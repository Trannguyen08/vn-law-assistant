"""API Công khai cho Module Tin tức & Văn bản Pháp luật mới (/api/public/updates) kèm TTL Cache siêu nhanh."""

from __future__ import annotations

from datetime import datetime, timezone
from math import ceil
import re
import time
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.db_models import AppSetting, Chunk, Document, Label, LegalNode
from app.pipeline.clean import clean_legal_text
from app.pipeline.parse import parse_legal_structure
from app.services.activity_service import log_client_event
from app.services.official_pdf_service import render_official_pdf_highlighted_bytes
from app.workers.incremental_crawl_worker import WORKER_LAST_SYNC_KEY

router = APIRouter(prefix="/api/public", tags=["Public Legal Updates"])

# In-memory TTL cache (giúp load danh sách & chi tiết văn bản < 5ms)
_LIST_CACHE: Dict[Tuple[Any, ...], Tuple[float, Dict[str, Any]]] = {}
_DETAIL_CACHE: Dict[int, Tuple[float, Dict[str, Any]]] = {}
_LIST_TTL_SEC = 60.0
_DETAIL_TTL_SEC = 600.0
_MAX_CACHE_ENTRIES = 256


def _cache_get(store: Dict[Any, Tuple[float, Any]], key: Any, ttl: float) -> Optional[Any]:
    hit = store.get(key)
    if not hit:
        return None
    ts, val = hit
    if time.monotonic() - ts > ttl:
        store.pop(key, None)
        return None
    return val


def _cache_set(store: Dict[Any, Tuple[float, Any]], key: Any, val: Any) -> None:
    if len(store) >= _MAX_CACHE_ENTRIES:
        oldest_key = min(store.items(), key=lambda kv: kv[1][0])[0]
        store.pop(oldest_key, None)
    store[key] = (time.monotonic(), val)


def invalidate_public_updates_cache() -> None:
    """Xóa cache Bản tin pháp luật mới khi có văn bản mới được crawl/đồng bộ."""
    _LIST_CACHE.clear()
    _DETAIL_CACHE.clear()


def _clean_snippet(text: str, max_len: int = 320) -> str:
    s = re.sub(r"\s+", " ", (text or "").strip())
    if len(s) <= max_len:
        return s
    return s[: max_len - 1].rsplit(" ", 1)[0] + "…"


