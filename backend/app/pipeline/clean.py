"""Module làm sạch văn bản pháp luật tiếng Việt."""

from __future__ import annotations

import re
import unicodedata
from bs4 import BeautifulSoup

ZERO_WIDTH_RE = re.compile(r"[\u200b\u200c\u200d\ufeff\u00ad\u2060]")
MULTI_SPACE_RE = re.compile(r"[ \t\f\v]+")
MULTI_NEWLINE_RE = re.compile(r"\n{3,}")

# Sửa lỗi số Điều/Chương/Mục bị ngắt dòng bất thường (kể cả khi có khoảng trắng đầu dòng)
BROKEN_ARTICLE_RE = re.compile(r"(?im)^[ \t]*(Điều)[ \t]*\n+[ \t]*(\d+[a-z]?)[ \t]*([\.:])?")
BROKEN_CHAPTER_RE = re.compile(r"(?im)^[ \t]*(Chương|CHƯƠNG)[ \t]*\n+[ \t]*([IVXLC]+|\d+)")
BROKEN_SECTION_RE = re.compile(r"(?im)^[ \t]*(Mục|MỤC)[ \t]*\n+[ \t]*(\d+)")

# Dòng nhiễu phổ biến từ trang web văn bản
NOISE_LINE_PATTERNS = [
    re.compile(r"(?i)^\s*(in văn bản|tải về|download|lượt xem|chia sẻ|facebook|zalo)\s*:?.*$"),
    re.compile(r"(?i)^\s*(vbpl\.vn|cơ sở dữ liệu quốc gia về văn bản pháp luật)\s*$"),
    re.compile(r"^\s*[-_=*]{4,}\s*$"),
]


def strip_html(raw: str) -> str:
    """Loại bỏ HTML nếu đầu vào còn chứa thẻ."""
    if not raw:
        return ""
    if "<" in raw and ">" in raw:
        soup = BeautifulSoup(raw, "lxml")
        for tag in soup(["script", "style", "noscript", "iframe", "nav", "footer", "aside"]):
            tag.decompose()
        for br in soup.find_all("br"):
            br.replace_with("\n")
        for blk in soup.find_all(["p", "div", "li", "tr", "h1", "h2", "h3", "h4"]):
            blk.insert_before("\n")
            blk.insert_after("\n")
        return soup.get_text()
    return raw


def clean_legal_text(raw_text: str) -> str:
    """
    Làm sạch văn bản pháp luật:
    - Bỏ HTML thừa (nếu có)
    - Chuẩn hóa Unicode NFC
    - Xóa ký tự zero-width / điều khiển ẩn
    - Chuẩn hóa khoảng trắng, xuống dòng, dấu câu
    - Sửa lỗi cấu trúc: số Điều/Chương bị ngắt dòng, bullet lẫn lộn
    """
    if not raw_text:
        return ""

    text = strip_html(raw_text)

    # 1. Chuẩn hóa Unicode NFC
    text = unicodedata.normalize("NFC", text)

    # 2. Thay non-breaking space và ký tự ẩn
    text = text.replace("\xa0", " ").replace("\r\n", "\n").replace("\r", "\n")
    text = ZERO_WIDTH_RE.sub("", text)
    # Chuẩn hóa dấu ngoặc kép, gạch ngang
    text = text.replace("“", '"').replace("”", '"').replace("–", "-").replace("—", "-")

    # 3. Sửa lỗi ngắt dòng giữa 'Điều' và số điều
    text = BROKEN_ARTICLE_RE.sub(lambda m: f"Điều {m.group(2)}{m.group(3) or '.'}", text)
    text = BROKEN_CHAPTER_RE.sub(lambda m: f"Chương {m.group(2)}", text)
    text = BROKEN_SECTION_RE.sub(lambda m: f"Mục {m.group(2)}", text)

    # 4. Làm sạch từng dòng
    cleaned_lines = []
    for line in text.split("\n"):
        line = MULTI_SPACE_RE.sub(" ", line).strip()
        if not line:
            cleaned_lines.append("")
            continue
        if any(pat.match(line) for pat in NOISE_LINE_PATTERNS):
            continue
        # Chuẩn hóa bullet hỗn hợp (•, ▪, ●) thành dấu gạch ngang
        line = re.sub(r"^[•▪●]\s*", "- ", line)
        # Khoảng trắng trước dấu chấm/phẩy
        line = re.sub(r"\s+([,.;:?!])", r"\1", line)
        cleaned_lines.append(line)

    result = "\n".join(cleaned_lines)
    result = MULTI_NEWLINE_RE.sub("\n\n", result).strip()
    return result
