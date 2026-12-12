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
        if bool(self.config.embedding.get("use_local_finetuned", False)):
            local_raw = self.config.embedding.get("local_model_path")
            if local_raw:
                p = Path(str(local_raw))
                if not p.is_absolute():
                    p = Path(__file__).resolve().parents[3] / p
                if p.exists():
                    return str(p)
                logger.warning("Không tìm thấy model fine-tune tại %s, fallback về model_name gốc.", p)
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
            try:
                # Ưu tiên nạp trực tiếp từ cache cục bộ để không tốn thời gian ping HuggingFace Hub khi khởi động
                self._model = SentenceTransformer(self.model_name, device=self._device, local_files_only=True)
            except Exception:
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
        return self.encode_queries([query])

    def encode_queries(self, queries: List[str]) -> np.ndarray:
        model = self._load_model()
        normalize = bool(self.config.embedding.get("normalize", True))
        formatted = [self._format_query(q) for q in queries]
        vecs = model.encode(
            formatted,
            batch_size=max(len(formatted), 1),
            normalize_embeddings=normalize,
            show_progress_bar=False,
        )
        return np.asarray(vecs, dtype="float32")

    @staticmethod
    def _build_item_and_embed_text(chunk: Chunk, doc: Document) -> tuple[Dict[str, Any], str]:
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
        return item, embed_text

    def _persist_index(self, vectors: np.ndarray, items: List[Dict[str, Any]]) -> Dict[str, Any]:
        import faiss

        idx_path = self.config.faiss_index_path
        meta_path = self.config.faiss_meta_path
        idx_path.parent.mkdir(parents=True, exist_ok=True)

        if len(items) == 0 or vectors.size == 0:
            self._index = None
            self._items = []
            if idx_path.exists():
                idx_path.unlink()
            meta_path.write_text(
                json.dumps({"model_name": self.model_name, "dim": 0, "items": []}, ensure_ascii=False),
                encoding="utf-8",
            )
            return {
                "total_vectors": 0,
                "dim": 0,
                "model": self.model_name,
                "device": self._device,
                "index_path": str(idx_path),
            }

        vectors = np.ascontiguousarray(vectors, dtype="float32")
        dim = int(vectors.shape[1])
        index = faiss.IndexFlatIP(dim)
        index.add(vectors)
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

    def rebuild_from_db(self, db: Session) -> Dict[str, Any]:
        """Tạo lại toàn bộ FAISS index và metadata JSON từ bảng chunks (idempotent, không kéo full-text lớn)."""
        from sqlalchemy.orm import defer

        rows = (
            db.query(Chunk, Document)
            .join(Document, Chunk.document_id == Document.id)
            .options(defer(Document.raw_text), defer(Document.clean_text))
            .order_by(Chunk.id.asc())
            .yield_per(2000)
        )
        items: List[Dict[str, Any]] = []
        embed_texts: List[str] = []

        for chunk, doc in rows:
            item, embed_text = self._build_item_and_embed_text(chunk, doc)
            items.append(item)
            embed_texts.append(embed_text)

        if not items:
            return self._persist_index(np.empty((0, 0), dtype="float32"), [])

        # Encode TRƯỚC khi import faiss để tránh xung đột OpenMP (libiomp5md) trên Windows
        vectors = self.encode_passages(embed_texts, show_progress=True)
        return self._persist_index(vectors, items)

    def upsert_documents(self, db: Session, document_ids: List[int]) -> Dict[str, Any]:
        """
        Cập nhật tăng dần (incremental) FAISS index chỉ cho các document_ids mới/vừa sửa.
        Giữ nguyên vectors của các văn bản khác, chỉ encode lại chunks của document_ids mục tiêu.
        """
        target_ids = {int(d) for d in document_ids if d is not None}
        if not target_ids:
            return {"mode": "noop", "total_vectors": len(self._items), "encoded_chunks": 0}

        # Nếu chưa có index cũ -> build full 1 lần
        if self._index is None and not self.load_from_disk():
            stats = self.rebuild_from_db(db)
            stats["mode"] = "full_rebuild"
            stats["encoded_chunks"] = stats["total_vectors"]
            return stats

        # Lấy toàn bộ chunks mới từ DB cho target_ids (không kéo raw_text/clean_text)
        from sqlalchemy.orm import defer

        rows = (
            db.query(Chunk, Document)
            .join(Document, Chunk.document_id == Document.id)
            .options(defer(Document.raw_text), defer(Document.clean_text))
            .filter(Chunk.document_id.in_(list(target_ids)))
            .order_by(Chunk.id.asc())
            .all()
        )
        new_items: List[Dict[str, Any]] = []
        new_texts: List[str] = []
        for chunk, doc in rows:
            item, embed_text = self._build_item_and_embed_text(chunk, doc)
            new_items.append(item)
            new_texts.append(embed_text)

        # Trích xuất vectors cũ của các văn bản KHÔNG nằm trong target_ids
        existing_vecs = self._index.reconstruct_n(0, self._index.ntotal)
        keep_indices = [
            i for i, it in enumerate(self._items) if int(it["document_id"]) not in target_ids
        ]
        kept_items = [self._items[i] for i in keep_indices]
        kept_vecs = existing_vecs[keep_indices] if keep_indices else np.empty((0, existing_vecs.shape[1]), dtype="float32")

        if new_texts:
            new_vecs = self.encode_passages(new_texts, show_progress=False)
            all_vecs = np.vstack([kept_vecs, new_vecs]) if len(kept_items) > 0 else new_vecs
            all_items = kept_items + new_items
        else:
            all_vecs = kept_vecs
            all_items = kept_items

        stats = self._persist_index(all_vecs, all_items)
        stats["mode"] = "incremental"
        stats["encoded_chunks"] = len(new_items)
        return stats

    def remove_documents(self, document_ids: List[int]) -> Dict[str, Any]:
        """Xóa vectors của các document_ids đã bị xóa khỏi FAISS index mà không cần encode lại."""
        target_ids = {int(d) for d in document_ids if d is not None}
        if not target_ids:
            return {"mode": "noop", "total_vectors": len(self._items), "removed_chunks": 0}
        if self._index is None and not self.load_from_disk():
            return {"mode": "noop", "total_vectors": 0, "removed_chunks": 0}

        existing_vecs = self._index.reconstruct_n(0, self._index.ntotal)
        keep_indices = [
            i for i, it in enumerate(self._items) if int(it["document_id"]) not in target_ids
        ]
        removed = len(self._items) - len(keep_indices)
        kept_items = [self._items[i] for i in keep_indices]
        kept_vecs = existing_vecs[keep_indices] if keep_indices else np.empty((0, 0), dtype="float32")
        stats = self._persist_index(kept_vecs, kept_items)
        stats["mode"] = "remove"
        stats["removed_chunks"] = removed
        return stats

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
        query_vector: Optional[np.ndarray] = None,
    ) -> List[Dict[str, Any]]:
        """Tìm top-K chunk bằng cosine similarity trên FAISS, có hỗ trợ filter metadata."""
        self.ensure_loaded(db)
        if self._index is None or not self._items:
            return []

        q_vec = query_vector if query_vector is not None else self.encode_query(query)
        if q_vec.ndim == 1:
            q_vec = q_vec.reshape(1, -1)
        has_filter = any(v is not None for v in (document_id, linh_vuc, tinh_trang_hieu_luc))
        fetch_k = min(len(self._items), max(top_k * 8, 300) if has_filter else top_k)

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