@router.get("/updates")
def list_public_legal_updates(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=12, ge=1, le=50),
    category: str = Query(default="all"),  # all | new_issued | upcoming | draft | effective
    linh_vuc: Optional[str] = Query(default=None),
    loai_van_ban: Optional[str] = Query(default=None),
    q: Optional[str] = Query(default=None),
    sort: str = Query(default="newest"),  # newest | effective_date | crawled_at
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Danh sách văn bản pháp luật mới cập nhật dành cho Client (có lọc, tìm kiếm, phân trang & TTL cache)."""
    cache_key = (page, page_size, category, linh_vuc or "", loai_van_ban or "", (q or "").strip().lower(), sort)
    cached = _cache_get(_LIST_CACHE, cache_key, _LIST_TTL_SEC)
    if cached is not None:
        return cached

    now_year = datetime.now(timezone.utc).year
    today_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    query = db.query(Document)

    if category == "new_issued":
        query = query.filter(Document.nam >= now_year - 1)
    elif category == "upcoming":
        query = query.filter(
            or_(
                Document.tinh_trang_hieu_luc.ilike("%chưa có hiệu lực%"),
                Document.ngay_hieu_luc > today_iso,
            )
        )
    elif category == "draft":
        query = query.filter(
            or_(
                Document.tinh_trang_hieu_luc.ilike("%dự thảo%"),
                Document.loai_van_ban.ilike("%dự thảo%"),
                Document.ten.ilike("%dự thảo%"),
            )
        )
    elif category == "effective":
        query = query.filter(Document.tinh_trang_hieu_luc.ilike("%còn hiệu lực%"))

    if linh_vuc:
        query = query.filter(Document.linh_vuc == linh_vuc)
    if loai_van_ban:
        query = query.filter(Document.loai_van_ban == loai_van_ban)
    if q and q.strip():
        kw = f"%{q.strip()}%"
        query = query.filter(
            or_(
                Document.ten.ilike(kw),
                Document.so_hieu.ilike(kw),
                Document.co_quan_ban_hanh.ilike(kw),
                Document.linh_vuc.ilike(kw),
            )
        )

    total = int(query.count())
    total_pages = max(1, ceil(total / page_size))
    safe_page = min(page, total_pages)

    if sort == "effective_date":
        query = query.order_by(Document.ngay_hieu_luc.desc().nullslast(), Document.nam.desc().nullslast(), Document.id.desc())
    elif sort == "crawled_at":
        query = query.order_by(Document.crawled_at.desc().nullslast(), Document.id.desc())
    else:
        query = query.order_by(Document.nam.desc().nullslast(), Document.ngay_ban_hanh.desc().nullslast(), Document.id.desc())

    docs = query.offset((safe_page - 1) * page_size).limit(page_size).all()
    doc_ids = [d.id for d in docs]

    article_counts: Dict[int, int] = {}
    if doc_ids:
        rows = (
            db.query(LegalNode.document_id, func.count(LegalNode.id))
            .filter(LegalNode.document_id.in_(doc_ids), LegalNode.level == "dieu")
            .group_by(LegalNode.document_id)
            .all()
        )
        article_counts = {int(did): int(cnt) for did, cnt in rows}

    items: List[Dict[str, Any]] = []
    for d in docs:
        is_draft = "dự thảo" in (d.tinh_trang_hieu_luc or "").lower() or "dự thảo" in (d.loai_van_ban or "").lower()
        is_upcoming = "chưa có hiệu lực" in (d.tinh_trang_hieu_luc or "").lower() or (
            bool(d.ngay_hieu_luc) and str(d.ngay_hieu_luc) > today_iso
        )
        items.append(
            {
                "id": d.id,
                "so_hieu": d.so_hieu,
                "ten": d.ten,
                "loai_van_ban": d.loai_van_ban or "Văn bản pháp luật",
                "co_quan_ban_hanh": d.co_quan_ban_hanh,
                "ngay_ban_hanh": d.ngay_ban_hanh,
                "ngay_hieu_luc": d.ngay_hieu_luc,
                "tinh_trang_hieu_luc": d.tinh_trang_hieu_luc or "Còn hiệu lực",
                "linh_vuc": d.linh_vuc or "Tổng hợp",
                "nam": d.nam,
                "so_dieu": article_counts.get(d.id, 0),
                "quality_score": round(float(d.quality_score or 0), 1),
                "nguon": d.nguon,
                "url": d.url,
                "crawled_at": d.crawled_at.isoformat() if d.crawled_at else None,
                "badge": "draft" if is_draft else ("upcoming" if is_upcoming else ("new" if (d.nam or 0) >= now_year - 1 else "effective")),
            }
        )

    total_docs = int(db.query(func.count(Document.id)).scalar() or 0)
    new_recent = int(db.query(func.count(Document.id)).filter(Document.nam >= now_year - 1).scalar() or 0)
    upcoming_cnt = int(
        db.query(func.count(Document.id))
        .filter(or_(Document.tinh_trang_hieu_luc.ilike("%chưa có hiệu lực%"), Document.ngay_hieu_luc > today_iso))
        .scalar()
        or 0
    )
    draft_cnt = int(
        db.query(func.count(Document.id))
        .filter(or_(Document.tinh_trang_hieu_luc.ilike("%dự thảo%"), Document.loai_van_ban.ilike("%dự thảo%")))
        .scalar()
        or 0
    )

    last_sync_row = db.query(AppSetting).filter(AppSetting.key == WORKER_LAST_SYNC_KEY).first()
    last_crawled_doc = db.query(func.max(Document.crawled_at)).scalar()
    last_synced_at = (
        last_sync_row.value
        if (last_sync_row and last_sync_row.value)
        else (last_crawled_doc.isoformat() if last_crawled_doc else None)
    )

    domains = [
        r[0]
        for r in db.query(Document.linh_vuc)
        .filter(Document.linh_vuc.isnot(None), Document.linh_vuc != "")
        .group_by(Document.linh_vuc)
        .order_by(func.count(Document.id).desc())
        .limit(20)
        .all()
    ]
    types = [
        r[0]
        for r in db.query(Document.loai_van_ban)
        .filter(Document.loai_van_ban.isnot(None), Document.loai_van_ban != "")
        .group_by(Document.loai_van_ban)
        .order_by(func.count(Document.id).desc())
        .limit(12)
        .all()
    ]

    if safe_page == 1 and not q:
        log_client_event(db, "legal_updates", f"Xem bản tin pháp luật ({category})", metadata={"category": category})

    payload = {
        "items": items,
        "total": total,
        "page": safe_page,
        "page_size": page_size,
        "total_pages": total_pages,
        "stats": {
            "total_docs": total_docs,
            "new_recent": new_recent,
            "upcoming_count": upcoming_cnt,
            "draft_count": draft_cnt,
            "last_synced_at": last_synced_at,
        },
        "facets": {
            "domains": domains,
            "types": types,
        },
    }
    _cache_set(_LIST_CACHE, cache_key, payload)
    return payload


@router.get("/updates/{doc_id}")
def get_public_legal_update_detail(doc_id: int, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Trang chi tiết tóm tắt dễ hiểu + mục lục Điều luật của 1 văn bản (có TTL cache < 5ms)."""
    cached = _cache_get(_DETAIL_CACHE, doc_id, _DETAIL_TTL_SEC)
    if cached is not None:
        return cached

    doc = db.query(Document).filter(Document.id == doc_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Không tìm thấy văn bản pháp luật này.")

    nodes = (
        db.query(LegalNode)
        .filter(LegalNode.document_id == doc_id, LegalNode.level.in_(["chuong", "dieu"]))
        .order_by(LegalNode.thu_tu.asc())
        .all()
    )

    chapters: List[Dict[str, Any]] = []
    articles: List[Dict[str, Any]] = []
    current_chapter = ""
    scope_summary = ""
    subject_summary = ""
    highlights: List[Dict[str, str]] = []

    for n in nodes:
        if n.level == "chuong":
            title = (n.tieu_de or n.noi_dung or "").strip()
            label = f"Chương {n.so_thu_tu}: {title}" if n.so_thu_tu and title else (title or f"Chương {n.so_thu_tu or ''}").strip()
            current_chapter = label
            chapters.append({"so_thu_tu": n.so_thu_tu or "", "tieu_de": title, "label": label})
        elif n.level == "dieu":
            content = (n.noi_dung or "").strip()
            title = (n.tieu_de or "").strip()
            so = (n.so_thu_tu or "").strip()
            articles.append(
                {
                    "id": n.id,
                    "so_thu_tu": so,
                    "tieu_de": title,
                    "noi_dung": content,
                    "chuong": current_chapter,
                }
            )
            title_l = title.lower()
            if not scope_summary and (so == "1" or "phạm vi điều chỉnh" in title_l):
                scope_summary = _clean_snippet(content, 360)
            elif not subject_summary and (so == "2" or "đối tượng áp dụng" in title_l):
                subject_summary = _clean_snippet(content, 320)

            # Trích xuất tối đa 5 điểm đáng chú ý (quyền, nghĩa vụ, hành vi cấm, mức phạt, hiệu lực)
            if len(highlights) < 5 and content:
                if any(
                    kw in title_l
                    for kw in (
                        "hành vi bị nghiêm cấm",
                        "nghiêm cấm",
                        "quyền",
                        "nghĩa vụ",
                        "xử phạt",
                        "mức phạt",
                        "hiệu lực thi hành",
                        "điều khoản chuyển tiếp",
                    )
                ):
                    highlights.append(
                        {
                            "dieu": f"Điều {so}" + (f". {title}" if title else ""),
                            "excerpt": _clean_snippet(content, 240),
                        }
                    )

    # Fallback tự động cho ~56 văn bản dạng PDF scan (0 Điều trong LegalNode):
    # 1) Thử lấy từ bảng Chunk; 2) Thử trích text layer từ PDF gốc; 3) Nếu là PDF ảnh scan -> nhúng inline PDF viewer ngay trên trang!
    is_scanned_pdf = False
    inline_pdf_url = f"/api/chat/document/{doc.id}/pdf"

    if not articles:
        chunks = db.query(Chunk).filter(Chunk.document_id == doc_id).order_by(Chunk.id.asc()).limit(80).all()
        if chunks:
            for idx, ch in enumerate(chunks, start=1):
                txt = (ch.content or "").strip()
                if txt:
                    articles.append(
                        {
                            "id": ch.id,
                            "so_thu_tu": str(idx),
                            "tieu_de": ch.dieu_so or f"Đoạn {idx}",
                            "noi_dung": txt,
                            "chuong": "",
                        }
                    )
        else:
            try:
                import pymupdf

                pdf_res = render_official_pdf_highlighted_bytes(db, doc, articles=[], match_terms=[])
                if pdf_res:
                    pdf_bytes, _fname = pdf_res
                    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as pdf_doc:
                        extracted_pages = [page.get_text("text") or "" for page in pdf_doc]
                    full_txt = "\n".join(extracted_pages).strip()
                    # Bản PDF scan có chữ ký số thường chỉ có ~150-300 ký tự "Người ký: CỤC THÔNG TIN..."
                    # Chỉ coi là PDF có lớp text thật nếu dài >= 600 ký tự và không chỉ là chữ ký số
                    has_real_text = len(full_txt) >= 600 and ("điều " in full_txt.lower() or "chương " in full_txt.lower())
                    if has_real_text:
                        cleaned = clean_legal_text(full_txt)
                        parsed_nodes = parse_legal_structure(cleaned)
                        cur_ch = ""
                        art_id_seq = 1
                        for pn in parsed_nodes:
                            lvl = pn.get("level")
                            if lvl == "chuong":
                                t = (pn.get("tieu_de") or pn.get("noi_dung") or "").strip()
                                cur_ch = f"Chương {pn.get('so_thu_tu', '')}: {t}".strip(": ")
                                chapters.append({"so_thu_tu": str(pn.get("so_thu_tu") or ""), "tieu_de": t, "label": cur_ch})
                            elif lvl == "dieu":
                                c = (pn.get("noi_dung") or "").strip()
                                t = (pn.get("tieu_de") or "").strip()
                                so = str(pn.get("so_thu_tu") or art_id_seq)
                                articles.append({"id": art_id_seq, "so_thu_tu": so, "tieu_de": t, "noi_dung": c, "chuong": cur_ch})
                                if not scope_summary and (so == "1" or "phạm vi" in t.lower()):
                                    scope_summary = _clean_snippet(c, 360)
                                elif not subject_summary and (so == "2" or "đối tượng" in t.lower()):
                                    subject_summary = _clean_snippet(c, 320)
                                art_id_seq += 1
                        if not articles:
                            is_scanned_pdf = True
                    else:
                        is_scanned_pdf = True
            except Exception:
                is_scanned_pdf = True

    # Nếu văn bản ít cấu trúc hoặc chưa bắt được highlights, lấy 3 điều đầu tiên làm điểm tóm tắt
    if not highlights and articles:
        for art in articles[:3]:
            highlights.append(
                {
                    "dieu": f"Điều {art['so_thu_tu']}" + (f". {art['tieu_de']}" if art["tieu_de"] else ""),
                    "excerpt": _clean_snippet(art["noi_dung"], 220),
                }
            )

    keywords = [
        r[0]
        for r in db.query(Label.value)
        .filter(Label.document_id == doc_id, Label.category.in_(["tu_khoa", "linh_vuc", "loai_dieu_khoan"]))
        .distinct()
        .limit(10)
        .all()
        if r[0]
    ]

    # Văn bản liên quan cùng lĩnh vực
    related_docs = (
        db.query(Document)
        .filter(Document.id != doc_id, Document.linh_vuc == doc.linh_vuc)
        .order_by(Document.nam.desc().nullslast(), Document.id.desc())
        .limit(4)
        .all()
        if doc.linh_vuc
        else []
    )

    payload = {
        "document": {
            "id": doc.id,
            "so_hieu": doc.so_hieu,
            "ten": doc.ten,
            "loai_van_ban": doc.loai_van_ban or "Văn bản pháp luật",
            "co_quan_ban_hanh": doc.co_quan_ban_hanh,
            "ngay_ban_hanh": doc.ngay_ban_hanh,
            "ngay_hieu_luc": doc.ngay_hieu_luc,
            "tinh_trang_hieu_luc": doc.tinh_trang_hieu_luc or "Còn hiệu lực",
            "linh_vuc": doc.linh_vuc or "Tổng hợp",
            "nam": doc.nam,
            "quality_score": round(float(doc.quality_score or 0), 1),
            "nguon": doc.nguon,
            "url": doc.url,
            "crawled_at": doc.crawled_at.isoformat() if doc.crawled_at else None,
        },
        "overview": {
            "total_chapters": len(chapters),
            "total_articles": len(articles),
            "is_scanned_pdf": is_scanned_pdf,
            "inline_pdf_url": inline_pdf_url,
            "scope_summary": scope_summary or (
                _clean_snippet(articles[0]["noi_dung"], 320)
                if articles
                else "Văn bản này được phát hành dưới dạng bản scan PDF có dấu đỏ chính thống. Bạn có thể đọc trực tiếp toàn văn PDF ngay bên dưới hoặc bấm 'Hỏi AI giải thích dễ hiểu'."
            ),
            "subject_summary": subject_summary,
            "highlights": highlights,
            "keywords": keywords,
        },
        "chapters": chapters,
        "articles": articles,
        "related": [
            {
                "id": rd.id,
                "so_hieu": rd.so_hieu,
                "ten": rd.ten,
                "nam": rd.nam,
                "loai_van_ban": rd.loai_van_ban,
            }
            for rd in related_docs
        ],
    }

    _cache_set(_DETAIL_CACHE, doc_id, payload)
    return payload
