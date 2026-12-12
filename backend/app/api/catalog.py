"""API quản lý Danh mục luật (Catalog)."""

import json
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.auth import verify_admin_token
from app.core.config import settings
from app.core.database import get_db
from app.crawlers.registry import get_source, list_sources
from app.models.db_models import CatalogItem, Document
from app.models.schemas import CatalogItemCreate, CatalogItemOut
from app.services.seed_service import load_seed_catalog

router = APIRouter(prefix="/api/catalog", tags=["Catalog"], dependencies=[Depends(verify_admin_token)])


@router.get("", response_model=List[CatalogItemOut])
def get_catalog(
    q: Optional[str] = Query(default=None),
    linh_vuc: Optional[str] = Query(default=None),
    trang_thai: Optional[str] = Query(default=None),
    nam: Optional[int] = Query(default=None),
    loai_van_ban: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    query = db.query(CatalogItem)
    if q:
        like = f"%{q.strip()}%"
        query = query.filter(
            (CatalogItem.ten.ilike(like))
            | (CatalogItem.so_hieu.ilike(like))
            | (CatalogItem.tu_khoa.ilike(like))
        )
    if linh_vuc:
        query = query.filter(CatalogItem.linh_vuc == linh_vuc)
    if trang_thai:
        query = query.filter(CatalogItem.trang_thai == trang_thai)
    if nam:
        query = query.filter(CatalogItem.nam == nam)
    if loai_van_ban:
        query = query.filter(CatalogItem.loai_van_ban == loai_van_ban)

    return query.order_by(CatalogItem.id.asc()).all()


@router.post("", response_model=CatalogItemOut)
def create_catalog_item(payload: CatalogItemCreate, db: Session = Depends(get_db)):
    item = CatalogItem(
        ten=payload.ten.strip(),
        so_hieu=payload.so_hieu,
        nam=payload.nam,
        loai_van_ban=payload.loai_van_ban or "Luật",
        linh_vuc=payload.linh_vuc,
        tu_khoa=payload.tu_khoa or payload.ten,
        nguon=payload.nguon or "vbpl",
        url=payload.url.strip() if payload.url else None,
        trang_thai="chua_crawl",
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


@router.put("/{item_id}", response_model=CatalogItemOut)
def update_catalog_item(item_id: int, payload: CatalogItemCreate, db: Session = Depends(get_db)):
    item = db.query(CatalogItem).filter(CatalogItem.id == item_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Không tìm thấy mục trong danh mục.")
    for field, val in payload.model_dump().items():
        setattr(item, field, val)
    if item.url and item.trang_thai == "not_found":
        item.trang_thai = "chua_crawl"
        item.error_message = None
    db.commit()
    db.refresh(item)
    return item


@router.delete("/{item_id}")
def delete_catalog_item(item_id: int, db: Session = Depends(get_db)):
    item = db.query(CatalogItem).filter(CatalogItem.id == item_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Không tìm thấy mục trong danh mục.")
    db.delete(item)
    db.commit()
    return {"deleted": True, "id": item_id}


@router.post("/reload-seed")
def reload_seed(db: Session = Depends(get_db)):
    return load_seed_catalog(db, force=False)


@router.get("/sources")
def get_available_sources():
    return list_sources()


@router.get("/search-source")
def search_on_source(
    q: str = Query(..., min_length=2),
    source: str = Query(default="vbpl"),
    limit: int = Query(default=10, le=20),
):
    src = get_source(source)
    results = src.search(q, limit=limit)
    return [r.__dict__ for r in results]


@router.get("/domains-progress")
def get_domains_progress(db: Session = Depends(get_db)):
    """Thống kê % tiến độ crawl theo từng lĩnh vực pháp luật Việt Nam, kèm danh sách mục chưa crawl."""
    items = db.query(CatalogItem).order_by(CatalogItem.nam.desc().nullslast(), CatalogItem.ten.asc()).all()
    doc_articles = {
        row[0]: (row[1] or 0)
        for row in db.query(Document.id, Document.total_articles).all()
    }

    groups = {}
    for it in items:
        domain = (it.linh_vuc or "Khác").strip()
        g = groups.setdefault(
            domain,
            {
                "linh_vuc": domain,
                "total": 0,
                "crawled": 0,
                "pending": 0,
                "failed": 0,
                "total_articles": 0,
                "uncrawled_items": [],
                "crawled_items": [],
            },
        )
        g["total"] += 1
        if it.trang_thai == "da_crawl":
            g["crawled"] += 1
            if it.document_id:
                g["total_articles"] += doc_articles.get(it.document_id, 0)
            g["crawled_items"].append({
                "id": it.id,
                "ten": it.ten,
                "so_hieu": it.so_hieu,
                "nam": it.nam,
                "document_id": it.document_id,
            })
        else:
            if it.trang_thai in ("loi", "not_found"):
                g["failed"] += 1
            else:
                g["pending"] += 1
            g["uncrawled_items"].append({
                "id": it.id,
                "ten": it.ten,
                "so_hieu": it.so_hieu,
                "nam": it.nam,
                "trang_thai": it.trang_thai,
                "error_message": it.error_message,
            })

    domains_list = []
    for g in groups.values():
        g["remaining"] = g["pending"] + g["failed"]
        g["percent"] = round((g["crawled"] * 100.0) / g["total"], 1) if g["total"] else 0.0
        domains_list.append(g)

    # Sắp xếp: ưu tiên % cao hoặc nhiều văn bản trước
    domains_list.sort(key=lambda x: (-x["percent"], -x["total"], x["linh_vuc"]))

    overall_total = len(items)
    overall_crawled = sum(d["crawled"] for d in domains_list)
    overall_remaining = overall_total - overall_crawled
    overall_percent = round((overall_crawled * 100.0) / overall_total, 1) if overall_total else 0.0

    audit_file = settings.data_path / "coverage_audit_report.json"
    coverage_audit = None
    if audit_file.exists():
        try:
            coverage_audit = json.loads(audit_file.read_text(encoding="utf-8"))
        except Exception:
            coverage_audit = None

    return {
        "overall": {
            "total": overall_total,
            "crawled": overall_crawled,
            "remaining": overall_remaining,
            "percent": overall_percent,
            "total_domains": len(domains_list),
            "completed_domains": sum(1 for d in domains_list if d["remaining"] == 0 and d["total"] > 0),
        },
        "coverage_audit": coverage_audit,
        "domains": domains_list,
    }


@router.get("/coverage")
def get_catalog_coverage(db: Session = Depends(get_db)):
    """Rà soát độ phủ dữ liệu chi tiết theo từng loại văn bản (Hiến pháp, Bộ luật, Luật, Nghị định, Thông tư, Dự thảo)."""
    from app.services.draft_lifecycle_service import get_coverage_summary

    return get_coverage_summary(db)


@router.post("/sync-drafts")
def trigger_sync_drafts(
    limit: int = Query(default=20, ge=1, le=80),
    max_pages: int = Query(default=2, ge=1, le=5),
    db: Session = Depends(get_db),
):
    """Đồng bộ ngay các Dự thảo VBQPPL mới nhất từ chinhphu.vn và tự động kiểm tra dự thảo đã được thông qua."""
    from app.services.draft_lifecycle_service import sync_drafts_from_portal

    return sync_drafts_from_portal(db, limit=limit, max_pages=max_pages)
