"""Module chunking theo Điều/Khoản và xây dựng chỉ mục tìm kiếm Hybrid (BM25 + tùy chọn Dense Vector)."""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from rank_bm25 import BM25Okapi
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.db_models import Chunk, Document, LegalNode

logger = logging.getLogger(__name__)

MAX_CHUNK_CHARS = 1600


VI_STOPWORDS = {
    "là", "và", "của", "các", "những", "một", "có", "được", "trong", "cho", "với",
    "về", "theo", "khi", "từ", "đến", "tại", "này", "đó", "như", "thế", "nào",
    "bao", "nhiêu", "nhất", "cách", "làm", "sao", "gì", "ai", "đâu", "hay", "hoặc",
    "nhưng", "mà", "nếu", "thì", "bị", "do", "vì", "để", "không", "chỉ", "phải",
    "quy", "định", "pháp", "luật",
}


def _tokenize_vi(text: str) -> List[str]:
    """Tách từ tiếng Việt gồm unigram + bigram (giữ dấu, bỏ stopwords)."""
    cleaned = re.sub(
        r"[^\w\sàáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ]",
        " ",
        (text or "").lower(),
    )
    raw_words = [w for w in cleaned.split() if len(w) > 1]
    unigrams = [w for w in raw_words if w not in VI_STOPWORDS]
    bigrams = [f"{raw_words[i]}_{raw_words[i+1]}" for i in range(len(raw_words) - 1)]
    tokens = unigrams + bigrams
    return tokens if tokens else raw_words


def build_chunks_for_document(db: Session, doc: Document) -> int:
    """
    Tạo các Chunk cho một văn bản:
    - Mỗi Điều là 1 chunk; nếu Điều quá dài (> MAX_CHUNK_CHARS) thì chia nhỏ theo Khoản.
    - Xóa chunk cũ của văn bản trước khi tạo mới (idempotent).
    """
    db.query(Chunk).filter(Chunk.document_id == doc.id).delete()

    nodes = (
        db.query(LegalNode)
        .filter(LegalNode.document_id == doc.id)
        .order_by(LegalNode.thu_tu)
        .all()
    )
    children_by_parent: Dict[int, List[LegalNode]] = {}
    for n in nodes:
        if n.parent_id:
            children_by_parent.setdefault(n.parent_id, []).append(n)

    dieu_nodes = [n for n in nodes if n.level == "dieu"]
    created = 0

    for dieu in dieu_nodes:
        header = f"Điều {dieu.so_thu_tu}. {dieu.tieu_de or ''}".strip()
        intro_text = (dieu.noi_dung or "").strip()
        khoans = [c for c in children_by_parent.get(dieu.id, []) if c.level == "khoan"]

        khoan_blocks: List[str] = []
        for k in khoans:
            sub_points = [p for p in children_by_parent.get(k.id, []) if p.level == "diem"]
            kb = f"{k.so_thu_tu}. {(k.noi_dung or '').strip()}".strip()
            if sub_points:
                kb = kb + "\n" + "\n".join(f"  {p.so_thu_tu}) {(p.noi_dung or '').strip()}" for p in sub_points)
            khoan_blocks.append(kb)
        children_full_text = "\n".join(khoan_blocks).strip()

        if children_full_text and len(intro_text) < int(len(children_full_text) * 0.7):
            full_body = "\n".join(part for part in (header, intro_text, children_full_text) if part).strip()
        else:
            full_body = "\n".join(part for part in (header, intro_text) if part).strip()

        if len(full_body) > MAX_CHUNK_CHARS and khoans:
            for k in khoans:
                sub_points = [p for p in children_by_parent.get(k.id, []) if p.level == "diem"]
                k_text = f"{header}\nKhoản {k.so_thu_tu}. {k.noi_dung or ''}"
                if sub_points:
                    k_text += "\n" + "\n".join(f"  {p.so_thu_tu}) {p.noi_dung}" for p in sub_points)
                citation = f"Điều {dieu.so_thu_tu}, Khoản {k.so_thu_tu} — {doc.ten}"
                db.add(
                    Chunk(
                        document_id=doc.id,
                        node_id=k.id,
                        citation=citation,
                        content=k_text.strip(),
                        meta={
                            "document_id": doc.id,
                            "document_name": doc.ten,
                            "so_hieu": doc.so_hieu,
                            "linh_vuc": doc.linh_vuc,
                            "dieu": dieu.so_thu_tu,
                            "khoan": k.so_thu_tu,
                            "url": doc.url,
                        },
                    )
                )
                created += 1
        else:
            citation = f"Điều {dieu.so_thu_tu} — {doc.ten}"
            db.add(
                Chunk(
                    document_id=doc.id,
                    node_id=dieu.id,
                    citation=citation,
                    content=full_body,
                    meta={
                        "document_id": doc.id,
                        "document_name": doc.ten,
                        "so_hieu": doc.so_hieu,
                        "linh_vuc": doc.linh_vuc,
                        "dieu": dieu.so_thu_tu,
                        "url": doc.url,
                    },
                )
            )
            created += 1

    # Fallback nếu văn bản chưa tách được Điều
    if created == 0 and doc.clean_text:
        text = doc.clean_text.strip()
        for i in range(0, len(text), MAX_CHUNK_CHARS):
            part = text[i : i + MAX_CHUNK_CHARS]
            db.add(
                Chunk(
                    document_id=doc.id,
                    node_id=None,
                    citation=f"Đoạn {i // MAX_CHUNK_CHARS + 1} — {doc.ten}",
                    content=part,
                    meta={
                        "document_id": doc.id,
                        "document_name": doc.ten,
                        "so_hieu": doc.so_hieu,
                        "linh_vuc": doc.linh_vuc,
                        "url": doc.url,
                    },
                )
            )
            created += 1

    db.commit()
    return created


