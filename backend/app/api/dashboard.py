"""API Dashboard thống kê và Cài đặt hệ thống."""

from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.auth import verify_admin_token
from app.core.config import settings
from app.core.database import get_db
from app.crawlers.registry import get_source, list_sources
from app.models.db_models import CatalogItem, Chunk, CrawlJob, Document, ExportHistory, Label, LegalNode
from app.models.schemas import SettingsUpdate

router = APIRouter(prefix="/api", tags=["Dashboard & Settings"], dependencies=[Depends(verify_admin_token)])


@router.get("/dashboard/summary")
def dashboard_summary(check_sources: bool = False, db: Session = Depends(get_db)):
    total_docs = db.query(func.count(Document.id)).scalar() or 0
    avg_quality_raw = db.query(func.avg(Document.quality_score)).scalar()
    avg_quality = round(float(avg_quality_raw or 0.0), 1) if total_docs else 0.0

    total_articles = db.query(func.count(LegalNode.id)).filter(LegalNode.level == "dieu").scalar() or 0
    total_labels = db.query(func.count(Label.id)).scalar() or 0
    total_chunks = db.query(func.count(Chunk.id)).scalar() or 0
    total_catalog = db.query(func.count(CatalogItem.id)).scalar() or 0
    total_exports = db.query(func.count(ExportHistory.id)).scalar() or 0

    domain_rows = (
        db.query(func.coalesce(Document.linh_vuc, "Khác"), func.count(Document.id))
        .group_by(func.coalesce(Document.linh_vuc, "Khác"))
        .order_by(func.count(Document.id).desc())
        .limit(12)
        .all()
    )
    type_rows = (
        db.query(func.coalesce(Document.loai_van_ban, "Khác"), func.count(Document.id))
        .group_by(func.coalesce(Document.loai_van_ban, "Khác"))
        .order_by(func.count(Document.id).desc())
        .limit(8)
        .all()
    )
    year_rows = (
        db.query(Document.nam, func.count(Document.id))
        .filter(Document.nam.isnot(None))
        .group_by(Document.nam)
        .order_by(Document.nam.asc())
        .all()
    )
    catalog_status_rows = (
        db.query(CatalogItem.trang_thai, func.count(CatalogItem.id))
        .group_by(CatalogItem.trang_thai)
        .all()
    )
    recent_jobs = db.query(CrawlJob).order_by(CrawlJob.id.desc()).limit(6).all()

    sources_info = []
    for src_meta in list_sources():
        if check_sources:
            info = get_source(src_meta["name"]).check_health()
        else:
            info = {**src_meta, "online": True}
        sources_info.append(info)

    return {
        "totals": {
            "documents": int(total_docs),
            "articles": int(total_articles),
            "labels": int(total_labels),
            "chunks": int(total_chunks),
            "catalog": int(total_catalog),
            "exports": int(total_exports),
            "avg_quality": avg_quality,
        },
        "charts": {
            "by_domain": [{"name": k, "value": int(v)} for k, v in domain_rows],
            "by_type": [{"name": k, "value": int(v)} for k, v in type_rows],
            "by_year": [{"name": str(k), "value": int(v)} for k, v in year_rows],
            "catalog_status": {k: int(v) for k, v in catalog_status_rows if k},
        },
        "recent_jobs": [
            {
                "id": j.id,
                "ten_job": j.ten_job,
                "loai_job": j.loai_job,
                "trang_thai": j.trang_thai,
                "tien_do": j.tien_do,
                "so_van_ban_ok": j.so_van_ban_ok,
                "so_van_ban_loi": j.so_van_ban_loi,
                "created_at": j.created_at,
            }
            for j in recent_jobs
        ],
        "sources": sources_info,
    }


@router.get("/settings")
def get_settings():
    masked_key = ""
    if settings.anthropic_api_key:
        k = settings.anthropic_api_key
        masked_key = f"{k[:8]}...{k[-4:]}" if len(k) > 12 else "***"
    return {
        "anthropic_api_key_masked": masked_key,
        "has_anthropic_key": bool(settings.anthropic_api_key),
        "claude_model": settings.claude_model,
        "enable_llm_labeling": settings.enable_llm_labeling,
        "crawl_rate_limit_rps": settings.crawl_rate_limit_rps,
        "enable_dense_embedding": settings.enable_dense_embedding,
        "embedding_model": settings.embedding_model,
        "sources": list_sources(),
    }


@router.put("/settings")
def update_settings(payload: SettingsUpdate):
    if payload.anthropic_api_key is not None:
        settings.anthropic_api_key = payload.anthropic_api_key.strip()
    if payload.claude_model is not None:
        settings.claude_model = payload.claude_model.strip()
    if payload.enable_llm_labeling is not None:
        settings.enable_llm_labeling = payload.enable_llm_labeling
    if payload.crawl_rate_limit_rps is not None:
        settings.crawl_rate_limit_rps = max(0.1, float(payload.crawl_rate_limit_rps))
    if payload.enable_dense_embedding is not None:
        settings.enable_dense_embedding = payload.enable_dense_embedding
    if payload.embedding_model is not None:
        settings.embedding_model = payload.embedding_model.strip()
    return get_settings()
