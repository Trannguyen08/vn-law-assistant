"""Worker Crawl Gia Tăng (Incremental One-Shot Worker) cho Production.

Thiết kế KHÔNG chạy 24/24 (Zero-Idle Production Pattern):
- Chỉ khởi chạy theo lịch (APScheduler Cron / GitHub Actions Cron / Cloud Run Job / Render Cron / crontab)
  hoặc theo yêu cầu (webhook / nút bấm trên Admin UI).
- Mỗi lần chạy chỉ kiểm tra phần chênh lệch (delta):
  1. Các mục trong Catalog ở trạng thái pending/not_found (ưu tiên văn bản mới nhất).
  2. Quét danh sách văn bản mới phát hành từ nguồn chính thống (vbpl / chinhphu), bỏ qua mọi văn bản
     đã tồn tại và không đổi content_hash.
- Xử lý trọn vẹn pipeline (crawl -> clean -> parse -> rule-label -> index) cho phần mới, ghi nhật ký
  vào CrawlJob + AppSetting watermark, rồi thoát sạch (exit code 0 -> 0% CPU / 0MB RAM giữa các đợt).

Chạy độc lập (CLI / Cron / Cloud Run Job):
    python -m app.workers.incremental_crawl_worker --max-docs 15 --source chinhphu
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import logging
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.core.database import SessionLocal, init_db
from app.crawlers.registry import get_source
from app.models.db_models import AppSetting, CatalogItem, CrawlJob, Document
from app.services.pipeline_service import crawl_and_process_catalog_item

logger = logging.getLogger(__name__)

WORKER_LAST_SYNC_KEY = "worker_last_sync_at"
WORKER_LAST_RESULT_KEY = "worker_last_result"
WORKER_CONFIG_KEY = "worker_schedule_config"


def _set_setting(db: Session, key: str, value: str) -> None:
    row = db.query(AppSetting).filter(AppSetting.key == key).first()
    if row:
        row.value = value
    else:
        db.add(AppSetting(key=key, value=value, is_secret=False))
    db.commit()


def _get_setting(db: Session, key: str, default: str = "") -> str:
    row = db.query(AppSetting).filter(AppSetting.key == key).first()
    return (row.value or default) if row else default


def run_incremental_sync(
    db: Session,
    *,
    sources: Optional[List[str]] = None,
    max_docs: int = 15,
    trigger: str = "cron",
    check_remote_latest: bool = True,
) -> Dict[str, Any]:
    """Chạy 1 đợt đồng bộ gia tăng (delta-only) và trả về báo cáo ngắn gọn."""
    source_list = sources or ["chinhphu", "vbpl"]
    started_at = datetime.now(timezone.utc)

    job = CrawlJob(
        ten_job=f"Worker đồng bộ văn bản mới ({trigger})",
        loai_job="incremental_sync",
        tham_so={
            "sources": source_list,
            "max_docs": max_docs,
            "trigger": trigger,
            "mode": "incremental_one_shot",
        },
        trang_thai="running",
        tien_do=5.0,
        started_at=started_at,
        log=f"[{started_at.strftime('%H:%M:%S')}] Bắt đầu Worker đồng bộ gia tăng (trigger={trigger}, max_docs={max_docs})\n",
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    logs: List[str] = [job.log.strip()]
    ok_count = 0
    err_count = 0
    skipped_count = 0
    discovered_new = 0
    failed_items: List[Dict[str, Any]] = []

    def _log(msg: str) -> None:
        ts = datetime.now(timezone.utc).strftime("%H:%M:%S")
        line = f"[{ts}] {msg}"
        logs.append(line)
        logger.info("[IncrementalWorker] %s", msg)

    try:
        # Bước 1: Thu thập ứng viên mới từ Catalog đang pending/not_found (ưu tiên năm mới nhất)
        pending_catalog = (
            db.query(CatalogItem)
            .filter(CatalogItem.trang_thai.in_(["pending", "not_found"]))
            .order_by(CatalogItem.nam.desc().nullslast(), CatalogItem.id.desc())
            .limit(max_docs)
            .all()
        )
        _log(f"Tìm thấy {len(pending_catalog)} mục Catalog chưa có dữ liệu.")

        # Bước 2: Nếu bật check_remote_latest và vẫn còn hạn mức, quét văn bản mới nhất từ nguồn chính thống
        existing_so_hieu = {
            (r[0] or "").strip().lower()
            for r in db.query(Document.so_hieu).filter(Document.so_hieu.isnot(None)).all()
        }
        existing_urls = {
            (r[0] or "").strip().lower()
            for r in db.query(Document.url).filter(Document.url.isnot(None)).all()
        }

        remote_candidates: List[Dict[str, Any]] = []
        if check_remote_latest and len(pending_catalog) < max_docs:
            remaining = max_docs - len(pending_catalog)
            for src_name in source_list:
                if remaining <= 0:
                    break
                try:
                    adapter = get_source(src_name)
                    latest_items = adapter.list_documents(limit=remaining + 5) or []
                    for item in latest_items:
                        url = (getattr(item, "url", None) or (item.get("url") if isinstance(item, dict) else "") or "").strip()
                        sh = (getattr(item, "so_hieu", None) or (item.get("so_hieu") if isinstance(item, dict) else "") or "").strip()
                        ten = (getattr(item, "ten", None) or (item.get("ten") if isinstance(item, dict) else "") or "").strip()
                        if (url and url.lower() in existing_urls) or (sh and sh.lower() in existing_so_hieu):
                            skipped_count += 1
                            continue
                        if url:
                            remote_candidates.append({"url": url, "so_hieu": sh, "ten": ten or sh or url, "source": src_name})
                            existing_urls.add(url.lower())
                            if sh:
                                existing_so_hieu.add(sh.lower())
                            discovered_new += 1
                            remaining -= 1
                            if remaining <= 0:
                                break
                    _log(f"Nguồn {src_name}: phát hiện {discovered_new} văn bản mới chưa có trong CSDL.")
                except Exception as exc:
                    _log(f"Nguồn {src_name}: bỏ qua do lỗi kết nối ({exc}).")

        total_tasks = len(pending_catalog) + len(remote_candidates)
        job.tong_so = total_tasks
        job.tien_do = 20.0
        db.commit()

        if total_tasks == 0:
            _log("Hệ thống đã cập nhật mới nhất — không có văn bản mới nào cần crawl thêm.")
            job.trang_thai = "done"
            job.tien_do = 100.0
            job.finished_at = datetime.now(timezone.utc)
            job.log = "\n".join(logs)
            db.commit()
        else:
            processed = 0
            # Xử lý pending catalog items
            for item in pending_catalog:
                processed += 1
                try:
                    doc = crawl_and_process_catalog_item(
                        db,
                        item,
                        source_name=item.nguon or source_list[0],
                        do_clean=True,
                        do_label_rule=True,
                        do_label_llm=False,
                        overwrite=False,
                    )
                    if doc:
                        ok_count += 1
                        _log(f"Đã đồng bộ: {item.so_hieu or item.ten}")
                    else:
                        skipped_count += 1
                        _log(f"Bỏ qua / chưa tìm thấy: {item.ten}")
                except Exception as exc:
                    err_count += 1
                    failed_items.append({"name": item.ten, "error": str(exc)})
                    _log(f"Lỗi xử lý {item.ten}: {exc}")

                job.tien_do = round(20.0 + (processed / total_tasks) * 75.0, 1)
                job.so_van_ban_ok = ok_count
                job.so_van_ban_loi = err_count
                db.commit()

            # Xử lý remote_candidates mới phát hiện (thêm vào CatalogItem để đồng bộ chuẩn)
            for cand in remote_candidates:
                processed += 1
                try:
                    new_item = CatalogItem(
                        ten=cand.get("ten") or "Văn bản mới",
                        so_hieu=cand.get("so_hieu") or None,
                        nguon=cand["source"],
                        url=cand["url"],
                        trang_thai="pending",
                    )
                    db.add(new_item)
                    db.commit()
                    db.refresh(new_item)
                    doc = crawl_and_process_catalog_item(
                        db,
                        new_item,
                        source_name=cand["source"],
                        do_clean=True,
                        do_label_rule=True,
                        do_label_llm=False,
                        overwrite=False,
                    )
                    if doc:
                        ok_count += 1
                        _log(f"Đã thêm văn bản mới: {doc.so_hieu or doc.ten}")
                    else:
                        skipped_count += 1
                except Exception as exc:
                    err_count += 1
                    failed_items.append({"name": cand.get("ten") or cand.get("url"), "error": str(exc)})
                    _log(f"Lỗi crawl mới {cand.get('url')}: {exc}")

                job.tien_do = round(20.0 + (processed / total_tasks) * 75.0, 1)
                job.so_van_ban_ok = ok_count
                job.so_van_ban_loi = err_count
                db.commit()

            job.trang_thai = "done"
            job.tien_do = 100.0
            job.failed_items = failed_items
            job.finished_at = datetime.now(timezone.utc)
            job.log = "\n".join(logs)
            db.commit()

    except Exception as exc:
        _log(f"Lỗi nghiêm trọng trong worker: {exc}")
        job.trang_thai = "failed"
        job.finished_at = datetime.now(timezone.utc)
        job.log = "\n".join(logs)
        db.commit()

    finished_at = datetime.now(timezone.utc)
    duration_sec = round((finished_at - started_at).total_seconds(), 2)
    summary = {
        "job_id": job.id,
        "status": job.trang_thai,
        "trigger": trigger,
        "ok": ok_count,
        "error": err_count,
        "skipped": skipped_count,
        "discovered_new": discovered_new,
        "duration_sec": duration_sec,
        "finished_at": finished_at.isoformat(),
    }
    _set_setting(db, WORKER_LAST_SYNC_KEY, finished_at.isoformat())
    _set_setting(db, WORKER_LAST_RESULT_KEY, json.dumps(summary, ensure_ascii=False))
    if ok_count > 0:
        try:
            from app.api.public_updates import invalidate_public_updates_cache
            from app.services.rag_service import invalidate_answer_cache

            invalidate_public_updates_cache()
            invalidate_answer_cache()
        except Exception:
            pass
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="LegalVN Incremental One-Shot Crawl Worker")
    parser.add_argument("--max-docs", type=int, default=15, help="Số văn bản tối đa mỗi đợt đồng bộ")
    parser.add_argument("--source", type=str, default="chinhphu,vbpl", help="Danh sách nguồn (ngăn cách bởi dấu phẩy)")
    parser.add_argument("--trigger", type=str, default="cli_cron", help="Nhãn nguồn kích hoạt (cli_cron/github_actions/cloud_run)")
    parser.add_argument("--no-remote", action="store_true", help="Chỉ xử lý Catalog pending, không quét danh sách mới từ web")
    args = parser.parse_args()

    init_db()
    db = SessionLocal()
    try:
        sources = [s.strip() for s in args.source.split(",") if s.strip()]
        res = run_incremental_sync(
            db,
            sources=sources,
            max_docs=args.max_docs,
            trigger=args.trigger,
            check_remote_latest=not args.no_remote,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
    finally:
        db.close()


if __name__ == "__main__":
    main()
