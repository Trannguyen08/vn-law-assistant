"""Unit tests cho 5 định dạng Exporter (JSON, CSV, XLSX, DOCX, PDF) + JSONL."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.exporters.exporter import run_export


SAMPLE_DOC = {
    "id": 1,
    "so_hieu": "45/2019/QH14",
    "ten": "Bộ luật Lao động 2019",
    "loai_van_ban": "Bộ luật",
    "co_quan_ban_hanh": "Quốc hội",
    "ngay_ban_hanh": "20/11/2019",
    "ngay_hieu_luc": "01/01/2021",
    "nam": 2019,
    "tinh_trang_hieu_luc": "Còn hiệu lực",
    "linh_vuc": "Lao động",
    "nguon": "vbpl",
    "url": "https://vbpl.vn/TW/Pages/vbpq-toanvan.aspx?ItemID=139252",
    "quality_score": 96.0,
    "total_articles": 2,
    "clean_text": "Điều 1. Phạm vi điều chỉnh\nQuy định tiêu chuẩn lao động.",
    "nodes": [
        {"id": 1, "level": "chuong", "so_thu_tu": "I", "tieu_de": "NHỮNG QUY ĐỊNH CHUNG", "noi_dung": "", "article_number": None},
        {
            "id": 2,
            "level": "dieu",
            "so_thu_tu": "1",
            "tieu_de": "Phạm vi điều chỉnh",
            "noi_dung": "Bộ luật Lao động quy định tiêu chuẩn lao động; quyền, nghĩa vụ, trách nhiệm của người lao động.",
            "article_number": 1,
        },
        {
            "id": 3,
            "level": "dieu",
            "so_thu_tu": "2",
            "tieu_de": "Đối tượng áp dụng",
            "noi_dung": "1. Người lao động Việt Nam.\n2. Người sử dụng lao động.",
            "article_number": 2,
        },
    ],
    "labels": [
        {"id": 1, "node_id": None, "category": "linh_vuc", "value": "Lao động", "source": "rule", "confidence": 0.95},
        {"id": 2, "node_id": 2, "category": "loai_dieu_khoan", "value": "Phạm vi & Đối tượng áp dụng", "source": "rule", "confidence": 0.85},
    ],
}


def test_export_all_formats(tmp_path: Path):
    for fmt in ("json", "jsonl", "csv", "xlsx", "docx", "pdf"):
        out_file = run_export([SAMPLE_DOC], fmt=fmt, prefix="test_ld", out_dir=tmp_path)
        assert out_file.exists(), f"File {fmt} không được tạo"
        assert out_file.stat().st_size > 100, f"File {fmt} quá nhỏ"

        if fmt == "json":
            data = json.loads(out_file.read_text(encoding="utf-8"))
            assert data["total_documents"] == 1
            assert data["documents"][0]["ten"] == "Bộ luật Lao động 2019"
        elif fmt == "csv":
            txt = out_file.read_text(encoding="utf-8-sig")
            assert "Bộ luật Lao động 2019" in txt
            assert "Phạm vi điều chỉnh" in txt
        elif fmt == "pdf":
            raw_bytes = out_file.read_bytes()
            assert raw_bytes.startswith(b"%PDF")


def test_export_with_article_range(tmp_path: Path):
    out_file = run_export(
        [SAMPLE_DOC], fmt="json", prefix="test_range", article_start=2, article_end=2, out_dir=tmp_path
    )
    data = json.loads(out_file.read_text(encoding="utf-8"))
    dieu_nodes = [n for n in data["documents"][0]["nodes"] if n["level"] == "dieu"]
    assert len(dieu_nodes) == 1
    assert dieu_nodes[0]["article_number"] == 2
