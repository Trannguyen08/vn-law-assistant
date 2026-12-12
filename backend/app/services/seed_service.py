"""Service nạp và đồng bộ danh mục luật từ config/seed_laws.yaml vào SQLite."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Dict

import yaml
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.db_models import CatalogItem

logger = logging.getLogger(__name__)


def load_seed_catalog(db: Session, force: bool = False) -> Dict[str, int]:
    """
    Đọc config/seed_laws.yaml và đồng bộ vào bảng catalog_items:
    - Tự động loại bỏ các mục cũ bị lỗi / dùng URL cũ không còn hợp lệ (vbpq-toanvan.aspx) chưa crawl thành công.
    - Cập nhật URL/metadata mới nhất nếu mục đã tồn tại theo URL hoặc tên.
    - Thêm mới toàn bộ các luật chuẩn từ seed_laws.yaml.
    """
    seed_file: Path = settings.config_path / "seed_laws.yaml"
    if not seed_file.exists():
        logger.warning("Không tìm thấy file seed: %s", seed_file)
        return {"loaded": 0, "updated": 0, "removed": 0, "total": 0}

    data = yaml.safe_load(seed_file.read_text(encoding="utf-8")) or {}
    laws = data.get("laws", [])
    valid_urls = {(item.get("url") or "").strip() for item in laws if item.get("url")}

    # 1. Dọn dẹp các mục cũ bị lỗi hoặc dùng link cũ không có trong seed chuẩn
    removed = 0
    if force or valid_urls:
        existing_all = db.query(CatalogItem).all()
        for row in existing_all:
            # Không xóa các văn bản dưới luật (Nghị định/Thông tư/Nghị quyết) từ seed_sublaws hoặc Auto-Discovery
            if row.loai_van_ban in ("Nghị định", "Thông tư", "Nghị quyết"):
                continue
            is_legacy_broken = (
                (row.url and "vbpq-toanvan.aspx" in row.url)
                or (not row.url and row.trang_thai in ("chua_crawl", "loi", "not_found"))
                or (row.trang_thai in ("loi", "not_found") and row.url not in valid_urls)
            )
            if is_legacy_broken and row.document_id is None:
                db.delete(row)
                removed += 1
        if removed:
            db.flush()

    existing_by_url = {
        row.url: row for row in db.query(CatalogItem).all() if row.url
    }
    existing_by_name = {
        row.ten.strip().lower(): row for row in db.query(CatalogItem).all()
    }

    loaded = 0
    updated = 0

    for item in laws:
        ten = (item.get("ten") or "").strip()
        url = (item.get("url") or "").strip() or None
        if not ten:
            continue

        found = (existing_by_url.get(url) if url else None) or existing_by_name.get(ten.lower())
        if found:
            changed = False
            if url and found.url != url:
                found.url = url
                changed = True
            if item.get("so_hieu") and found.so_hieu != item.get("so_hieu"):
                found.so_hieu = item.get("so_hieu")
                changed = True
            if item.get("linh_vuc") and found.linh_vuc != item.get("linh_vuc"):
                found.linh_vuc = item.get("linh_vuc")
                changed = True
            if item.get("nam") and found.nam != item.get("nam"):
                found.nam = item.get("nam")
                changed = True
            if found.trang_thai in ("loi", "not_found") and url:
                found.trang_thai = "chua_crawl"
                found.error_message = None
                changed = True
            if changed:
                updated += 1
            continue

        new_row = CatalogItem(
            ten=ten,
            so_hieu=item.get("so_hieu"),
            nam=item.get("nam"),
            loai_van_ban=item.get("loai_van_ban") or "Luật",
            linh_vuc=item.get("linh_vuc"),
            tu_khoa=item.get("tu_khoa") or ten,
            nguon=item.get("nguon") or "vbpl",
            url=url,
            trang_thai="chua_crawl",
        )
        db.add(new_row)
        if url:
            existing_by_url[url] = new_row
        existing_by_name[ten.lower()] = new_row
        loaded += 1

    db.commit()
    total = db.query(CatalogItem).count()
    logger.info(
        "Đồng bộ seed catalog: +%d mới, %d cập nhật, -%d mục cũ lỗi, tổng %d.",
        loaded,
        updated,
        removed,
        total,
    )
    return {"loaded": loaded, "updated": updated, "removed": removed, "total": total}
