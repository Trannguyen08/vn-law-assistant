"""Dịch vụ tải lên & phân tích tài liệu người dùng (Plan 5 — PDF / DOCX / Ảnh chụp hợp đồng, biên bản).

Quy trình an toàn:
1. Kiểm tra định dạng (pdf, docx, png, jpg, jpeg, webp) & dung lượng (<= 5MB).
2. Trích xuất văn bản:
   - PDF: PyMuPDF text layer + fallback RapidOCR nếu là PDF scan (tối đa 5 trang đầu để phản hồi nhanh).
   - DOCX: python-docx đọc toàn bộ đoạn văn & bảng.
   - Ảnh (PNG/JPG/WEBP): RapidOCR.
3. Tự động chạy PII Redaction (Nghị định 13/2023/NĐ-CP) trước khi phân tích.
4. Suy luận loại tài liệu & câu hỏi trọng tâm để gửi sang RAG đối chiếu điều khoản rủi ro với kho 1.802 luật.
"""

from __future__ import annotations

import io
import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Tuple

from app.core.pii_redactor import redact_pii

logger = logging.getLogger(__name__)

MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB
ALLOWED_EXTENSIONS = {".pdf", ".docx", ".png", ".jpg", ".jpeg", ".webp"}


def validate_uploaded_file(filename: str, size_bytes: int) -> Tuple[bool, str]:
    ext = Path(filename or "").suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        return False, f"Định dạng '{ext or 'không xác định'}' không được hỗ trợ. Chỉ chấp nhận: PDF, DOCX, PNG, JPG, WEBP."
    if size_bytes <= 0:
        return False, "Tệp tải lên đang trống."
    if size_bytes > MAX_UPLOAD_BYTES:
        return False, f"Dung lượng tệp vượt quá giới hạn 5MB ({size_bytes / (1024 * 1024):.1f}MB)."
    return True, ext


def _ocr_image_bytes(img_bytes: bytes) -> str:
    try:
        from rapidocr_onnxruntime import RapidOCR

        ocr = RapidOCR()
        res, _ = ocr(img_bytes)
        if not res:
            return ""
        return "\n".join(line[1] for line in res if line and len(line) >= 2 and line[1])
    except Exception as exc:
        logger.warning("RapidOCR không khả dụng khi đọc file upload: %s", exc)
        return ""


def extract_text_from_upload(filename: str, content: bytes) -> Dict[str, Any]:
    """Trích xuất văn bản từ file upload (PDF/DOCX/Ảnh) + tự động che PII theo NĐ 13/2023/NĐ-CP."""
    ok, ext_or_err = validate_uploaded_file(filename, len(content))
    if not ok:
        raise ValueError(ext_or_err)
    ext = ext_or_err

    raw_text = ""
    method = "text"

    if ext == ".pdf":
        import pymupdf

        doc = pymupdf.open(stream=content, filetype="pdf")
        pages_text: List[str] = []
        for idx in range(min(len(doc), 15)):
            t = (doc[idx].get_text("text") or "").strip()
            if t:
                pages_text.append(t)
        raw_text = "\n\n".join(pages_text).strip()
        if len(raw_text) < 80 and len(doc) > 0:
            # PDF scan -> OCR tối đa 4 trang đầu
            method = "pdf_ocr"
            ocr_pages = []
            for idx in range(min(len(doc), 4)):
                pix = doc[idx].get_pixmap(dpi=120)
                ot = _ocr_image_bytes(pix.tobytes("png"))
                if ot:
                    ocr_pages.append(ot)
            raw_text = "\n\n".join(ocr_pages).strip()
        else:
            method = "pdf_text"
        doc.close()

    elif ext == ".docx":
        import docx

        d = docx.Document(io.BytesIO(content))
        parts = [p.text.strip() for p in d.paragraphs if p.text and p.text.strip()]
        for tbl in d.tables:
            for row in tbl.rows:
                row_txt = " | ".join(c.text.strip() for c in row.cells if c.text and c.text.strip())
                if row_txt:
                    parts.append(row_txt)
        raw_text = "\n".join(parts).strip()
        method = "docx_text"

    else:
        raw_text = _ocr_image_bytes(content).strip()
        method = "image_ocr"

    raw_text = re.sub(r"\n{3,}", "\n\n", raw_text).strip()
    redacted_text, pii_types = redact_pii(raw_text)

    # Suy luận chủ đề tài liệu để RAG tìm đúng luật đối chiếu
    low = redacted_text.lower()
    if any(k in low for k in ("hợp đồng lao động", "thử việc", "người sử dụng lao động", "tiền lương")):
        doc_type_hint = "Hợp đồng lao động"
        search_focus = "hợp đồng lao động thời gian thử việc tiền lương bảo hiểm xã hội chấm dứt hợp đồng"
    elif any(k in low for k in ("thuê nhà", "bên cho thuê", "bên thuê", "tiền cọc")):
        doc_type_hint = "Hợp đồng thuê nhà"
        search_focus = "hợp đồng thuê nhà ở quyền nghĩa vụ đơn phương chấm dứt hợp đồng thuê nhà"
    elif any(k in low for k in ("vay tiền", "hợp đồng vay", "lãi suất")):
        doc_type_hint = "Hợp đồng vay tài sản"
        search_focus = "hợp đồng vay tài sản lãi suất vay tối đa 20% Điều 468 Bộ luật Dân sự"
    elif any(k in low for k in ("biên bản vi phạm", "xử phạt vi phạm hành chính", "cảnh sát giao thông")):
        doc_type_hint = "Biên bản xử phạt vi phạm hành chính"
        search_focus = "xử phạt vi phạm hành chính thẩm quyền lập biên bản mức phạt quyền khiếu nại"
    else:
        doc_type_hint = "Tài liệu / Hợp đồng pháp lý"
        search_focus = redacted_text[:280]

    return {
        "filename": filename,
        "ext": ext,
        "method": method,
        "doc_type_hint": doc_type_hint,
        "search_focus": search_focus,
        "extracted_chars": len(redacted_text),
        "redacted_text": redacted_text[:6000],
        "pii_redacted_types": pii_types,
    }
