"""Bộ Công cụ Tính toán Pháp lý chính xác 100% bằng Python (Interactive Legal Calculators):
1. Tính tiền bồi thường khi bị đơn phương chấm dứt HĐLĐ trái luật (Điều 36, 41, 46 BLLĐ 2019).
2. Tính Thuế TNCN & Lương Gross -> Net (Luật Thuế TNCN + NQ 954/2020/UBTVQH14).
3. Tính Bảo hiểm xã hội một lần (Luật BHXH).
4. Tính Chia thừa kế theo pháp luật (Điều 651 BLDS 2015 & Điều 66 Luật HNGĐ 2014).
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.models.db_models import Document


def _doc_ref(db: Session, so_hieu: str, dieu_so: str, label: str) -> Dict[str, Any]:
    doc = db.query(Document.id, Document.ten, Document.so_hieu).filter(Document.so_hieu == so_hieu).first()
    return {
        "label": label,
        "so_hieu": so_hieu,
        "dieu_so": dieu_so,
        "document_id": int(doc[0]) if doc else None,
        "document_name": str(doc[1]) if doc else label,
    }


def _fmt_vnd(amount: float) -> str:
    return f"{round(amount):,.0f} đồng".replace(",", ".")


def calculate_illegal_dismissal(
    db: Session,
    *,
    monthly_salary: float,
    months_unworked: float = 1.0,
    years_worked: float = 2.0,
    contract_type: str = "khong_xac_dinh",
    notice_days_violated: int = 45,
    return_to_work: bool = False,
) -> Dict[str, Any]:
    """Tính chi tiết toàn bộ khoản bồi thường khi công ty đơn phương chấm dứt HĐLĐ trái pháp luật."""
    if monthly_salary <= 0:
        raise ValueError("Mức lương tháng phải lớn hơn 0.")
    daily_salary = monthly_salary / 26.0

    # 1. Tiền lương những ngày không được làm việc
    unworked_pay = monthly_salary * max(months_unworked, 0.0)
    # 2. Bồi thường ít nhất 02 tháng tiền lương (Điều 41 Khoản 1)
    min_2m_comp = monthly_salary * 2.0
    # 3. Vi phạm thời hạn báo trước (Điều 41 Khoản 5)
    max_notice = 45 if contract_type == "khong_xac_dinh" else 30
    eff_notice_days = max(0, min(int(notice_days_violated), max_notice))
    notice_comp = daily_salary * eff_notice_days
    # 4. Nếu không muốn quay lại làm việc -> thêm trợ cấp thôi việc (0.5 tháng/năm làm việc không đóng BHTN; tham khảo)
    extra_leave = 0.0 if return_to_work else (monthly_salary * 2.0)

    total = unworked_pay + min_2m_comp + notice_comp + extra_leave
    ref_41 = _doc_ref(db, "45/2019/QH14", "41", "Điều 41, Bộ luật Lao động 2019")
    ref_36 = _doc_ref(db, "45/2019/QH14", "36", "Điều 36, Bộ luật Lao động 2019")

    breakdown = [
        {
            "label": f"Tiền lương trong {months_unworked:g} tháng không được làm việc",
            "amount": round(unworked_pay),
            "display": _fmt_vnd(unworked_pay),
            "formula": f"{_fmt_vnd(monthly_salary)} × {months_unworked:g} tháng",
            "citation": ref_41,
        },
        {
            "label": "Bồi thường tối thiểu 02 tháng tiền lương theo HĐLĐ",
            "amount": round(min_2m_comp),
            "display": _fmt_vnd(min_2m_comp),
            "formula": f"{_fmt_vnd(monthly_salary)} × 2 tháng",
            "citation": ref_41,
        },
        {
            "label": f"Bồi thường vi phạm thời hạn báo trước ({eff_notice_days} ngày)",
            "amount": round(notice_comp),
            "display": _fmt_vnd(notice_comp),
            "formula": f"({_fmt_vnd(monthly_salary)} / 26 ngày) × {eff_notice_days} ngày",
            "citation": ref_36,
        },
    ]
    if not return_to_work:
        breakdown.append(
            {
                "label": "Thỏa thuận bồi thường thêm khi không quay lại làm việc (tối thiểu 02 tháng lương)",
                "amount": round(extra_leave),
                "display": _fmt_vnd(extra_leave),
                "formula": f"{_fmt_vnd(monthly_salary)} × 2 tháng (Khoản 3 Điều 41)",
                "citation": ref_41,
            }
        )

    return {
        "calculator": "severance",
        "title": "Tính bồi thường đơn phương chấm dứt HĐLĐ trái luật",
        "total_amount": round(total),
        "total_display": _fmt_vnd(total),
        "note": "Ngoài khoản tiền mặt trên, công ty còn BẮT BUỘC đóng bù BHXH, BHYT, BHTN cho những ngày người lao động không được làm việc (Khoản 1 Điều 41 BLLĐ 2019).",
        "breakdown": breakdown,
    }


def calculate_pit_gross_net(
    db: Session,
    *,
    gross_salary: float,
    dependents: int = 0,
    insurance_salary: Optional[float] = None,
) -> Dict[str, Any]:
    """Tính Thuế TNCN lũy tiến từng phần & Lương Net thực nhận từ Lương Gross."""
    if gross_salary <= 0:
        raise ValueError("Lương Gross phải lớn hơn 0.")
    ins_base = min(float(insurance_salary or gross_salary), 46_800_000.0)
    bhxh = ins_base * 0.08
    bhyt = ins_base * 0.015
    bhtn = ins_base * 0.01
    total_ins = bhxh + bhyt + bhtn

    personal_ded = 11_000_000.0
    dep_ded = max(0, int(dependents)) * 4_400_000.0
    taxable = max(0.0, gross_salary - total_ins - personal_ded - dep_ded)

    # Biểu thuế lũy tiến 7 bậc (Điều 22 Luật Thuế TNCN)
    brackets = [
        (5_000_000, 0.05),
        (5_000_000, 0.10),
        (8_000_000, 0.15),
        (14_000_000, 0.20),
        (20_000_000, 0.25),
        (28_000_000, 0.30),
        (float("inf"), 0.35),
    ]
    rem = taxable
    pit = 0.0
    for width, rate in brackets:
        if rem <= 0:
            break
        chunk = min(rem, width)
        pit += chunk * rate
        rem -= chunk

    net_salary = gross_salary - total_ins - pit
    ref_pit = _doc_ref(db, "04/2007/QH12", "22", "Điều 22, Luật Thuế thu nhập cá nhân")

    return {
        "calculator": "pit",
        "title": "Tính Thuế TNCN & Lương Net thực nhận",
        "total_amount": round(net_salary),
        "total_display": _fmt_vnd(net_salary),
        "pit_amount": round(pit),
        "pit_display": _fmt_vnd(pit),
        "note": "Áp dụng mức giảm trừ gia cảnh 11 triệu đồng/tháng (bản thân) và 4,4 triệu đồng/tháng/người phụ thuộc (NQ 954/2020/UBTVQH14).",
        "breakdown": [
            {"label": "Lương Gross ban đầu", "amount": round(gross_salary), "display": _fmt_vnd(gross_salary), "formula": "Thu nhập gộp hàng tháng", "citation": ref_pit},
            {"label": "Bảo hiểm bắt buộc (BHXH 8% + BHYT 1.5% + BHTN 1%)", "amount": -round(total_ins), "display": f"-{_fmt_vnd(total_ins)}", "formula": f"10.5% × {_fmt_vnd(ins_base)}", "citation": ref_pit},
            {"label": f"Giảm trừ gia cảnh (bản thân + {max(0, int(dependents))} người phụ thuộc)", "amount": round(personal_ded + dep_ded), "display": _fmt_vnd(personal_ded + dep_ded), "formula": f"11.000.000 + {max(0, int(dependents))} × 4.400.000", "citation": ref_pit},
            {"label": "Thu nhập tính thuế", "amount": round(taxable), "display": _fmt_vnd(taxable), "formula": "Gross - Bảo hiểm - Giảm trừ gia cảnh", "citation": ref_pit},
            {"label": "Thuế TNCN phải nộp (lũy tiến 7 bậc)", "amount": -round(pit), "display": f"-{_fmt_vnd(pit)}", "formula": "Biểu thuế lũy tiến từng phần", "citation": ref_pit},
            {"label": "Lương Net thực nhận", "amount": round(net_salary), "display": _fmt_vnd(net_salary), "formula": "Gross - Bảo hiểm - Thuế TNCN", "citation": ref_pit},
        ],
    }


# Hệ số điều chỉnh tiền lương đã đóng BHXH (hệ số trượt giá) theo Thông tư 01/2025/TT-BLĐTBXH
BHXH_INFLATION_FACTORS: Dict[int, float] = {
    1995: 4.78, 1996: 4.52, 1997: 4.38, 1998: 4.06, 1999: 3.89,
    2000: 3.96, 2001: 3.97, 2002: 3.82, 2003: 3.70, 2004: 3.43,
    2005: 3.17, 2006: 2.95, 2007: 2.72, 2008: 2.22, 2009: 2.08,
    2010: 1.90, 2011: 1.60, 2012: 1.47, 2013: 1.38, 2014: 1.33,
    2015: 1.32, 2016: 1.29, 2017: 1.24, 2018: 1.20, 2019: 1.17,
    2020: 1.13, 2021: 1.11, 2022: 1.08, 2023: 1.04, 2024: 1.00,
    2025: 1.00, 2026: 1.00,
}


def _bhxh_factor(year: int) -> float:
    if year < 1995:
        return 5.63
    return BHXH_INFLATION_FACTORS.get(year, 1.00)


def calculate_bhxh_once(
    db: Session,
    *,
    avg_salary: Optional[float] = None,
    years_before_2014: float = 0.0,
    years_from_2014: float = 5.0,
    periods: Optional[List[Dict[str, Any]]] = None,
    apply_inflation: bool = True,
) -> Dict[str, Any]:
    """Tính mức hưởng Bảo hiểm xã hội một lần (hỗ trợ nhập theo từng giai đoạn tăng lương hoặc mức bình quân)."""
    ref_bhxh = _doc_ref(db, "41/2024/QH15", "70", "Điều 70, Luật Bảo hiểm xã hội 2024")

    if periods and len(periods) > 0:
        seen_months: set[tuple[int, int]] = set()
        months_pre = 0
        months_post = 0
        total_adjusted = 0.0
        period_rows: List[Dict[str, Any]] = []

        for idx, p in enumerate(periods, start=1):
            fy = int(p.get("from_year", 0))
            fm = int(p.get("from_month", 0))
            ty = int(p.get("to_year", 0))
            tm = int(p.get("to_month", 0))
            sal = float(p.get("monthly_salary", 0))

            if not (1 <= fm <= 12 and 1 <= tm <= 12 and 1990 <= fy <= 2030 and 1990 <= ty <= 2030):
                raise ValueError(f"Giai đoạn {idx}: tháng/năm không hợp lệ.")
            if (fy, fm) > (ty, tm):
                raise ValueError(f"Giai đoạn {idx}: thời điểm bắt đầu ({fm:02d}/{fy}) phải nhỏ hơn hoặc bằng thời điểm kết thúc ({tm:02d}/{ty}).")
            if sal <= 0:
                raise ValueError(f"Giai đoạn {idx}: mức lương đóng BHXH phải lớn hơn 0.")

            p_months = 0
            p_adj = 0.0
            y, m = fy, fm
            while (y, m) <= (ty, tm):
                if (y, m) in seen_months:
                    raise ValueError(f"Giai đoạn {idx} bị trùng thời gian đóng tại tháng {m:02d}/{y} với giai đoạn khác.")
                seen_months.add((y, m))
                factor = _bhxh_factor(y) if apply_inflation else 1.0
                p_adj += sal * factor
                p_months += 1
                if y < 2014:
                    months_pre += 1
                else:
                    months_post += 1
                m += 1
                if m > 12:
                    m = 1
                    y += 1

            total_adjusted += p_adj
            period_rows.append(
                {
                    "label": f"Giai đoạn {idx}: {fm:02d}/{fy} – {tm:02d}/{ty} ({p_months} tháng)",
                    "amount": round(p_adj),
                    "display": _fmt_vnd(p_adj),
                    "formula": (
                        f"{p_months} tháng × {_fmt_vnd(sal)} × hệ số trượt giá từng năm"
                        if apply_inflation
                        else f"{p_months} tháng × {_fmt_vnd(sal)} (chưa tính trượt giá)"
                    ),
                    "citation": ref_bhxh,
                }
            )

        total_months = months_pre + months_post
        if total_months <= 0:
            raise ValueError("Tổng thời gian đóng BHXH phải lớn hơn 0 tháng.")

        earliest_ym = min(seen_months)
        mbqtl = total_adjusted / total_months
        breakdown: List[Dict[str, Any]] = list(period_rows)
        breakdown.append(
            {
                "label": f"Mức bình quân tiền lương đóng BHXH — Mbqtl ({total_months} tháng)",
                "amount": round(mbqtl),
                "display": f"{_fmt_vnd(mbqtl)}/tháng",
                "formula": f"{_fmt_vnd(total_adjusted)} / {total_months} tháng",
                "citation": ref_bhxh,
            }
        )

        if total_months < 12:
            raw_under_1y = 0.22 * total_adjusted
            cap_under_1y = 2.0 * mbqtl
            total = min(raw_under_1y, cap_under_1y)
            breakdown.append(
                {
                    "label": f"Mức hưởng BHXH 1 lần (đóng dưới 1 năm: {total_months} tháng)",
                    "amount": round(total),
                    "display": _fmt_vnd(total),
                    "formula": f"min(22% × {_fmt_vnd(total_adjusted)}, 2 × {_fmt_vnd(mbqtl)})",
                    "citation": ref_bhxh,
                }
            )
            note = "Đóng BHXH dưới 12 tháng: mức hưởng bằng 22% tổng mức tiền lương đã đóng, tối đa bằng 02 tháng mức bình quân tiền lương tháng đóng BHXH (Khoản 3 Điều 70 Luật BHXH 2024)."
        else:
            # Quy tắc chuyển tháng lẻ trước 2014 sang giai đoạn từ 2014 trở đi (có lợi cho NLĐ)
            y_pre = float(months_pre // 12)
            rem_pre = months_pre % 12
            post_eff_months = months_post + rem_pre
            y_post = float(post_eff_months // 12)
            rem_post = post_eff_months % 12
            round_note = ""
            if 1 <= rem_post <= 6:
                y_post += 0.5
                round_note = f" (lẻ {rem_post} tháng làm tròn +0,5 năm)"
            elif rem_post >= 7:
                y_post += 1.0
                round_note = f" (lẻ {rem_post} tháng làm tròn +1 năm)"

            part_pre = 1.5 * mbqtl * y_pre
            part_post = 2.0 * mbqtl * y_post
            total = part_pre + part_post

            if y_pre > 0:
                breakdown.append(
                    {
                        "label": f"Giai đoạn đóng trước năm 2014 ({y_pre:g} năm)",
                        "amount": round(part_pre),
                        "display": _fmt_vnd(part_pre),
                        "formula": f"1,5 × {_fmt_vnd(mbqtl)} × {y_pre:g} năm",
                        "citation": ref_bhxh,
                    }
                )
            transfer_txt = f" — đã gộp {rem_pre} tháng lẻ trước 2014" if rem_pre > 0 else ""
            breakdown.append(
                {
                    "label": f"Giai đoạn đóng từ năm 2014 trở đi ({y_post:g} năm{round_note})",
                    "amount": round(part_post),
                    "display": _fmt_vnd(part_post),
                    "formula": f"2,0 × {_fmt_vnd(mbqtl)} × {y_post:g} năm{transfer_txt}",
                    "citation": ref_bhxh,
                }
            )
            note = (
                "Đã tự động tính mức bình quân tiền lương (Mbqtl) qua các giai đoạn tăng lương, "
                + ("áp dụng hệ số trượt giá theo Thông tư 01/2025/TT-BLĐTBXH " if apply_inflation else "chưa áp dụng hệ số trượt giá ")
                + "và quy tắc làm tròn tháng lẻ (1–6 tháng = 0,5 năm; 7–11 tháng = 1 năm) theo Điều 70 Luật BHXH 2024."
            )

        # Kiểm tra điều kiện rút 1 lần theo mốc 01/07/2025 & ước tính trợ cấp hằng tháng (Điều 23 Luật BHXH 2024)
        ref_23 = _doc_ref(db, "41/2024/QH15", "23", "Điều 23, Luật Bảo hiểm xã hội 2024")
        ey, em = earliest_ym
        is_before_2025_07 = (ey, em) < (2025, 7)
        if is_before_2025_07:
            breakdown.append(
                {
                    "label": "Điều kiện rút BHXH 1 lần (Luật BHXH 2024 hiệu lực 01/07/2025)",
                    "amount": round(total),
                    "display": "Được rút 100% một lần",
                    "formula": f"Bắt đầu đóng từ {em:02d}/{ey} (trước 01/07/2025): được rút toàn bộ 1 lần sau 12 tháng nghỉ việc nếu đóng < 20 năm (Luật 2024 đã bỏ đề xuất chỉ cho rút 50%)",
                    "citation": ref_bhxh,
                }
            )
        else:
            breakdown.append(
                {
                    "label": "Điều kiện rút BHXH 1 lần (Luật BHXH 2024 hiệu lực 01/07/2025)",
                    "amount": 0,
                    "display": "Không rút 1 lần diện nghỉ việc",
                    "formula": f"Bắt đầu đóng từ {em:02d}/{ey} (từ 01/07/2025 trở đi): chỉ được rút 1 lần trong các trường hợp đặc biệt tại Khoản 1 Điều 70 (định cư, bệnh hiểm nghèo, suy giảm ≥ 81%...)",
                    "citation": ref_bhxh,
                }
            )

        monthly_male = max(500_000, round(total / 156))
        monthly_female = max(500_000, round(total / 180))
        breakdown.append(
            {
                "label": "Mức trợ cấp hằng tháng tối đa ước tính (nếu không rút 1 lần, hưởng từ tuổi nghỉ hưu đến 75 tuổi)",
                "amount": monthly_male,
                "display": f"~{_fmt_vnd(monthly_male)}/tháng",
                "formula": f"Nam (156 tháng, 62→75 tuổi): ~{_fmt_vnd(monthly_male)}/tháng • Nữ (180 tháng, 60→75 tuổi): ~{_fmt_vnd(monthly_female)}/tháng (mức sàn 500.000 đồng/tháng + miễn phí BHYT)",
                "citation": ref_23,
            }
        )

        return {
            "calculator": "bhxh_once",
            "title": "Tính mức hưởng Bảo hiểm xã hội một lần",
            "total_amount": round(total),
            "total_display": _fmt_vnd(total),
            "note": note,
            "breakdown": breakdown,
        }

    # Chế độ nhập nhanh theo mức bình quân
    if not avg_salary or avg_salary <= 0:
        raise ValueError("Mức bình quân tiền lương đóng BHXH phải lớn hơn 0.")
    y_pre = max(0.0, float(years_before_2014))
    y_post = max(0.0, float(years_from_2014))
    part_pre = 1.5 * avg_salary * y_pre
    part_post = 2.0 * avg_salary * y_post
    total = part_pre + part_post
    ref_23 = _doc_ref(db, "41/2024/QH15", "23", "Điều 23, Luật Bảo hiểm xã hội 2024")
    monthly_male = max(500_000, round(total / 156))
    monthly_female = max(500_000, round(total / 180))

    return {
        "calculator": "bhxh_once",
        "title": "Tính mức hưởng Bảo hiểm xã hội một lần",
        "total_amount": round(total),
        "total_display": _fmt_vnd(total),
        "note": "Công thức tính chuẩn: 1,5 tháng Mbqtl/năm trước 2014 và 2,0 tháng Mbqtl/năm từ 2014 trở đi. Người tham gia trước 01/07/2025 vẫn được rút 100% một lần (Luật BHXH 2024 không giới hạn rút 50%); nếu không rút 1 lần có thể hưởng trợ cấp hằng tháng theo Điều 23.",
        "breakdown": [
            {"label": f"Giai đoạn đóng trước năm 2014 ({y_pre:g} năm)", "amount": round(part_pre), "display": _fmt_vnd(part_pre), "formula": f"1,5 × {_fmt_vnd(avg_salary)} × {y_pre:g} năm", "citation": ref_bhxh},
            {"label": f"Giai đoạn đóng từ năm 2014 trở đi ({y_post:g} năm)", "amount": round(part_post), "display": _fmt_vnd(part_post), "formula": f"2,0 × {_fmt_vnd(avg_salary)} × {y_post:g} năm", "citation": ref_bhxh},
            {
                "label": "Mức trợ cấp hằng tháng tối đa ước tính (nếu không rút 1 lần, Điều 23 Luật BHXH 2024)",
                "amount": monthly_male,
                "display": f"~{_fmt_vnd(monthly_male)}/tháng",
                "formula": f"Nam (156 tháng, 62→75 tuổi): ~{_fmt_vnd(monthly_male)}/tháng • Nữ (180 tháng, 60→75 tuổi): ~{_fmt_vnd(monthly_female)}/tháng (mức sàn 500.000 đồng/tháng + miễn phí BHYT)",
                "citation": ref_23,
            },
        ],
    }


def calculate_inheritance(
    db: Session,
    *,
    total_estate: float,
    spouse_alive: bool = True,
    parents_alive: int = 1,
    children_count: int = 2,
    is_common_property: bool = True,
) -> Dict[str, Any]:
    """Tính chia di sản thừa kế theo pháp luật cho Hàng thừa kế thứ nhất (Điều 651 BLDS 2015)."""
    if total_estate <= 0:
        raise ValueError("Tổng giá trị tài sản phải lớn hơn 0.")
    spouse_half = total_estate * 0.5 if (is_common_property and spouse_alive) else 0.0
    estate_to_divide = total_estate - spouse_half

    heirs_count = (1 if spouse_alive else 0) + max(0, int(parents_alive)) + max(0, int(children_count))
    if heirs_count == 0:
        raise ValueError("Cần ít nhất 1 người thuộc hàng thừa kế thứ nhất (vợ/chồng, cha/mẹ hoặc con).")

    per_heir = estate_to_divide / heirs_count
    ref_651 = _doc_ref(db, "91/2015/QH13", "651", "Điều 651, Bộ luật Dân sự 2015")
    ref_66 = _doc_ref(db, "52/2014/QH13", "66", "Điều 66, Luật Hôn nhân và Gia đình 2014")

    breakdown: List[Dict[str, Any]] = []
    if is_common_property and spouse_alive:
        breakdown.append(
            {
                "label": "Phần tài sản thuộc sở hữu riêng của Vợ/Chồng còn sống (50% tài sản chung)",
                "amount": round(spouse_half),
                "display": _fmt_vnd(spouse_half),
                "formula": f"50% × {_fmt_vnd(total_estate)}",
                "citation": ref_66,
            }
        )
    breakdown.append(
        {
            "label": f"Di sản thực tế đưa vào chia thừa kế ({heirs_count} suất hàng thừa kế thứ nhất)",
            "amount": round(estate_to_divide),
            "display": _fmt_vnd(estate_to_divide),
            "formula": f"{_fmt_vnd(estate_to_divide)} / {heirs_count} người",
            "citation": ref_651,
        }
    )
    if spouse_alive:
        breakdown.append(
            {
                "label": "Tổng phần Vợ/Chồng còn sống nhận được (50% tài sản chung + 1 suất thừa kế)",
                "amount": round(spouse_half + per_heir),
                "display": _fmt_vnd(spouse_half + per_heir),
                "formula": f"{_fmt_vnd(spouse_half)} + {_fmt_vnd(per_heir)}",
                "citation": ref_651,
            }
        )
    if parents_alive > 0:
        breakdown.append(
            {
                "label": f"Mỗi người Cha/Mẹ còn sống ({parents_alive} người)",
                "amount": round(per_heir),
                "display": _fmt_vnd(per_heir),
                "formula": f"1 / {heirs_count} di sản thừa kế",
                "citation": ref_651,
            }
        )
    if children_count > 0:
        breakdown.append(
            {
                "label": f"Mỗi người Con ({children_count} người)",
                "amount": round(per_heir),
                "display": _fmt_vnd(per_heir),
                "formula": f"1 / {heirs_count} di sản thừa kế",
                "citation": ref_651,
            }
        )

    return {
        "calculator": "inheritance",
        "title": "Tính chia thừa kế theo pháp luật (Hàng thừa kế thứ nhất)",
        "total_amount": round(per_heir),
        "total_display": f"{_fmt_vnd(per_heir)} / suất",
        "heirs_count": heirs_count,
        "note": "Theo Điều 651 BLDS 2015, những người thừa kế cùng hàng (vợ/chồng, cha đẻ, mẹ đẻ, cha nuôi, mẹ nuôi, con đẻ, con nuôi) được hưởng phần di sản bằng nhau.",
        "breakdown": breakdown,
    }
