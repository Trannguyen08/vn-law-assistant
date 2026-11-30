"""FAISS Vector Store lưu embedding + metadata cho các chunk pháp luật Việt Nam."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
from sqlalchemy.orm import Session

from app.models.db_models import Chunk, Document
from app.retrieval.config import RetrievalConfig, get_retrieval_config

logger = logging.getLogger(__name__)


class FaissVectorStore:
    """Quản lý FAISS IndexFlatIP (cosine similarity) và metadata chunk trên đĩa (data/index/)."""

    def __init__(self, config: Optional[RetrievalConfig] = None):
        self.config = config or get_retrieval_config()
        self._model = None
        self._index = None
        self._items: List[Dict[str, Any]] = []
        self._device: str = self.config.resolve_device(
            str(self.config.embedding.get("device", "auto"))
        )

    @property
    def model_name(self) -> str:
        return str(self.config.embedding.get("model_name", "intfloat/multilingual-e5-base"))

    def _is_e5_model(self) -> bool:
        return "e5" in self.model_name.lower()

    def _format_passage(self, text: str) -> str:
        max_chars = int(self.config.embedding.get("max_passage_chars", 1400))
        clipped = (text or "")[:max_chars]
        if self._is_e5_model():
            prefix = str(self.config.embedding.get("passage_prefix", "passage: "))
            return f"{prefix}{clipped}"
        return clipped

    def _format_query(self, query: str) -> str:
        q = (query or "").strip()
        if self._is_e5_model():
            prefix = str(self.config.embedding.get("query_prefix", "query: "))
            return f"{prefix}{q}"
        return q

    def _load_model(self):
        if self._model is None:
            from sentence_transformers import SentenceTransformer

            logger.info("Đang nạp embedding model %s trên %s...", self.model_name, self._device)
            self._model = SentenceTransformer(self.model_name, device=self._device)
        return self._model

    def encode_passages(self, texts: List[str], *, show_progress: bool = False) -> np.ndarray:
        model = self._load_model()
        formatted = [self._format_passage(t) for t in texts]
        batch_size = int(self.config.embedding.get("batch_size", 32))
        normalize = bool(self.config.embedding.get("normalize", True))
        vecs = model.encode(
            formatted,
            batch_size=batch_size,
            normalize_embeddings=normalize,
            show_progress_bar=show_progress,
        )
        return np.asarray(vecs, dtype="float32")

    def encode_query(self, query: str) -> np.ndarray:
        model = self._load_model()
        normalize = bool(self.config.embedding.get("normalize", True))
        vec = model.encode(
            [self._format_query(query)],
            normalize_embeddings=normalize,
            show_progress_bar=False,
        )
        return np.asarray(vec, dtype="float32")

    def rebuild_from_db(self, db: Session) -> Dict[str, Any]:
        """Tạo lại toàn bộ FAISS index và metadata JSON từ bảng chunks (idempotent)."""
        rows = (
            db.query(Chunk, Document)
            .join(Document, Chunk.document_id == Document.id)
            .order_by(Chunk.id.asc())
            .all()
        )
        items: List[Dict[str, Any]] = []
        embed_texts: List[str] = []

        for chunk, doc in rows:
            meta = dict(chunk.meta or {})
            embed_text = meta.get("embed_text") or f"{doc.ten} > {chunk.citation}: {chunk.content}"
            item = {
                "chunk_id": chunk.id,
                "document_id": doc.id,
                "document_name": doc.ten,
                "so_hieu": doc.so_hieu,
                "loai_van_ban": meta.get("loai_van_ban") or doc.loai_van_ban,
                "linh_vuc": meta.get("linh_vuc") or doc.linh_vuc,
                "tinh_trang_hieu_luc": meta.get("tinh_trang_hieu_luc") or doc.tinh_trang_hieu_luc or "Còn hiệu lực",
                "ngay_hieu_luc": meta.get("ngay_hieu_luc") or doc.ngay_hieu_luc,
                "nam": meta.get("nam") or doc.nam,
                "url": doc.url,
                "citation": chunk.citation,
                "structure_path": meta.get("structure_path") or chunk.citation,
                "level": meta.get("level") or "dieu",
                "dieu": meta.get("dieu"),
                "khoan": meta.get("khoan"),
                "diem": meta.get("diem"),
                "parent_node_id": meta.get("parent_node_id"),
                "parent_chunk_id": meta.get("parent_chunk_id"),
                "content": chunk.content,
            }
            items.append(item)
            embed_texts.append(embed_text)

        if not items:
            self._items = []
            self._index = None
            return {
                "total_vectors": 0,
                "dim": 0,
                "model": self.model_name,
                "device": self._device,
                "index_path": str(self.config.faiss_index_path),
            }

        # Encode TRƯỚC khi import faiss để tránh xung đột OpenMP (libiomp5md) trên Windows
        vectors = self.encode_passages(embed_texts, show_progress=True)
        import faiss

        dim = int(vectors.shape[1])
        index = faiss.IndexFlatIP(dim)
        index.add(vectors)

        idx_path = self.config.faiss_index_path
        meta_path = self.config.faiss_meta_path
        idx_path.parent.mkdir(parents=True, exist_ok=True)
        faiss.write_index(index, str(idx_path))
        meta_path.write_text(
            json.dumps(
                {
                    "model_name": self.model_name,
                    "dim": dim,
                    "items": items,
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        self._index = index
        self._items = items
        return {
            "total_vectors": len(items),
            "dim": dim,
            "model": self.model_name,
            "device": self._device,
            "index_path": str(idx_path),
        }

    def load_from_disk(self) -> bool:
        """Nạp FAISS index và metadata từ đĩa; trả về False nếu chưa có hoặc lệch model."""
        idx_path = self.config.faiss_index_path
        meta_path = self.config.faiss_meta_path
        if not idx_path.exists() or not meta_path.exists():
            return False
        try:
            import faiss

            meta_obj = json.loads(meta_path.read_text(encoding="utf-8"))
            if meta_obj.get("model_name") != self.model_name:
                logger.info(
                    "FAISS index model (%s) khác config (%s), cần rebuild.",
                    meta_obj.get("model_name"),
                    self.model_name,
                )
                return False
            self._index = faiss.read_index(str(idx_path))
            self._items = meta_obj.get("items") or []
            return len(self._items) == self._index.ntotal and len(self._items) > 0
        except Exception as exc:
            logger.warning("Không nạp được FAISS index từ đĩa: %s", exc)
            return False

    def ensure_loaded(self, db: Session) -> None:
        if self._index is not None and self._items:
            return
        if self.load_from_disk():
            return
        self.rebuild_from_db(db)

    @property
    def items(self) -> List[Dict[str, Any]]:
        return self._items

    def search(
        self,
        db: Session,
        query: str,
        top_k: int = 50,
        document_id: Optional[int] = None,
        linh_vuc: Optional[str] = None,
        tinh_trang_hieu_luc: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Tìm top-K chunk bằng cosine similarity trên FAISS, có hỗ trợ filter metadata."""
        self.ensure_loaded(db)
        if self._index is None or not self._items:
            return []

        q_vec = self.encode_query(query)
        has_filter = any(v is not None for v in (document_id, linh_vuc, tinh_trang_hieu_luc))
        fetch_k = min(len(self._items), max(top_k * 5, 200) if has_filter else top_k)

        scores, indices = self._index.search(q_vec, fetch_k)
        results: List[Dict[str, Any]] = []
        for score, idx in zip(scores[0], indices[0]):
            if idx < 0 or idx >= len(self._items):
                continue
            item = self._items[int(idx)]
            if document_id is not None and item["document_id"] != document_id:
                continue
            if linh_vuc and (item.get("linh_vuc") or "").lower() != linh_vuc.lower():
                continue
            if tinh_trang_hieu_luc and (item.get("tinh_trang_hieu_luc") or "").lower() != tinh_trang_hieu_luc.lower():
                continue
            results.append({**item, "vector_score": float(score), "score": float(score)})
            if len(results) >= top_k:
                break
        return results
