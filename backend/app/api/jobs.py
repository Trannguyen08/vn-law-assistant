"""API quản lý Job nền (tạo, theo dõi, SSE log realtime, tạm dừng, hủy, chạy lại lỗi)."""

import json
import time
from typing import List
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.core.auth import verify_admin_token
from app.core.database import SessionLocal, get_db
from app.models.db_models import CatalogItem, CrawlJob
from app.models.schemas import CrawlJobCreate, CrawlJobOut
from app.services.error_recovery_worker import error_recovery_worker
from app.services.job_runner import job_manager

router = APIRouter(prefix="/api/jobs", tags=["Jobs"], dependencies=[Depends(verify_admin_token)])


@router.get("/recovery-worker/status")
def get_recovery_worker_status(db: Session = Depends(get_db)):
    """Trạng thái realtime của Error-Recovery Worker chạy song song."""
    from sqlalchemy import func

    pending_failed_in_db = (
        db.query(func.count(CatalogItem.id))
        .filter(CatalogItem.trang_thai.in_(["loi", "not_found"]))
        .scalar()
        or 0
    )
    status = error_recovery_worker.get_status()
    status["failed_in_catalog"] = int(pending_failed_in_db)
    return status


@router.post("/recovery-worker/enqueue-failed")
def enqueue_all_failed_to_worker(
    source: str = "chinhphu",
    job_id: int | None = None,
    db: Session = Depends(get_db),
):
    """Đẩy toàn bộ văn bản đang ở trạng thái lỗi / not_found vào Error-Recovery Worker chạy song song."""
    return error_recovery_worker.enqueue_all_failed(db, source_name=source, job_id=job_id)


@router.get("", response_model=List[CrawlJobOut])
def list_jobs(limit: int = 50, db: Session = Depends(get_db)):
    return db.query(CrawlJob).order_by(CrawlJob.id.desc()).limit(limit).all()


@router.post("", response_model=CrawlJobOut)
def create_job(payload: CrawlJobCreate, db: Session = Depends(get_db)):
    try:
        return job_manager.create_and_submit(db, payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/{job_id}", response_model=CrawlJobOut)
def get_job(job_id: int, db: Session = Depends(get_db)):
    job = db.query(CrawlJob).filter(CrawlJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Không tìm thấy Job.")
    return job


@router.post("/{job_id}/cancel", response_model=CrawlJobOut)
def cancel_job(job_id: int, db: Session = Depends(get_db)):
    job = job_manager.cancel_job(db, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Không tìm thấy Job.")
    return job


@router.post("/{job_id}/pause", response_model=CrawlJobOut)
def pause_or_resume_job(job_id: int, db: Session = Depends(get_db)):
    job = job_manager.toggle_pause_job(db, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Không tìm thấy Job.")
    return job


@router.post("/{job_id}/retry-failed", response_model=CrawlJobOut)
def retry_failed(job_id: int, db: Session = Depends(get_db)):
    """Kích hoạt Error-Recovery Worker chạy song song để khôi phục các mục lỗi và ghi log trực tiếp vào khung Log realtime."""
    new_job = error_recovery_worker.submit_recovery_job(db, source_job_id=job_id)
    if not new_job:
        raise HTTPException(status_code=400, detail="Job này không có mục lỗi nào để chạy lại.")
    return new_job


@router.get("/{job_id}/stream")
def stream_job_logs(job_id: int):
    """Stream tiến độ và log realtime của Job qua Server-Sent Events (SSE)."""

    def event_gen():
        last_len = -1
        last_status = None
        for _ in range(600):  # tối đa ~10 phút
            db = SessionLocal()
            try:
                job = db.query(CrawlJob).filter(CrawlJob.id == job_id).first()
                if not job:
                    yield f"data: {json.dumps({'error': 'not_found'})}\n\n"
                    return
                log_str = job.log or ""
                if len(log_str) != last_len or job.trang_thai != last_status:
                    last_len = len(log_str)
                    last_status = job.trang_thai
                    payload = {
                        "id": job.id,
                        "trang_thai": job.trang_thai,
                        "tien_do": job.tien_do,
                        "tong_so": job.tong_so,
                        "so_van_ban_ok": job.so_van_ban_ok,
                        "so_van_ban_loi": job.so_van_ban_loi,
                        "log": log_str,
                        "failed_items": job.failed_items or [],
                        "export_files": job.export_files or [],
                    }
                    yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
                if job.trang_thai in ("done", "failed", "cancelled"):
                    return
            finally:
                db.close()
            time.sleep(1.0)

    return StreamingResponse(event_gen(), media_type="text/event-stream")
