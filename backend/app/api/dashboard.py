"""API Dashboard thống kê và Cài đặt hệ thống."""

from collections import Counter
from fastapi import APIRouter, Depends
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
    docs = db.query(Document).all()
    total_docs = len(docs)
    total_articles = db.query(LegalNode).filter(LegalNode.level == "dieu").count()
    total_labels = db.query(Label).count()
    total_chunks = db.query(Chunk).count()
    total_catalog = db.query(CatalogItem).count()
    total_exports = db.query(ExportHistory).count()

    by_domain = Counter((d.linh_vuc or "Khác") for d in docs)
    by_type = Counter((d.loai_van_ban or "Khác") for d in docs)
    by_year = Counter(str(d.nam) for d in docs if d.nam)

    catalog_status = Counter(row[0] for row in db.query(CatalogItem.trang_thai).all())
    recent_jobs = db.query(CrawlJob).order_by(CrawlJob.id.desc()).limit(6).all()

    sources_info = []
    for src_meta in list_sources():
        if check_sources:
            info = get_source(src_meta["name"]).check_health()
        else:
            info = {**src_meta, "online": True}
        sources_info.append(info)

    avg_quality = round(sum((d.quality_score or 0) for d in docs) / total_docs, 1) if total_docs else 0.0

    return {
        "totals": {
            "documents": total_docs,
            "articles": total_articles,
            "labels": total_labels,
            "chunks": total_chunks,
            "catalog": total_catalog,
            "exports": total_exports,
            "avg_quality": avg_quality,
        },
        "charts": {
            "by_domain": [{"name": k, "value": v} for k, v in by_domain.most_common(12)],
            "by_type": [{"name": k, "value": v} for k, v in by_type.most_common(8)],
            "by_year": [{"name": k, "value": v} for k, v in sorted(by_year.items())],
            "catalog_status": dict(catalog_status),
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
