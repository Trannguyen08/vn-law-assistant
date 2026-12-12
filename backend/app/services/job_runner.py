"""Quản lý và thực thi Job nền (ThreadPoolExecutor + APScheduler), hỗ trợ hủy, tạm dừng, chạy lại lỗi và log realtime."""

from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import SessionLocal
from app.exporters.exporter import run_export
from app.models.db_models import CatalogItem, CrawlJob, Document, ExportHistory
from app.models.schemas import CrawlJobCreate
from app.pipeline.index import search_index
from app.retrieval.chunker import rechunk_all_documents
from app.services.pipeline_service import (
    crawl_and_process_catalog_item,
    ingest_demo_documents,
    resolve_catalog_item,
    serialize_document_for_export,
)

logger = logging.getLogger(__name__)


class JobManager:
    """Trình quản lý job crawl/resolve/reindex/demo chạy nền trong process."""

    def __init__(self, max_workers: int = 2):
        self._max_workers = max_workers
        self.executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="legalvn-job")
        self.scheduler = BackgroundScheduler(timezone="Asia/Ho_Chi_Minh")
        self._cancel_flags: Dict[int, threading.Event] = {}
        self._pause_flags: Dict[int, threading.Event] = {}
        self._lock = threading.Lock()
        self._started = False

    def start(self) -> None:
        if getattr(self.executor, "_shutdown", False):
            self.executor = ThreadPoolExecutor(
                max_workers=self._max_workers, thread_name_prefix="legalvn-job"
            )
        if not self._started:
            if not self.scheduler.running:
                self.scheduler = BackgroundScheduler(timezone="Asia/Ho_Chi_Minh")
                self.scheduler.start()
            # Tự động đồng bộ Dự thảo & kiểm tra chuyển trạng thái khi được thông qua mỗi 12 giờ (06:00 & 18:00)
            if settings.app_env != "test":
                try:
                    if not self.scheduler.get_job("auto_sync_drafts"):
                        self.scheduler.add_job(
                            self._run_auto_sync_drafts,
                            trigger=CronTrigger(hour="6,18", minute="0"),
                            id="auto_sync_drafts",
                            replace_existing=True,
                        )
                        logger.info("Đã kích hoạt lịch tự động đồng bộ Dự thảo VBQPPL (06:00 & 18:00 hàng ngày).")
                except Exception as exc:
                    logger.warning("Không thể đăng ký lịch đồng bộ dự thảo: %s", exc)
            self._started = True
        from app.services.error_recovery_worker import error_recovery_worker

        error_recovery_worker.start()

    def _run_auto_sync_drafts(self) -> None:
        """Tác vụ định kỳ tự động cập nhật Dự thảo và nâng cấp thành văn bản chính thức khi được thông qua."""
        db = SessionLocal()
        try:
            from app.services.draft_lifecycle_service import sync_drafts_from_portal

            res = sync_drafts_from_portal(db, limit=25, max_pages=2)
            logger.info(
                "Auto-sync Dự thảo hoàn tất: tạo mới=%d, cập nhật=%d, thông qua=%d",
                res.get("created", 0),
                res.get("updated", 0),
                res.get("promoted_count", 0),
            )
        except Exception as exc:
            logger.warning("Auto-sync Dự thảo gặp lỗi: %s", exc)
        finally:
            db.close()

    def shutdown(self) -> None:
        from app.services.error_recovery_worker import error_recovery_worker

        error_recovery_worker.shutdown()
        if self._started:
            self.scheduler.shutdown(wait=False)
            self._started = False
        self.executor.shutdown(wait=False)

    def _append_log(self, db: Session, job: CrawlJob, message: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}] {message}"
        job.log = f"{job.log}\n{line}".strip() if job.log else line
        db.commit()

    def create_and_submit(self, db: Session, payload: CrawlJobCreate) -> CrawlJob:
        """Tạo bản ghi CrawlJob và đưa vào hàng đợi chạy ngay hoặc lên lịch cron."""
        ten_job = payload.ten_job or self._default_job_name(payload)
        job = CrawlJob(
            ten_job=ten_job,
            loai_job=payload.loai_job,
            tham_so=payload.model_dump(),
            trang_thai="pending",
            tien_do=0.0,
            tong_so=0,
            so_van_ban_ok=0,
            so_van_ban_loi=0,
            failed_items=[],
            export_files=[],
            log="",
            cron_expression=payload.cron_expression,
        )
        db.add(job)
        db.commit()
        db.refresh(job)

        if payload.cron_expression and payload.cron_expression.strip():
            self._schedule_cron_job(job.id, payload.cron_expression.strip())
            self._append_log(db, job, f"Đã lên lịch chạy định kỳ theo cron: {payload.cron_expression}")
        else:
            self.submit_job_id(job.id)

        return job

    def create_discover_job(
        self,
        db: Session,
        *,
        source: str = "vbpl",
        doc_type: str = "Nghị định",
        limit: Optional[int] = None,
        year_from: Optional[int] = None,
        keyword: Optional[str] = None,
        refresh: bool = False,
        deduplicate_older: bool = True,
    ) -> CrawlJob:
        """Tạo CrawlJob loại 'discover' (quét cạn nguồn chính thống + khử trùng bản cũ + gán nhãn) chạy nền."""
        extras: List[str] = []
        if year_from:
            extras.append(f"từ {year_from}")
        if keyword:
            extras.append(f"từ khóa '{keyword}'")
        suffix = f" ({', '.join(extras)})" if extras else ""
        ten_job = f"Quét cạn [{source}] — {doc_type}{suffix}"
        job = CrawlJob(
            ten_job=ten_job,
            loai_job="discover",
            tham_so={
                "source": source,
                "doc_type": doc_type,
                "limit": limit,
                "year_from": year_from,
                "keyword": keyword,
                "refresh": refresh,
                "deduplicate_older": deduplicate_older,
            },
            trang_thai="pending",
            tien_do=0.0,
            tong_so=0,
            so_van_ban_ok=0,
            so_van_ban_loi=0,
            failed_items=[],
            export_files=[],
            log="",
        )
        db.add(job)
        db.commit()
        db.refresh(job)
        self.submit_job_id(job.id)
        return job

    def _default_job_name(self, payload: CrawlJobCreate) -> str:
        if payload.loai_job == "demo_seed":
            return "Nạp dữ liệu mẫu offline (7 bộ luật)"
        if payload.loai_job == "reindex":
            return "Tái lập chỉ mục tìm kiếm RAG"
        if payload.loai_job == "resolve":
            return f"Resolve URL tự động ({payload.source})"
        scope_map = {
            "selected": f"{len(payload.catalog_ids)} văn bản đã chọn",
            "all": "Toàn bộ danh mục (~100 văn bản)",
            "filter": f"Theo bộ lọc ({payload.filter_linh_vuc or payload.filter_loai_van_ban or payload.filter_nam or 'tất cả'})",
        }
        return f"Crawl [{payload.source}] — {scope_map.get(payload.scope_mode, payload.scope_mode)}"

    def _schedule_cron_job(self, template_job_id: int, cron_expr: str) -> None:
        self.start()
        parts = cron_expr.split()
        if len(parts) != 5:
            raise ValueError("Biểu thức cron phải gồm đúng 5 trường (vd: '0 2 * * *').")
        trigger = CronTrigger.from_crontab(cron_expr)

        def _trigger_clone():
            db = SessionLocal()
            try:
                tpl = db.query(CrawlJob).filter(CrawlJob.id == template_job_id).first()
                if not tpl or not tpl.tham_so:
                    return
                params = dict(tpl.tham_so)
                params["cron_expression"] = None
                params["ten_job"] = f"[Lịch định kỳ] {tpl.ten_job}"
                self.create_and_submit(db, CrawlJobCreate(**params))
            finally:
                db.close()

        self.scheduler.add_job(_trigger_clone, trigger=trigger, id=f"cron_job_{template_job_id}", replace_existing=True)

    def submit_job_id(self, job_id: int) -> None:
        with self._lock:
            if getattr(self.executor, "_shutdown", False):
                self.executor = ThreadPoolExecutor(
                    max_workers=self._max_workers, thread_name_prefix="legalvn-job"
                )
            self._cancel_flags[job_id] = threading.Event()
            self._pause_flags[job_id] = threading.Event()
        self.executor.submit(self._run_job, job_id)

    def cancel_job(self, db: Session, job_id: int) -> Optional[CrawlJob]:
        job = db.query(CrawlJob).filter(CrawlJob.id == job_id).first()
        if not job:
            return None
        with self._lock:
            ev = self._cancel_flags.get(job_id)
            if ev:
                ev.set()
            pev = self._pause_flags.get(job_id)
            if pev:
                pev.clear()
        if job.trang_thai in ("pending", "running", "paused"):
            job.trang_thai = "cancelled"
            job.finished_at = datetime.now(timezone.utc)
            self._append_log(db, job, "Người dùng đã yêu cầu hủy Job.")
        return job

    def toggle_pause_job(self, db: Session, job_id: int) -> Optional[CrawlJob]:
        job = db.query(CrawlJob).filter(CrawlJob.id == job_id).first()
        if not job:
            return None
        with self._lock:
            pev = self._pause_flags.get(job_id)
        if pev is None:
            return job
        if pev.is_set():
            pev.clear()
            job.trang_thai = "running"
            self._append_log(db, job, "Tiếp tục chạy Job.")
        else:
            pev.set()
            job.trang_thai = "paused"
            self._append_log(db, job, "Tạm dừng Job.")
        return job

    def retry_failed_items(self, db: Session, job_id: int) -> Optional[CrawlJob]:
        """Tạo job mới chỉ chạy lại các mục bị lỗi của job cũ."""
        old_job = db.query(CrawlJob).filter(CrawlJob.id == job_id).first()
        if not old_job or not old_job.failed_items:
            return None
        failed_ids = [
            it["catalog_id"] for it in old_job.failed_items if it.get("catalog_id")
        ]
        if not failed_ids:
            return None
        params = dict(old_job.tham_so or {})
        params["scope_mode"] = "selected"
        params["catalog_ids"] = failed_ids
        params["cron_expression"] = None
        params["ten_job"] = f"Chạy lại {len(failed_ids)} mục lỗi (từ Job #{old_job.id})"
        return self.create_and_submit(db, CrawlJobCreate(**params))

    def _select_catalog_items(self, db: Session, params: Dict[str, Any]) -> List[CatalogItem]:
        scope_mode = params.get("scope_mode", "selected")
        q = db.query(CatalogItem)
        if scope_mode == "selected":
            ids = params.get("catalog_ids") or []
            if not ids:
                return []
            return q.filter(CatalogItem.id.in_(ids)).order_by(CatalogItem.id).all()
        if scope_mode == "filter":
            if params.get("filter_linh_vuc"):
                q = q.filter(CatalogItem.linh_vuc == params["filter_linh_vuc"])
            if params.get("filter_nam"):
                q = q.filter(CatalogItem.nam == int(params["filter_nam"]))
            if params.get("filter_loai_van_ban"):
                q = q.filter(CatalogItem.loai_van_ban == params["filter_loai_van_ban"])
            return q.order_by(CatalogItem.id).all()
        # scope_mode == "all"
        return q.order_by(CatalogItem.id).all()

    def _check_pause_or_cancel(self, job_id: int) -> bool:
        """Trả về True nếu job bị hủy; chờ nếu đang tạm dừng."""
        cancel_ev = self._cancel_flags.get(job_id)
        pause_ev = self._pause_flags.get(job_id)
        while pause_ev and pause_ev.is_set():
            if cancel_ev and cancel_ev.is_set():
                return True
            time.sleep(0.5)
        return bool(cancel_ev and cancel_ev.is_set())

    def _sync_semantic_index(
        self,
        db: Session,
        job: CrawlJob,
        doc_ids: List[int],
        *,
        full_rebuild: bool = False,
    ) -> None:
        """Tự động đồng bộ FAISS vector index tăng dần (chỉ encode văn bản mới) sau khi crawl/reindex."""
        if settings.app_env == "test":
            return
        try:
            from app.retrieval.pipeline import get_semantic_pipeline

            pipeline = get_semantic_pipeline()
            if full_rebuild:
                vec_stats = pipeline.rebuild_all(db)
                self._append_log(
                    db,
                    job,
                    f"Đã tái xây dựng FAISS index ({vec_stats.get('total_vectors', 0)} vectors).",
                )
            elif doc_ids:
                vec_stats = pipeline.sync_documents(db, doc_ids)
                self._append_log(
                    db,
                    job,
                    f"Đã đồng bộ tăng dần FAISS index (mode={vec_stats.get('mode')}, "
                    f"encoded={vec_stats.get('encoded_chunks', 0)} chunks mới, "
                    f"tổng={vec_stats.get('total_vectors', 0)} vectors).",
                )
        except Exception as exc:
            logger.warning("Không thể đồng bộ FAISS index tự động: %s", exc)
            self._append_log(db, job, f"Cảnh báo: chưa đồng bộ được FAISS index tự động ({exc}).")

    def _run_job(self, job_id: int) -> None:
        db = SessionLocal()
        try:
            job = db.query(CrawlJob).filter(CrawlJob.id == job_id).first()
            if not job:
                return
            params = job.tham_so or {}
            job.trang_thai = "running"
            job.started_at = datetime.now(timezone.utc)
            self._append_log(db, job, f"Bắt đầu chạy Job #{job.id}: {job.ten_job}")

            loai = job.loai_job
            processed_docs: List[Document] = []

            if loai == "demo_seed":
                docs = ingest_demo_documents(db, overwrite=bool(params.get("overwrite", True)))
                job.tong_so = len(docs)
                job.so_van_ban_ok = len(docs)
                job.tien_do = 85.0
                processed_docs = docs
                self._append_log(db, job, f"Đã nạp {len(docs)} văn bản mẫu offline vào cơ sở dữ liệu.")
                idx_info = search_index.rebuild(db)
                self._append_log(db, job, f"Đã xây dựng chỉ mục RAG với {idx_info['total_chunks']} chunks.")
                self._sync_semantic_index(db, job, [d.id for d in docs], full_rebuild=False)

            elif loai == "discover":
                from app.services.legal_graph_service import discover_sublaws_from_source

                def _on_progress(pct: float, msg: str) -> None:
                    job.tien_do = pct
                    self._append_log(db, job, msg)

                res = discover_sublaws_from_source(
                    db,
                    source_name=params.get("source") or "vbpl",
                    doc_type=params.get("doc_type") or "Nghị định",
                    limit=params.get("limit"),
                    year_from=params.get("year_from"),
                    keyword=params.get("keyword"),
                    refresh=bool(params.get("refresh", False)),
                    deduplicate_older=bool(params.get("deduplicate_older", True)),
                    progress_cb=_on_progress,
                )
                job.tong_so = int(res.get("discovered_raw", 0))
                job.so_van_ban_ok = int(res.get("added_to_catalog", 0)) + int(res.get("upgraded_older", 0))
                job.so_van_ban_loi = 0
                job.tien_do = 100.0
                top_domains = sorted(
                    (res.get("by_domain") or {}).items(),
                    key=lambda kv: kv[1],
                    reverse=True,
                )[:6]
                domain_summary = ", ".join(f"{k}: {v}" for k, v in top_domains) or "không có"
                self._append_log(
                    db,
                    job,
                    f"Hoàn tất quét cạn [{res['source']} — {res['doc_type']}]: "
                    f"quét thô {res['discovered_raw']} mục → loại {res['deduplicated_older']} bản cũ cùng chủ đề → "
                    f"thêm mới {res['added_to_catalog']} mục, nâng cấp {res['upgraded_older']} bản cũ, "
                    f"bỏ qua {res['skipped_existing']} đã có. Phân bố lĩnh vực: {domain_summary}.",
                )

            elif loai == "reindex":
                chunk_stats = rechunk_all_documents(db)
                job.tong_so = chunk_stats["total_documents"]
                idx_info = search_index.rebuild(db)
                self._sync_semantic_index(db, job, [], full_rebuild=True)
                job.so_van_ban_ok = chunk_stats["total_documents"]
                job.tien_do = 100.0
                self._append_log(
                    db,
                    job,
                    f"Tái lập chỉ mục thành công: {chunk_stats['total_documents']} văn bản, "
                    f"{idx_info['total_chunks']} chunks.",
                )

            else:
                items = self._select_catalog_items(db, params)
                job.tong_so = len(items)
                db.commit()

                if not items:
                    self._append_log(db, job, "Không có văn bản nào khớp với phạm vi đã chọn.")
                else:
                    source_name = params.get("source") or "vbpl"
                    rps = float(params.get("rate_limit_rps") or 1.0)
                    failed_list: List[Dict[str, Any]] = []

                    for idx, item in enumerate(items, start=1):
                        if self._check_pause_or_cancel(job_id):
                            job.trang_thai = "cancelled"
                            job.finished_at = datetime.now(timezone.utc)
                            self._append_log(db, job, f"Đã dừng Job tại mục {idx}/{len(items)}.")
                            return

                        # Bỏ qua văn bản đã crawl nếu không chọn ghi đè
                        if loai == "crawl" and not params.get("overwrite") and item.trang_thai == "da_crawl" and item.document_id:
                            existing_doc = db.query(Document).filter(Document.id == item.document_id).first()
                            if existing_doc:
                                processed_docs.append(existing_doc)
                                job.so_van_ban_ok += 1
                                job.tien_do = round(idx * 100.0 / len(items), 1)
                                self._append_log(db, job, f"[{idx}/{len(items)}] Bỏ qua (đã crawl): {item.ten}")
                                continue

                        try:
                            if loai == "resolve":
                                url = resolve_catalog_item(db, item, source_name=source_name, rps=rps)
                                if url:
                                    job.so_van_ban_ok += 1
                                    self._append_log(db, job, f"[{idx}/{len(items)}] Resolved OK: {item.ten} -> {url}")
                                else:
                                    job.so_van_ban_loi += 1
                                    failed_list.append({"catalog_id": item.id, "ten": item.ten, "error": "not_found"})
                                    self._append_log(db, job, f"[{idx}/{len(items)}] Không tìm thấy (not_found): {item.ten}")
                            else:
                                self._append_log(db, job, f"[{idx}/{len(items)}] Đang crawl: {item.ten} ...")
                                doc = crawl_and_process_catalog_item(
                                    db,
                                    item,
                                    source_name=source_name,
                                    detail_mode=params.get("detail_mode", "full"),
                                    first_n=params.get("first_n"),
                                    article_start=params.get("article_start"),
                                    article_end=params.get("article_end"),
                                    selected_chapters=params.get("selected_chapters"),
                                    do_clean=bool(params.get("do_clean", True)),
                                    do_label_rule=bool(params.get("do_label_rule", True)),
                                    do_label_llm=bool(params.get("do_label_llm", False)),
                                    do_index=bool(params.get("do_index", True)),
                                    overwrite=bool(params.get("overwrite", False)),
                                    rps=rps,
                                )
                                processed_docs.append(doc)
                                job.so_van_ban_ok += 1
                                self._append_log(
                                    db,
                                    job,
                                    f"[{idx}/{len(items)}] Hoàn tất: {doc.ten} ({doc.total_articles} Điều, điểm CL: {doc.quality_score})",
                                )
                        except Exception as exc:
                            db.rollback()
                            job = db.query(CrawlJob).filter(CrawlJob.id == job_id).first()
                            item = db.query(CatalogItem).filter(CatalogItem.id == item.id).first()
                            job.so_van_ban_loi += 1
                            err_msg = str(exc)[:300]
                            if item:
                                item.trang_thai = "not_found" if "Không tìm thấy URL" in err_msg else "loi"
                                item.error_message = err_msg
                            failed_list.append({"catalog_id": item.id if item else None, "ten": item.ten if item else "", "error": err_msg})
                            self._append_log(db, job, f"[{idx}/{len(items)}] LỖI '{item.ten if item else ''}': {err_msg}")

                        job.failed_items = failed_list
                        job.tien_do = round(idx * 100.0 / len(items), 1)
                        db.commit()

                    # Cập nhật lại chỉ mục RAG nếu có văn bản mới và bật do_index
                    if processed_docs and params.get("do_index", True):
                        idx_info = search_index.rebuild(db)
                        self._append_log(db, job, f"Đã cập nhật chỉ mục RAG ({idx_info['total_chunks']} chunks).")
                        self._sync_semantic_index(
                            db, job, [d.id for d in processed_docs], full_rebuild=False
                        )

            # Tự động xuất file nếu người dùng chọn định dạng đầu ra trong Job
            export_formats = params.get("export_formats") or []
            if export_formats and processed_docs:
                serialized = [serialize_document_for_export(db, d) for d in processed_docs]
                doc_ids = [d.id for d in processed_docs]
                exported_meta = []
                for fmt in export_formats:
                    try:
                        out_path = run_export(serialized, fmt=fmt, prefix=f"job_{job.id}")
                        hist = ExportHistory(
                            filename=out_path.name,
                            file_path=str(out_path),
                            format=fmt.lower(),
                            document_ids=doc_ids,
                            file_size=out_path.stat().st_size,
                            scope_desc=f"Xuất tự động từ Job #{job.id}",
                        )
                        db.add(hist)
                        db.commit()
                        db.refresh(hist)
                        exported_meta.append({"export_id": hist.id, "filename": hist.filename, "format": hist.format})
                        self._append_log(db, job, f"Đã xuất file {fmt.upper()}: {hist.filename}")
                    except Exception as exc:
                        self._append_log(db, job, f"Lỗi xuất file {fmt.upper()}: {exc}")
                job.export_files = exported_meta

            job.tien_do = 100.0
            job.trang_thai = "done"
            job.finished_at = datetime.now(timezone.utc)
            self._append_log(
                db,
                job,
                f"Job hoàn tất! Thành công: {job.so_van_ban_ok}, Lỗi: {job.so_van_ban_loi}.",
            )
        except Exception as exc:
            logger.exception("Job #%d gặp lỗi nghiêm trọng: %s", job_id, exc)
            try:
                db.rollback()
                job = db.query(CrawlJob).filter(CrawlJob.id == job_id).first()
                if job:
                    job.trang_thai = "failed"
                    job.finished_at = datetime.now(timezone.utc)
                    self._append_log(db, job, f"Job thất bại: {str(exc)[:500]}")
            except Exception as inner_exc:
                logger.exception("Không thể cập nhật trạng thái failed cho Job #%d: %s", job_id, inner_exc)
        finally:
            with self._lock:
                self._cancel_flags.pop(job_id, None)
                self._pause_flags.pop(job_id, None)
            db.close()


job_manager = JobManager()