class LegalSearchIndex:
    """Chỉ mục tìm kiếm Hybrid (BM25 + tùy chọn Dense Vector) lưu metadata tại data/index/."""

    def __init__(self):
        self._chunks: List[Dict[str, Any]] = []
        self._bm25: Optional[BM25Okapi] = None
        self._dense_model = None
        self._dense_vectors = None

    @property
    def index_meta_path(self) -> Path:
        return settings.index_dir / "chunks_index.json"

    def rebuild(self, db: Session) -> Dict[str, Any]:
        """Tái xây dựng chỉ mục từ toàn bộ bảng chunks trong DB (không kéo raw_text/clean_text lớn tránh OOM)."""
        from sqlalchemy.orm import defer

        rows = (
            db.query(
                Chunk.id,
                Chunk.document_id,
                Chunk.citation,
                Chunk.content,
                Document.ten,
                Document.so_hieu,
                Document.linh_vuc,
                Document.url,
            )
            .join(Document, Chunk.document_id == Document.id)
            .yield_per(2000)
        )
        items: List[Dict[str, Any]] = []
        corpus_tokens: List[List[str]] = []

        for cid, doc_id, citation, content, doc_ten, so_hieu, linh_vuc, url in rows:
            searchable = f"{doc_ten} {so_hieu or ''} {linh_vuc or ''} {citation} {content}"
            tokens = _tokenize_vi(searchable)
            items.append({
                "chunk_id": cid,
                "document_id": doc_id,
                "document_name": doc_ten,
                "so_hieu": so_hieu,
                "linh_vuc": linh_vuc,
                "citation": citation,
                "url": url,
                "content": content,
            })
            corpus_tokens.append(tokens if tokens else ["empty"])

        self._chunks = items
        self._bm25 = BM25Okapi(corpus_tokens) if corpus_tokens else None

        # Lưu snapshot ra đĩa để khởi động lại nhanh
        self.index_meta_path.write_text(
            json.dumps(items, ensure_ascii=False), encoding="utf-8"
        )

        # Tùy chọn dense embedding (nếu bật và có cài sentence-transformers)
        dense_enabled = False
        if settings.enable_dense_embedding and items:
            try:
                from sentence_transformers import SentenceTransformer
                import numpy as np

                if self._dense_model is None:
                    self._dense_model = SentenceTransformer(settings.embedding_model)
                texts = [f"passage: {it['citation']} {it['content'][:800]}" for it in items]
                vecs = self._dense_model.encode(texts, normalize_embeddings=True)
                self._dense_vectors = np.asarray(vecs, dtype="float32")
                dense_enabled = True
            except Exception as exc:
                logger.warning("Không bật được dense embedding (dùng BM25): %s", exc)

        return {
            "total_chunks": len(items),
            "dense_enabled": dense_enabled,
        }

    def ensure_loaded(self, db: Session) -> None:
        """Đảm bảo chỉ mục đã nạp vào RAM."""
        if self._bm25 is not None and self._chunks:
            return
        self.rebuild(db)

    def _search_serverless_sql(
        self,
        db: Session,
        query: str,
        top_k: int = 5,
        document_id: Optional[int] = None,
        linh_vuc: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Tìm nhanh trên Serverless (< 3MB RAM): tiền lọc bằng SQL rồi chấm điểm BM25 trên <= 160 chunk ứng viên."""
        from sqlalchemy import or_

        q_tokens = _tokenize_vi(query)
        q_unigrams = sorted({t for t in q_tokens if "_" not in t}, key=len, reverse=True)[:6]
        q_bigrams = {t for t in q_tokens if "_" in t}

        stmt = (
            db.query(
                Chunk.id,
                Chunk.document_id,
                Chunk.citation,
                Chunk.content,
                Document.ten,
                Document.so_hieu,
                Document.linh_vuc,
                Document.url,
            )
            .join(Document, Chunk.document_id == Document.id)
        )
        if document_id is not None:
            stmt = stmt.filter(Chunk.document_id == document_id)
        if linh_vuc:
            stmt = stmt.filter(Document.linh_vuc.ilike(linh_vuc))

        kw_filters = []
        for term in q_unigrams[:5]:
            kw_filters.append(Chunk.content.ilike(f"%{term}%"))
            kw_filters.append(Chunk.citation.ilike(f"%{term}%"))
            kw_filters.append(Document.ten.ilike(f"%{term}%"))
        sh_m = re.search(r"\b(\d{1,4}/\d{4}(?:/[A-ZĐ0-9-]+)?)\b", query or "", re.IGNORECASE)
        if sh_m:
            kw_filters.append(Document.so_hieu.ilike(f"%{sh_m.group(1)}%"))
        dieu_m = re.search(r"\bđiều\s+(\d+[a-z]?)\b", query or "", re.IGNORECASE)
        if dieu_m:
            kw_filters.append(Chunk.citation.ilike(f"Điều {dieu_m.group(1)}%"))
        if kw_filters:
            stmt = stmt.filter(or_(*kw_filters))

        rows = stmt.limit(160).all()
        if not rows:
            return []

        # Pre-filter đã lọc bằng từ khóa nên không dùng IDF trừ điểm (vì df > N/2 sẽ cho IDF âm!);
        # thay vào đó chấm trực tiếp mật độ unigram + bigram + khớp Điều / Số hiệu.
        unigram_set = set(q_unigrams)
        all_unigrams = {t for t in q_tokens if "_" not in t} or unigram_set
        scored: List[tuple[float, Dict[str, Any]]] = []
        for cid, doc_id, citation, content, doc_ten, so_hieu, l_vuc, url in rows:
            searchable = f"{doc_ten} {so_hieu or ''} {l_vuc or ''} {citation} {content}"
            doc_toks = set(_tokenize_vi(searchable))
            cit_toks = set(_tokenize_vi(f"{doc_ten} {so_hieu or ''} {citation}"))

            u_hits = len(all_unigrams & doc_toks)
            b_hits = len(q_bigrams & doc_toks)
            cit_hits = len(all_unigrams & cit_toks)

            score = (u_hits * 1.5) + (b_hits * 3.0) + (cit_hits * 1.2)
            if sh_m and so_hieu and sh_m.group(1).lower() in str(so_hieu).lower():
                score += 10.0
            if dieu_m and citation and f"điều {dieu_m.group(1).lower()}" in str(citation).lower():
                score += 8.0

            if score > 0.0:
                scored.append(
                    (
                        score,
                        {
                            "chunk_id": cid,
                            "document_id": doc_id,
                            "document_name": doc_ten,
                            "so_hieu": so_hieu,
                            "linh_vuc": l_vuc,
                            "citation": citation,
                            "url": url,
                            "content": content,
                        },
                    )
                )

        scored.sort(key=lambda x: x[0], reverse=True)
        return [{**it, "score": round(float(sc), 4)} for sc, it in scored[:top_k]]

    def search(
        self,
        db: Session,
        query: str,
        top_k: int = 5,
        document_id: Optional[int] = None,
        linh_vuc: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Tìm top-K chunk liên quan nhất theo BM25 (+ dense cosine nếu bật)."""
        if settings.is_serverless:
            return self._search_serverless_sql(
                db,
                query,
                top_k=top_k,
                document_id=document_id,
                linh_vuc=linh_vuc,
            )

        self.ensure_loaded(db)
        if not self._chunks or self._bm25 is None:
            return []

        q_tokens = _tokenize_vi(query)
        if not q_tokens:
            return []
        q_bigrams = {t for t in q_tokens if "_" in t}
        q_unigrams = {t for t in q_tokens if "_" not in t}

        bm25_scores = self._bm25.get_scores(q_tokens)
        max_bm25 = float(max(bm25_scores)) if len(bm25_scores) > 0 else 1.0
        if max_bm25 <= 0:
            max_bm25 = 1.0

        dense_scores = None
        if self._dense_model is not None and self._dense_vectors is not None:
            try:
                import numpy as np

                q_vec = self._dense_model.encode([f"query: {query}"], normalize_embeddings=True)[0]
                dense_scores = np.dot(self._dense_vectors, q_vec)
            except Exception:
                dense_scores = None

        scored: List[tuple[float, Dict[str, Any]]] = []
        for idx, item in enumerate(self._chunks):
            if document_id is not None and item["document_id"] != document_id:
                continue
            if linh_vuc and (item.get("linh_vuc") or "").lower() != linh_vuc.lower():
                continue

            # Kiểm tra khớp tối thiểu: phải khớp >= 30% từ khóa câu hỏi (tránh trùng ngẫu nhiên 1 cụm từ như 'nam_định' trong 'Việt Nam định cư')
            doc_tokens = set(_tokenize_vi(f"{item['document_name']} {item['citation']} {item['content']}"))
            bigram_hits = len(q_bigrams & doc_tokens)
            unigram_hits = len(q_unigrams & doc_tokens)
            overlap_ratio = unigram_hits / max(len(q_unigrams), 1)
            if len(q_unigrams) >= 3 and (overlap_ratio < 0.42 or (bigram_hits == 0 and unigram_hits < 3)):
                continue

            b_score = float(bm25_scores[idx]) / max_bm25
            if dense_scores is not None:
                score = 0.5 * b_score + 0.5 * float(dense_scores[idx])
                min_threshold = 0.25
            else:
                score = float(bm25_scores[idx])
                min_threshold = 2.0

            if score >= min_threshold:
                scored.append((score, item))

        scored.sort(key=lambda x: x[0], reverse=True)
        results = []
        for score, item in scored[:top_k]:
            results.append({
                **item,
                "score": round(float(score), 4),
            })
        return results


search_index = LegalSearchIndex()
