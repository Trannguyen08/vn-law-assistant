"""Trình tạo Đơn từ Pháp lý chuẩn thể thức Nghị định 30/2020/NĐ-CP xuất trực tiếp file Word (.DOCX)."""

from __future__ import annotations

import io
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from docx import Document as DocxDocument
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Cm, Pt

FORM_TEMPLATES: Dict[str, Dict[str, Any]] = {
    "khieu_nai_duoi_viec": {
        "id": "khieu_nai_duoi_viec",
        "title": "ĐƠN KHIẾU NẠI / YÊU CẦU BỒI THƯỜNG CHẤM DỨT HĐLĐ TRÁI PHÁP LUẬT",
        "short_name": "Đơn khiếu nại bị đuổi việc trái luật",
        "domain": "Lao động",
        "default_recipient": "Ban Giám đốc Công ty / Thanh tra Sở Lao động - Thương binh và Xã hội",
        "default_legal_basis": [
            "Bộ luật Lao động số 45/2019/QH14 (Điều 36, Điều 39, Điều 41, Điều 48)",
            "Nghị định 145/2020/NĐ-CP quy định chi tiết và hướng dẫn thi hành một số điều của Bộ luật Lao động",
        ],
        "default_requests": [
            "Hủy bỏ quyết định đơn phương chấm dứt hợp đồng lao động trái pháp luật hoặc thanh toán đủ các khoản bồi thường theo Điều 41 Bộ luật Lao động 2019.",
            "Thanh toán đầy đủ tiền lương, phụ cấp còn nợ và đóng bù BHXH, BHYT, BHTN cho những ngày không được làm việc.",
            "Hoàn tất thủ tục xác nhận thời gian đóng BHXH và trả lại đầy đủ giấy tờ gốc (nếu có) theo Điều 48 Bộ luật Lao động 2019.",
        ],
        "keywords": ["đuổi việc", "sa thải", "chấm dứt hợp đồng", "không báo trước", "bồi thường lao động", "nợ lương"],
    },
    "tranh_chap_thue_nha": {
        "id": "tranh_chap_thue_nha",
        "title": "ĐƠN YÊU CẦU THỰC HIỆN ĐÚNG HỢP ĐỒNG THUÊ NHÀ VÀ HOÀN TRẢ TIỀN CỌC",
        "short_name": "Đơn khiếu nại chủ nhà đuổi thuê / giữ cọc",
        "domain": "Nhà ở",
        "default_recipient": "Ông/Bà chủ cho thuê nhà và UBND phường/xã nơi có nhà cho thuê (hòa giải cơ sở)",
        "default_legal_basis": [
            "Luật Nhà ở số 27/2023/QH15 (quy định về đơn phương chấm dứt thực hiện hợp đồng thuê nhà ở)",
            "Bộ luật Dân sự số 91/2015/QH13 (Điều 328 về đặt cọc, Điều 428 về đơn phương chấm dứt thực hiện hợp đồng)",
        ],
        "default_requests": [
            "Chấm dứt ngay hành vi đơn phương buộc dọn ra khỏi nhà trái thỏa thuận hợp đồng và không báo trước đúng thời hạn luật định (ít nhất 30 ngày).",
            "Hoàn trả đầy đủ số tiền đặt cọc và bồi thường thiệt hại phát sinh (phạt cọc theo Điều 328 Bộ luật Dân sự 2015 nếu bên cho thuê vi phạm).",
        ],
        "keywords": ["thuê nhà", "chủ nhà", "đuổi người thuê", "tiền cọc", "đặt cọc", "phòng trọ"],
    },
    "don_ly_hon": {
        "id": "don_ly_hon",
        "title": "ĐƠN KHỞI KIỆN XIN LY HÔN, GIẢI QUYẾT QUYỀN NUÔI CON VÀ CHIA TÀI SẢN",
        "short_name": "Đơn xin ly hôn (quyền nuôi con & chia tài sản)",
        "domain": "Hôn nhân & Gia đình",
        "default_recipient": "Tòa án nhân dân quận/huyện nơi bị đơn cư trú, làm việc",
        "default_legal_basis": [
            "Luật Hôn nhân và Gia đình số 52/2014/QH13 (Điều 51, Điều 56, Điều 59, Điều 81, Điều 82)",
            "Bộ luật Tố tụng dân sự số 92/2015/QH13 (quy định về thẩm quyền và thủ tục khởi kiện vụ án hôn nhân gia đình)",
        ],
        "default_requests": [
            "Giải quyết cho tôi được ly hôn với người có thông tin nêu trên theo quy định pháp luật.",
            "Giải quyết quyền trực tiếp nuôi dưỡng con chung và nghĩa vụ cấp dưỡng bảo đảm quyền lợi mọi mặt của con theo Điều 81 Luật Hôn nhân và Gia đình 2014.",
            "Phân chia tài sản chung và nợ chung (nếu có) công bằng, hợp pháp theo Điều 59 Luật Hôn nhân và Gia đình 2014.",
        ],
        "keywords": ["ly hôn", "nuôi con", "chia tài sản", "vợ chồng", "cấp dưỡng"],
    },
    "khieu_nai_phat_giao_thong": {
        "id": "khieu_nai_phat_giao_thong",
        "title": "ĐƠN KHIẾU NẠI QUYẾT ĐỊNH XỬ PHẠT VI PHẠM HÀNH CHÍNH GIAO THÔNG",
        "short_name": "Đơn khiếu nại quyết định xử phạt giao thông",
        "domain": "Giao thông",
        "default_recipient": "Trưởng Công an / Thủ trưởng cơ quan đã ban hành Quyết định xử phạt vi phạm hành chính",
        "default_legal_basis": [
            "Luật Khiếu nại số 02/2011/QH13 (Điều 7, Điều 8, Điều 9 về quyền và thời hiệu khiếu nại)",
            "Luật Xử lý vi phạm hành chính số 15/2012/QH13 (sửa đổi, bổ sung năm 2020)",
            "Nghị định 168/2024/NĐ-CP quy định xử phạt vi phạm hành chính về trật tự, an toàn giao thông đường bộ",
        ],
        "default_requests": [
            "Xem xét lại toàn bộ hồ sơ, hình ảnh/chứng cứ và căn cứ áp dụng mức xử phạt đối với quyết định xử phạt nêu trên.",
            "Hủy bỏ hoặc điều chỉnh Quyết định xử phạt vi phạm hành chính cho đúng quy định pháp luật hiện hành.",
        ],
        "keywords": ["đèn đỏ", "giao thông", "phạt nguội", "nồng độ cồn", "giấy phép lái xe", "biên bản phạt"],
    },
    "khoi_kien_vay_no": {
        "id": "khoi_kien_vay_no",
        "title": "ĐƠN KHỞI KIỆN TRANH CHẤP HỢP ĐỒNG VAY TÀI SẢN",
        "short_name": "Đơn khởi kiện đòi nợ / tranh chấp hợp đồng vay",
        "domain": "Dân sự",
        "default_recipient": "Tòa án nhân dân quận/huyện nơi bị đơn cư trú",
        "default_legal_basis": [
            "Bộ luật Dân sự số 91/2015/QH13 (Điều 463, Điều 466 về nghĩa vụ trả nợ của bên vay, Điều 468 về lãi suất)",
            "Bộ luật Tố tụng dân sự số 92/2015/QH13 (Điều 189 về hình thức, nội dung đơn khởi kiện)",
        ],
        "default_requests": [
            "Buộc bên vay hoàn trả đầy đủ số tiền gốc đã vay theo đúng thỏa thuận.",
            "Buộc bên vay thanh toán tiền lãi phát sinh và lãi chậm trả đúng mức trần quy định tại Điều 468 Bộ luật Dân sự 2015.",
        ],
        "keywords": ["vay tiền", "đòi nợ", "lãi suất", "trả nợ", "mượn tiền", "bùng nợ"],
    },
}


