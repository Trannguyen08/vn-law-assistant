"""Quản lý lịch chạy Worker Crawl gia tăng (không chạy 24/24 — chỉ thức dậy đúng lịch Cron hoặc khi kích hoạt)."""

from __future__ import annotations

import json
import logging
import threading
from typing import Any, Dict, Optional

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.models.db_models import AppSetting
from app.workers.incremental_crawl_worker import (
    WORKER_CONFIG_KEY,
    WORKER_LAST_RESULT_KEY,
    WORKER_LAST_SYNC_KEY,
    run_incremental_sync,
)

logger = logging.getLogger(__name__)

DEFAULT_WORKER_CONFIG: Dict[str, Any] = {
    "enabled": True,
    "cron_expression": "0 2 * * *",  # 02:00 sáng mỗi ngày (không chạy 24/24)
    "max_docs": 15,
    "sources": ["chinhphu", "vbpl"],
    "mode": "scheduled_cron",  # scheduled_cron | external_webhook_only
}


class IncrementalWorkerScheduler:
    """Bộ lập lịch nhẹ dựa trên APScheduler CronTrigger (ngủ 0% CPU giữa các đợt)."""

    JOB_ID = "legalvn_incremental_sync"

    def __init__(self) -> None:
        self._scheduler = BackgroundScheduler(timezone="Asia/Ho_Chi_Minh")
        self._started = False
        self._running_lock = threading.Lock()
        self._is_running = False

    def load_config(self, db: Session) -> Dict[str, Any]:
        row = db.query(AppSetting).filter(AppSetting.key == WORKER_CONFIG_KEY).first()
        if row and row.value:
            try:
                parsed = json.loads(row.value)
                return {**DEFAULT_WORKER_CONFIG, **parsed}
            except Exception:
                pass
        return dict(DEFAULT_WORKER_CONFIG)

    def save_config(self, db: Session, cfg: Dict[str, Any]) -> Dict[str, Any]:
        merged = {**DEFAULT_WORKER_CONFIG, **cfg}
        row = db.query(AppSetting).filter(AppSetting.key == WORKER_CONFIG_KEY).first()
        val = json.dumps(merged, ensure_ascii=False)
        if row:
            row.value = val
        else:
            db.add(AppSetting(key=WORKER_CONFIG_KEY, value=val, is_secret=False))
        db.commit()
        self._apply_schedule(merged)
        return merged

    def start(self) -> None:
        if self._started:
            return
        self._scheduler.start()
        self._started = True
        db = SessionLocal()
        try:
            cfg = self.load_config(db)
            self._apply_schedule(cfg)
        finally:
            db.close()

    def shutdown(self) -> None:
        if self._started:
            self._scheduler.shutdown(wait=False)
            self._started = False

    def _apply_schedule(self, cfg: Dict[str, Any]) -> None:
        if not self._started:
            return
        try:
            if self._scheduler.get_job(self.JOB_ID):
                self._scheduler.remove_job(self.JOB_ID)
            if cfg.get("enabled") and cfg.get("mode", "scheduled_cron") == "scheduled_cron":
                expr = (cfg.get("cron_expression") or "0 2 * * *").strip()
                trigger = CronTrigger.from_crontab(expr, timezone="Asia/Ho_Chi_Minh")
                self._scheduler.add_job(
                    self._scheduled_tick,
                    trigger=trigger,
                    id=self.JOB_ID,
                    replace_existing=True,
                    max_instances=1,
                    coalesce=True,
                )
                logger.info("Worker Crawl gia tăng đã lên lịch Cron '%s' (Asia/Ho_Chi_Minh).", expr)
            else:
                logger.info("Worker Crawl gia tăng đang ở chế độ chờ kích hoạt ngoài (không chạy nền).")
        except Exception as exc:
            logger.warning("Không thể áp dụng lịch Cron '%s': %s", cfg.get("cron_expression"), exc)

    def _scheduled_tick(self) -> None:
        self.trigger_async(trigger="scheduled_cron")

    def trigger_async(self, *, trigger: str = "manual", max_docs: Optional[int] = None) -> Dict[str, Any]:
        if self._is_running:
            return {"started": False, "message": "Worker đồng bộ gia tăng đang chạy một đợt khác."}

        def _runner() -> None:
            if not self._running_lock.acquire(blocking=False):
                return
            self._is_running = True
            db = SessionLocal()
            try:
                cfg = self.load_config(db)
                run_incremental_sync(
                    db,
                    sources=cfg.get("sources") or ["chinhphu", "vbpl"],
                    max_docs=int(max_docs or cfg.get("max_docs") or 15),
                    trigger=trigger,
                    check_remote_latest=True,
                )
            except Exception as exc:
                logger.exception("Lỗi chạy IncrementalWorker: %s", exc)
            finally:
                self._is_running = False
                db.close()
                self._running_lock.release()

        threading.Thread(target=_runner, name=f"incremental-worker-{trigger}", daemon=True).start()
        return {"started": True, "message": "Đã kích hoạt Worker đồng bộ văn bản mới trong nền."}

    def get_status(self, db: Session) -> Dict[str, Any]:
        cfg = self.load_config(db)
        last_sync_row = db.query(AppSetting).filter(AppSetting.key == WORKER_LAST_SYNC_KEY).first()
        last_res_row = db.query(AppSetting).filter(AppSetting.key == WORKER_LAST_RESULT_KEY).first()
        last_result = None
        if last_res_row and last_res_row.value:
            try:
                last_result = json.loads(last_res_row.value)
            except Exception:
                last_result = None

        next_run_at = None
        if self._started:
            job = self._scheduler.get_job(self.JOB_ID)
            if job and job.next_run_time:
                next_run_at = job.next_run_time.isoformat()

        return {
            "is_running": self._is_running,
            "config": cfg,
            "last_sync_at": last_sync_row.value if last_sync_row else None,
            "last_result": last_result,
            "next_run_at": next_run_at,
            "architecture": {
                "zero_idle": True,
                "description": "Worker chạy dạng one-shot theo lịch Cron hoặc Webhook (0% CPU/RAM giữa các đợt, không giữ tiến trình crawl 24/24).",
                "cli_command": "python -m app.workers.incremental_crawl_worker --max-docs 15 --source chinhphu,vbpl",
                "webhook_endpoint": "POST /api/worker/run-now",
            },
        }


worker_scheduler = IncrementalWorkerScheduler()
