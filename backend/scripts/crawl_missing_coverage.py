"""Script rà soát & crawl bổ sung để phủ đầy dữ liệu:
1. Đồng bộ Dự thảo VBQPPL mới nhất từ chinhphu.vn/du-thao-vbqppl + kiểm tra dự thảo đã thông qua.
2. Crawl bổ sung Thông tư từ vanban.chinhphu.vn.
3. Crawl nốt các Luật / Nghị định đang ở trạng thái chua_crawl hoặc loi trong catalog_items.
4. Đồng bộ tăng dần FAISS + BM25 index và in báo cáo độ phủ cuối cùng.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import List

ROOT_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT_DIR / "backend"))

from app.core.database import SessionLocal  # noqa: E402
from app.crawlers.sources.chinhphu import ChinhPhuSource  # noqa: E402
from app.models.db_models import CatalogItem, Document  # noqa: E402
from app.services.draft_lifecycle_service import (  # noqa: E402
    get_coverage_summary,
    sync_drafts_from_portal,
)
from app.services.pipeline_service import crawl_and_process_catalog_item  # noqa: E402


def main() -> None:
    db = SessionLocal()
    newly_indexed_ids: List[int] = []
    try:
        print("=== 1. ĐỒNG BỘ DỰ THẢO VBQPPL (chinhphu.vn/du-thao-vbqppl) ===")
        draft_res = sync_drafts_from_portal(db, limit=15, max_pages=2, rps=2.0, do_sync_index=False)
        newly_indexed_ids.extend(draft_res.get("doc_ids") or [])
        print("Draft sync:", draft_res)

        print("\n=== 2. CRAWL BỔ SUNG THÔNG TƯ (congbao/vanban.chinhphu.vn) ===")
        cp = ChinhPhuSource(rps=2.0)
        tt_items = cp.discover_by_type(doc_type="Thông tư", limit=40)
        print(f"Tìm thấy {len(tt_items)} Thông tư mới từ vanban.chinhphu.vn")
        tt_ok = 0
        tt_err = 0
        for idx, sr in enumerate(tt_items, start=1):
            if db.query(Document).filter(Document.url == sr.url).first():
                continue
            try:
                cat = db.query(CatalogItem).filter(CatalogItem.url == sr.url).first()
                if not cat:
                    yr = int(sr.snippet) if (sr.snippet and sr.snippet.isdigit()) else None
                    cat = CatalogItem(
                        ten=sr.title[:500],
                        so_hieu=(sr.so_hieu or "")[:100],
                        loai_van_ban="Thông tư",
                        nam=yr,
                        linh_vuc="Khác",
                        tu_khoa=sr.title[:200],
                        nguon="chinhphu",
                        url=sr.url,
                        trang_thai="chua_crawl",
                    )
                    db.add(cat)
                    db.commit()
                    db.refresh(cat)
                doc = crawl_and_process_catalog_item(
                    db,
                    cat,
                    source_name="chinhphu",
                    overwrite=False,
                    do_clean=True,
                    do_label_rule=True,
                    do_label_llm=False,
                    rps=2.0,
                )
                if doc:
                    doc.loai_van_ban = "Thông tư"
                    db.commit()
                    newly_indexed_ids.append(doc.id)
                    tt_ok += 1
                    if tt_ok % 5 == 0:
                        print(f"  Thông tư OK: {tt_ok}/{len(tt_items)}")
            except Exception as exc:
                db.rollback()
                tt_err += 1
                print(f"  [TT ERR] {sr.so_hieu}: {exc}")
        print(f"Hoàn tất Thông tư: OK={tt_ok}, ERR={tt_err}")

        print("\n=== 3. CRAWL NỐT CÁC LUẬT / NGHỊ ĐỊNH CHƯA CRAWL TRONG CATALOG ===")
        pending = (
            db.query(CatalogItem)
            .filter(CatalogItem.trang_thai.in_(["chua_crawl", "loi"]))
            .limit(35)
            .all()
        )
        print(f"Có {len(pending)} mục chưa crawl / lỗi trong catalog")
        p_ok = 0
        p_err = 0
        for cat in pending:
            src_name = "chinhphu" if (cat.url and "chinhphu.vn" in cat.url) else (cat.nguon or "vbpl")
            try:
                doc = crawl_and_process_catalog_item(
                    db,
                    cat,
                    source_name=src_name,
                    overwrite=False,
                    do_clean=True,
                    do_label_rule=True,
                    do_label_llm=False,
                    rps=2.0,
                )
                if doc:
                    newly_indexed_ids.append(doc.id)
                    p_ok += 1
            except Exception as exc:
                db.rollback()
                p_err += 1
                print(f"  [PENDING ERR] {cat.so_hieu or cat.ten[:40]}: {exc}")
        print(f"Hoàn tất pending catalog: OK={p_ok}, ERR={p_err}")

        if newly_indexed_ids:
            print(f"\n=== 4. ĐỒNG BỘ TĂNG DẦN FAISS + BM25 CHO {len(newly_indexed_ids)} VĂN BẢN MỚI ===")
            from app.retrieval.pipeline import get_semantic_pipeline
            from app.services.rag_service import invalidate_doc_status_cache

            invalidate_doc_status_cache()
            sync_res = get_semantic_pipeline().sync_documents(db, list(dict.fromkeys(newly_indexed_ids)))
            print("Index sync result:", sync_res)

        print("\n=== 5. BÁO CÁO ĐỘ PHỦ DỮ LIỆU SAU KHI CRAWL ===")
        cov = get_coverage_summary(db)
        print("Tổng documents:", cov["total_documents"], "| Tổng catalog:", cov["total_catalog"], "| Tổng chunks:", cov["total_chunks"])
        print("Theo loại văn bản (documents):", cov["documents_by_type"])
        print("Tiến độ catalog theo loại:", cov["catalog_by_type_status"])
    finally:
        db.close()


if __name__ == "__main__":
    main()