def list_form_templates() -> List[Dict[str, Any]]:
    return [
        {
            "id": t["id"],
            "title": t["title"],
            "short_name": t["short_name"],
            "domain": t["domain"],
            "default_recipient": t["default_recipient"],
            "default_legal_basis": t["default_legal_basis"],
            "default_requests": t["default_requests"],
            "keywords": t["keywords"],
        }
        for t in FORM_TEMPLATES.values()
    ]


def suggest_template_for_question(question: str) -> Optional[str]:
    low = (question or "").lower()
    for tid, tpl in FORM_TEMPLATES.items():
        if any(kw in low for kw in tpl["keywords"]):
            return tid
    return None


def _set_run_font(run, size_pt: int = 13, bold: bool = False, italic: bool = False) -> None:
    run.font.name = "Times New Roman"
    run.font.size = Pt(size_pt)
    run.bold = bold
    run.italic = italic


def generate_legal_form_docx(
    template_id: str,
    *,
    sender_name: str,
    sender_id_number: str = "",
    sender_address: str = "",
    sender_phone: str = "",
    recipient: str = "",
    location: str = "TP. Hồ Chí Minh",
    incident_summary: str = "",
    custom_requests: Optional[List[str]] = None,
    verified_citations: Optional[List[str]] = None,
) -> Tuple[bytes, str]:
    """Sinh file Word .DOCX chuẩn thể thức văn bản hành chính theo Nghị định 30/2020/NĐ-CP."""
    tpl = FORM_TEMPLATES.get(template_id)
    if not tpl:
        raise ValueError(f"Mẫu đơn không hợp lệ: {template_id}")

    doc = DocxDocument()
    # Căn lề chuẩn Nghị định 30/2020/NĐ-CP (Trên 2cm, Dưới 2cm, Trái 3cm, Phải 1.5cm)
    for sec in doc.sections:
        sec.top_margin = Cm(2.0)
        sec.bottom_margin = Cm(2.0)
        sec.left_margin = Cm(3.0)
        sec.right_margin = Cm(1.5)

    # 1. Quốc hiệu & Tiêu ngữ
    p_qh = doc.add_paragraph()
    p_qh.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_qh.paragraph_format.space_after = Pt(2)
    _set_run_font(p_qh.add_run("CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM"), size_pt=13, bold=True)

    p_tn = doc.add_paragraph()
    p_tn.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_tn.paragraph_format.space_after = Pt(2)
    _set_run_font(p_tn.add_run("Độc lập - Tự do - Hạnh phúc"), size_pt=13, bold=True)

    p_line = doc.add_paragraph()
    p_line.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_line.paragraph_format.space_after = Pt(10)
    _set_run_font(p_line.add_run("───────────────"), size_pt=11, bold=False)

    # 2. Địa danh, ngày tháng năm
    now = datetime.now()
    p_date = doc.add_paragraph()
    p_date.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    p_date.paragraph_format.space_after = Pt(12)
    _set_run_font(
        p_date.add_run(f"{location or 'Việt Nam'}, ngày {now.day:02d} tháng {now.month:02d} năm {now.year}"),
        size_pt=13,
        italic=True,
    )

    # 3. Tên đơn
    p_title = doc.add_paragraph()
    p_title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_title.paragraph_format.space_after = Pt(12)
    _set_run_font(p_title.add_run(tpl["title"]), size_pt=14, bold=True)

    # 4. Kính gửi
    p_kg = doc.add_paragraph()
    p_kg.paragraph_format.space_after = Pt(8)
    _set_run_font(p_kg.add_run("Kính gửi: "), size_pt=13, bold=True)
    _set_run_font(p_kg.add_run((recipient or tpl["default_recipient"]).strip()), size_pt=13, bold=False)

    # 5. Thông tin người làm đơn
    p_h1 = doc.add_paragraph()
    p_h1.paragraph_format.space_before = Pt(6)
    p_h1.paragraph_format.space_after = Pt(4)
    _set_run_font(p_h1.add_run("I. THÔNG TIN NGƯỜI LÀM ĐƠN"), size_pt=13, bold=True)

    info_lines = [
        ("Họ và tên: ", sender_name.strip() or "..........................................................."),
        ("Số CCCD/CMND: ", sender_id_number.strip() or "..........................................................."),
        ("Địa chỉ liên hệ: ", sender_address.strip() or "..........................................................."),
        ("Số điện thoại: ", sender_phone.strip() or "..........................................................."),
    ]
    for k, v in info_lines:
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(3)
        _set_run_font(p.add_run(f"- {k}"), size_pt=13, bold=True)
        _set_run_font(p.add_run(v), size_pt=13)

    # 6. Nội dung sự việc
    p_h2 = doc.add_paragraph()
    p_h2.paragraph_format.space_before = Pt(8)
    p_h2.paragraph_format.space_after = Pt(4)
    _set_run_font(p_h2.add_run("II. NỘI DUNG SỰ VIỆC"), size_pt=13, bold=True)

    p_body = doc.add_paragraph()
    p_body.paragraph_format.space_after = Pt(6)
    p_body.paragraph_format.line_spacing = 1.25
    summary_txt = (incident_summary or "").strip() or (
        "Tôi làm đơn này kính đề nghị Quý cơ quan xem xét, giải quyết vụ việc liên quan đến quyền và lợi ích hợp pháp của tôi theo đúng quy định pháp luật hiện hành."
    )
    _set_run_font(p_body.add_run(summary_txt), size_pt=13)

    # 7. Căn cứ pháp lý (kết hợp căn cứ chuẩn + trích dẫn xác thực từ RAG)
    p_h3 = doc.add_paragraph()
    p_h3.paragraph_format.space_before = Pt(8)
    p_h3.paragraph_format.space_after = Pt(4)
    _set_run_font(p_h3.add_run("III. CĂN CỨ PHÁP LÝ ÁP DỤNG"), size_pt=13, bold=True)

    basis_list = list(dict.fromkeys([*(verified_citations or []), *tpl["default_legal_basis"]]))
    for b in basis_list[:6]:
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(3)
        _set_run_font(p.add_run(f"- {b}"), size_pt=13)

    # 8. Yêu cầu giải quyết
    p_h4 = doc.add_paragraph()
    p_h4.paragraph_format.space_before = Pt(8)
    p_h4.paragraph_format.space_after = Pt(4)
    _set_run_font(p_h4.add_run("IV. YÊU CẦU GIẢI QUYẾT"), size_pt=13, bold=True)

    reqs = [r.strip() for r in (custom_requests or []) if r and r.strip()] or tpl["default_requests"]
    for idx, req_line in enumerate(reqs, start=1):
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(4)
        _set_run_font(p.add_run(f"{idx}. {req_line}"), size_pt=13)

    # 9. Cam đoan & Chữ ký
    p_cam = doc.add_paragraph()
    p_cam.paragraph_format.space_before = Pt(8)
    p_cam.paragraph_format.space_after = Pt(12)
    _set_run_font(
        p_cam.add_run(
            "Tôi xin cam đoan những nội dung trình bày trên đây là hoàn toàn đúng sự thật và chịu trách nhiệm trước pháp luật. "
            "Kính mong Quý cơ quan xem xét, giải quyết để bảo vệ quyền và lợi ích hợp pháp của tôi."
        ),
        size_pt=13,
        italic=True,
    )

    p_sig = doc.add_paragraph()
    p_sig.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    p_sig.paragraph_format.space_after = Pt(2)
    _set_run_font(p_sig.add_run("NGƯỜI LÀM ĐƠN"), size_pt=13, bold=True)

    p_sig2 = doc.add_paragraph()
    p_sig2.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    p_sig2.paragraph_format.space_after = Pt(36)
    _set_run_font(p_sig2.add_run("(Ký và ghi rõ họ tên)"), size_pt=12, italic=True)

    p_sig3 = doc.add_paragraph()
    p_sig3.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    _set_run_font(p_sig3.add_run(sender_name.strip() or ""), size_pt=13, bold=True)

    buf = io.BytesIO()
    doc.save(buf)
    filename = f"{template_id}_{now.strftime('%Y%m%d')}.docx"
    return buf.getvalue(), filename
