"""Kiểm thử Unit + Integration + API cho toàn bộ 5 tính năng đột phá (/api/tools/* & Time Machine)."""

from __future__ import annotations

import io
import os
import sys
from pathlib import Path

import pytest
from docx import Document as DocxDocument
from fastapi.testclient import TestClient

os.environ["APP_ENV"] = "test"

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import SessionLocal, init_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models.db_models import Document, LegalNode  # noqa: E402
from app.retrieval.pipeline import _is_not_yet_effective_at, _parse_iso_date  # noqa: E402
from app.services.contract_scanner_service import scan_contract_text  # noqa: E402
from app.services.legal_calculator_service import (  # noqa: E402
    calculate_bhxh_once,
    calculate_illegal_dismissal,
    calculate_inheritance,
    calculate_pit_gross_net,
)
from app.services.legal_diff_service import (  # noqa: E402
    _extract_numeric_changes,
    _word_diff_segments,
    compute_legal_diff,
)
from app.services.legal_form_service import (  # noqa: E402
    generate_legal_form_docx,
    list_form_templates,
    suggest_template_for_question,
)

client = TestClient(app)


# ==================== 1. UNIT TESTS: LEGAL DIFF ====================


def test_word_diff_and_numeric_changes():
    left, right = _word_diff_segments(
        "Phạt tiền từ 800.000 đồng đến 1.000.000 đồng đối với xe máy.",
        "Phạt tiền từ 4.000.000 đồng đến 6.000.000 đồng đối với xe máy.",
    )
    assert any(s["type"] == "delete" and "800.000" in s["text"] for s in left)
    assert any(s["type"] == "insert" and "4.000.000" in s["text"] for s in right)

    nums = _extract_numeric_changes("Phạt 800.000 đồng trong 30 ngày", "Phạt 4.000.000 đồng trong 45 ngày")
    assert len(nums) >= 2
    assert nums[0]["old"] == "800.000 đồng"
    assert nums[0]["new"] == "4.000.000 đồng"


def test_compute_legal_diff_integration():
    init_db()
    db = SessionLocal()
    try:
        # Tạo 2 văn bản test tách biệt rồi dọn sạch ở finally
        d1 = Document(
            so_hieu="TEST-OLD/2019/NĐ-CP",
            ten="Nghị định Test Cũ",
            loai_van_ban="Nghị định",
            nguon="test",
            url="https://test.local/diff-old-1",
            total_articles=2,
        )
        d2 = Document(
            so_hieu="TEST-NEW/2024/NĐ-CP",
            ten="Nghị định Test Mới",
            loai_van_ban="Nghị định",
            nguon="test",
            url="https://test.local/diff-new-1",
            total_articles=2,
        )
        db.add_all([d1, d2])
        db.commit()
        db.refresh(d1)
        db.refresh(d2)

        db.add_all(
            [
                LegalNode(document_id=d1.id, level="dieu", so_thu_tu="1", tieu_de="Phạm vi", noi_dung="Áp dụng toàn quốc.", thu_tu=1),
                LegalNode(document_id=d1.id, level="dieu", so_thu_tu="2", tieu_de="Mức phạt", noi_dung="Phạt tiền 1.000.000 đồng.", thu_tu=2),
                LegalNode(document_id=d2.id, level="dieu", so_thu_tu="1", tieu_de="Phạm vi", noi_dung="Áp dụng toàn quốc.", thu_tu=1),
                LegalNode(document_id=d2.id, level="dieu", so_thu_tu="2", tieu_de="Mức phạt", noi_dung="Phạt tiền 5.000.000 đồng.", thu_tu=2),
                LegalNode(document_id=d2.id, level="dieu", so_thu_tu="3", tieu_de="Trừ điểm", noi_dung="Trừ 4 điểm GPLX.", thu_tu=3),
            ]
        )
        db.commit()

        diff = compute_legal_diff(db, d1.id, d2.id, only_changed=False)
        assert diff["summary"]["unchanged"] == 1
        assert diff["summary"]["modified"] == 1
        assert diff["summary"]["added"] == 1
        assert diff["summary"]["removed"] == 0

        # Kiểm tra API POST /api/tools/diff
        r_api = client.post("/api/tools/diff", json={"old_doc_id": d1.id, "new_doc_id": d2.id, "only_changed": True})
        assert r_api.status_code == 200
        body = r_api.json()
        assert len(body["items"]) == 2  # Chỉ Điều 2 (modified) & Điều 3 (added)
        assert client.post("/api/tools/diff", json={"old_doc_id": d1.id, "new_doc_id": d1.id}).status_code == 400

        # Kiểm tra API POST /api/tools/diff/upload (user tự dán / tải 2 văn bản)
        r_up = client.post(
            "/api/tools/diff/upload",
            data={
                "old_text": "Điều 1. Giá thuê nhà là 5.000.000 đồng/tháng.\nĐiều 2. Thời hạn thuê là 12 tháng.",
                "new_text": "Điều 1. Giá thuê nhà là 7.000.000 đồng/tháng.\nĐiều 2. Thời hạn thuê là 12 tháng.",
                "only_changed": "true",
            },
        )
        assert r_up.status_code == 200
        up_body = r_up.json()
        assert up_body["summary"]["modified"] == 1
        assert len(up_body["items"]) == 1
    finally:
        for u in ("https://test.local/diff-old-1", "https://test.local/diff-new-1"):
            row = db.query(Document).filter(Document.url == u).first()
            if row:
                db.delete(row)
        db.commit()
        db.close()


