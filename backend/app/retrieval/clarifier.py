"""Phát hiện thiếu dữ kiện pháp lý quan trọng và sinh câu hỏi làm rõ kèm chip chọn nhanh (Plan 2 — Clarifier).

Chạy thuần Python trong < 1ms (0ms LLM latency), trả về cấu trúc có sẵn `quick_options`
để người dùng bấm chọn ngay trên Chat UI và gửi nối tiếp vào ngữ cảnh hội thoại.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional


def detect_clarifying_questions(
    question: str,
    hits: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Phát hiện dữ kiện còn thiếu ảnh hưởng trực tiếp tới mức phạt/quyền lợi và đề xuất 1-2 câu hỏi làm rõ."""
    low = (question or "").strip().lower()
    if not low:
        return []

    questions: List[Dict[str, Any]] = []

    # 1. Giao thông: hỏi vượt đèn đỏ / nồng độ cồn / vi phạm giao thông mà chưa nêu loại xe
    is_traffic = any(k in low for k in ("vượt đèn đỏ", "đèn tín hiệu", "nồng độ cồn", "uống rượu", "đi ngược chiều", "quá tốc độ"))
    has_vehicle = any(k in low for k in ("ô tô", "xe hơi", "xe máy", "mô tô", "xe gắn máy", "xe đạp", "đi bộ", "xe tải"))
    if is_traffic and not has_vehicle:
        questions.append({
            "question": "Bạn đang điều khiển loại phương tiện nào?",
            "quick_options": [
                "Tôi đi xe máy / mô tô",
                "Tôi lái xe ô tô",
                "Tôi đi xe đạp / xe đạp điện",
            ],
        })

    # 2. Lao động: đuổi việc / nghỉ ngang / chấm dứt HĐLĐ mà chưa nêu loại hợp đồng
    is_labor_term = any(
        k in low for k in ("đuổi việc", "sa thải", "nghỉ việc không báo trước", "tự ý nghỉ việc", "nghỉ ngang", "chấm dứt hợp đồng")
    )
    has_contract_type = any(k in low for k in ("không xác định thời hạn", "xác định thời hạn", "thử việc", "mùa vụ"))
    if is_labor_term and not has_contract_type:
        questions.append({
            "question": "Bạn đang ký loại hợp đồng lao động nào?",
            "quick_options": [
                "HĐLĐ không xác định thời hạn",
                "HĐLĐ xác định thời hạn (12–36 tháng)",
                "Đang trong thời gian thử việc",
            ],
        })

    # 3. Thuế & Kinh doanh: không đóng thuế / trốn thuế mà chưa nêu loại hình kinh doanh
    is_tax_evasion = any(k in low for k in ("không đóng thuế", "k đóng thuế", "ko đóng thuế", "trốn thuế", "chậm nộp thuế"))
    has_entity_type = any(k in low for k in ("hộ kinh doanh", "doanh nghiệp", "công ty", "cá nhân kinh doanh"))
    if is_tax_evasion and not has_entity_type:
        questions.append({
            "question": "Bạn đang kinh doanh theo hình thức nào và doanh thu/số thuế ước tính khoảng bao nhiêu?",
            "quick_options": [
                "Hộ kinh doanh cá thể",
                "Công ty / Doanh nghiệp (TNHH, CP)",
                "Bán hàng online cá nhân chưa đăng ký",
            ],
        })

    # 4. Hôn nhân & Gia đình: ly hôn giành quyền nuôi con mà chưa nêu độ tuổi của con
    is_custody = "ly hôn" in low and any(k in low for k in ("nuôi con", "con nhỏ", "quyền nuôi"))
    has_child_age = any(k in low for k in ("36 tháng", "3 tuổi", "7 tuổi", "12 tháng", "dưới 1 tuổi"))
    if is_custody and not has_child_age:
        questions.append({
            "question": "Con hiện tại bao nhiêu tuổi (dưới 36 tháng, từ 3–7 tuổi, hay từ đủ 7 tuổi trở lên)?",
            "quick_options": [
                "Con dưới 36 tháng tuổi",
                "Con từ 3 đến dưới 7 tuổi",
                "Con từ đủ 7 tuổi trở lên",
            ],
        })

    # 5. Đất đai: mua bán đất giấy tay mà chưa nêu thời điểm giao dịch
    if any(k in low for k in ("giấy tay", "viết tay")) and any(k in low for k in ("đất", "nhà", "sổ đỏ")):
        if not any(y in low for y in ("2008", "2014", "2024", "trước năm", "sau năm")):
            questions.append({
                "question": "Giao dịch mua bán đất viết giấy tay thực hiện vào thời điểm nào và đất đã có sổ đỏ chưa?",
                "quick_options": [
                    "Mua bán viết tay trước ngày 01/7/2014",
                    "Mua bán viết tay sau ngày 01/7/2014",
                    "Đất chưa có sổ đỏ, đang sử dụng ổn định",
                ],
            })

    # 6. Thuê nhà: chủ nhà đòi nhà / đuổi người thuê trước hạn
    if any(k in low for k in ("đuổi người thuê", "lấy lại nhà", "chấm dứt hợp đồng thuê")) and not any(
        k in low for k in ("chậm trả tiền", "nợ tiền thuê", "vi phạm", "sửa chữa")
    ):
        questions.append({
            "question": "Hợp đồng thuê nhà có thời hạn bao lâu và người thuê có vi phạm nghĩa vụ (như chậm trả tiền) không?",
            "quick_options": [
                "Người thuê không vi phạm, chủ nhà tự ý đòi lại",
                "Người thuê chậm trả tiền thuê trên 3 tháng",
            ],
        })

    # 7. Hình sự: tự vệ / phòng vệ chính đáng hoặc đánh nhau gây thương tích
    if any(k in low for k in ("tự vệ", "phòng vệ", "chống trả")) and any(
        k in low for k in ("thương tích", "chết người", "đánh", "xử lý")
    ):
        questions.append({
            "question": "Mức độ chống trả có tương xứng với hành vi tấn công không và tỷ lệ thương tích khoảng bao nhiêu?",
            "quick_options": [
                "Bị tấn công trước, chống trả tương xứng để tự vệ",
                "Chống trả quá mức cần thiết / có dùng hung khí",
                "Hoàn toàn vô ý, không thể lường trước hậu quả",
            ],
        })
    elif any(k in low for k in ("đánh nhau", "gây thương tích", "cố ý gây thương tích")) and "%" not in low:
        questions.append({
            "question": "Tỷ lệ tổn thương cơ thể (giám định thương tích) có từ 11% trở lên hoặc có dùng hung khí nguy hiểm không?",
            "quick_options": [
                "Thương tích dưới 11%, không dùng hung khí",
                "Thương tích dưới 11% nhưng có dùng hung khí",
                "Thương tích từ 11% trở lên",
            ],
        })

    # 8. Dân sự: vay tiền không có hợp đồng / tin nhắn chuyển khoản
    if any(k in low for k in ("đòi nợ", "vay tiền", "chuyển khoản")) and any(
        k in low for k in ("mất hợp đồng", "không có hợp đồng", "tin nhắn")
    ):
        questions.append({
            "question": "Khoản vay có ghi rõ nội dung cho vay khi chuyển khoản và đã quá hạn trả nợ chưa?",
            "quick_options": [
                "Có sao kê chuyển khoản + tin nhắn xác nhận nợ",
                "Chỉ chuyển khoản không ghi nội dung",
            ],
        })

    return questions[:2]
