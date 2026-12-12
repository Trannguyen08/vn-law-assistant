"""Unit tests toàn diện cho Plan 2: Citation Verifier, Legal Calculators (5 công cụ + trường hợp biên) và Clarifier."""

import pytest

from app.retrieval.citation_verifier import verify_citations
from app.retrieval.clarifier import detect_clarifying_questions
from app.retrieval.legal_calculators import (
    calculate_civil_court_fee,
    calculate_job_loss_allowance,
    calculate_loan_interest,
    calculate_personal_income_tax,
    calculate_severance_pay,
    detect_and_calculate,
)


# ==================== 1. CITATION VERIFIER TESTS ====================

def test_citation_verifier_all_grounded():
    citations = [
        {
            "dieu_so": "25",
            "so_hieu": "45/2019/QH14",
            "citation": "Điều 25 — Bộ luật Lao động 2019",
            "snippet": "Điều 25. Thời gian thử việc không quá 180 ngày, 60 ngày, 30 ngày, 6 ngày làm việc.",
        },
        {
            "dieu_so": "26",
            "so_hieu": "45/2019/QH14",
            "citation": "Điều 26 — Bộ luật Lao động 2019",
            "snippet": "Tiền lương thử việc ít nhất phải bằng 85% mức lương của công việc đó.",
        },
    ]
    answer = (
        "### Tóm tắt nhanh\n"
        "Thời gian thử việc tối đa là **60 ngày** và lương thử việc tối thiểu bằng **85%** "
        "(*Điều 25, Điều 26, Bộ luật Lao động số 45/2019/QH14*)."
    )
    res = verify_citations(answer, citations)
    assert res["status"] == "verified"
    assert res["grounding_score"] == 1.0
    assert "Điều 25" in res["verified_articles"]
    assert "Điều 26" in res["verified_articles"]
    assert res["unverified_articles"] == []
    assert res["warnings"] == []


def test_citation_verifier_detects_hallucinated_article():
    citations = [
        {
            "dieu_so": "6",
            "so_hieu": "168/2024/NĐ-CP",
            "citation": "Điều 6, Khoản 9 — Nghị định 168/2024/NĐ-CP",
            "snippet": "Phạt tiền từ 18.000.000 đồng đến 20.000.000 đồng.",
        }
    ]
    answer = (
        "### Tóm tắt nhanh\n"
        "Theo Điều 999 và Điều 888 của Nghị định 999/2099/NĐ-CP, phạt tiền 50 triệu đồng."
    )
    res = verify_citations(answer, citations)
    assert res["status"] == "unverified"
    assert res["grounding_score"] == 0.0
    assert "Điều 999" in res["unverified_articles"]
    assert "Điều 888" in res["unverified_articles"]
    assert "999/2099/NĐ-CP" in res["unverified_so_hieu"]
    assert len(res["warnings"]) >= 1


def test_citation_verifier_partial_grounding_and_ignores_followup_section():
    citations = [
        {
            "dieu_so": "17",
            "so_hieu": "125/2020/NĐ-CP",
            "citation": "Điều 17 — Nghị định 125/2020/NĐ-CP",
            "snippet": "Phạt tiền 1 lần đến 2,5 lần số tiền thuế trốn.",
        }
    ]
    answer = (
        "### Tóm tắt nhanh\n"
        "Theo Điều 17 Nghị định 125/2020/NĐ-CP và Điều 200, phạt từ 1 đến 2,5 lần.\n\n"
        "### Có thể bạn cũng quan tâm\n"
        "- Điều 555 có áp dụng không?"
    )
    res = verify_citations(answer, citations)
    assert res["status"] == "partial"
    assert "Điều 17" in res["verified_articles"]
    assert "Điều 200" in res["unverified_articles"]
    # Không bị nhiễm số Điều trong mục gợi ý
    assert "Điều 555" not in res["unverified_articles"]


# ==================== 2. LEGAL CALCULATORS TESTS ====================

def test_severance_pay_and_rounding_rules():
    # 5 năm chẵn, lương 12tr -> 0.5 * 5 * 12tr = 30tr
    r1 = calculate_severance_pay(12_000_000, 5)
    assert r1["primary_value"] == 30_000_000

    # 3 năm 4 tháng (lẻ 1-6 tháng làm tròn 0.5 năm -> 3.5 năm), lương 10tr -> 17.5tr
    r2 = calculate_severance_pay(10_000_000, 3, extra_months=4)
    assert r2["primary_value"] == 17_500_000

    # 2 năm 8 tháng (lẻ >6 tháng làm tròn 1 năm -> 3 năm), lương 10tr -> 15tr
    r3 = calculate_severance_pay(10_000_000, 2, extra_months=8)
    assert r3["primary_value"] == 15_000_000


def test_job_loss_allowance_and_minimum_floor():
    # 4 năm, lương 15tr -> 60tr
    r1 = calculate_job_loss_allowance(15_000_000, 4)
    assert r1["primary_value"] == 60_000_000

    # 1 năm, lương 10tr -> áp dụng sàn tối thiểu 2 tháng lương = 20tr
    r2 = calculate_job_loss_allowance(10_000_000, 1)
    assert r2["primary_value"] == 20_000_000