# ==================== 2. UNIT + API TESTS: AUTO LEGAL FORM .DOCX ====================


def test_legal_form_templates_and_docx_nd30():
    tpls = list_form_templates()
    assert len(tpls) == 5
    assert suggest_template_for_question("Bị công ty đuổi việc không báo trước") == "khieu_nai_duoi_viec"
    assert suggest_template_for_question("Ly hôn quyền nuôi con dưới 36 tháng") == "don_ly_hon"

    raw_bytes, fname = generate_legal_form_docx(
        "khieu_nai_duoi_viec",
        sender_name="Nguyễn Văn Minh",
        sender_id_number="079095001122",
        sender_address="Quận 1, TP.HCM",
        incident_summary="Công ty chấm dứt HĐLĐ không báo trước.",
        verified_citations=["Điều 41, Bộ luật Lao động 2019 (45/2019/QH14)"],
    )
    assert fname.endswith(".docx")
    assert raw_bytes.startswith(b"PK")  # Valid ZIP/DOCX container

    parsed = DocxDocument(io.BytesIO(raw_bytes))
    full_txt = "\n".join(p.text for p in parsed.paragraphs)
    assert "CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM" in full_txt
    assert "Độc lập - Tự do - Hạnh phúc" in full_txt
    assert "Nguyễn Văn Minh" in full_txt
    assert "Điều 41, Bộ luật Lao động 2019" in full_txt
    # Kiểm chứng có nội dung quy định chi tiết chứ không chỉ tên điều khoản
    assert "45 ngày" in full_txt and "02 tháng tiền lương" in full_txt

    # Kiểm chứng lọc bỏ trích dẫn lạc lĩnh vực (vd. 'người giúp việc gia đình' không được lọt vào đơn thuê nhà)
    rent_bytes, _ = generate_legal_form_docx(
        "tranh_chap_thue_nha",
        sender_name="Nguyễn Văn A",
        verified_citations=[
            {"citation": "Điều 172, Khoản 4 — Luật Nhà ở số 27/2023/QH15", "content": "Bên đơn phương chấm dứt hợp đồng thuê nhà phải báo trước ít nhất 30 ngày."},
            {"citation": "Điều 12 — Nghị định 27/2014/NĐ-CP về lao động là người giúp việc gia đình", "content": "Nội dung giúp việc gia đình"},
        ],
    )
    rent_txt = "\n".join(p.text for p in DocxDocument(io.BytesIO(rent_bytes)).paragraphs)
    assert "báo trước ít nhất 30 ngày" in rent_txt
    assert "người giúp việc gia đình" not in rent_txt

    # API test
    r_tpl = client.get("/api/tools/forms/templates")
    assert r_tpl.status_code == 200
    assert len(r_tpl.json()["templates"]) == 5

    r_gen = client.post(
        "/api/tools/forms/generate",
        json={"template_id": "don_ly_hon", "sender_name": "Trần Thị B", "incident_summary": "Xin ly hôn thuận tình"},
    )
    assert r_gen.status_code == 200
    assert r_gen.content.startswith(b"PK")
    assert client.post("/api/tools/forms/generate", json={"template_id": "khong_ton_tai", "sender_name": "A"}).status_code == 400


# ==================== 3. UNIT + API TESTS: CONTRACT RISK SCANNER ====================


