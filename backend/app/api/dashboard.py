"""API Dashboard thống kê và Cài đặt hệ thống."""

from math import ceil
from typing import List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.auth import verify_admin_token
from app.core.config import settings
from app.core.database import get_db
from app.crawlers.registry import get_source, list_sources
from app.models.db_models import (
    CatalogItem,
    ChatFeedback,
    Chunk,
    ClientActivityEvent,
    CrawlJob,
    Document,
    ExportHistory,
    Label,
    LegalNode,
    QueryAuditLog,
)
from app.models.schemas import SettingsUpdate
from app.services.worker_scheduler import worker_scheduler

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


@router.get("/dashboard/activity")
def dashboard_activity(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=8, ge=1, le=50),
    jobs_page: int = Query(default=1, ge=1),
    jobs_page_size: int = Query(default=6, ge=1, le=30),
    event_type: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    """Thống kê hoạt động trên Client (Chat + Bộ công cụ + Tin mới) và hoạt động Crawl có phân trang."""
    chat_total = int(db.query(func.count(QueryAuditLog.id)).scalar() or 0)
    tool_counts_rows = (
        db.query(ClientActivityEvent.event_type, func.count(ClientActivityEvent.id))
        .group_by(ClientActivityEvent.event_type)
        .all()
    )
    by_feature = {"chat": chat_total}
    for et, cnt in tool_counts_rows:
        by_feature[str(et)] = int(cnt)
    total_client_actions = sum(by_feature.values())

    # Gộp log hoạt động gần đây của Client (ClientActivityEvent + QueryAuditLog)
    recent_events = []
    if not event_type or event_type == "chat":
        q_logs = db.query(QueryAuditLog).order_by(QueryAuditLog.id.desc()).limit(60).all()
        for qlog in q_logs:
            recent_events.append(
                {
                    "id": f"chat-{qlog.id}",
                    "event_type": "chat",
                    "summary": f"Truy vấn Hỏi đáp AI ({qlog.domain or 'Tổng hợp'}) — {qlog.citations_count} trích dẫn",
                    "latency_ms": round(float(qlog.latency_ms or 0), 1),
                    "status": "blocked" if qlog.blocked_injection else ("oos" if qlog.is_out_of_scope else "ok"),
                    "created_at": qlog.created_at.isoformat() if qlog.created_at else None,
                }
            )
    if not event_type or event_type != "chat":
        ev_query = db.query(ClientActivityEvent)
        if event_type:
            ev_query = ev_query.filter(ClientActivityEvent.event_type == event_type)
        for ev in ev_query.order_by(ClientActivityEvent.id.desc()).limit(60).all():
            recent_events.append(
                {
                    "id": f"ev-{ev.id}",
                    "event_type": ev.event_type,
                    "summary": ev.summary,
                    "latency_ms": round(float(ev.latency_ms or 0), 1),
                    "status": ev.status or "ok",
                    "created_at": ev.created_at.isoformat() if ev.created_at else None,
                }
            )

    recent_events.sort(key=lambda x: x["created_at"] or "", reverse=True)
    ev_total = len(recent_events)
    ev_total_pages = max(1, ceil(ev_total / page_size))
    safe_page = min(page, ev_total_pages)
    paged_events = recent_events[(safe_page - 1) * page_size : safe_page * page_size]

    # Phân trang Crawl Jobs
    jobs_total = int(db.query(func.count(CrawlJob.id)).scalar() or 0)
    jobs_total_pages = max(1, ceil(jobs_total / jobs_page_size))
    safe_jobs_page = min(jobs_page, jobs_total_pages)
    paged_jobs = (
        db.query(CrawlJob)
        .order_by(CrawlJob.id.desc())
        .offset((safe_jobs_page - 1) * jobs_page_size)
        .limit(jobs_page_size)
        .all()
    )

    jobs_by_status = {
        str(k): int(v)
        for k, v in db.query(CrawlJob.trang_thai, func.count(CrawlJob.id)).group_by(CrawlJob.trang_thai).all()
        if k
    }

    return {
        "client": {
            "total_actions": total_client_actions,
            "by_feature": by_feature,
            "events": paged_events,
            "page": safe_page,
            "page_size": page_size,
            "total": ev_total,
            "total_pages": ev_total_pages,
        },
        "crawl": {
            "total_jobs": jobs_total,
            "by_status": jobs_by_status,
            "jobs": [
                {
                    "id": j.id,
                    "ten_job": j.ten_job,
                    "loai_job": j.loai_job,
                    "trang_thai": j.trang_thai,
                    "tien_do": j.tien_do,
                    "so_van_ban_ok": j.so_van_ban_ok,
                    "so_van_ban_loi": j.so_van_ban_loi,
                    "created_at": j.created_at.isoformat() if j.created_at else None,
                    "finished_at": j.finished_at.isoformat() if j.finished_at else None,
                }
                for j in paged_jobs
            ],
            "page": safe_jobs_page,
            "page_size": jobs_page_size,
            "total": jobs_total,
            "total_pages": jobs_total_pages,
        },
        "worker": worker_scheduler.get_status(db),
    }


class WorkerScheduleUpdate(BaseModel):
    enabled: bool = True
    cron_expression: str = Field(default="0 2 * * *", min_length=5, max_length=60)
    max_docs: int = Field(default=15, ge=1, le=200)
    mode: str = Field(default="scheduled_cron")  # scheduled_cron | external_webhook_only
    sources: Optional[List[str]] = None


@router.get("/worker/status")
def get_worker_status(db: Session = Depends(get_db)):
    """Xem trạng thái và cấu hình Worker Crawl gia tăng (không chạy 24/24)."""
    return worker_scheduler.get_status(db)


@router.put("/worker/schedule")
def update_worker_schedule(payload: WorkerScheduleUpdate, db: Session = Depends(get_db)):
    """Cập nhật lịch Cron hoặc chế độ kích hoạt của Worker Crawl gia tăng."""
    cfg = worker_scheduler.save_config(db, payload.model_dump(exclude_none=True))
    return {"config": cfg, "status": worker_scheduler.get_status(db)}


@router.post("/worker/run-now")
def trigger_worker_now(
    trigger: str = Query(default="manual"),
    max_docs: Optional[int] = Query(default=None, ge=1, le=200),
):
    """Kích hoạt ngay 1 đợt đồng bộ văn bản mới (dùng cho Admin UI hoặc External Cron Webhook)."""
    return worker_scheduler.trigger_async(trigger=trigger, max_docs=max_docs)
