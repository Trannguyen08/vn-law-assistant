"""Trình tạo Đơn từ Pháp lý chuẩn thể thức Nghị định 30/2020/NĐ-CP xuất trực tiếp file Word (.DOCX)."""

from __future__ import annotations

import io
import re
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from docx import Document as DocxDocument
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Cm, Pt
from sqlalchemy.orm import Session

from app.models.db_models import Document, LegalNode

FORM_TEMPLATES: Dict[str, Dict[str, Any]] = {
    "khieu_nai_duoi_viec": {
        "id": "khieu_nai_duoi_viec",
        "title": "ĐƠN KHIẾU NẠI / YÊU CẦU BỒI THƯỜNG CHẤM DỨT HĐLĐ TRÁI PHÁP LUẬT",
        "short_name": "Đơn khiếu nại bị đuổi việc trái luật",
        "domain": "Lao động",
        "default_recipient": "Ban Giám đốc Công ty / Thanh tra Sở Lao động - Thương binh và Xã hội",
        "default_legal_basis": [
            {
                "citation": "Điều 36, Bộ luật Lao động số 45/2019/QH14 (Quyền đơn phương chấm dứt HĐLĐ của người sử dụng lao động)",
                "content": "Người sử dụng lao động chỉ được đơn phương chấm dứt hợp đồng lao động khi có căn cứ luật định và phải báo trước ít nhất 45 ngày đối với hợp đồng không xác định thời hạn, ít nhất 30 ngày đối với hợp đồng xác định thời hạn từ 12 tháng đến 36 tháng.",
            },
            {
                "citation": "Điều 41, Bộ luật Lao động số 45/2019/QH14 (Nghĩa vụ của người sử dụng lao động khi đơn phương chấm dứt HĐLĐ trái pháp luật)",
                "content": "Phải nhận người lao động trở lại làm việc; trả tiền lương, đóng BHXH, BHYT, BHTN trong những ngày không được làm việc và trả thêm ít nhất 02 tháng tiền lương theo HĐLĐ. Trường hợp vi phạm thời hạn báo trước phải trả thêm một khoản tiền tương ứng với tiền lương theo hợp đồng trong những ngày không báo trước.",
            },
            {
                "citation": "Điều 48, Bộ luật Lao động số 45/2019/QH14 (Trách nhiệm khi chấm dứt HĐLĐ)",
                "content": "Trong thời hạn 14 ngày làm việc kể từ ngày chấm dứt HĐLĐ, hai bên có trách nhiệm thanh toán đầy đủ các khoản tiền có liên quan đến quyền lợi của mỗi bên; người sử dụng lao động có trách nhiệm hoàn thành thủ tục xác nhận thời gian đóng BHXH, BHTN và trả lại bản chính giấy tờ đã giữ của người lao động.",
            },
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
            {
                "citation": "Điều 172, Luật Nhà ở số 27/2023/QH15 (Đơn phương chấm dứt thực hiện hợp đồng thuê nhà ở)",
                "content": "Trong thời hạn thuê nhà ở theo thỏa thuận trong hợp đồng, bên cho thuê không được đơn phương chấm dứt hợp đồng và thu hồi nhà ở đang cho thuê, trừ trường hợp pháp luật quy định. Bên đơn phương chấm dứt hợp đồng thuê nhà ở phải thông báo bằng văn bản cho bên kia biết trước ít nhất 30 ngày, trừ trường hợp các bên có thỏa thuận khác; nếu vi phạm gây thiệt hại thì phải bồi thường theo quy định của pháp luật.",
            },
            {
                "citation": "Điều 328, Bộ luật Dân sự số 91/2015/QH13 (Đặt cọc)",
                "content": "Nếu bên nhận đặt cọc từ chối việc giao kết, thực hiện hợp đồng thì phải trả cho bên đặt cọc tài sản đặt cọc và một khoản tiền tương đương giá trị tài sản đặt cọc, trừ trường hợp có thỏa thuận khác.",
            },
            {
                "citation": "Điều 428, Bộ luật Dân sự số 91/2015/QH13 (Đơn phương chấm dứt thực hiện hợp đồng)",
                "content": "Bên đơn phương chấm dứt thực hiện hợp đồng phải thông báo ngay cho bên kia biết; nếu không thông báo mà gây thiệt hại thì phải bồi thường. Bên vi phạm nghĩa vụ gây thiệt hại phải bồi thường toàn bộ thiệt hại phát sinh cho bên bị vi phạm.",
            },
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
            {
                "citation": "Điều 56, Luật Hôn nhân và Gia đình số 52/2014/QH13 (Ly hôn theo yêu cầu của một bên)",
                "content": "Khi vợ hoặc chồng yêu cầu ly hôn mà hòa giải tại Tòa án không thành thì Tòa án giải quyết cho ly hôn nếu có căn cứ về việc vợ, chồng có hành vi bạo lực gia đình hoặc vi phạm nghiêm trọng quyền, nghĩa vụ làm cho hôn nhân lâm vào tình trạng trầm trọng, đời sống chung không thể kéo dài, mục đích của hôn nhân không đạt được.",
            },
            {
                "citation": "Điều 59, Luật Hôn nhân và Gia đình số 52/2014/QH13 (Nguyên tắc giải quyết tài sản của vợ chồng khi ly hôn)",
                "content": "Tài sản chung của vợ chồng được chia đôi nhưng có tính đến hoàn cảnh gia đình, công sức đóng góp vào việc tạo lập, duy trì và phát triển khối tài sản chung, lỗi của mỗi bên và bảo vệ lợi ích chính đáng của vợ, con chưa thành niên.",
            },
            {
                "citation": "Điều 81, Luật Hôn nhân và Gia đình số 52/2014/QH13 (Việc trông nom, chăm sóc, nuôi dưỡng, giáo dục con sau khi ly hôn)",
                "content": "Vợ, chồng thỏa thuận về người trực tiếp nuôi con; nếu không thỏa thuận được thì Tòa án quyết định giao con cho một bên căn cứ vào quyền lợi về mọi mặt của con. Con dưới 36 tháng tuổi được giao cho mẹ trực tiếp nuôi (trừ trường hợp người mẹ không đủ điều kiện); con từ đủ 07 tuổi trở lên phải xem xét nguyện vọng của con.",
            },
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
            {
                "citation": "Điều 7 & Điều 9, Luật Khiếu nại số 02/2011/QH13 (Quyền và thời hiệu khiếu nại)",
                "content": "Công dân có quyền khiếu nại quyết định hành chính, hành vi hành chính khi có căn cứ cho rằng quyết định, hành vi đó là trái pháp luật, xâm phạm trực tiếp đến quyền, lợi ích hợp pháp của mình. Thời hiệu khiếu nại là 90 ngày kể từ ngày nhận được quyết định hành chính.",
            },
            {
                "citation": "Nghị định số 168/2024/NĐ-CP (Xử phạt vi phạm hành chính về trật tự, an toàn giao thông đường bộ)",
                "content": "Quy định cụ thể hành vi vi phạm, khung tiền phạt, hình thức xử phạt bổ sung và mức trừ điểm giấy phép lái xe; việc xử phạt phải đúng người, đúng hành vi, đúng thẩm quyền và có chứng cứ, hình ảnh hợp pháp.",
            },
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
            {
                "citation": "Điều 463 & Điều 466, Bộ luật Dân sự số 91/2015/QH13 (Hợp đồng vay tài sản & Nghĩa vụ trả nợ của bên vay)",
                "content": "Bên vay tài sản là tiền thì phải trả đủ tiền khi đến hạn. Trường hợp vay có lãi mà khi đến hạn bên vay không trả hoặc trả không đầy đủ thì phải trả lãi trên nợ gốc theo lãi suất thỏa thuận trong hợp đồng tương ứng với thời hạn vay mà đến hạn chưa trả và lãi trên nợ gốc quá hạn bằng 150% lãi suất vay theo hợp đồng.",
            },
            {
                "citation": "Điều 468, Bộ luật Dân sự số 91/2015/QH13 (Lãi suất)",
                "content": "Lãi suất vay do các bên thỏa thuận nhưng không được vượt quá 20%/năm của khoản tiền vay, trừ trường hợp luật khác có liên quan quy định khác.",
            },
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


def _lookup_article_content_from_db(db: Optional[Session], citation_label: str) -> str:
    """Tra cứu nhanh nội dung thật của Điều luật từ PostgreSQL theo số hiệu & số Điều trong chuỗi trích dẫn."""
    if db is None or not citation_label:
        return ""
    m_dieu = re.search(r"Điều\s+(\d+[a-z]?)", citation_label, re.IGNORECASE)
    m_sh = re.search(r"\b(\d+/\d{4}/[A-ZĐ0-9\-]+)\b", citation_label, re.IGNORECASE)
    if not m_dieu or not m_sh:
        return ""
    dieu_so = m_dieu.group(1).strip()
    so_hieu = m_sh.group(1).strip()
    doc = db.query(Document.id).filter(Document.so_hieu == so_hieu).first()
    if not doc:
        return ""
    node = (
        db.query(LegalNode)
        .filter(LegalNode.document_id == doc[0], LegalNode.level == "dieu", LegalNode.so_thu_tu == dieu_so)
        .first()
    )
    if not node:
        return ""
    kids = (
        db.query(LegalNode.so_thu_tu, LegalNode.noi_dung)
        .filter(LegalNode.parent_id == node.id, LegalNode.level == "khoan")
        .order_by(LegalNode.thu_tu.asc())
        .limit(4)
        .all()
    )
    parts: List[str] = []
    if node.tieu_de:
        parts.append(f"{node.tieu_de.strip().rstrip('.')}.")
    if node.noi_dung:
        parts.append(node.noi_dung.strip())
    for k_so, k_nd in kids:
        if k_nd and k_nd.strip():
            parts.append(f"{k_so}. {k_nd.strip()}")
    full = re.sub(r"\s+", " ", " ".join(parts)).strip()
    return (full[:520] + "...") if len(full) > 520 else full


def _is_relevant_citation_for_template(tpl: Dict[str, Any], citation_text: str) -> bool:
    """Lọc bỏ trích dẫn nhiễu lạc lĩnh vực (vd: không chèn 'người giúp việc gia đình' vào đơn thuê nhà)."""
    low = (citation_text or "").lower()
    domain_hints: Dict[str, Tuple[str, ...]] = {
        "khieu_nai_duoi_viec": ("lao động", "45/2019/qh14", "145/2020", "bảo hiểm xã hội", "việc làm", "hợp đồng lao động"),
        "tranh_chap_thue_nha": ("nhà ở", "27/2023/qh15", "65/2014/qh13", "dân sự", "91/2015/qh13", "đặt cọc", "thuê nhà", "bất động sản"),
        "don_ly_hon": ("hôn nhân", "52/2014/qh13", "tố tụng dân sự", "92/2015/qh13", "ly hôn", "nuôi con"),
        "khieu_nai_phat_giao_thong": ("giao thông", "168/2024", "100/2019", "khiếu nại", "xử lý vi phạm hành chính", "đường bộ"),
        "khoi_kien_vay_no": ("dân sự", "91/2015/qh13", "tố tụng dân sự", "92/2015/qh13", "vay", "lãi suất"),
    }
    hints = domain_hints.get(tpl["id"])
    if not hints:
        return True
    return any(h in low for h in hints)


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
    verified_citations: Optional[List[Any]] = None,
    db: Optional[Session] = None,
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

    # 7. Căn cứ pháp lý (Ghi rõ tên Điều/Luật KÈM NỘI DUNG QUY ĐỊNH cụ thể, lọc bỏ trích dẫn lạc lĩnh vực)
    p_h3 = doc.add_paragraph()
    p_h3.paragraph_format.space_before = Pt(8)
    p_h3.paragraph_format.space_after = Pt(4)
    _set_run_font(p_h3.add_run("III. CĂN CỨ PHÁP LÝ ÁP DỤNG"), size_pt=13, bold=True)

    basis_entries: List[Dict[str, str]] = []
    seen_cites: set[str] = set()

    for item in (verified_citations or []):
        if isinstance(item, dict):
            c_title = (item.get("citation") or "").strip()
            c_body = re.sub(r"\s+", " ", (item.get("content") or item.get("snippet") or "").strip())
        else:
            c_title = str(item or "").strip()
            c_body = ""
        if not c_title or not _is_relevant_citation_for_template(tpl, c_title):
            continue
        if not c_body:
            c_body = _lookup_article_content_from_db(db, c_title)
        if len(c_body) > 520:
            c_body = c_body[:520].rstrip() + "..."
        key = c_title.lower()
        if key not in seen_cites:
            seen_cites.add(key)
            basis_entries.append({"citation": c_title, "content": c_body})

    for def_item in tpl["default_legal_basis"]:
        c_title = def_item["citation"] if isinstance(def_item, dict) else str(def_item)
        c_body = def_item.get("content", "") if isinstance(def_item, dict) else ""
        key = c_title.lower()
        if key not in seen_cites:
            seen_cites.add(key)
            basis_entries.append({"citation": c_title, "content": c_body})

    for idx_b, entry in enumerate(basis_entries[:5], start=1):
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(5)
        p.paragraph_format.line_spacing = 1.2
        _set_run_font(p.add_run(f"{idx_b}. {entry['citation']}"), size_pt=13, bold=True)
        if entry.get("content"):
            _set_run_font(p.add_run(": "), size_pt=13, bold=True)
            _set_run_font(p.add_run(entry["content"]), size_pt=13, bold=False)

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


def generate_legal_form_preview_html(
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
    verified_citations: Optional[List[Any]] = None,
    db: Optional[Session] = None,
) -> str:
    """Sinh trang HTML xem trước khổ A4 chuẩn thể thức Nghị định 30/2020/NĐ-CP để mở trên tab mới."""
    from html import escape as esc

    tpl = FORM_TEMPLATES.get(template_id)
    if not tpl:
        raise ValueError(f"Mẫu đơn không hợp lệ: {template_id}")

    now = datetime.now()
    basis_entries: List[Dict[str, str]] = []
    seen_cites: set[str] = set()
    for item in (verified_citations or []):
        if isinstance(item, dict):
            c_title = (item.get("citation") or "").strip()
            c_body = re.sub(r"\s+", " ", (item.get("content") or item.get("snippet") or "").strip())
        else:
            c_title = str(item or "").strip()
            c_body = ""
        if not c_title or not _is_relevant_citation_for_template(tpl, c_title):
            continue
        if not c_body:
            c_body = _lookup_article_content_from_db(db, c_title)
        if len(c_body) > 520:
            c_body = c_body[:520].rstrip() + "..."
        key = c_title.lower()
        if key not in seen_cites:
            seen_cites.add(key)
            basis_entries.append({"citation": c_title, "content": c_body})

    for def_item in tpl["default_legal_basis"]:
        c_title = def_item["citation"] if isinstance(def_item, dict) else str(def_item)
        c_body = def_item.get("content", "") if isinstance(def_item, dict) else ""
        key = c_title.lower()
        if key not in seen_cites:
            seen_cites.add(key)
            basis_entries.append({"citation": c_title, "content": c_body})

    reqs = [r.strip() for r in (custom_requests or []) if r and r.strip()] or tpl["default_requests"]
    summary_txt = (incident_summary or "").strip() or (
        "Tôi làm đơn này kính đề nghị Quý cơ quan xem xét, giải quyết vụ việc liên quan đến quyền và lợi ích hợp pháp của tôi theo đúng quy định pháp luật hiện hành."
    )

    basis_html = "".join(
        f"<p style='margin:6px 0;text-align:justify;'><strong>{i}. {esc(b['citation'])}</strong>"
        + (f": {esc(b['content'])}" if b.get("content") else "")
        + "</p>"
        for i, b in enumerate(basis_entries[:5], start=1)
    )
    reqs_html = "".join(
        f"<p style='margin:5px 0;text-align:justify;'>{i}. {esc(r)}</p>" for i, r in enumerate(reqs, start=1)
    )

    return f"""<!DOCTYPE html>
<html lang="vi">
<head>
<meta charset="utf-8" />
<title>Xem trước — {esc(tpl['short_name'])}</title>
<style>
  body {{ background: #e2e8f0; margin: 0; padding: 24px; font-family: 'Times New Roman', Times, serif; color: #111; }}
  .toolbar {{ max-width: 820px; margin: 0 auto 14px auto; display: flex; justify-content: space-between; align-items: center; font-family: system-ui, sans-serif; }}
  .btn {{ background: #059669; color: #fff; border: none; padding: 8px 16px; border-radius: 8px; font-weight: 600; cursor: pointer; font-size: 13px; }}
  .sheet {{ max-width: 820px; min-height: 1120px; margin: 0 auto; background: #fff; padding: 56px 56px 64px 85px; box-shadow: 0 10px 30px rgba(0,0,0,0.12); font-size: 13.5pt; line-height: 1.45; box-sizing: border-box; }}
  @media print {{ body {{ background: #fff; padding: 0; }} .toolbar {{ display: none; }} .sheet {{ box-shadow: none; padding: 20mm 15mm 20mm 30mm; }} }}
</style>
</head>
<body>
  <div class="toolbar">
    <span style="font-size:13px;color:#334155;font-weight:600;">Xem trước Đơn từ chuẩn Nghị định 30/2020/NĐ-CP</span>
    <button class="btn" onclick="window.print()">In / Lưu PDF</button>
  </div>
  <div class="sheet">
    <div style="text-align:center;font-weight:bold;">CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM</div>
    <div style="text-align:center;font-weight:bold;">Độc lập - Tự do - Hạnh phúc</div>
    <div style="text-align:center;margin-bottom:14px;">───────────────</div>
    <div style="text-align:right;font-style:italic;margin-bottom:18px;">{esc(location or 'Việt Nam')}, ngày {now.day:02d} tháng {now.month:02d} năm {now.year}</div>
    <h2 style="text-align:center;font-size:15pt;margin:0 0 16px 0;">{esc(tpl['title'])}</h2>
    <p><strong>Kính gửi:</strong> {esc((recipient or tpl['default_recipient']).strip())}</p>
    <p style="font-weight:bold;margin-top:14px;">I. THÔNG TIN NGƯỜI LÀM ĐƠN</p>
    <p style="margin:4px 0;">- <strong>Họ và tên:</strong> {esc(sender_name.strip() or '........................................')}</p>
    <p style="margin:4px 0;">- <strong>Số CCCD/CMND:</strong> {esc(sender_id_number.strip() or '........................................')}</p>
    <p style="margin:4px 0;">- <strong>Địa chỉ liên hệ:</strong> {esc(sender_address.strip() or '........................................')}</p>
    <p style="margin:4px 0;">- <strong>Số điện thoại:</strong> {esc(sender_phone.strip() or '........................................')}</p>
    <p style="font-weight:bold;margin-top:14px;">II. NỘI DUNG SỰ VIỆC</p>
    <p style="text-align:justify;">{esc(summary_txt)}</p>
    <p style="font-weight:bold;margin-top:14px;">III. CĂN CỨ PHÁP LÝ ÁP DỤNG</p>
    {basis_html}
    <p style="font-weight:bold;margin-top:14px;">IV. YÊU CẦU GIẢI QUYẾT</p>
    {reqs_html}
    <p style="font-style:italic;margin-top:14px;text-align:justify;">Tôi xin cam đoan những nội dung trình bày trên đây là hoàn toàn đúng sự thật và chịu trách nhiệm trước pháp luật. Kính mong Quý cơ quan xem xét, giải quyết để bảo vệ quyền và lợi ích hợp pháp của tôi.</p>
    <div style="margin-top:24px;text-align:right;padding-right:24px;">
      <div style="font-weight:bold;">NGƯỜI LÀM ĐƠN</div>
      <div style="font-style:italic;font-size:12pt;margin-bottom:56px;">(Ký và ghi rõ họ tên)</div>
      <div style="font-weight:bold;">{esc(sender_name.strip())}</div>
    </div>
  </div>
</body>
</html>"""
