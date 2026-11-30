"""API quản lý Job nền (tạo, theo dõi, SSE log realtime, tạm dừng, hủy, chạy lại lỗi)."""

import json
import time
from typing import List
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.core.auth import verify_admin_token
from app.core.database import SessionLocal, get_db
from app.models.db_models import CrawlJob
from app.models.schemas import CrawlJobCreate, CrawlJobOut
from app.services.job_runner import job_manager

router = APIRouter(prefix="/api/jobs", tags=["Jobs"], dependencies=[Depends(verify_admin_token)])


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
    new_job = job_manager.retry_failed_items(db, job_id)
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
