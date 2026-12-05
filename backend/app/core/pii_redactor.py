"""Ẩn danh dữ liệu cá nhân (PII Redaction) tuân thủ Nghị định 13/2023/NĐ-CP về Bảo vệ dữ liệu cá nhân.

Tự động phát hiện và che các thông tin nhạy cảm trước khi gửi sang LLM bên thứ 3:
- Email cá nhân -> [EMAIL]
- Số điện thoại Việt Nam (03/05/07/08/09 hoặc +84...) -> [SO_DIEN_THOAI]
- Số CCCD / CMND (9 hoặc 12 chữ số đứng độc lập) -> [CCCD_CMND]
- Số tài khoản ngân hàng (đi kèm từ khóa STK / tài khoản) -> [SO_TAI_KHOAN]
- Biển số xe Việt Nam (vd: 30A-123.45, 51G-12345) -> [BIEN_SO_XE]

Bảo toàn tuyệt đối: số hiệu văn bản luật (45/2019/QH14, 168/2024/NĐ-CP), số tiền VNĐ (18.000.000), ngày tháng!
"""

from __future__ import annotations

import re
from typing import List, Tuple


RE_EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")

RE_VN_PHONE = re.compile(
    r"(?<!\d)(?:\+?84[\s.-]?|0)(?:3[2-9]|5[25689]|7[06-9]|8[1-9]|9[0-9])(?:[\s.-]?\d){7}(?!\d)"
)

RE_BANK_ACCOUNT = re.compile(
    r"((?:số\s+tài\s+khoản|stk|tk\s+ngân\s+hàng|tài\s+khoản)\s*[:#]?\s*)(\d{8,16})\b",
    re.IGNORECASE,
)

RE_CCCD_12 = re.compile(r"(?<![\d/.-])\b(0\d{11})\b(?![\d/.-])")
RE_CCCD_CONTEXT = re.compile(
    r"((?:cccd|cmnd|căn\s+cước|chứng\s+minh\s+nhân\s+dân|số\s+định\s+danh)\s*(?:số)?\s*[:#]?\s*)(\d{9,12})\b",
    re.IGNORECASE,
)

RE_LICENSE_PLATE = re.compile(
    r"\b(\d{2}[A-ZĐ]{1,2}\d?[\s-]\d{3}\.?\d{2})\b"
)


def redact_pii(text: str) -> Tuple[str, List[str]]:
    """Che toàn bộ dữ liệu cá nhân nhạy cảm trong chuỗi đầu vào.
    Trả về (redacted_text, detected_types).
    """
    if not text:
        return "", []

    out = text
    detected: List[str] = []

    def _mark(label: str) -> None:
        if label not in detected:
            detected.append(label)

    if RE_EMAIL.search(out):
        out = RE_EMAIL.sub("[EMAIL]", out)
        _mark("Email")

    if RE_BANK_ACCOUNT.search(out):
        out = RE_BANK_ACCOUNT.sub(r"\1[SO_TAI_KHOAN]", out)
        _mark("Số tài khoản")

    if RE_CCCD_CONTEXT.search(out):
        out = RE_CCCD_CONTEXT.sub(r"\1[CCCD_CMND]", out)
        _mark("CCCD/CMND")
    if RE_CCCD_12.search(out):
        out = RE_CCCD_12.sub("[CCCD_CMND]", out)
        _mark("CCCD/CMND")

    if RE_VN_PHONE.search(out):
        out = RE_VN_PHONE.sub("[SO_DIEN_THOAI]", out)
        _mark("Số điện thoại")

    if RE_LICENSE_PLATE.search(out):
        out = RE_LICENSE_PLATE.sub("[BIEN_SO_XE]", out)
        _mark("Biển số xe")

    return out, detected