def test_personal_income_tax_brackets_and_caps():
    # 15tr + 1 người phụ thuộc -> 0 đồng
    r0 = calculate_personal_income_tax(15_000_000, dependents=1)
    assert r0["primary_value"] == 0

    # 20tr, 0 người phụ thuộc: BH 2.1tr, giảm trừ 11tr -> TNTT 6.9tr -> 5tr*5% + 1.9tr*10% = 440,000đ
    r1 = calculate_personal_income_tax(20_000_000, dependents=0)
    assert r1["primary_value"] == 440_000

    # 30tr, 1 người phụ thuộc: BH 3.15tr, giảm trừ 15.4tr -> TNTT 11.45tr -> 250k + 500k + 1.45tr*15% = 967,500đ
    r2 = calculate_personal_income_tax(30_000_000, dependents=1)
    assert r2["primary_value"] == 967_500

    # 50tr, 2 người phụ thuộc (chạm trần BHXH/BHYT 46.8tr):
    # BH = 46.8tr*9.5% + 50tr*1% = 4,446,000 + 500,000 = 4,946,000
    # Giảm trừ = 11tr + 8.8tr = 19.8tr -> TNTT = 25,254,000
    # Thuế = 250k + 500k + 1.2tr + (25,254,000 - 18,000,000)*20% = 1,950,000 + 1,450,800 = 3,400,800đ
    r3 = calculate_personal_income_tax(50_000_000, dependents=2)
    assert r3["primary_value"] == 3_400_800


def test_loan_interest_and_usury_warning():
    # 100tr, 12 tháng -> trần 20% = 20tr
    r1 = calculate_loan_interest(100_000_000, months=12)
    assert r1["primary_value"] == 20_000_000

    # 50tr, 6 tháng, thỏa thuận 36%/năm -> vượt trần, tối đa 5tr
    r2 = calculate_loan_interest(50_000_000, months=6, agreed_annual_rate_pct=36.0)
    assert r2["primary_value"] == 5_000_000
    assert "Vượt trần" in r2["summary"]

    # 120%/năm -> cảnh báo Tội cho vay lãi nặng (Điều 201 BLHS)
    r3 = calculate_loan_interest(50_000_000, months=12, agreed_annual_rate_pct=120.0)
    assert "Điều 201" in r3["summary"]


def test_civil_court_fee_all_6_brackets():
    assert calculate_civil_court_fee(5_000_000)["primary_value"] == 300_000
    assert calculate_civil_court_fee(200_000_000)["primary_value"] == 10_000_000
    assert calculate_civil_court_fee(500_000_000)["primary_value"] == 24_000_000
    assert calculate_civil_court_fee(1_500_000_000)["primary_value"] == 57_000_000
    assert calculate_civil_court_fee(3_000_000_000)["primary_value"] == 92_000_000
    assert calculate_civil_court_fee(5_000_000_000)["primary_value"] == 113_000_000


def test_detect_and_calculate_router():
    assert detect_and_calculate("Lương gross 20 triệu/tháng, không có người phụ thuộc, đóng thuế TNCN bao nhiêu?")["primary_value"] == 440_000
    assert detect_and_calculate("Khởi kiện tranh chấp 500 triệu đồng thì án phí dân sự sơ thẩm là bao nhiêu?")["primary_value"] == 24_000_000
    assert detect_and_calculate("Làm 5 năm không đóng BHTN, lương 12 triệu, tính trợ cấp thôi việc")["primary_value"] == 30_000_000
    assert detect_and_calculate("Độ tuổi kết hôn hợp pháp là bao nhiêu?") is None


# ==================== 3. CLARIFIER TESTS ====================

def test_clarifier_detects_missing_facts():
    c1 = detect_clarifying_questions("Vượt đèn đỏ có bị sao không?")
    assert len(c1) >= 1 and any("phương tiện" in x["question"].lower() for x in c1)

    c2 = detect_clarifying_questions("Bị đuổi việc không báo trước thì xử lý sao?")
    assert len(c2) >= 1 and any("hợp đồng" in x["question"].lower() for x in c2)

    c3 = detect_clarifying_questions("Kinh doanh mà không đóng thuế có bị sao không?")
    assert len(c3) >= 1 and any("hình thức" in x["question"].lower() for x in c3)

    c4 = detect_clarifying_questions("Ly hôn thì con nhỏ ai được quyền nuôi?")
    assert len(c4) >= 1 and any("tuổi" in x["question"].lower() for x in c4)


def test_clarifier_skips_when_facts_provided():
    assert detect_clarifying_questions("Chạy xe máy vượt đèn đỏ phạt bao nhiêu tiền?") == []
    assert detect_clarifying_questions("Độ tuổi kết hôn hợp pháp là bao nhiêu?") == []
