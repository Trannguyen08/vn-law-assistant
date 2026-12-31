"""Hybrid Retriever: kết hợp FAISS Semantic Vector + Fast Inverted-Index BM25 (NumPy) bằng Reciprocal Rank Fusion (RRF)."""

from __future__ import annotations

from collections import Counter, defaultdict
import logging
import math
import pickle
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from sqlalchemy.orm import Session

from app.core.config import settings
from app.pipeline.index import _tokenize_vi
from app.retrieval.config import RetrievalConfig, get_retrieval_config
from app.retrieval.vector_store import FaissVectorStore

logger = logging.getLogger(__name__)


class FastInvertedBM25:
    """
    BM25 Okapi dùng Inverted Index + NumPy vectorized (nhanh hơn rank_bm25 >1.000 lần trên >100k chunks).
    Chỉ chạm tới các doc thực sự chứa từ khóa truy vấn thay vì duyệt vét cạn toàn bộ 166k dict Python.
    """

    def __init__(self, k1: float = 1.5, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b
        self.num_docs: int = 0
        self.avgdl: float = 1.0
        self.doc_len: np.ndarray = np.empty(0, dtype=np.float32)
        self.idf: Dict[str, float] = {}
        # term -> (doc_ids: np.ndarray[int32], tf: np.ndarray[float32])
        self.postings: Dict[str, Tuple[np.ndarray, np.ndarray]] = {}

    @classmethod
    def build(cls, corpus_tokens: List[List[str]], k1: float = 1.5, b: float = 0.75) -> "FastInvertedBM25":
        inst = cls(k1=k1, b=b)
        n = len(corpus_tokens)
        inst.num_docs = n
        if n == 0:
            return inst

        lens = np.empty(n, dtype=np.float32)
        raw_postings: Dict[str, Tuple[List[int], List[int]]] = defaultdict(lambda: ([], []))
        for doc_id, toks in enumerate(corpus_tokens):
            lens[doc_id] = float(len(toks))
            tf_map = Counter(toks)
            for term, freq in tf_map.items():
                d_list, f_list = raw_postings[term]
                d_list.append(doc_id)
                f_list.append(freq)

        inst.doc_len = lens
        inst.avgdl = float(lens.mean()) if n > 0 else 1.0

        # Chuẩn công thức IDF của BM25Okapi (có floor chống âm)
        idf_vals: Dict[str, float] = {}
        neg_terms: List[str] = []
        for term, (d_list, f_list) in raw_postings.items():
            df = len(d_list)
            val = math.log((n - df + 0.5) / (df + 0.5))
            idf_vals[term] = val
            if val < 0:
                neg_terms.append(term)
            inst.postings[term] = (
                np.asarray(d_list, dtype=np.int32),
                np.asarray(f_list, dtype=np.float32),
            )
        if idf_vals:
            avg_idf = sum(idf_vals.values()) / len(idf_vals)
            eps = 0.25 * max(avg_idf, 0.01)
            for t in neg_terms:
                idf_vals[t] = eps
        inst.idf = idf_vals
        return inst

    def get_top_indices(self, q_tokens: List[str], top_n: int = 200) -> Tuple[np.ndarray, np.ndarray]:
        """Tính điểm BM25 siêu nhanh bằng NumPy và trả về (indices, scores) giảm dần."""
        if self.num_docs == 0 or not q_tokens:
            return np.empty(0, dtype=np.int32), np.empty(0, dtype=np.float32)

        scores = np.zeros(self.num_docs, dtype=np.float32)
        k1 = self.k1
        b = self.b
        avgdl = self.avgdl or 1.0
        k1_one = k1 + 1.0
        norm_base = k1 * (1.0 - b)
        norm_slope = k1 * b / avgdl

        # Gộp tần suất token trong query để tránh lặp dư
        q_counts = Counter(q_tokens)
        touched = False
        for term, q_mult in q_counts.items():
            posting = self.postings.get(term)
            if posting is None:
                continue
            touched = True
            doc_ids, tfs = posting
            idf = self.idf.get(term, 0.0) * float(q_mult)
            denom = tfs + norm_base + norm_slope * self.doc_len[doc_ids]
            contrib = idf * (tfs * k1_one / denom)
            np.add.at(scores, doc_ids, contrib)

        if not touched:
            return np.empty(0, dtype=np.int32), np.empty(0, dtype=np.float32)

        nz_idx = np.flatnonzero(scores > 0.0)
        if nz_idx.size == 0:
            return np.empty(0, dtype=np.int32), np.empty(0, dtype=np.float32)

        nz_scores = scores[nz_idx]
        if nz_idx.size <= top_n:
            order = np.argsort(-nz_scores)
            return nz_idx[order], nz_scores[order]

        part = np.argpartition(-nz_scores, top_n)[:top_n]
        top_idx = nz_idx[part]
        top_sc = nz_scores[part]
        order = np.argsort(-top_sc)
        return top_idx[order], top_sc[order]


def reciprocal_rank_fusion(
    ranked_lists: Sequence[Tuple[List[Dict[str, Any]], float]],
    *,
    rrf_k: int = 60,
    top_k: int = 35,
) -> List[Dict[str, Any]]:
    """
    Gộp nhiều danh sách xếp hạng bằng Reciprocal Rank Fusion:
        score(d) = sum_i weight_i / (rrf_k + rank_i(d))
    Giữ lại metadata phong phú nhất của từng chunk_id.
    """
    scores: Dict[int, float] = {}
    items_by_id: Dict[int, Dict[str, Any]] = {}

    for hits, weight in ranked_lists:
        if not hits or weight <= 0:
            continue
        for rank, item in enumerate(hits, start=1):
            cid = int(item["chunk_id"])
            scores[cid] = scores.get(cid, 0.0) + float(weight) / (float(rrf_k) + float(rank))
            if cid not in items_by_id:
                items_by_id[cid] = dict(item)
            else:
                # Bổ sung điểm thành phần (vector_score / bm25_score) nếu có
                for key in ("vector_score", "bm25_score"):
                    if key in item and key not in items_by_id[cid]:
                        items_by_id[cid][key] = item[key]

    ordered = sorted(scores.items(), key=lambda x: x[1], reverse=True)[:top_k]
    fused: List[Dict[str, Any]] = []
    for cid, rrf_score in ordered:
        entry = dict(items_by_id[cid])
        entry["rrf_score"] = round(float(rrf_score), 6)
        entry["score"] = round(float(rrf_score), 6)
        fused.append(entry)
    return fused


class HybridRetriever:
    """Truy hồi kết hợp Vector (FAISS) + Từ khóa (BM25 pre-tokenized) + RRF + filter metadata."""

    def __init__(self, config: Optional[RetrievalConfig] = None):
        self.config = config or get_retrieval_config()
        self.vector_store = FaissVectorStore(self.config)
        self._bm25: Optional[FastInvertedBM25] = None
        self._items: List[Dict[str, Any]] = []
        self._ready_lock = threading.Lock()

    @property
    def _bm25_cache_path(self) -> Path:
        return settings.index_dir / "bm25_inverted.pkl"

    def _refresh_bm25_from_store(self, *, use_cache: bool = True) -> None:
        self._items = list(self.vector_store.items)
        n = len(self._items)
        if use_cache and n > 0 and self._bm25_cache_path.exists():
            try:
                cached = pickle.loads(self._bm25_cache_path.read_bytes())
                if isinstance(cached, FastInvertedBM25) and cached.num_docs == n:
                    self._bm25 = cached
                    logger.info("Đã nạp nhanh BM25 Inverted Index từ cache (%d chunks).", n)
                    return
            except Exception as exc:
                logger.warning("Không nạp được BM25 cache, sẽ tạo mới: %s", exc)

        corpus_tokens: List[List[str]] = []
        for it in self._items:
            searchable = (
                f"{it.get('document_name', '')} {it.get('so_hieu') or ''} "
                f"{it.get('linh_vuc') or ''} {it.get('structure_path') or ''} "
                f"{it.get('citation', '')} {it.get('content', '')}"
            )
            toks = _tokenize_vi(searchable)
            corpus_tokens.append(toks if toks else ["empty"])
        self._bm25 = FastInvertedBM25.build(corpus_tokens) if corpus_tokens else None
        if self._bm25 is not None and n > 0:
            try:
                self._bm25_cache_path.parent.mkdir(parents=True, exist_ok=True)
                self._bm25_cache_path.write_bytes(pickle.dumps(self._bm25, protocol=pickle.HIGHEST_PROTOCOL))
                logger.info("Đã lưu cache BM25 Inverted Index (%d chunks).", n)
            except Exception as exc:
                logger.warning("Không lưu được BM25 cache: %s", exc)

    def ensure_ready(self, db: Session) -> None:
        """Đảm bảo FAISS index, embedding model và BM25 pre-tokenized đã nạp sẵn vào RAM (thread-safe)."""
        if self._bm25 is not None and len(self._items) == len(self.vector_store.items):
            return
        with self._ready_lock:
            self.vector_store.ensure_loaded(db)
            if bool(self.config.hybrid.get("enable_vector", True)):
                self.vector_store._load_model()
            if self._bm25 is not None and len(self._items) == len(self.vector_store.items):
                return
            self._refresh_bm25_from_store(use_cache=True)

    def sync_documents(self, db: Session, document_ids: List[int]) -> Dict[str, Any]:
        """Cập nhật tăng dần FAISS + làm mới BM25 cho các văn bản mới crawl."""
        stats = self.vector_store.upsert_documents(db, document_ids)
        self._refresh_bm25_from_store(use_cache=False)
        return stats

    def remove_documents(self, document_ids: List[int]) -> Dict[str, Any]:
        """Xóa các văn bản khỏi FAISS + làm mới BM25."""
        stats = self.vector_store.remove_documents(document_ids)
        self._refresh_bm25_from_store(use_cache=False)
        return stats

    def rebuild_all(self, db: Session) -> Dict[str, Any]:
        """Tái xây dựng toàn bộ FAISS + BM25."""
        stats = self.vector_store.rebuild_from_db(db)
        self._refresh_bm25_from_store(use_cache=False)
        return stats

    def _search_bm25(
        self,
        query: str,
        top_k: int = 50,
        document_id: Optional[int] = None,
        linh_vuc: Optional[str] = None,
        tinh_trang_hieu_luc: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        if self._bm25 is None or not self._items:
            return []
        q_tokens = _tokenize_vi(query)
        if not q_tokens:
            return []

        has_filter = any([document_id is not None, linh_vuc, tinh_trang_hieu_luc])
        pool_size = max(top_k * 8, 400) if has_filter else max(top_k * 2, 100)
        top_idx, top_sc = self._bm25.get_top_indices(q_tokens, top_n=pool_size)

        results: List[Dict[str, Any]] = []
        lv_low = (linh_vuc or "").lower()
        tt_low = (tinh_trang_hieu_luc or "").lower()
        for idx_raw, sc_raw in zip(top_idx.tolist(), top_sc.tolist()):
            it = self._items[idx_raw]
            if document_id is not None and it["document_id"] != document_id:
                continue
            if lv_low and (it.get("linh_vuc") or "").lower() != lv_low:
                continue
            if tt_low and (it.get("tinh_trang_hieu_luc") or "").lower() != tt_low:
                continue
            results.append({**it, "bm25_score": float(sc_raw), "score": float(sc_raw)})
            if len(results) >= top_k:
                break
        return results

    def search_single(
        self,
        db: Session,
        query: str,
        *,
        top_k: Optional[int] = None,
        document_id: Optional[int] = None,
        linh_vuc: Optional[str] = None,
        tinh_trang_hieu_luc: Optional[str] = None,
        query_vector: Optional[Any] = None,
    ) -> List[Dict[str, Any]]:
        """Tìm kiếm hybrid cho 1 câu truy vấn, gộp vector + BM25 bằng RRF."""
        self.ensure_ready(db)
        hcfg = self.config.hybrid
        rrf_k = int(hcfg.get("rrf_k", 60))
        vec_w = float(hcfg.get("vector_weight", 1.0))
        bm25_w = float(hcfg.get("bm25_weight", 1.0))
        vec_k = max(int(hcfg.get("vector_top_k", 40)), 80)
        bm25_k = max(int(hcfg.get("bm25_top_k", 40)), 100)
        out_k = int(top_k or hcfg.get("fused_top_k", 14))

        ranked_lists: List[Tuple[List[Dict[str, Any]], float]] = []
        if bool(hcfg.get("enable_vector", True)):
            vec_hits = self.vector_store.search(
                db,
                query=query,
                top_k=vec_k,
                document_id=document_id,
                linh_vuc=linh_vuc,
                tinh_trang_hieu_luc=tinh_trang_hieu_luc,
                query_vector=query_vector,
            )
            ranked_lists.append((vec_hits, vec_w))

        if bool(hcfg.get("enable_bm25", True)):
            bm25_hits = self._search_bm25(
                query=query,
                top_k=bm25_k,
                document_id=document_id,
                linh_vuc=linh_vuc,
                tinh_trang_hieu_luc=tinh_trang_hieu_luc,
            )
            ranked_lists.append((bm25_hits, bm25_w))

        return reciprocal_rank_fusion(ranked_lists, rrf_k=rrf_k, top_k=out_k)

    def search_multi_queries(
        self,
        db: Session,
        queries: List[str],
        *,
        top_k: Optional[int] = None,
        document_id: Optional[int] = None,
        linh_vuc: Optional[str] = None,
        tinh_trang_hieu_luc: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Tìm nhiều câu truy vấn (encode 1 batch duy nhất) rồi gộp tiếp bằng RRF."""
        clean_queries = [q.strip() for q in queries if q and q.strip()]
        if not clean_queries:
            return []
        if len(clean_queries) == 1:
            return self.search_single(
                db,
                clean_queries[0],
                top_k=top_k,
                document_id=document_id,
                linh_vuc=linh_vuc,
                tinh_trang_hieu_luc=tinh_trang_hieu_luc,
            )

        self.ensure_ready(db)
        hcfg = self.config.hybrid
        rrf_k = int(hcfg.get("rrf_k", 60))
        out_k = int(top_k or hcfg.get("fused_top_k", 14))

        # Batch encode toàn bộ queries trong 1 lần gọi duy nhất (nhanh gấp 3-4x trên CPU)
        q_vecs = (
            self.vector_store.encode_queries(clean_queries)
            if bool(hcfg.get("enable_vector", True))
            else [None] * len(clean_queries)
        )

        ranked_lists: List[Tuple[List[Dict[str, Any]], float]] = []
        for idx, (q, qv) in enumerate(zip(clean_queries, q_vecs)):
            # Ưu tiên câu truy vấn đã chuẩn hóa sang thuật ngữ pháp lý chuẩn (idx >= 1) hơn văn nói gốc (idx == 0)
            weight = 1.35 if idx == 1 else (0.95 if idx == 0 else 1.0)
            hits = self.search_single(
                db,
                q,
                top_k=max(out_k * 2, 60),
                document_id=document_id,
                linh_vuc=linh_vuc,
                tinh_trang_hieu_luc=tinh_trang_hieu_luc,
                query_vector=qv,
            )
            ranked_lists.append((hits, weight))

        fused = reciprocal_rank_fusion(ranked_lists, rrf_k=rrf_k, top_k=max(out_k * 2, 80))

        # Phrase-match boost tổng quát: nếu nội dung chunk chứa nguyên cụm 4+ từ pháp lý từ câu truy vấn đã viết lại
        # (vd: "không chấp hành hiệu lệnh của đèn tín hiệu giao thông", "hành vi trốn thuế", "nồng độ cồn")
        # thì cộng điểm nhẹ để không bị chìm dưới các Điều mở đầu chung chung.
        legal_q = (clean_queries[1] if len(clean_queries) > 1 else clean_queries[0]).lower()
        legal_words = [w for w in legal_q.split() if len(w) >= 2]
        ngrams_4 = [" ".join(legal_words[i : i + 4]) for i in range(max(0, len(legal_words) - 3))]
        if ngrams_4:
            for item in fused:
                body_low = (item.get("content") or "").lower()
                hits_ng = sum(1 for ng in ngrams_4 if ng in body_low)
                if hits_ng > 0:
                    boost = min(0.035, 0.012 * hits_ng)
                    item["score"] = round(float(item.get("score", 0.0)) + boost, 6)
            fused.sort(key=lambda x: float(x.get("score", 0.0)), reverse=True)

        return fused[:out_k]
