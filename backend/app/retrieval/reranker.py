"""Cross-Encoder Reranker chấm lại điểm ứng viên từ Hybrid Search.

Mọi tham số (tên model, input_top_k, output_top_k, max_doc_chars, batch_size, device)
đều đọc từ config/retrieval.yaml, không hard-code.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from app.retrieval.config import RetrievalConfig, get_retrieval_config

logger = logging.getLogger(__name__)


class CrossEncoderReranker:
    """Chấm điểm lại (rerank) top ứng viên bằng CrossEncoder đa ngôn ngữ."""

    def __init__(self, config: Optional[RetrievalConfig] = None):
        self.config = config or get_retrieval_config()
        self._model = None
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

    def ensure_loaded(self) -> None:
        if self._model is None:
            from sentence_transformers import CrossEncoder

            max_len = int(self.config.reranker.get("max_length", 256))
            logger.info("Đang nạp reranker %s trên %s (max_length=%d)...", self.model_name, self._device, max_len)
            try:
                # Ưu tiên nạp trực tiếp từ cache cục bộ (tránh 10-15s ping HuggingFace Hub lúc khởi động)
                self._model = CrossEncoder(self.model_name, device=self._device, max_length=max_len, local_files_only=True)
            except Exception:
                self._model = CrossEncoder(self.model_name, device=self._device, max_length=max_len)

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
        try:
            self.ensure_loaded()
            pairs = [
                (
                    query,
                    f"{c.get('document_name', '')} > {c.get('structure_path') or c.get('citation', '')}: "
                    f"{(c.get('content') or '')[:max_doc_chars]}",
                )
                for c in pool
            ]
            scores = self._model.predict(pairs, batch_size=batch_size, show_progress_bar=False)
            ranked = sorted(
                zip(scores, pool),
                key=lambda x: float(x[0]),
                reverse=True,
            )
            min_score = self.config.reranker.get("min_score")
            max_drop = self.config.reranker.get("max_score_drop_from_top")
            if relaxed:
                # Câu hỏi phức hợp (2+ ý): nới lỏng ngưỡng lọc để giữ đủ điều luật cho cả các ý phụ
                if min_score is not None:
                    min_score = float(min_score) - 2.0
                if max_drop is not None:
                    max_drop = float(max_drop) + 2.5
            top_score = float(ranked[0][0]) if ranked else 0.0

            results: List[Dict[str, Any]] = []
            for sc, item in ranked[:out_k]:
                fsc = float(sc)
                # Luôn giữ tối thiểu top 1 nếu >= min_score; lọc các kết quả nhiễu cách quá xa top 1
                if results:
                    if min_score is not None and fsc < float(min_score):
                        continue
                    if max_drop is not None and (top_score - fsc) > float(max_drop):
                        continue
                entry = dict(item)
                entry["rerank_score"] = round(fsc, 4)
                entry["score"] = round(fsc, 4)
                results.append(entry)
            return results
        except Exception as exc:
            logger.warning("Reranker lỗi (%s), fallback giữ nguyên thứ tự Hybrid Search.", exc)
            return pool[:out_k]