def test_contract_risk_scanner_redline_and_pii():
    init_db()
    db = SessionLocal()
    try:
        bad_contract = (
            "HỢP ĐỒNG LAO ĐỘNG\n"
            "Ông Nguyễn Văn A, CCCD 001098012345, SĐT 0912345678.\n"
            "Điều 1. Thời gian thử việc là 90 ngày, lương thử việc là 70% lương chính thức.\n"
            "Điều 2. Công ty giữ bản chính bằng tốt nghiệp đại học của nhân viên.\n"
            "Điều 3. Công ty có quyền chấm dứt hợp đồng bất cứ lúc nào không cần báo trước.\n"
            "Điều 4. Thời giờ làm việc 8 giờ/ngày từ thứ Hai đến thứ Sáu."
        )
        res = scan_contract_text(db, bad_contract)
        assert res["contract_type"] == "lao_dong"
        assert res["danger_count"] >= 3
        assert res["safety_score"] < 55
        assert len(res["pii_redacted_types"]) >= 1
        assert "001098012345" not in " ".join(c["text"] for c in res["clauses"])
        assert any(c["status"] == "safe" for c in res["clauses"])

        # API test
        r_api = client.post("/api/tools/contract-scan", json={"text": bad_contract, "contract_type": "auto"})
        assert r_api.status_code == 200
        assert r_api.json()["danger_count"] >= 3
    finally:
        db.close()


# ==================== 4. UNIT TESTS: LEGAL TIME MACHINE ====================


def test_time_machine_date_filtering():
    assert _parse_iso_date("01/01/2025") == "2025-01-01"
    assert _parse_iso_date("2024-10-15") == "2024-10-15"

    nd168 = {"so_hieu": "168/2024/NĐ-CP", "ngay_hieu_luc": "01/01/2025"}
    nd100 = {"so_hieu": "100/2019/NĐ-CP", "ngay_hieu_luc": "01/01/2020"}

    # Ngày sự việc 15/10/2024 -> NĐ 168 CHƯA có hiệu lực (bị lọc bỏ), NĐ 100 ĐANG có hiệu lực
    assert _is_not_yet_effective_at(nd168, "2024-10-15") is True
    assert _is_not_yet_effective_at(nd100, "2024-10-15") is False
    # Ngày sự việc 15/02/2025 -> NĐ 168 ĐÃ có hiệu lực
    assert _is_not_yet_effective_at(nd168, "2025-02-15") is False


# ==================== 5. UNIT + API TESTS: 4 INTERACTIVE LEGAL CALCULATORS ====================


def test_all_four_legal_calculators():
    init_db()
    db = SessionLocal()
    try:
        # 1. Severance
        sev = calculate_illegal_dismissal(
            db, monthly_salary=26_000_000, months_unworked=1, notice_days_violated=45, return_to_work=False
        )
        # 26tr (1 tháng) + 52tr (2 tháng) + 45tr (45 ngày * 1tr/ngày) + 52tr (không quay lại) = 175tr
        assert sev["total_amount"] == 175_000_000

        # 2. PIT Gross -> Net
        pit = calculate_pit_gross_net(db, gross_salary=30_000_000, dependents=1)
        assert pit["pit_amount"] > 0
        assert pit["total_amount"] < 30_000_000

        # 3. BHXH 1 lần
        bhxh = calculate_bhxh_once(db, avg_salary=10_000_000, years_before_2014=2, years_from_2014=5)
        # 1.5*10*2 + 2.0*10*5 = 30tr + 100tr = 130tr
        assert bhxh["total_amount"] == 130_000_000

        # 4. Chia thừa kế
        inh = calculate_inheritance(
            db, total_estate=4_000_000_000, spouse_alive=True, parents_alive=1, children_count=2, is_common_property=True
        )
        # 50% tài sản chung = 2 tỷ -> chia đều cho 4 người (1 vợ + 1 cha/mẹ + 2 con) = 500tr/suất
        assert inh["heirs_count"] == 4
        assert inh["total_amount"] == 500_000_000

        # API checks
        assert client.post("/api/tools/calculate/severance", json={"monthly_salary": 15000000}).status_code == 200
        assert client.post("/api/tools/calculate/pit", json={"gross_salary": 30000000, "dependents": 1}).status_code == 200
        assert client.post("/api/tools/calculate/bhxh_once", json={"avg_salary": 12000000, "years_from_2014": 6}).status_code == 200
        assert client.post("/api/tools/calculate/inheritance", json={"total_estate": 4000000000}).status_code == 200
        # Boundary validation
        assert client.post("/api/tools/calculate/pit", json={"gross_salary": -100}).status_code == 422
    finally:
        db.close()
