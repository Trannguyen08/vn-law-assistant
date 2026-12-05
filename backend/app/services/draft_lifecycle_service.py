"""Quản lý vòng đời Dự thảo / Dự kiến văn bản QPPL:
1. Đồng bộ định kỳ các bản Dự thảo mới nhất từ chinhphu.vn/du-thao-vbqppl (kèm file .docx/.pdf).
2. Tự động đối chiếu Dự thảo với văn bản chính thức mới ban hành -> chuyển trạng thái 'Đã thông qua'
   và liên kết sang văn bản chính thức trong Đồ thị Pháp lý (Legal Graph).
3. Thống kê độ phủ dữ liệu theo từng loại văn bản (Hiến pháp, Bộ luật, Luật, Nghị định, Thông tư, Dự thảo).
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.crawlers.sources.duthao import DuThaoChinhPhuSource
from app.models.db_models import CatalogItem, Chunk, Document, DocumentRelation
from app.services.pipeline_service import crawl_and_process_catalog_item

logger = logging.getLogger(__name__)

_STOP_TOKENS: Set[str] = {
    "dự", "thảo", "luật", "bộ", "nghị", "định", "thông", "tư", "quyết", "của", "về",
    "quy", "hướng", "dẫn", "thi", "hành", "một", "số", "điều", "chính", "phủ", "quốc",
    "hội", "bổ", "sung", "sửa", "đổi", "chi", "tiết", "và", "các", "cho", "theo", "tại",
    "việt", "nam", "trưởng", "bản", "tổng", "hợp", "ý", "kiến", "hồ", "sơ", "góp",
}


def _extract_core_tokens(title: str) -> Set[str]:
    cleaned = re.sub(r"[^\w\sàáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵđ]", " ", (title or "").lower())
    return {t for t in cleaned.split() if len(t) >= 2 and t not in _STOP_TOKENS}


def _infer_target_doc_kind(draft_title: str) -> Optional[str]:
    low = (draft_title or "").lower()
    if "dự thảo nghị định" in low or "dự án nghị định" in low:
        return "Nghị định"
    if "dự thảo thông tư" in low or "dự thảo hồ sơ thông tư" in low:
        return "Thông tư"
    if "dự thảo luật" in low or "dự án luật" in low:
        return "Luật"
    if "dự thảo nghị quyết" in low:
        return "Nghị quyết"
    return None


def sync_drafts_from_portal(
    db: Session,
    *,
    limit: int = 25,
    max_pages: int = 3,
    rps: float = 1.5,
    do_sync_index: bool = True,
) -> Dict[str, Any]:
    """Crawl & cập nhật các bản Dự thảo VBQPPL mới nhất từ chinhphu.vn/du-thao-vbqppl."""
    source = DuThaoChinhPhuSource(rps=rps)
    items = source.list_documents(limit=limit, max_pages=max_pages)

    created_docs: List[int] = []
    updated_docs: List[int] = []
    skipped = 0
    errors: List[str] = []

    for sr in items:
        try:
            extra = json.loads(sr.snippet) if sr.snippet and sr.snippet.startswith("{") else {}
        except Exception:
            extra = {}
        url = sr.url
        so_hieu = sr.so_hieu or f"DT-{extra.get('draft_id', '')}"
        title = sr.title.strip()
        linh_vuc = extra.get("linh_vuc") or "Khác"

        # Bỏ qua các bản tổng hợp ý kiến nếu không phải toàn văn dự thảo
        if title.lower().startswith("bản tổng hợp ý kiến") and not extra.get("best_attachment"):
            skipped += 1
            continue

        try:
            cat = db.query(CatalogItem).filter(CatalogItem.url == url).first()
            if not cat:
                cat = CatalogItem(
                    ten=title[:500],
                    so_hieu=so_hieu[:100],
                    loai_van_ban="Dự thảo",
                    nam=datetime.now(timezone.utc).year,
                    linh_vuc=linh_vuc[:120],
                    tu_khoa=title[:250],
                    nguon=source.name,
                    url=url,
                    trang_thai="chua_crawl",
                )
                db.add(cat)
                db.commit()
                db.refresh(cat)

            existed_doc = db.query(Document).filter(Document.url == url).first()
            doc = crawl_and_process_catalog_item(
                db,
                cat,
                source_name=source.name,
                overwrite=True,
                do_clean=True,
                do_label_rule=True,
                do_label_llm=False,
                rps=rps,
            )
            if doc:
                # Đảm bảo giữ đúng phân loại Dự thảo & trạng thái lấy ý kiến
                doc.loai_van_ban = "Dự thảo"
                if not (doc.tinh_trang_hieu_luc or "").lower().startswith("đã thông qua"):
                    doc.tinh_trang_hieu_luc = extra.get("status") or "Dự thảo — Đang lấy ý kiến"
                db.commit()
                if existed_doc:
                    updated_docs.append(doc.id)
                else:
                    created_docs.append(doc.id)
        except Exception as exc:
            db.rollback()
            logger.warning("Lỗi crawl dự thảo '%s': %s", title[:60], exc)
            errors.append(f"{so_hieu}: {exc}")

    # Đồng bộ tăng dần FAISS + BM25 cho các dự thảo mới/cập nhật
    synced_ids = list(dict.fromkeys(created_docs + updated_docs))
    if synced_ids and do_sync_index:
        try:
            from app.retrieval.pipeline import get_semantic_pipeline
            from app.services.rag_service import invalidate_doc_status_cache

            invalidate_doc_status_cache()
            get_semantic_pipeline().sync_documents(db, synced_ids)
        except Exception as exc:
            logger.warning("Đồng bộ index cho dự thảo mới lỗi: %s", exc)

    promoted = check_and_promote_enacted_drafts(db)

    return {
        "fetched_listing": len(items),
        "created": len(created_docs),
        "updated": len(updated_docs),
        "doc_ids": synced_ids,
        "skipped": skipped,
        "errors_count": len(errors),
        "errors": errors[:10],
        "promoted_count": promoted["promoted_count"],
        "promoted_items": promoted["promoted_items"],
    }


def check_and_promote_enacted_drafts(db: Session) -> Dict[str, Any]:
    """
    Đối chiếu tất cả các Dự thảo đang theo dõi với các văn bản chính thức đã ban hành trong DB.
    Nếu trùng khớp (>= 72% từ khóa cốt lõi & cùng loại văn bản mục tiêu):
    - Tự động chuyển trạng thái Dự thảo -> 'Đã thông qua — Đã ban hành chính thức'
    - Ghi liên kết 'da_thong_qua_thanh' vào bảng document_relations (Legal Graph)
    """
    drafts = (
        db.query(Document)
        .filter(Document.loai_van_ban == "Dự thảo")
        .all()
    )
    if not drafts:
        return {"checked": 0, "promoted_count": 0, "promoted_items": []}

    officials = (
        db.query(Document.id, Document.ten, Document.so_hieu, Document.loai_van_ban, Document.tinh_trang_hieu_luc)
        .filter(
            Document.loai_van_ban != "Dự thảo",
            ~func.lower(func.coalesce(Document.tinh_trang_hieu_luc, "")).like("%hết hiệu lực%"),
        )
        .all()
    )
    official_index: List[Tuple[int, str, str, str, Set[str]]] = [
        (oid, oten or "", osh or "", oloai or "", _extract_core_tokens(oten or ""))
        for oid, oten, osh, oloai, _ in officials
    ]

    promoted_items: List[Dict[str, Any]] = []
    for draft in drafts:
        cur_status = (draft.tinh_trang_hieu_luc or "").lower()
        if "đã thông qua" in cur_status:
            continue
        target_kind = _infer_target_doc_kind(draft.ten or "")
        d_tokens = _extract_core_tokens(draft.ten or "")
        if len(d_tokens) < 4:
            continue

        best_match: Optional[Tuple[float, int, str, str]] = None
        for oid, oten, osh, oloai, o_tokens in official_index:
            if target_kind and oloai != target_kind:
                continue
            if len(o_tokens) < 4:
                continue
            inter = len(d_tokens & o_tokens)
            overlap = inter / max(min(len(d_tokens), len(o_tokens)), 1)
            jaccard = inter / max(len(d_tokens | o_tokens), 1)
            score = 0.6 * overlap + 0.4 * jaccard
            if score >= 0.72 and (best_match is None or score > best_match[0]):
                best_match = (score, oid, osh, oten)

        if best_match:
            score, oid, osh, oten = best_match
            draft.tinh_trang_hieu_luc = f"Đã thông qua — Đã ban hành chính thức ({osh or oten[:60]})"
            existing_rel = (
                db.query(DocumentRelation)
                .filter(
                    DocumentRelation.source_document_id == draft.id,
                    DocumentRelation.target_document_id == oid,
                    DocumentRelation.relation_type == "da_thong_qua_thanh",
                )
                .first()
            )
            if not existing_rel:
                db.add(
                    DocumentRelation(
                        source_document_id=draft.id,
                        source_so_hieu=(draft.so_hieu or f"DT-{draft.id}")[:100],
                        source_ten=(draft.ten or "")[:500],
                        target_document_id=oid,
                        target_so_hieu=(osh or f"DOC-{oid}")[:100],
                        target_ten=(oten or "")[:500],
                        relation_type="da_thong_qua_thanh",
                        note=f"Dự thảo đã được chính thức thông qua thành {osh} (độ khớp {score:.0%})",
                        source="auto_lifecycle",
                        confidence=round(float(score), 3),
                    )
                )
            promoted_items.append(
                {
                    "draft_id": draft.id,
                    "draft_title": draft.ten,
                    "official_id": oid,
                    "official_so_hieu": osh,
                    "official_title": oten,
                    "similarity": round(score, 3),
                }
            )

    if promoted_items:
        db.commit()
        try:
            from app.services.rag_service import invalidate_doc_status_cache

            invalidate_doc_status_cache()
        except Exception:
            pass

    return {
        "checked": len(drafts),
        "promoted_count": len(promoted_items),
        "promoted_items": promoted_items,
    }


def get_coverage_summary(db: Session) -> Dict[str, Any]:
    """Báo cáo độ phủ dữ liệu theo từng loại văn bản & tiến độ crawl."""
    doc_counts = dict(
        db.query(Document.loai_van_ban, func.count(Document.id))
        .group_by(Document.loai_van_ban)
        .all()
    )
    cat_rows = (
        db.query(CatalogItem.loai_van_ban, CatalogItem.trang_thai, func.count(CatalogItem.id))
        .group_by(CatalogItem.loai_van_ban, CatalogItem.trang_thai)
        .all()
    )
    cat_by_type: Dict[str, Dict[str, int]] = {}
    for loai, st, cnt in cat_rows:
        key = str(loai or "Khác")
        cat_by_type.setdefault(key, {})[str(st or "chua_crawl")] = int(cnt)

    return {
        "total_documents": int(db.query(Document.id).count()),
        "total_catalog": int(db.query(CatalogItem.id).count()),
        "total_chunks": int(db.query(Chunk.id).count()),
        "documents_by_type": {str(k or "Khác"): int(v) for k, v in doc_counts.items()},
        "catalog_by_type_status": cat_by_type,
    }
