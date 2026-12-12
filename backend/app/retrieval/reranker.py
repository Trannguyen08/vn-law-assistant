"""Cross-Encoder Reranker chấm lại điểm ứng viên từ Hybrid Search.

Mọi tham số (tên model, input_top_k, output_top_k, max_doc_chars, batch_size, device)
đều đọc từ config/retrieval.yaml, không hard-code.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from app.retrieval.config import RetrievalConfig, get_retrieval_config
from app.retrieval.ltr_features import extract_ltr_features

logger = logging.getLogger(__name__)


class CrossEncoderReranker:
    """Chấm điểm lại (rerank) top ứng viên bằng CrossEncoder (hỗ trợ ONNX INT8 + PyTorch)."""

    def __init__(self, config: Optional[RetrievalConfig] = None):
        self.config = config or get_retrieval_config()
        self._model = None
        self._ort_session = None
        self._ort_tokenizer = None
        self._ltr_bundle: Optional[Dict[str, Any]] = None
        self._ltr_load_attempted: bool = False
        self._active_backend: str = "unloaded"
        self._last_mode: str = "none"
        self.cascade_hits: int = 0
        self.cascade_total: int = 0
        self._device: str = self.config.resolve_device(
            str(self.config.reranker.get("device", "auto"))
        )

    @property
    def model_name(self) -> str:
        return str(
            self.config.reranker.get(
                "model_name", "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"
            )
        )

    @property
    def active_backend(self) -> str:
        return self._active_backend

    @property
    def last_mode(self) -> str:
        return self._last_mode

    def _load_ltr_bundle(self) -> Optional[Dict[str, Any]]:
        if self._ltr_load_attempted:
            return self._ltr_bundle
        self._ltr_load_attempted = True
        raw_path = self.config.reranker.get("ltr_model_path", "data/models/ltr_reranker.joblib")
        if not raw_path:
            return None
        p = Path(str(raw_path))
        if not p.is_absolute():
            p = Path(__file__).resolve().parents[3] / p
        if not p.exists():
            return None
        try:
            import joblib

            self._ltr_bundle = joblib.load(p)
            logger.info("Đã nạp Cascade LTR Student Reranker từ %s.", p.name)
            return self._ltr_bundle
        except Exception as exc:
            logger.warning("Không nạp được Cascade LTR Reranker (%s).", exc)
            return None

    def _try_ltr_cascade(
        self,
        query: str,
        pool: List[Dict[str, Any]],
        *,
        out_k: int,
        relaxed: bool,
    ) -> Optional[List[Dict[str, Any]]]:
        """Chấm nhanh bằng Student LTR (~2ms); bỏ qua Cross-Encoder 12 tầng khi đủ tự tin."""
        if not bool(self.config.reranker.get("enable_ltr_cascade", True)):
            return None
        bundle = self._load_ltr_bundle()
        if not bundle or "student_model" not in bundle:
            return None

        X = extract_ltr_features(query, pool)
        if X.shape[0] == 0:
            return None
        student_scores = np.asarray(bundle["student_model"].predict(X), dtype=np.float32).reshape(-1)
        order = np.argsort(-student_scores)
        top1 = float(student_scores[order[0]])
        top2 = float(student_scores[order[1]]) if len(order) >= 2 else (top1 - 99.0)
        margin = top1 - top2

        cfg_margin = self.config.reranker.get("ltr_cascade_margin")
        threshold_margin = float(cfg_margin) if cfg_margin is not None else float(bundle.get("cascade_margin", 0.65))
        min_top1 = float(self.config.reranker.get("ltr_min_top1_score", bundle.get("min_top1_score", 0.0)))

        # Bỏ qua Cross-Encoder khi biên độ tin cậy đạt ngưỡng HOẶC khớp đích danh Điều/Số hiệu
        exact_hit = bool(X[order[0], 6] > 0.5 or X[order[0], 7] > 0.5)
        if not ((margin >= threshold_margin and top1 >= min_top1) or (exact_hit and top1 >= min_top1 - 0.5)):
            return None

        ranked = [(float(student_scores[i]), pool[int(i)]) for i in order]
        return self._format_ranked(ranked, out_k=out_k, relaxed=relaxed, mode="ltr_cascade_fast")

    def _format_ranked(
        self,
        ranked: List[Tuple[float, Dict[str, Any]]],
        *,
        out_k: int,
        relaxed: bool,
        mode: str,
    ) -> List[Dict[str, Any]]:
        min_score = self.config.reranker.get("min_score")
        max_drop = self.config.reranker.get("max_score_drop_from_top")
        if relaxed:
            if min_score is not None:
                min_score = float(min_score) - 2.0
            if max_drop is not None:
                max_drop = float(max_drop) + 2.5
        top_score = float(ranked[0][0]) if ranked else 0.0

        results: List[Dict[str, Any]] = []
        for sc, item in ranked[:out_k]:
            fsc = float(sc)
            if results:
                if min_score is not None and fsc < float(min_score):
                    continue
                if max_drop is not None and (top_score - fsc) > float(max_drop):
                    continue
            entry = dict(item)
            entry["rerank_score"] = round(fsc, 4)
            entry["score"] = round(fsc, 4)
            entry["rerank_mode"] = mode
            results.append(entry)
        self._last_mode = mode
        return results

    def _resolve_onnx_path(self) -> Optional[Path]:
        raw_path = self.config.reranker.get("onnx_model_path")
        if not raw_path:
            return None
        p = Path(str(raw_path))
        if not p.is_absolute():
            # Resolve relative to project root (parent of backend/)
            project_root = Path(__file__).resolve().parents[3]
            p = project_root / p
        return p if p.exists() else None

    def _try_load_onnx(self) -> bool:
        onnx_path = self._resolve_onnx_path()
        if onnx_path is None:
            return False
        try:
            import onnxruntime as ort
            from transformers import AutoTokenizer

            sess_opts = ort.SessionOptions()
            sess_opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            # Tắt spin-wait của ORT để không chiếm CPU khi PyTorch/FAISS chạy cùng process
            sess_opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
            sess_opts.add_session_config_entry("session.inter_op.allow_spinning", "0")
            sess_opts.intra_op_num_threads = max(1, (os.cpu_count() or 4) // 2)
            sess_opts.inter_op_num_threads = 1
            providers = ["CUDAExecutionProvider", "CPUExecutionProvider"] if self._device == "cuda" else ["CPUExecutionProvider"]
            self._ort_session = ort.InferenceSession(str(onnx_path), sess_options=sess_opts, providers=providers)
            tok_dir = onnx_path.parent
            try:
                self._ort_tokenizer = AutoTokenizer.from_pretrained(str(tok_dir), local_files_only=True)
            except Exception:
                self._ort_tokenizer = AutoTokenizer.from_pretrained(self.model_name, local_files_only=True)
            self._active_backend = "onnx"
            logger.info("Đã nạp reranker ONNX (%s) trên %s.", onnx_path.name, self._device)
            return True
        except Exception as exc:
            logger.warning("Không nạp được ONNX reranker (%s), fallback sang PyTorch.", exc)
            self._ort_session = None
            self._ort_tokenizer = None
            return False

    def ensure_loaded(self) -> None:
        if self._ort_session is not None or self._model is not None:
            return

        preferred_backend = str(self.config.reranker.get("backend", "auto")).lower()
        if preferred_backend in ("auto", "onnx") and self._device == "cpu":
            if self._try_load_onnx():
                return
        elif preferred_backend == "onnx":
            if self._try_load_onnx():
                return

        from sentence_transformers import CrossEncoder

        max_len = int(self.config.reranker.get("max_length", 256))
        logger.info("Đang nạp reranker PyTorch %s trên %s (max_length=%d)...", self.model_name, self._device, max_len)
        try:
            # Ưu tiên nạp trực tiếp từ cache cục bộ (tránh 10-15s ping HuggingFace Hub lúc khởi động)
            self._model = CrossEncoder(self.model_name, device=self._device, max_length=max_len, local_files_only=True)
        except Exception:
            self._model = CrossEncoder(self.model_name, device=self._device, max_length=max_len)
        self._active_backend = "torch"

    def _predict_scores(self, pairs: List[Tuple[str, str]], batch_size: int) -> List[float]:
        if self._ort_session is not None and self._ort_tokenizer is not None:
            max_len = int(self.config.reranker.get("max_length", 256))
            valid_inputs = {inp.name for inp in self._ort_session.get_inputs()}
            scores: List[float] = []
            for start in range(0, len(pairs), batch_size):
                chunk = pairs[start : start + batch_size]
                enc = self._ort_tokenizer(
                    [p[0] for p in chunk],
                    [p[1] for p in chunk],
                    padding=True,
                    truncation=True,
                    max_length=max_len,
                    return_tensors="np",
                )
                ort_inputs = {k: np.asarray(v, dtype=np.int64) for k, v in enc.items() if k in valid_inputs}
                logits = self._ort_session.run(None, ort_inputs)[0]
                scores.extend(np.asarray(logits, dtype=np.float32).reshape(-1).tolist())
            return scores

        raw_scores = self._model.predict(pairs, batch_size=batch_size, show_progress_bar=False)
        return [float(s) for s in raw_scores]

    def rerank(
        self,
        query: str,
        candidates: List[Dict[str, Any]],
        *,
        top_k: Optional[int] = None,
        relaxed: bool = False,
    ) -> List[Dict[str, Any]]:
        """Chấm lại điểm `candidates` và trả về top_k ứng viên tốt nhất."""
        if not candidates:
            return []

        input_k = int(self.config.reranker.get("input_top_k", 30))
        out_k = int(top_k or self.config.reranker.get("output_top_k", 6))
        max_doc_chars = int(self.config.reranker.get("max_doc_chars", 800))
        batch_size = int(self.config.reranker.get("batch_size", 32))

        pool = candidates[:input_k]
        self.cascade_total += 1
        try:
            # 1. Cascade LTR Student (~2ms): bỏ qua Cross-Encoder 12 tầng khi đủ tự tin
            fast_results = self._try_ltr_cascade(query, pool, out_k=out_k, relaxed=relaxed)
            if fast_results is not None:
                self.cascade_hits += 1
                return fast_results

            # 2. Fallback: 12-layer Cross-Encoder cho các câu nhập nhằng / khó phân định
            self.ensure_loaded()
            pairs = [
                (
                    query,
                    f"{c.get('document_name', '')} > {c.get('structure_path') or c.get('citation', '')}: "
                    f"{(c.get('content') or '')[:max_doc_chars]}",
                )
                for c in pool
            ]
            scores = self._predict_scores(pairs, batch_size=batch_size)
            ranked = sorted(
                zip(scores, pool),
                key=lambda x: float(x[0]),
                reverse=True,
            )
            return self._format_ranked(ranked, out_k=out_k, relaxed=relaxed, mode=f"cross_encoder_{self._active_backend}")
        except Exception as exc:
            logger.warning("Reranker lỗi (%s), fallback giữ nguyên thứ tự Hybrid Search.", exc)
            return pool[:out_k]
