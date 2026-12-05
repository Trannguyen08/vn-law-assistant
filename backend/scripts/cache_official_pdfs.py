"""Script tải & cache hàng loạt file PDF/DOCX chính gốc cho văn bản trong DB (ưu tiên Bộ luật, Luật, Nghị định trọng yếu)."""

from __future__ import annotations

import argparse
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import List

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.core.database import SessionLocal
from app.models.db_models import Document
from app.services.official_pdf_service import resolve_and_cache_official_pdf

PRIORITY_SO_HIEU = {
    "100/2015/QH13", "45/2019/QH14", "91/2015/QH13", "59/2020/QH14", "31/2024/QH15",
    "27/2023/QH15", "52/2014/QH13", "36/2024/QH15", "41/2024/QH15", "108/2025/QH15",
    "109/2025/QH15", "26/2023/QH15", "68/2020/QH14", "78/2015/QH13", "116/2025/QH15",
    "168/2024/NĐ-CP", "125/2020/NĐ-CP", "158/2025/NĐ-CP", "68/2026/NĐ-CP", "70/2024/NĐ-CP",
    "13/2023/NĐ-CP", "144/2021/NĐ-CP", "145/2020/NĐ-CP", "123/2020/NĐ-CP", "168/2025/NĐ-CP",
    "15/2020/NĐ-CP", "146/2018/NĐ-CP", "55/2024/NĐ-CP", "102/2024/NĐ-CP", "95/2024/NĐ-CP",
}


def _cache_one(doc_id: int) -> tuple[int, str, str, int]:
    db = SessionLocal()
    try:
        doc = db.query(Document).filter(Document.id == doc_id).first()
        if not doc:
            return doc_id, "missing", "", 0
        meta = resolve_and_cache_official_pdf(db, doc)
        if meta and meta.get("found"):
            return doc_id, str(doc.so_hieu or ""), str(meta.get("source") or ""), int(meta.get("total_pages") or 0)
        return doc_id, str(doc.so_hieu or ""), "failed", 0
    finally:
        db.close()


def main(mode: str = "priority", workers: int = 4) -> None:
    t0 = time.perf_counter()
    db = SessionLocal()
    if mode == "all":
        doc_ids = [r[0] for r in db.query(Document.id).order_by(Document.id.asc()).all()]
    else:
        rows = db.query(Document.id, Document.so_hieu, Document.loai_van_ban, Document.tinh_trang_hieu_luc).all()
        doc_ids: List[int] = []
        for did, sh, loai, status in rows:
            if (status or "").lower() == "hết hiệu lực":
                continue
            if loai in ("Bộ luật", "Hiến pháp") or (sh and sh.strip() in PRIORITY_SO_HIEU):
                doc_ids.append(did)
    db.close()

    print(f"Caching official PDFs for {len(doc_ids)} documents (mode={mode}, workers={workers})...")
    ok = 0
    by_source = {}
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(_cache_one, did) for did in doc_ids]
        for idx, fut in enumerate(as_completed(futs), start=1):
            did, sh, src, pages = fut.result()
            if src != "failed":
                ok += 1
            by_source[src] = by_source.get(src, 0) + 1
            if idx % 10 == 0 or idx == len(doc_ids):
                print(f"  Progress {idx}/{len(doc_ids)} | ok={ok} | sources={by_source}")

    print(f"DONE in {time.perf_counter()-t0:.1f}s | ok={ok}/{len(doc_ids)} | sources={by_source}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--mode", choices=["priority", "all"], default="priority")
    p.add_argument("--workers", type=int, default=4)
    args = p.parse_args()
    main(mode=args.mode, workers=args.workers)
