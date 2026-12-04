"""API Dashboard thống kê và Cài đặt hệ thống."""

from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.auth import verify_admin_token
from app.core.config import settings
from app.core.database import get_db
from app.crawlers.registry import get_source, list_sources
from app.models.db_models import CatalogItem, ChatFeedback, Chunk, CrawlJob, Document, ExportHistory, Label, LegalNode, QueryAuditLog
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


@router.get("/admin/observability")
def admin_observability(db: Session = Depends(get_db)):
    """Thống kê giám sát chất lượng RAG, bảo mật (PII/Injection) và phản hồi 👍/👎 của người dùng (Plan 4)."""
    total_queries = int(db.query(func.count(QueryAuditLog.id)).scalar() or 0)
    out_of_scope_cnt = int(
        db.query(func.count(QueryAuditLog.id)).filter(QueryAuditLog.is_out_of_scope.is_(True)).scalar() or 0
    )
    pii_cnt = int(
        db.query(func.count(QueryAuditLog.id)).filter(QueryAuditLog.pii_redacted.is_(True)).scalar() or 0
    )
    blocked_cnt = int(
        db.query(func.count(QueryAuditLog.id)).filter(QueryAuditLog.blocked_injection.is_(True)).scalar() or 0
    )

    lat_rows = [
        float(r[0])
        for r in db.query(QueryAuditLog.latency_ms)
        .filter(QueryAuditLog.latency_ms > 0)
        .order_by(QueryAuditLog.id.desc())
        .limit(500)
        .all()
    ]
    avg_latency_ms = round(sum(lat_rows) / len(lat_rows), 1) if lat_rows else 0.0
    sorted_lat = sorted(lat_rows)
    p95_latency_ms = round(sorted_lat[int(len(sorted_lat) * 0.95)], 1) if sorted_lat else 0.0

    up_cnt = int(db.query(func.count(ChatFeedback.id)).filter(ChatFeedback.rating == "up").scalar() or 0)
    down_cnt = int(db.query(func.count(ChatFeedback.id)).filter(ChatFeedback.rating == "down").scalar() or 0)
    recent_negative = (
        db.query(ChatFeedback)
        .filter(ChatFeedback.rating == "down")
        .order_by(ChatFeedback.id.desc())
        .limit(15)
        .all()
    )

    return {
        "queries": {
            "total": total_queries,
            "avg_latency_ms": avg_latency_ms,
            "p95_latency_ms": p95_latency_ms,
            "out_of_scope_count": out_of_scope_cnt,
            "out_of_scope_rate": round(out_of_scope_cnt / total_queries, 4) if total_queries else 0.0,
            "pii_redacted_count": pii_cnt,
            "blocked_injection_count": blocked_cnt,
        },
        "feedback": {
            "up": up_cnt,
            "down": down_cnt,
            "total": up_cnt + down_cnt,
            "satisfaction_rate": round(up_cnt / (up_cnt + down_cnt), 4) if (up_cnt + down_cnt) else 1.0,
            "recent_negative": [
                {
                    "id": f.id,
                    "question": f.question,
                    "reason": f.reason,
                    "comment": f.comment,
                    "created_at": f.created_at,
                }
                for f in recent_negative
            ],
        },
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
