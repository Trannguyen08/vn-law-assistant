"""Hybrid Retriever: kết hợp FAISS Semantic Vector + BM25 bằng Reciprocal Rank Fusion (RRF)."""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Sequence, Tuple

from rank_bm25 import BM25Okapi
from sqlalchemy.orm import Session

from app.pipeline.index import _tokenize_vi
from app.retrieval.config import RetrievalConfig, get_retrieval_config
from app.retrieval.vector_store import FaissVectorStore

logger = logging.getLogger(__name__)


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
        self._bm25: Optional[BM25Okapi] = None
        self._items: List[Dict[str, Any]] = []

    def _refresh_bm25_from_store(self) -> None:
        self._items = list(self.vector_store.items)
        corpus_tokens: List[List[str]] = []
        for it in self._items:
            searchable = (
                f"{it.get('document_name', '')} {it.get('so_hieu') or ''} "
                f"{it.get('linh_vuc') or ''} {it.get('structure_path') or ''} "
                f"{it.get('citation', '')} {it.get('content', '')}"
            )
            toks = _tokenize_vi(searchable)
            corpus_tokens.append(toks if toks else ["empty"])
        self._bm25 = BM25Okapi(corpus_tokens) if corpus_tokens else None

    def ensure_ready(self, db: Session) -> None:
        """Đảm bảo FAISS index, embedding model và BM25 pre-tokenized đã nạp sẵn vào RAM."""
        self.vector_store.ensure_loaded(db)
        if bool(self.config.hybrid.get("enable_vector", True)):
            self.vector_store._load_model()
        if self._bm25 is not None and len(self._items) == len(self.vector_store.items):
            return
        self._refresh_bm25_from_store()

    def sync_documents(self, db: Session, document_ids: List[int]) -> Dict[str, Any]:
        """Cập nhật tăng dần FAISS + làm mới BM25 cho các văn bản mới crawl."""
        stats = self.vector_store.upsert_documents(db, document_ids)
        self._refresh_bm25_from_store()
        return stats

    def remove_documents(self, document_ids: List[int]) -> Dict[str, Any]:
        """Xóa các văn bản khỏi FAISS + làm mới BM25."""
        stats = self.vector_store.remove_documents(document_ids)
        self._refresh_bm25_from_store()
        return stats

    def rebuild_all(self, db: Session) -> Dict[str, Any]:
        """Tái xây dựng toàn bộ FAISS + BM25."""
        stats = self.vector_store.rebuild_from_db(db)
        self._refresh_bm25_from_store()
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

        raw_scores = self._bm25.get_scores(q_tokens)
        scored: List[Tuple[float, int]] = []
        for idx, score in enumerate(raw_scores):
            if score <= 0:
                continue
            it = self._items[idx]
            if document_id is not None and it["document_id"] != document_id:
                continue
            if linh_vuc and (it.get("linh_vuc") or "").lower() != linh_vuc.lower():
                continue
            if tinh_trang_hieu_luc and (it.get("tinh_trang_hieu_luc") or "").lower() != tinh_trang_hieu_luc.lower():
                continue
            scored.append((float(score), idx))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [
            {**self._items[idx], "bm25_score": sc, "score": sc}
            for sc, idx in scored[:top_k]
        ]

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
        vec_k = int(hcfg.get("vector_top_k", 40))
        bm25_k = int(hcfg.get("bm25_top_k", 40))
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
            weight = 1.25 if idx == 0 else 1.0
            hits = self.search_single(
                db,
                q,
                top_k=max(out_k * 2, 24),
                document_id=document_id,
                linh_vuc=linh_vuc,
                tinh_trang_hieu_luc=tinh_trang_hieu_luc,
                query_vector=qv,
            )
            ranked_lists.append((hits, weight))

        return reciprocal_rank_fusion(ranked_lists, rrf_k=rrf_k, top_k=out_k)
