"""Bộ công cụ tính toán pháp lý thuần Python chính xác tuyệt đối (Plan 2 — Legal Calculator Tools).

Thay vì để LLM tự cộng trừ dễ sai, tự động nhận diện câu hỏi có số liệu tính toán và trả về kết quả chuẩn hóa:
1. Trợ cấp thôi việc (Điều 46 Bộ luật Lao động 2019)
2. Trợ cấp mất việc làm (Điều 47 Bộ luật Lao động 2019)
3. Thuế Thu nhập cá nhân theo biểu lũy tiến từng phần 7 bậc (Luật Thuế TNCN & NQ 954/2020/UBTVQH14)
4. Lãi suất vay tối đa & kiểm tra vượt trần (Điều 468 Bộ luật Dân sự 2015, Điều 201 BLHS 2015)
5. Án phí dân sự sơ thẩm có giá ngạch (Nghị quyết 326/2016/UBTVQH14)
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple


def _fmt_vnd(amount: float) -> str:
    return f"{int(round(amount)):,} đồng".replace(",", ".")


def _round_labor_years(years: float, months: int = 0) -> float:
    """Quy tắc làm tròn thời gian tính trợ cấp theo Điều 8 Nghị định 145/2020/NĐ-CP & Điều 46-47 BLLĐ 2019:
    - Tháng lẻ từ 1 đến đủ 6 tháng -> tính 0,5 năm.
    - Tháng lẻ trên 6 tháng -> tính tròn 1 năm.
    """
    total_months = int(round(years * 12)) + int(months)
    if total_months <= 0:
        return 0.0
    full_years = total_months // 12
    rem_months = total_months % 12
    if rem_months == 0:
        return float(full_years)
    if rem_months <= 6:
        return float(full_years) + 0.5
    return float(full_years) + 1.0


def calculate_severance_pay(
    avg_salary_vnd: float,
    years: float,
    extra_months: int = 0,
) -> Dict[str, Any]:
    """Tính trợ cấp thôi việc theo Điều 46 Bộ luật Lao động 2019 (mỗi năm làm việc = 0,5 tháng tiền lương)."""
    rounded_years = _round_labor_years(years, extra_months)
    total = round(0.5 * rounded_years * avg_salary_vnd)
    return {
        "tool": "severance_pay",
        "title": "Tính trợ cấp thôi việc (Điều 46 BLLĐ 2019)",
        "legal_basis": "Điều 46 Bộ luật Lao động số 45/2019/QH14; Điều 8 Nghị định 145/2020/NĐ-CP",
        "primary_value": total,
        "primary_display": _fmt_vnd(total),
        "summary": (
            f"Trợ cấp thôi việc ước tính: **{_fmt_vnd(total)}** "
            f"(= 0,5 × {rounded_years:g} năm × {_fmt_vnd(avg_salary_vnd)})."
        ),
        "breakdown": [
            {"label": "Tiền lương bình quân 6 tháng liền kề", "value": _fmt_vnd(avg_salary_vnd)},
            {"label": "Thời gian làm việc tính trợ cấp (đã làm tròn theo luật)", "value": f"{rounded_years:g} năm"},
            {"label": "Công thức áp dụng", "value": "0,5 tháng lương × số năm không đóng BHTN"},
            {"label": "Tổng trợ cấp thôi việc", "value": _fmt_vnd(total)},
        ],
    }


def calculate_job_loss_allowance(
    avg_salary_vnd: float,
    years: float,
    extra_months: int = 0,
) -> Dict[str, Any]:
    """Tính trợ cấp mất việc làm theo Điều 47 Bộ luật Lao động 2019 (mỗi năm = 1 tháng lương, ít nhất bằng 2 tháng lương)."""
    rounded_years = _round_labor_years(years, extra_months)
    raw_total = round(1.0 * rounded_years * avg_salary_vnd)
    min_floor = round(2.0 * avg_salary_vnd)
    total = max(raw_total, min_floor)
    applied_floor = total == min_floor and raw_total < min_floor
    return {
        "tool": "job_loss_allowance",
        "title": "Tính trợ cấp mất việc làm (Điều 47 BLLĐ 2019)",
        "legal_basis": "Điều 47 Bộ luật Lao động số 45/2019/QH14; Điều 8 Nghị định 145/2020/NĐ-CP",
        "primary_value": total,
        "primary_display": _fmt_vnd(total),
        "summary": (
            f"Trợ cấp mất việc làm ước tính: **{_fmt_vnd(total)}**"
            + (" (áp dụng mức sàn tối thiểu bằng 02 tháng tiền lương theo Khoản 1 Điều 47)." if applied_floor else f" (= 1 × {rounded_years:g} năm × {_fmt_vnd(avg_salary_vnd)}).")
        ),
        "breakdown": [
            {"label": "Tiền lương bình quân 6 tháng liền kề", "value": _fmt_vnd(avg_salary_vnd)},
            {"label": "Thời gian làm việc tính trợ cấp (đã làm tròn)", "value": f"{rounded_years:g} năm"},
            {"label": "Mức sàn tối thiểu theo luật", "value": f"02 tháng lương = {_fmt_vnd(min_floor)}"},
            {"label": "Tổng trợ cấp mất việc làm", "value": _fmt_vnd(total)},
        ],
    }


# Biểu thuế lũy tiến từng phần 7 bậc (VNĐ/tháng)
_PIT_BRACKETS: List[Tuple[float, float]] = [
    (5_000_000, 0.05),
    (5_000_000, 0.10),    # 5 -> 10tr
    (8_000_000, 0.15),    # 10 -> 18tr
    (14_000_000, 0.20),   # 18 -> 32tr
    (20_000_000, 0.25),   # 32 -> 52tr
    (28_000_000, 0.30),   # 52 -> 80tr
    (float("inf"), 0.35), # > 80tr
]


def calculate_personal_income_tax(
    gross_monthly_vnd: float,
    dependents: int = 0,
    include_insurance: bool = True,
) -> Dict[str, Any]:
    """Tính thuế Thu nhập cá nhân hằng tháng từ tiền lương, tiền công (biểu lũy tiến 7 bậc)."""
    # Bảo hiểm bắt buộc người lao động: 8% BHXH + 1.5% BHYT (trần 46,8tr) + 1% BHTN (trần 99,2tr) = 10.5%
    if include_insurance:
        bhxh_bhyt = min(gross_monthly_vnd, 46_800_000) * 0.095
        bhtn = min(gross_monthly_vnd, 99_200_000) * 0.01
        insurance = round(bhxh_bhyt + bhtn)
    else:
        insurance = 0

    self_deduction = 11_000_000
    dep_deduction = max(0, int(dependents)) * 4_400_000
    taxable_income = max(0.0, gross_monthly_vnd - insurance - self_deduction - dep_deduction)

    remaining = taxable_income
    total_tax = 0.0
    bracket_details: List[str] = []
    for idx, (width, rate) in enumerate(_PIT_BRACKETS, start=1):
        if remaining <= 0:
            break
        chunk = min(remaining, width)
        tax_part = chunk * rate
        total_tax += tax_part
        bracket_details.append(f"Bậc {idx} ({int(rate*100)}%): {_fmt_vnd(tax_part)}")
        remaining -= chunk

    total_tax_int = round(total_tax)
    net_income = round(gross_monthly_vnd - insurance - total_tax_int)
    return {
        "tool": "personal_income_tax",
        "title": "Tính thuế Thu nhập cá nhân (TNCN) hằng tháng",
        "legal_basis": "Luật Thuế thu nhập cá nhân; Nghị quyết 954/2020/UBTVQH14 (mức giảm trừ gia cảnh 11 triệu / 4,4 triệu)",
        "primary_value": total_tax_int,
        "primary_display": _fmt_vnd(total_tax_int),
        "summary": (
            f"Thuế TNCN phải nộp ước tính: **{_fmt_vnd(total_tax_int)}/tháng** "
            f"(thu nhập tính thuế: {_fmt_vnd(taxable_income)}, lương thực nhận dự kiến: {_fmt_vnd(net_income)})."
        ),
        "breakdown": [
            {"label": "Thu nhập gộp (Gross)/tháng", "value": _fmt_vnd(gross_monthly_vnd)},
            {"label": "Bảo hiểm bắt buộc (10,5% có trần)", "value": f"- {_fmt_vnd(insurance)}"},
            {"label": "Giảm trừ bản thân", "value": f"- {_fmt_vnd(self_deduction)}"},
            {"label": f"Giảm trừ người phụ thuộc ({max(0, int(dependents))} người)", "value": f"- {_fmt_vnd(dep_deduction)}"},
            {"label": "Thu nhập tính thuế", "value": _fmt_vnd(taxable_income)},
            {"label": "Thuế TNCN phải nộp/tháng", "value": _fmt_vnd(total_tax_int)},
            {"label": "Chi tiết bậc thuế", "value": "; ".join(bracket_details) if bracket_details else "Không phải nộp thuế (0 đồng)"},
        ],
    }


def calculate_loan_interest(
    principal_vnd: float,
    months: float = 12.0,
    agreed_annual_rate_pct: Optional[float] = None,
) -> Dict[str, Any]:
    """Tính lãi suất vay tối đa theo Điều 468 Bộ luật Dân sự 2015 (trần 20%/năm) & cảnh báo cho vay lãi nặng (Điều 201 BLHS)."""
    max_annual_rate = 20.0
    max_interest = round(principal_vnd * (max_annual_rate / 100.0) * (months / 12.0))
    default_10_interest = round(principal_vnd * 0.10 * (months / 12.0))

    status_note = "Hợp pháp (trong trần 20%/năm)."
    agreed_interest = None
    if agreed_annual_rate_pct is not None:
        agreed_interest = round(principal_vnd * (agreed_annual_rate_pct / 100.0) * (months / 12.0))
        if agreed_annual_rate_pct >= 100.0:
            status_note = (
                f"VI PHẠM NGHIÊM TRỌNG: Lãi suất {agreed_annual_rate_pct:g}%/năm gấp ≥ 5 lần mức trần 20%/năm — "
                "có dấu hiệu Tội cho vay lãi nặng trong giao dịch dân sự (Điều 201 Bộ luật Hình sự 2015)."
            )
        elif agreed_annual_rate_pct > max_annual_rate:
            excess = agreed_interest - max_interest
            status_note = (
                f"Vượt trần 20%/năm! Phần lãi vượt mức ({_fmt_vnd(excess)}) không có hiệu lực theo Khoản 1 Điều 468 BLDS 2015."
            )

    breakdown = [
        {"label": "Số tiền gốc vay", "value": _fmt_vnd(principal_vnd)},
        {"label": "Thời hạn vay", "value": f"{months:g} tháng"},
        {"label": "Mức trần lãi suất hợp pháp (Điều 468 BLDS)", "value": "20%/năm (≈ 1,667%/tháng)"},
        {"label": "Tiền lãi hợp pháp tối đa", "value": _fmt_vnd(max_interest)},
        {"label": "Lãi suất mặc định khi có tranh chấp lãi (Khoản 2 Điều 468)", "value": f"10%/năm = {_fmt_vnd(default_10_interest)}"},
    ]
    if agreed_annual_rate_pct is not None and agreed_interest is not None:
        breakdown.append({"label": f"Tiền lãi theo mức thỏa thuận ({agreed_annual_rate_pct:g}%/năm)", "value": _fmt_vnd(agreed_interest)})
        breakdown.append({"label": "Đánh giá pháp lý", "value": status_note})

    return {
        "tool": "loan_interest",
        "title": "Tính lãi suất vay tối đa (Điều 468 BLDS 2015)",
        "legal_basis": "Điều 468 Bộ luật Dân sự số 91/2015/QH13; Điều 201 Bộ luật Hình sự số 100/2015/QH13",
        "primary_value": max_interest,
        "primary_display": _fmt_vnd(max_interest),
        "summary": (
            f"Với khoản vay **{_fmt_vnd(principal_vnd)}** trong **{months:g} tháng**, tiền lãi hợp pháp tối đa (20%/năm) là **{_fmt_vnd(max_interest)}**. "
            + (status_note if agreed_annual_rate_pct is not None else "")
        ).strip(),
        "breakdown": breakdown,
    }


def calculate_civil_court_fee(dispute_value_vnd: float) -> Dict[str, Any]:
    """Tính án phí dân sự sơ thẩm có giá ngạch theo Danh mục Nghị quyết 326/2016/UBTVQH14."""
    v = max(0.0, float(dispute_value_vnd))
    if v <= 6_000_000:
        fee = 300_000
        formula = "Từ 6 triệu đồng trở xuống: mức cố định 300.000 đồng"
    elif v <= 400_000_000:
        fee = round(v * 0.05)
        formula = "Trên 6 triệu đến 400 triệu đồng: 5% giá trị tài sản có tranh chấp"
    elif v <= 800_000_000:
        fee = round(20_000_000 + (v - 400_000_000) * 0.04)
        formula = "Trên 400 triệu đến 800 triệu đồng: 20 triệu + 4% phần vượt quá 400 triệu"
    elif v <= 2_000_000_000:
        fee = round(36_000_000 + (v - 800_000_000) * 0.03)
        formula = "Trên 800 triệu đến 2 tỷ đồng: 36 triệu + 3% phần vượt quá 800 triệu"
    elif v <= 4_000_000_000:
        fee = round(72_000_000 + (v - 2_000_000_000) * 0.02)
        formula = "Trên 2 tỷ đến 4 tỷ đồng: 72 triệu + 2% phần vượt quá 2 tỷ"
    else:
        fee = round(112_000_000 + (v - 4_000_000_000) * 0.001)
        formula = "Trên 4 tỷ đồng: 112 triệu + 0,1% phần vượt quá 4 tỷ"

    advance = round(fee * 0.5)
    return {
        "tool": "civil_court_fee",
        "title": "Tính án phí dân sự sơ thẩm có giá ngạch",
        "legal_basis": "Điều 147 Bộ luật Tố tụng dân sự 2015; Nghị quyết 326/2016/UBTVQH14",
        "primary_value": fee,
        "primary_display": _fmt_vnd(fee),
        "summary": (
            f"Với giá trị tranh chấp **{_fmt_vnd(v)}**, mức án phí dân sự sơ thẩm là **{_fmt_vnd(fee)}** "
            f"(tạm ứng án phí 50% khi nộp đơn khởi kiện: **{_fmt_vnd(advance)}**)."
        ),
        "breakdown": [
            {"label": "Giá trị tài sản tranh chấp", "value": _fmt_vnd(v)},
            {"label": "Khung áp dụng (NQ 326/2016/UBTVQH14)", "value": formula},
            {"label": "Án phí dân sự sơ thẩm phải nộp", "value": _fmt_vnd(fee)},
            {"label": "Tạm ứng án phí sơ thẩm (50%)", "value": _fmt_vnd(advance)},
        ],
    }


def _parse_money_vnd(text: str) -> Optional[float]:
    """Trích xuất số tiền VNĐ đầu tiên từ văn bản tiếng Việt (hỗ trợ '1,5 tỷ', '200 triệu', '15.000.000 đồng')."""
    # Ưu tiên đơn vị tỷ / triệu
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*(tỷ|tỉ|triệu|tr)\b", text, re.IGNORECASE)
    if m:
        num = float(m.group(1).replace(",", "."))
        unit = m.group(2).lower()
        return num * (1_000_000_000 if unit in ("tỷ", "tỉ") else 1_000_000)
    m2 = re.search(r"(\d{1,3}(?:\.\d{3}){2,})\s*(?:đồng|vnđ|vnd)?\b", text, re.IGNORECASE)
    if m2:
        return float(m2.group(1).replace(".", ""))
    return None


def detect_and_calculate(question: str) -> Optional[Dict[str, Any]]:
    """Router tự động nhận diện intent tính toán pháp lý và trích tham số từ câu hỏi tiếng Việt."""
    q = (question or "").strip()
    low = q.lower()
    if not q:
        return None

    money = _parse_money_vnd(q)

    # 1. Án phí dân sự sơ thẩm
    if any(k in low for k in ("án phí", "tạm ứng án phí")) and money is not None:
        return calculate_civil_court_fee(money)

    # 2. Thuế thu nhập cá nhân (TNCN)
    if any(k in low for k in ("thuế thu nhập cá nhân", "thuế tncn")) and money is not None and any(
        k in low for k in ("lương", "thu nhập", "tính", "bao nhiêu", "phải đóng", "phải nộp")
    ):
        dep_m = re.search(r"(\d+)\s*người phụ thuộc", low)
        deps = int(dep_m.group(1)) if dep_m else 0
        return calculate_personal_income_tax(gross_monthly_vnd=money, dependents=deps)

    # 3. Trợ cấp mất việc làm (Điều 47) vs Trợ cấp thôi việc (Điều 46)
    if any(k in low for k in ("trợ cấp mất việc", "mất việc làm")) and money is not None:
        ym = re.search(r"(\d+(?:[.,]\d+)?)\s*năm", low)
        mm = re.search(r"(\d+)\s*tháng(?!\s*(?:cuối|liền kề|lương))", low)
        years = float(ym.group(1).replace(",", ".")) if ym else 0.0
        months = int(mm.group(1)) if mm else 0
        if years > 0 or months > 0:
            return calculate_job_loss_allowance(avg_salary_vnd=money, years=years, extra_months=months)

    if "trợ cấp thôi việc" in low and money is not None:
        ym = re.search(r"(\d+(?:[.,]\d+)?)\s*năm", low)
        mm = re.search(r"(\d+)\s*tháng(?!\s*(?:cuối|liền kề|lương))", low)
        years = float(ym.group(1).replace(",", ".")) if ym else 0.0
        months = int(mm.group(1)) if mm else 0
        if years > 0 or months > 0:
            return calculate_severance_pay(avg_salary_vnd=money, years=years, extra_months=months)

    # 4. Lãi suất vay theo Điều 468 BLDS 2015
    if any(k in low for k in ("vay", "lãi suất", "tiền lãi")) and money is not None and any(
        k in low for k in ("lãi", "468", "tối đa", "vượt trần")
    ):
        mm = re.search(r"(\d+(?:[.,]\d+)?)\s*tháng", low)
        ym = re.search(r"(\d+(?:[.,]\d+)?)\s*năm(?!\s*20\d\d)", low)
        months = float(mm.group(1).replace(",", ".")) if mm else (float(ym.group(1).replace(",", ".")) * 12.0 if ym else 12.0)
        rate_m = re.search(r"(\d+(?:[.,]\d+)?)\s*%\s*/\s*năm", low)
        agreed_rate = float(rate_m.group(1).replace(",", ".")) if rate_m else None
        return calculate_loan_interest(principal_vnd=money, months=months, agreed_annual_rate_pct=agreed_rate)

    # 5. Bảo hiểm xã hội 1 lần (Điều 70 Luật BHXH 2024)
    if any(k in low for k in ("bảo hiểm xã hội", "bhxh")) and any(k in low for k in ("1 lần", "một lần")) and money is not None:
        ym = re.search(r"(\d+(?:[.,]\d+)?)\s*năm", low)
        mm = re.search(r"(\d+)\s*tháng(?!\s*(?:lương|bình quân))", low)
        years = float(ym.group(1).replace(",", ".")) if ym else 0.0
        months = int(mm.group(1)) if mm else 0
        eff_years = _round_labor_years(years, months)
        if eff_years > 0:
            total = round(2.0 * money * eff_years)
            return {
                "tool": "bhxh_once",
                "title": "Tính mức hưởng Bảo hiểm xã hội một lần",
                "legal_basis": "Điều 70 Luật Bảo hiểm xã hội số 41/2024/QH15",
                "primary_value": total,
                "primary_display": _fmt_vnd(total),
                "summary": (
                    f"Mức hưởng BHXH 1 lần ước tính (tính theo giai đoạn từ 2014 trở đi): **{_fmt_vnd(total)}** "
                    f"(= 2,0 × {eff_years:g} năm × {_fmt_vnd(money)}/tháng)."
                ),
                "breakdown": [
                    {"label": "Mức bình quân tiền lương đóng BHXH (Mbqtl)", "value": f"{_fmt_vnd(money)}/tháng"},
                    {"label": "Thời gian đóng (đã làm tròn theo luật)", "value": f"{eff_years:g} năm"},
                    {"label": "Hệ số áp dụng (từ 2014 trở đi)", "value": "2,0 tháng lương / mỗi năm đóng"},
                    {"label": "Tổng mức hưởng BHXH 1 lần", "value": _fmt_vnd(total)},
                ],
            }

    # 6. Chia thừa kế theo pháp luật (Điều 651 BLDS 2015)
    if "thừa kế" in low and money is not None and any(k in low for k in ("vợ", "chồng", "con", "cha", "mẹ")):
        is_common = "tài sản chung" in low or "vợ chồng" in low
        spouse = 1 if ("vợ" in low or "chồng" in low) else 0
        child_m = re.search(r"(\d+)\s*(?:người\s*)?con", low)
        children = int(child_m.group(1)) if child_m else (1 if "con" in low else 0)
        parent_m = re.search(r"(\d+)\s*(?:cha|mẹ|bố|ông bà|bậc sinh thành)", low)
        parents = int(parent_m.group(1)) if parent_m else 0
        heirs = spouse + children + parents
        if heirs > 0:
            spouse_own = round(money * 0.5) if (is_common and spouse) else 0
            estate = money - spouse_own
            per_heir = round(estate / heirs)
            breakdown = []
            if spouse_own > 0:
                breakdown.append({"label": "50% tài sản riêng của Vợ/Chồng (Điều 66 Luật HNGĐ)", "value": _fmt_vnd(spouse_own)})
            breakdown.append({"label": f"Di sản chia đều cho {heirs} suất hàng thừa kế thứ nhất", "value": _fmt_vnd(estate)})
            breakdown.append({"label": "Mỗi suất thừa kế được hưởng (Điều 651 BLDS)", "value": _fmt_vnd(per_heir)})
            if spouse:
                breakdown.append({"label": "Tổng phần Vợ/Chồng còn sống nhận", "value": _fmt_vnd(spouse_own + per_heir)})
            return {
                "tool": "inheritance",
                "title": "Tính chia thừa kế theo pháp luật (Hàng thứ nhất)",
                "legal_basis": "Điều 651 Bộ luật Dân sự số 91/2015/QH13; Điều 66 Luật Hôn nhân và Gia đình 2014",
                "primary_value": per_heir,
                "primary_display": f"{_fmt_vnd(per_heir)}/suất",
                "summary": f"Di sản đưa vào chia thừa kế là **{_fmt_vnd(estate)}** cho **{heirs} người** — mỗi suất hưởng **{_fmt_vnd(per_heir)}**.",
                "breakdown": breakdown,
            }

    return None
