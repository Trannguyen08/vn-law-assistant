"""
Worker nền chạy song song chuyên xử lý và khôi phục các mục crawl bị lỗi (Error-Recovery Worker).

Khi luồng crawl chính gặp lỗi ở một văn bản, thay vì dừng lại hoặc đợi cuối job,
nó đẩy mục lỗi vào hàng đợi của `error_recovery_worker` và lập tức chuyển sang crawl mục tiếp theo.
`CrawlErrorRecoveryWorker` chạy trên thread độc lập với DB session riêng:
  1. Thử resolve lại URL thông minh theo số hiệu (vd: 102/2024/NĐ-CP) trên `vanban.chinhphu.vn` / nguồn dự phòng.
  2. Retry crawl & ingest với exponential backoff và session DB sạch.
  3. Nếu khôi phục thành công: tự động cập nhật `CatalogItem`, cộng `so_van_ban_ok`, trừ `so_van_ban_loi`,
     gỡ khỏi `failed_items` của Job gốc và ghi log realtime `[ErrorWorker]`.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
import logging
import queue
import threading
import time
from typing import Any, Deque, Dict, List, Optional

from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.crawlers.registry import get_source
from app.models.db_models import CatalogItem, CrawlJob
from app.pipeline.index import search_index
from app.services.pipeline_service import crawl_and_process_catalog_item

logger = logging.getLogger(__name__)


@dataclass
class RecoveryTask:
    catalog_item_id: int
    source_name: str = "chinhphu"
    job_id: Optional[int] = None
    params: Dict[str, Any] = field(default_factory=dict)
    initial_error: str = ""
    enqueued_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class CrawlErrorRecoveryWorker:
    """Worker độc lập chạy song song chuyên khôi phục các mục crawl bị lỗi."""

    def __init__(self, max_attempts: int = 2) -> None:
        self.max_attempts = max_attempts
        self._queue: queue.Queue[Optional[RecoveryTask]] = queue.Queue()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._in_flight: set[int] = set()

        self._current_item: Optional[Dict[str, Any]] = None
        self._total_enqueued: int = 0
        self._total_recovered: int = 0
        self._total_permanent_failed: int = 0
        self._recent_events: Deque[Dict[str, Any]] = deque(maxlen=40)

    def start(self) -> None:
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._worker_loop,
                name="crawl-error-recovery-worker",
                daemon=True,
            )
            self._thread.start()
            logger.info("[ErrorWorker] Đã khởi động worker xử lý lỗi song song.")

    def shutdown(self) -> None:
        self._stop_event.set()
        try:
            self._queue.put_nowait(None)
        except Exception:
            pass
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)

    def enqueue(
        self,
        *,
        catalog_item_id: int,
        source_name: str = "chinhphu",
        job_id: Optional[int] = None,
        params: Optional[Dict[str, Any]] = None,
        initial_error: str = "",
    ) -> bool:
        """Đẩy 1 mục lỗi vào hàng đợi khôi phục song song (không chặn luồng crawl chính)."""
        self.start()
        with self._lock:
            if catalog_item_id in self._in_flight:
                return False
            self._in_flight.add(catalog_item_id)
            self._total_enqueued += 1

        task = RecoveryTask(
            catalog_item_id=catalog_item_id,
            source_name=source_name or "chinhphu",
            job_id=job_id,
            params=dict(params or {}),
            initial_error=initial_error[:300],
        )
        self._queue.put(task)
        self._record_event(
            "enqueued",
            f"Đã xếp hàng khôi phục mục #{catalog_item_id} (Job #{job_id or 'manual'})",
            catalog_item_id=catalog_item_id,
            job_id=job_id,
        )
        return True

    def enqueue_all_failed(
        self,
        db: Session,
        *,
        source_name: str = "chinhphu",
        job_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Quét toàn bộ mục đang ở trạng thái 'loi' hoặc 'not_found' và đẩy vào Error Worker chạy song song."""
        failed_rows = (
            db.query(CatalogItem)
            .filter(CatalogItem.trang_thai.in_(["loi", "not_found"]))
            .order_by(CatalogItem.id.asc())
            .all()
        )
        enqueued = 0
        skipped_in_flight = 0
        for row in failed_rows:
            src = row.nguon if row.nguon in ("chinhphu", "vbpl") else source_name
            if row.url and "chinhphu.vn" in row.url:
                src = "chinhphu"
            ok = self.enqueue(
                catalog_item_id=row.id,
                source_name=src,
                job_id=job_id,
                params={"do_clean": True, "do_label_rule": True, "do_index": True, "overwrite": True},
                initial_error=row.error_message or "",
            )
            if ok:
                enqueued += 1
            else:
                skipped_in_flight += 1

        return {
            "total_failed_found": len(failed_rows),
            "enqueued": enqueued,
            "skipped_already_queued": skipped_in_flight,
            "worker": self.get_status(),
        }

    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            running = bool(self._thread and self._thread.is_alive())
            return {
                "is_running": running,
                "queue_size": self._queue.qsize(),
                "in_flight_count": len(self._in_flight),
                "current_item": self._current_item,
                "total_enqueued": self._total_enqueued,
                "total_recovered": self._total_recovered,
                "total_permanent_failed": self._total_permanent_failed,
                "recent_events": list(self._recent_events),
            }

    def submit_recovery_job(
        self,
        db: Session,
        *,
        source_job_id: int,
    ) -> Optional[CrawlJob]:
        """
        Tạo 1 CrawlJob loại 'error_recovery' chạy trên thread riêng của Error-Recovery Worker
        (song song hoàn toàn với luồng crawl chính) và ghi toàn bộ log realtime thẳng vào khung đen của Job.
        """
        old_job = db.query(CrawlJob).filter(CrawlJob.id == source_job_id).first()
        if not old_job or not old_job.failed_items:
            return None

        failed_ids = [
            f["catalog_id"]
            for f in (old_job.failed_items or [])
            if isinstance(f, dict) and f.get("catalog_id")
        ]
        # Loại trùng giữ nguyên thứ tự
        failed_ids = list(dict.fromkeys(failed_ids))
        if not failed_ids:
            return None

        old_params = dict(old_job.tham_so or {})
        old_params["catalog_ids"] = failed_ids
        old_params["scope_mode"] = "selected"
        old_params["overwrite"] = True
        old_params["cron_expression"] = None

        rec_job = CrawlJob(
            ten_job=f"[ErrorWorker] Khôi phục {len(failed_ids)} mục lỗi (từ Job #{old_job.id})",
            loai_job="error_recovery",
            tham_so=old_params,
            trang_thai="pending",
            tien_do=0.0,
            tong_so=len(failed_ids),
            so_van_ban_ok=0,
            so_van_ban_loi=0,
            failed_items=[],
            export_files=[],
            log="",
        )
        db.add(rec_job)
        db.commit()
        db.refresh(rec_job)

        t = threading.Thread(
            target=self._run_recovery_job,
            args=(rec_job.id, failed_ids, old_params),
            name=f"error-recovery-job-{rec_job.id}",
            daemon=True,
        )
        t.start()
        return rec_job

    def _run_recovery_job(
        self,
        job_id: int,
        catalog_ids: List[int],
        params: Dict[str, Any],
    ) -> None:
        """Chạy song song trên thread riêng của Error-Recovery Worker và ghi log trực tiếp vào CrawlJob."""
        db = SessionLocal()
        try:
            job = db.query(CrawlJob).filter(CrawlJob.id == job_id).first()
            if not job:
                return
            job.trang_thai = "running"
            job.started_at = datetime.now(timezone.utc)
            job.tong_so = len(catalog_ids)
            self._append_job_log(
                db,
                job_id,
                f"Khởi chạy Error-Recovery Worker song song cho {len(catalog_ids)} mục lỗi...",
            )

            default_source = params.get("source") or "chinhphu"
            failed_list: List[Dict[str, Any]] = []
            recovered_doc_ids: List[int] = []

            for idx, cid in enumerate(catalog_ids, start=1):
                # Kiểm tra nếu người dùng bấm Hủy Job
                job = db.query(CrawlJob).filter(CrawlJob.id == job_id).first()
                if not job or job.trang_thai == "cancelled":
                    self._append_job_log(db, job_id, f"Đã dừng Error-Recovery Worker tại mục {idx}/{len(catalog_ids)}.")
                    return

                item = db.query(CatalogItem).filter(CatalogItem.id == cid).first()
                if not item:
                    continue

                chosen_source = default_source
                if item.url and "chinhphu.vn" in item.url:
                    chosen_source = "chinhphu"

                self._append_job_log(
                    db,
                    job_id,
                    f"[{idx}/{len(catalog_ids)}] Đang khôi phục: {item.so_hieu or ''} {item.ten[:100]}",
                )

                recovered = False
                last_err = item.error_message or ""
                for attempt in range(1, self.max_attempts + 1):
                    if attempt > 1:
                        time.sleep(1.5 * attempt)
                    try:
                        if not item.url or "Không tìm thấy URL" in last_err:
                            resolved = self._smart_resolve_url(item, chosen_source)
                            if resolved:
                                item.url, chosen_source = resolved
                                item.nguon = chosen_source
                                db.commit()
                                self._append_job_log(
                                    db,
                                    job_id,
                                    f"  ↳ Đã tìm thấy URL mới ({chosen_source}): {item.url[:80]}",
                                )

                        if not item.url:
                            raise RuntimeError(
                                f"Không tìm thấy URL cho '{item.so_hieu or item.ten[:80]}' trên các nguồn chính thống"
                            )

                        doc = crawl_and_process_catalog_item(
                            db,
                            item,
                            source_name=chosen_source,
                            detail_mode=params.get("detail_mode", "full"),
                            first_n=params.get("first_n"),
                            article_start=params.get("article_start"),
                            article_end=params.get("article_end"),
                            selected_chapters=params.get("selected_chapters"),
                            do_clean=bool(params.get("do_clean", True)),
                            do_label_rule=bool(params.get("do_label_rule", True)),
                            do_label_llm=bool(params.get("do_label_llm", False)),
                            do_index=bool(params.get("do_index", True)),
                            overwrite=True,
                            rps=float(params.get("rate_limit_rps") or 1.0),
                        )
                        item.trang_thai = "da_crawl"
                        item.error_message = None
                        db.commit()
                        recovered_doc_ids.append(doc.id)
                        recovered = True

                        job = db.query(CrawlJob).filter(CrawlJob.id == job_id).first()
                        job.so_van_ban_ok = int(job.so_van_ban_ok or 0) + 1
                        job.tien_do = round(idx * 100.0 / len(catalog_ids), 1)
                        db.commit()
                        self._append_job_log(
                            db,
                            job_id,
                            f"[{idx}/{len(catalog_ids)}] ✓ Khôi phục thành công (lần thử {attempt}/{self.max_attempts}): "
                            f"{doc.ten[:90]} ({doc.total_articles} Điều, điểm CL: {doc.quality_score})",
                        )
                        break
                    except Exception as exc:
                        db.rollback()
                        last_err = str(exc)[:300]
                        item = db.query(CatalogItem).filter(CatalogItem.id == cid).first()
                        if not item:
                            break
                        if "403" in last_err and chosen_source == "vbpl":
                            chosen_source = "chinhphu"
                            item.url = None
                        if attempt < self.max_attempts:
                            self._append_job_log(
                                db,
                                job_id,
                                f"  ↳ Lần thử {attempt} lỗi ({last_err[:120]}), đang thử lại...",
                            )

                if not recovered and item:
                    item.trang_thai = "not_found" if "Không tìm thấy URL" in last_err else "loi"
                    item.error_message = last_err
                    failed_list.append({"catalog_id": item.id, "ten": item.ten, "error": last_err})
                    job = db.query(CrawlJob).filter(CrawlJob.id == job_id).first()
                    job.so_van_ban_loi = int(job.so_van_ban_loi or 0) + 1
                    job.failed_items = failed_list
                    job.tien_do = round(idx * 100.0 / len(catalog_ids), 1)
                    db.commit()
                    self._append_job_log(
                        db,
                        job_id,
                        f"[{idx}/{len(catalog_ids)}] ✗ Vẫn lỗi sau {self.max_attempts} lần thử: {last_err}",
                    )

            if recovered_doc_ids and params.get("do_index", True):
                try:
                    idx_info = search_index.rebuild(db)
                    self._append_job_log(
                        db,
                        job_id,
                        f"Đã đồng bộ lại chỉ mục RAG ({idx_info['total_chunks']} chunks) cho {len(recovered_doc_ids)} văn bản vừa khôi phục.",
                    )
                except Exception as exc:
                    self._append_job_log(db, job_id, f"Cảnh báo đồng bộ chỉ mục: {exc}")

            job = db.query(CrawlJob).filter(CrawlJob.id == job_id).first()
            if job and job.trang_thai != "cancelled":
                job.tien_do = 100.0
                job.trang_thai = "done"
                job.finished_at = datetime.now(timezone.utc)
                db.commit()
                self._append_job_log(
                    db,
                    job_id,
                    f"Hoàn tất Error-Recovery Worker! Khôi phục thành công: {job.so_van_ban_ok}, Vẫn lỗi: {job.so_van_ban_loi}.",
                )
        except Exception as exc:
            logger.exception("[ErrorWorker] Job #%d lỗi nghiêm trọng: %s", job_id, exc)
            try:
                db.rollback()
                job = db.query(CrawlJob).filter(CrawlJob.id == job_id).first()
                if job:
                    job.trang_thai = "failed"
                    job.finished_at = datetime.now(timezone.utc)
                    db.commit()
                    self._append_job_log(db, job_id, f"Job khôi phục thất bại: {str(exc)[:300]}")
            except Exception:
                pass
        finally:
            db.close()

    def _record_event(
        self,
        status: str,
        message: str,
        *,
        catalog_item_id: Optional[int] = None,
        job_id: Optional[int] = None,
    ) -> None:
        with self._lock:
            self._recent_events.appendleft(
                {
                    "time": datetime.now().strftime("%H:%M:%S"),
                    "status": status,
                    "message": message,
                    "catalog_item_id": catalog_item_id,
                    "job_id": job_id,
                }
            )

    def _append_job_log(
        self,
        db: Session,
        job_id: Optional[int],
        message: str,
        *,
        recovered_catalog_id: Optional[int] = None,
    ) -> None:
        if not job_id:
            return
        try:
            job = db.query(CrawlJob).filter(CrawlJob.id == job_id).first()
            if not job:
                return
            ts = datetime.now().strftime("%H:%M:%S")
            line = f"[{ts}] [ErrorWorker] {message}"
            job.log = f"{job.log}\n{line}".strip() if job.log else line
            if recovered_catalog_id is not None:
                job.so_van_ban_ok = int(job.so_van_ban_ok or 0) + 1
                job.so_van_ban_loi = max(0, int(job.so_van_ban_loi or 0) - 1)
                old_failed = list(job.failed_items or [])
                job.failed_items = [
                    f for f in old_failed if f.get("catalog_id") != recovered_catalog_id
                ]
            db.commit()
        except Exception as exc:
            logger.warning("[ErrorWorker] Không cập nhật được log cho Job #%s: %s", job_id, exc)
            db.rollback()

    def _build_chinhphu_year_index(self, doc_type: str, year: int) -> Dict[str, str]:
        """Tải danh mục 1 năm duy nhất trên vanban.chinhphu.vn và lập bảng tra cứu exact normalized_so_hieu -> url."""
        from app.services.legal_graph_service import normalize_so_hieu

        if not hasattr(self, "_year_index_cache"):
            self._year_index_cache: Dict[tuple[str, int], Dict[str, str]] = {}

        cache_key = (doc_type or "Nghị định", int(year))
        if cache_key in self._year_index_cache:
            return self._year_index_cache[cache_key]

        idx_map: Dict[str, str] = {}
        try:
            import httpx
            from bs4 import BeautifulSoup
            from app.crawlers.sources.chinhphu import ChinhPhuSource

            src = ChinhPhuSource()
            rel_path = src.DOC_TYPE_URLS.get(doc_type, src.DOC_TYPE_URLS["Nghị định"])
            target_url = f"{src.base_url}{rel_path}"
            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36"
            }
            seen: set[str] = set()
            with httpx.Client(headers=headers, timeout=20.0, follow_redirects=True) as client:
                r0 = client.get(target_url)
                r0.raise_for_status()
                soup = BeautifulSoup(r0.text, "lxml")

                form_data = src._extract_hidden_form_fields(soup)
                form_data["ctrl_191017_163$drdDocYear"] = str(year)
                form_data["ctrl_191017_163$drdRecordPerPage"] = "500"
                form_data["__EVENTTARGET"] = "ctrl_191017_163$drdDocYear"
                form_data["__EVENTARGUMENT"] = ""
                r_yr = client.post(target_url, data=form_data)
                r_yr.raise_for_status()
                cur_soup = BeautifulSoup(r_yr.text, "lxml")

                for page_num in range(1, 10):
                    batch = src._parse_grv_documents(cur_soup, doc_type, seen)
                    for hit in batch:
                        sh_norm = normalize_so_hieu(hit.so_hieu)
                        if sh_norm and hit.url and sh_norm not in idx_map:
                            idx_map[sh_norm] = hit.url
                    next_arg = f"Page${page_num + 1}"
                    if not batch or not cur_soup.find("a", href=lambda h: h and f"'{next_arg}'" in h):
                        break
                    p_data = src._extract_hidden_form_fields(cur_soup)
                    p_data["ctrl_191017_163$drdDocYear"] = str(year)
                    p_data["ctrl_191017_163$drdRecordPerPage"] = "500"
                    p_data["__EVENTTARGET"] = "ctrl_191017_163$grvDocument"
                    p_data["__EVENTARGUMENT"] = next_arg
                    r_next = client.post(target_url, data=p_data)
                    r_next.raise_for_status()
                    cur_soup = BeautifulSoup(r_next.text, "lxml")
        except Exception as exc:
            logger.warning("[ErrorWorker] Không lập được index năm %s (%s) trên chinhphu: %s", year, doc_type, exc)

        self._year_index_cache[cache_key] = idx_map
        return idx_map

    def _smart_resolve_url(self, item: CatalogItem, primary_source: str) -> Optional[tuple[str, str]]:
        """Tra cứu URL chính xác 100% theo số hiệu chuẩn (có cache theo năm trên vanban.chinhphu.vn — cực nhanh)."""
        import re
        from app.services.legal_graph_service import normalize_so_hieu

        so_hieu = (item.so_hieu or "").strip()
        sh_norm = normalize_so_hieu(so_hieu)
        year = item.nam
        if not year and sh_norm:
            m = re.search(r"/((?:19|20)\d{2})/", sh_norm)
            if m:
                year = int(m.group(1))

        # 1. Tra cứu nhanh qua cache năm của vanban.chinhphu.vn (exact match 100% số hiệu)
        if sh_norm and year:
            year_map = self._build_chinhphu_year_index(item.loai_van_ban or "Nghị định", year)
            if sh_norm in year_map:
                return year_map[sh_norm], "chinhphu"

        # 2. Fallback nhẹ qua chinhphu.search theo số hiệu chính xác (không gọi vbpl.vn 403)
        try:
            src = get_source("chinhphu")
            q = so_hieu or (item.ten or "")[:70]
            if q:
                results = src.search(q, limit=5)
                for r in results:
                    if sh_norm and r.so_hieu and normalize_so_hieu(r.so_hieu) == sh_norm and r.url:
                        return r.url, "chinhphu"
                    if not sh_norm and r.url:
                        return r.url, "chinhphu"
        except Exception:
            pass
        return None

    def _worker_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                task = self._queue.get(timeout=1.0)
            except queue.Empty:
                continue

            if task is None:
                break

            try:
                self._process_task(task)
            except Exception as exc:
                logger.exception(
                    "[ErrorWorker] Lỗi không mong muốn khi xử lý mục #%d: %s",
                    task.catalog_item_id,
                    exc,
                )
            finally:
                with self._lock:
                    self._in_flight.discard(task.catalog_item_id)
                    self._current_item = None
                self._queue.task_done()

    def _process_task(self, task: RecoveryTask) -> None:
        db = SessionLocal()
        try:
            item = db.query(CatalogItem).filter(CatalogItem.id == task.catalog_item_id).first()
            if not item:
                return
            if item.trang_thai == "da_crawl" and item.document_id:
                return

            with self._lock:
                self._current_item = {
                    "catalog_item_id": item.id,
                    "ten": item.ten,
                    "so_hieu": item.so_hieu,
                    "job_id": task.job_id,
                }

            params = task.params or {}
            chosen_source = task.source_name or item.nguon or "chinhphu"
            if item.url and "chinhphu.vn" in item.url:
                chosen_source = "chinhphu"

            last_err = task.initial_error
            for attempt in range(1, self.max_attempts + 1):
                if self._stop_event.is_set():
                    return
                # Backoff nhẹ để không đè rate-limit của luồng crawl chính
                time.sleep(1.5 * attempt)

                try:
                    # Nếu chưa có URL hoặc lỗi trước là không tìm thấy URL -> resolve thông minh
                    if not item.url or "Không tìm thấy URL" in last_err:
                        resolved = self._smart_resolve_url(item, chosen_source)
                        if resolved:
                            item.url, chosen_source = resolved
                            item.nguon = chosen_source
                            db.commit()

                    if not item.url:
                        raise RuntimeError(
                            f"Không tìm thấy URL cho '{item.so_hieu or item.ten[:80]}' trên các nguồn chính thống"
                        )

                    doc = crawl_and_process_catalog_item(
                        db,
                        item,
                        source_name=chosen_source,
                        detail_mode=params.get("detail_mode", "full"),
                        first_n=params.get("first_n"),
                        article_start=params.get("article_start"),
                        article_end=params.get("article_end"),
                        selected_chapters=params.get("selected_chapters"),
                        do_clean=bool(params.get("do_clean", True)),
                        do_label_rule=bool(params.get("do_label_rule", True)),
                        do_label_llm=bool(params.get("do_label_llm", False)),
                        do_index=bool(params.get("do_index", True)),
                        overwrite=True,
                        rps=float(params.get("rate_limit_rps") or 1.0),
                    )
                    item.trang_thai = "da_crawl"
                    item.error_message = None
                    db.commit()

                    # Đồng bộ chỉ mục tìm kiếm cho văn bản vừa khôi phục
                    if params.get("do_index", True):
                        try:
                            search_index.rebuild(db)
                        except Exception:
                            pass

                    with self._lock:
                        self._total_recovered += 1
                    msg = f"✓ Khôi phục thành công '{item.ten[:90]}' (lần thử {attempt}/{self.max_attempts}, {doc.total_articles} Điều, nguồn {chosen_source})"
                    self._record_event("recovered", msg, catalog_item_id=item.id, job_id=task.job_id)
                    self._append_job_log(db, task.job_id, msg, recovered_catalog_id=item.id)
                    return

                except Exception as exc:
                    db.rollback()
                    last_err = str(exc)[:300]
                    # Nạp lại item sau rollback
                    item = db.query(CatalogItem).filter(CatalogItem.id == task.catalog_item_id).first()
                    if not item:
                        return
                    # Nếu nguồn chính lỗi (vd vbpl 403), đổi nguồn cho lần thử tiếp theo
                    if "403" in last_err and chosen_source == "vbpl":
                        chosen_source = "chinhphu"
                        item.url = None

            # Hết số lần thử khôi phục
            item.trang_thai = "not_found" if "Không tìm thấy URL" in last_err else "loi"
            item.error_message = last_err
            db.commit()
            with self._lock:
                self._total_permanent_failed += 1
            msg = f"✗ Không khôi phục được '{item.ten[:90]}' sau {self.max_attempts} lần thử: {last_err}"
            self._record_event("failed", msg, catalog_item_id=item.id, job_id=task.job_id)
            self._append_job_log(db, task.job_id, msg)
        finally:
            db.close()


error_recovery_worker = CrawlErrorRecoveryWorker()
