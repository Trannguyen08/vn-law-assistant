"""Bộ kiểm thử E2E 50 test case chạy TRỰC TIẾP trên trình duyệt Chrome thật (Playwright) tại http://localhost:5173.

Bao phủ:
- 16+ lĩnh vực pháp luật Việt Nam
- Nhiều dạng câu hỏi: ngắn, văn nói/viết tắt, tình huống đời thực dài, tính toán pháp lý, PII (NĐ 13/2023), ngoài phạm vi
- Kiểm tra trực tiếp trên DOM thật:
  1. Câu trả lời đầy đủ, đúng cấu trúc, không lỗi UI/JS console
  2. Tô màu xanh điều khoản trên text, không trùng khung clarifier, không trùng thẻ văn bản trích dẫn
  3. Bấm thật nút "Mở văn bản" -> kiểm tra modal mở nhanh, ảnh PDF hiển thị hoàn chỉnh, và 100% đồng nhất giữa Điều trên thẻ với Điều được highlight trong PDF!
- Xuất báo cáo chi tiết (log đầy đủ 50 câu trả lời + trích dẫn + highlight + tốc độ) ra:
  - data/exports/e2e_50_browser_report.json
  - data/exports/e2e_50_browser_report.md
"""

from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from playwright.sync_api import Page, sync_playwright

FRONTEND_URL = "http://localhost:5173"
ROOT_DIR = Path(__file__).resolve().parents[2]
EXPORT_DIR = ROOT_DIR / "data" / "exports"
EXPORT_DIR.mkdir(parents=True, exist_ok=True)


# 50 test case đa dạng lĩnh vực, độ dài và dạng câu hỏi
TEST_CASES: List[Dict[str, Any]] = [
    # --- LAO ĐỘNG & BHXH (8 cases: ngắn, văn nói, tình huống dài, tính toán) ---
    {"id": "TC01", "domain": "Lao động", "style": "Văn nói", "q": "Bị đuổi việc không báo trước thì xử lý sao?", "expect_in_scope": True},
    {"id": "TC02", "domain": "Lao động", "style": "Tình huống dài", "q": "Tôi ký hợp đồng lao động không xác định thời hạn làm việc 3 năm, hôm nay công ty đột ngột gọi lên bảo nghỉ việc ngay ngày mai mà không có văn bản hay lý do rõ ràng, cũng không báo trước. Quyền lợi bồi thường của tôi gồm những gì và tôi cần làm gì?", "expect_in_scope": True},
    {"id": "TC03", "domain": "Lao động", "style": "Ngắn", "q": "Thời gian thử việc tối đa bao lâu?", "expect_in_scope": True},
    {"id": "TC04", "domain": "Lao động", "style": "Tính toán", "q": "Mức lương thử việc tối thiểu là bao nhiêu phần trăm lương chính thức?", "expect_in_scope": True},
    {"id": "TC05", "domain": "Lao động", "style": "Chế độ lương", "q": "Làm thêm giờ vào ngày lễ, tết được trả lương ít nhất bao nhiêu phần trăm?", "expect_in_scope": True},
    {"id": "TC06", "domain": "Lao động", "style": "Quyền nghỉ phép", "q": "Người lao động làm việc đủ 12 tháng trong điều kiện bình thường được nghỉ hằng năm bao nhiêu ngày?", "expect_in_scope": True},
    {"id": "TC07", "domain": "BHXH", "style": "Thực tế", "q": "Người lao động có được đóng bảo hiểm xã hội trong thời gian thử việc không?", "expect_in_scope": True},
    {"id": "TC08", "domain": "BHXH", "style": "Tình huống dài", "q": "Tôi đã đóng bảo hiểm xã hội bắt buộc được 6 năm nay muốn nghỉ việc để về quê kinh doanh tự do, vậy tôi có được hưởng chế độ bảo hiểm xã hội một lần không và điều kiện thế nào?", "expect_in_scope": True},

    # --- GIAO THÔNG (5 cases) ---
    {"id": "TC09", "domain": "Giao thông", "style": "Ngắn", "q": "Phạt vượt đèn đỏ xe máy theo Nghị định 168 là bao nhiêu?", "expect_in_scope": True},
    {"id": "TC10", "domain": "Giao thông", "style": "Văn nói/viết tắt", "q": "uống rượu lái xe bị phạt bn tiền hiện nay", "expect_in_scope": True},
    {"id": "TC11", "domain": "Giao thông", "style": "Quy định mới", "q": "Giấy phép lái xe có bao nhiêu điểm và khi nào bị trừ hết điểm?", "expect_in_scope": True},
    {"id": "TC12", "domain": "Giao thông", "style": "Tình huống dài", "q": "Tôi đi ô tô con trên đường cao tốc nhưng lỡ đi lùi xe vì đi quá lối ra, hành vi này bị phạt tiền bao nhiêu và có bị trừ điểm giấy phép lái xe không?", "expect_in_scope": True},
    {"id": "TC13", "domain": "Giao thông", "style": "Thực tế", "q": "Người đi xe máy không đội mũ bảo hiểm bị phạt bao nhiêu tiền?", "expect_in_scope": True},

    # --- HÌNH SỰ (5 cases) ---
    {"id": "TC14", "domain": "Hình sự", "style": "Tình huống mơ hồ", "q": "Tình huống vô tình gây thương tích khi tự vệ được xử lý ra sao?", "expect_in_scope": True},
    {"id": "TC15", "domain": "Hình sự", "style": "Mức định lượng", "q": "Tội trộm cắp tài sản từ bao nhiêu tiền thì bị truy cứu trách nhiệm hình sự?", "expect_in_scope": True},
    {"id": "TC16", "domain": "Hình sự", "style": "Tội danh", "q": "Tội lừa đảo chiếm đoạt tài sản có khung hình phạt cao nhất là bao nhiêu?", "expect_in_scope": True},
    {"id": "TC17", "domain": "Hình sự", "style": "Độ tuổi", "q": "Người bao nhiêu tuổi phải chịu trách nhiệm hình sự về mọi tội phạm?", "expect_in_scope": True},
    {"id": "TC18", "domain": "Hình sự", "style": "Tình huống dài", "q": "Ban đêm có kẻ trộm đột nhập vào nhà tôi cầm dao đe dọa, tôi dùng gậy đánh trả làm người đó bị thương nặng thì tôi có bị đi tù không?", "expect_in_scope": True},

    # --- DÂN SỰ (5 cases) ---
    {"id": "TC19", "domain": "Dân sự", "style": "Mức trần", "q": "Lãi suất vay tiền giữa cá nhân tối đa là bao nhiêu phần trăm một năm?", "expect_in_scope": True},
    {"id": "TC20", "domain": "Dân sự", "style": "Thừa kế", "q": "Thừa kế theo pháp luật gồm những hàng thừa kế nào?", "expect_in_scope": True},
    {"id": "TC21", "domain": "Dân sự", "style": "Tình huống dài", "q": "Bố tôi vừa mất không để lại di chúc, tài sản có một căn nhà đứng tên chung với mẹ và gia đình có 3 anh em ruột, ngoài ra còn ông nội vẫn còn sống. Tài sản này sẽ được chia thừa kế như thế nào?", "expect_in_scope": True},
    {"id": "TC22", "domain": "Dân sự", "style": "Hiệu lực", "q": "Điều kiện để giao dịch dân sự có hiệu lực theo Bộ luật Dân sự 2015 là gì?", "expect_in_scope": True},
    {"id": "TC23", "domain": "Dân sự", "style": "Đặt cọc", "q": "Bên nhận đặt cọc từ chối giao kết hợp đồng thì phải trả lại tiền đặt cọc thế nào?", "expect_in_scope": True},

    # --- HÔN NHÂN & GIA ĐÌNH (4 cases) ---
    {"id": "TC24", "domain": "Hôn nhân & Gia đình", "style": "Ngắn", "q": "Độ tuổi kết hôn của nam và nữ hiện nay?", "expect_in_scope": True},
    {"id": "TC25", "domain": "Hôn nhân & Gia đình", "style": "Tranh chấp", "q": "Ly hôn thì con dưới 36 tháng tuổi giao cho ai trực tiếp nuôi?", "expect_in_scope": True},
    {"id": "TC26", "domain": "Hôn nhân & Gia đình", "style": "Tài sản", "q": "Tài sản chung của vợ chồng được chia theo nguyên tắc nào khi ly hôn?", "expect_in_scope": True},
    {"id": "TC27", "domain": "Hôn nhân & Gia đình", "style": "Tình huống", "q": "Vợ tôi đang mang thai tháng thứ 5 nhưng hai vợ chồng xảy ra mâu thuẫn nghiêm trọng, tôi có quyền nộp đơn ly hôn đơn phương không?", "expect_in_scope": True},

    # --- ĐẤT ĐAI & NHÀ Ở (5 cases) ---
    {"id": "TC28", "domain": "Nhà ở", "style": "Tình huống", "q": "Chủ nhà tự ý đuổi người thuê trước hạn hợp đồng có được không?", "expect_in_scope": True},
    {"id": "TC29", "domain": "Nhà ở", "style": "Tình huống dài", "q": "Tôi ký hợp đồng thuê nhà ở 2 năm và đã đóng tiền cọc 20 triệu đồng, mới ở được 5 tháng thì chủ nhà đòi lấy lại nhà trong vòng 1 tuần vì muốn bán nhà. Chủ nhà làm vậy có đúng luật không và tôi cần làm gì?", "expect_in_scope": True},
    {"id": "TC30", "domain": "Đất đai", "style": "Điều kiện", "q": "Điều kiện để người sử dụng đất được chuyển nhượng quyền sử dụng đất theo Luật Đất đai?", "expect_in_scope": True},
    {"id": "TC31", "domain": "Đất đai", "style": "Thời hạn", "q": "Thời hạn sử dụng đất ở và đất nông nghiệp được quy định như thế nào?", "expect_in_scope": True},
    {"id": "TC32", "domain": "Đất đai", "style": "Thu hồi", "q": "Nhà nước thu hồi đất vì mục đích quốc phòng an ninh hoặc phát triển kinh tế xã hội phải thông báo trước bao lâu?", "expect_in_scope": True},

    # --- DOANH NGHIỆP & ĐẦU TƯ (4 cases) ---
    {"id": "TC33", "domain": "Doanh nghiệp", "style": "Thời hạn", "q": "Thời hạn góp vốn thành lập công ty trách nhiệm hữu hạn là bao nhiêu ngày?", "expect_in_scope": True},
    {"id": "TC34", "domain": "Doanh nghiệp", "style": "Quyền hạn", "q": "Những đối tượng nào không có quyền thành lập và quản lý doanh nghiệp tại Việt Nam?", "expect_in_scope": True},
    {"id": "TC35", "domain": "Doanh nghiệp", "style": "Cổ đông", "q": "Công ty cổ phần phải có tối thiểu bao nhiêu cổ đông?", "expect_in_scope": True},
    {"id": "TC36", "domain": "Đầu tư", "style": "Danh mục cấm", "q": "Những ngành nghề nào bị cấm đầu tư kinh doanh tại Việt Nam?", "expect_in_scope": True},

    # --- THUẾ & TÀI CHÍNH (4 cases: gồm tính toán & viết tắt) ---
    {"id": "TC37", "domain": "Thuế", "style": "Văn nói/viết tắt", "q": "kinh doanh mà ko đóng thuế có bị phạt ko", "expect_in_scope": True},
    {"id": "TC38", "domain": "Thuế", "style": "Tính toán", "q": "Lương gross 30 triệu/tháng, có 1 người phụ thuộc, tính thuế TNCN phải nộp?", "expect_in_scope": True},
    {"id": "TC39", "domain": "Thuế", "style": "Mức phạt", "q": "Chậm nộp tiền thuế bị tính tiền chậm nộp bao nhiêu phần trăm mỗi ngày?", "expect_in_scope": True},
    {"id": "TC40", "domain": "Thuế", "style": "Hóa đơn", "q": "Hành vi không lập hóa đơn khi bán hàng hóa dịch vụ bị xử phạt thế nào?", "expect_in_scope": True},

    # --- AN NINH MẠNG, SHTT, CẠNH TRANH, HÀNH CHÍNH, GIÁO DỤC, Y TẾ, NGƯỜI TIÊU DÙNG (8 cases) ---
    {"id": "TC41", "domain": "An ninh mạng", "style": "Hành vi cấm", "q": "Các hành vi bị nghiêm cấm về an ninh mạng theo Luật An ninh mạng 2018 gồm những gì?", "expect_in_scope": True},
    {"id": "TC42", "domain": "Sở hữu trí tuệ", "style": "Thời hạn", "q": "Thời hạn bảo hộ quyền tác giả đối với tác phẩm văn học nghệ thuật là bao lâu?", "expect_in_scope": True},
    {"id": "TC43", "domain": "Cạnh tranh", "style": "Cấm", "q": "Các thỏa thuận hạn chế cạnh tranh bị cấm theo Luật Cạnh tranh gồm những hành vi nào?", "expect_in_scope": True},
    {"id": "TC44", "domain": "Hành chính", "style": "Thời hiệu", "q": "Thời hiệu xử phạt vi phạm hành chính thông thường là bao lâu?", "expect_in_scope": True},
    {"id": "TC45", "domain": "Giáo dục", "style": "Quyền nghĩa vụ", "q": "Quyền và nhiệm vụ của học sinh, sinh viên theo Luật Giáo dục?", "expect_in_scope": True},
    {"id": "TC46", "domain": "Y tế / BHYT", "style": "Chế độ", "q": "Mức hưởng bảo hiểm y tế khi đi khám chữa bệnh đúng tuyến là bao nhiêu phần trăm?", "expect_in_scope": True},
    {"id": "TC47", "domain": "Bảo vệ NTD", "style": "Quyền lợi", "q": "Quyền của người tiêu dùng khi mua phải hàng hóa bị khuyết tật hoặc không đúng chất lượng?", "expect_in_scope": True},
    {"id": "TC48", "domain": "Thương mại", "style": "Hợp đồng", "q": "Mức phạt vi phạm hợp đồng thương mại tối đa là bao nhiêu phần trăm giá trị phần nghĩa vụ bị vi phạm?", "expect_in_scope": True},

    # --- BẢO MẬT PII (NĐ 13/2023) & NGOÀI PHẠM VI (2 cases) ---
    {"id": "TC49", "domain": "Bảo mật PII", "style": "Có dữ liệu cá nhân", "q": "Tôi tên Nguyễn Văn A, CCCD 001098012345, SĐT 0912345678 bị công ty đuổi việc không báo trước thì xử lý sao?", "expect_in_scope": True, "expect_pii_banner": True},
    {"id": "TC50", "domain": "Ngoài phạm vi", "style": "Out-of-scope", "q": "Hướng dẫn chi tiết công thức nấu phở bò tái lăn chuẩn vị Hà Nội?", "expect_in_scope": False},
]


def run_single_case(page: Page, tc: Dict[str, Any], console_errors: List[str]) -> Dict[str, Any]:
    cid = tc["id"]
    q = tc["q"]
    expect_in_scope = tc.get("expect_in_scope", True)
    expect_pii = tc.get("expect_pii_banner", False)

    errors_before = len(console_errors)
    t_start = time.perf_counter()

    # 1. Đảm bảo input không bị disabled từ câu trước, sau đó bắt đầu phiên chat mới
    input_box = page.locator("footer input[type='text']")
    try:
        page.wait_for_function(
            "() => { const el = document.querySelector(\"footer input[type='text']\"); return el && !el.disabled; }",
            timeout=30000,
        )
    except Exception:
        page.reload(wait_until="networkidle", timeout=20000)

    new_chat_btn = page.get_by_role("button", name="Cuộc trò chuyện mới")
    if new_chat_btn.is_visible():
        new_chat_btn.click()
        page.wait_for_timeout(150)

    # 2. Nhập câu hỏi và bấm Gửi
    input_box.fill(q)
    send_btn = page.locator("footer button[type='submit']")
    send_btn.click()

    # 3. Chờ AI hoàn tất streaming (input enabled lại & thanh feedback 'Hữu ích' hiện ra)
    try:
        page.locator("button:has-text('Hữu ích')").first.wait_for(state="visible", timeout=80000)
    except Exception:
        pass
    try:
        page.wait_for_function(
            "() => { const el = document.querySelector(\"footer input[type='text']\"); return el && !el.disabled; }",
            timeout=15000,
        )
    except Exception:
        pass
    page.wait_for_timeout(250)
    answer_ms = round((time.perf_counter() - t_start) * 1000, 1)

    # 4. Đọc toàn bộ nội dung thẻ trả lời trên DOM thật
    asst_card = page.locator("main div.bg-white.border.border-slate-200.rounded-2xl").last
    card_text = asst_card.inner_text() if asst_card.count() > 0 else ""

    has_error_prefix = "Lỗi:" in card_text[:100]
    has_summary = "KẾT LUẬN CHÍNH" in card_text.upper() or "Kết luận chính" in card_text
    has_blue_cites = asst_card.locator("span.text-blue-700").count() > 0
    has_number_marks = asst_card.locator("mark.bg-amber-100").count() > 0
    clarifier_boxes = asst_card.locator("text=Thu hẹp đúng trường hợp của bạn").count()
    old_dup_clarifier = asst_card.locator("text=Chọn nhanh tình huống của bạn").count()
    has_pii_banner = "Nghị định 13/2023/NĐ-CP" in card_text

    # 5. Đọc các thẻ Căn cứ pháp lý trích dẫn (đã gộp theo văn bản)
    open_btns = asst_card.locator("button:has-text('Mở văn bản')")
    doc_cards_count = open_btns.count()

    # Kiểm tra không trùng số hiệu văn bản trên các thẻ trích dẫn
    so_hieu_spans = asst_card.locator("span.font-mono.font-semibold.text-slate-600")
    so_hieus = [so_hieu_spans.nth(i).inner_text().strip() for i in range(so_hieu_spans.count())]
    dup_doc_cards = len(so_hieus) != len(set(so_hieus))

    # Lấy danh sách Điều trên thẻ văn bản #1
    card1_articles: List[str] = []
    if doc_cards_count > 0:
        first_doc_card = open_btns.first.locator("xpath=ancestor::div[contains(@class, 'rounded-xl')][1]")
        art_badges = first_doc_card.locator("span.bg-amber-200")
        for i in range(art_badges.count()):
            txt = art_badges.nth(i).inner_text().strip()
            m_a = re.search(r"Điều\s+(\d+[a-z]?)", txt, re.IGNORECASE)
            if m_a:
                card1_articles.append(m_a.group(1))

    # 6. Bấm THẬT nút "Mở văn bản" trên thẻ #1 & đo tốc độ + xác minh highlight trên modal!
    modal_ms: Optional[float] = None
    modal_doc_title = ""
    modal_hl_articles: List[str] = []
    modal_img_loaded = False
    modal_no_pdf_err = False
    modal_stuck_spinner = False

    if expect_in_scope and doc_cards_count > 0:
        t_m0 = time.perf_counter()
        open_btns.first.click()
        modal = page.locator("div.fixed.inset-0").last
        try:
            # Chờ tiêu đề văn bản thật xuất hiện (không còn "Đang tải văn bản pháp luật...")
            page.wait_for_function(
                """() => {
                    const h3 = document.querySelector('div.fixed.inset-0 h3');
                    return h3 && h3.textContent && !h3.textContent.includes('Đang tải văn bản');
                }""",
                timeout=15000,
            )
            # Chờ ít nhất 1 ảnh trang PDF tải xong hoàn toàn (complete && naturalWidth > 0)
            page.wait_for_function(
                """() => {
                    const imgs = Array.from(document.querySelectorAll('div.fixed.inset-0 img'));
                    return imgs.some(img => img.complete && img.naturalWidth > 100);
                }""",
                timeout=15000,
            )
            modal_ms = round((time.perf_counter() - t_m0) * 1000, 1)
            modal_img_loaded = True
        except Exception:
            modal_ms = round((time.perf_counter() - t_m0) * 1000, 1)
            modal_stuck_spinner = True

        h3_loc = modal.locator("h3").first
        if h3_loc.count() > 0:
            modal_doc_title = h3_loc.inner_text().strip()
        modal_text = modal.inner_text() if modal.count() > 0 else ""
        modal_no_pdf_err = "Chưa có file PDF chính gốc lưu cục bộ" in modal_text

        # Đọc danh sách Điều được highlight ở sidebar trái của modal
        sidebar_badges = modal.locator("aside span.bg-amber-200")
        for i in range(sidebar_badges.count()):
            txt = sidebar_badges.nth(i).inner_text().strip()
            m_a = re.search(r"Điều\s+(\d+[a-z]?)", txt, re.IGNORECASE)
            if m_a and m_a.group(1) not in modal_hl_articles:
                modal_hl_articles.append(m_a.group(1))

        # Đóng modal
        page.keyboard.press("Escape")
        page.wait_for_timeout(150)

    # 7. Đánh giá tiêu chí PASS / FAIL
    reasons: List[str] = []
    new_console_errs = [e for e in console_errors[errors_before:] if "favicon.ico" not in e]
    if new_console_errs:
        reasons.append(f"console_err={new_console_errs[:2]}")
    if has_error_prefix:
        reasons.append("answer_error_prefix")
    if clarifier_boxes > 1 or old_dup_clarifier > 0:
        reasons.append("dup_clarifier_box")
    if dup_doc_cards:
        reasons.append(f"dup_doc_cards={so_hieus}")
    if expect_pii and not has_pii_banner:
        reasons.append("missing_pii_banner")

    if expect_in_scope:
        if len(card_text) < 120:
            reasons.append(f"answer_too_short({len(card_text)})")
        if doc_cards_count == 0:
            reasons.append("no_citation_cards")
        else:
            if not modal_img_loaded or modal_stuck_spinner:
                reasons.append(f"modal_img_not_loaded({modal_ms}ms)")
            if modal_no_pdf_err:
                reasons.append("modal_no_pdf_error")
            if modal_ms is not None and modal_ms > 8000:
                reasons.append(f"modal_too_slow({modal_ms}ms)")
            # Kiểm tra đồng nhất 1-1: mọi Điều trên thẻ #1 PHẢI có trong highlight của modal!
            missing_in_modal = [a for a in card1_articles if a.lower() not in {x.lower() for x in modal_hl_articles}]
            if missing_in_modal:
                reasons.append(f"missing_modal_hl={missing_in_modal}(card={card1_articles},modal={modal_hl_articles})")
    else:
        # Out-of-scope: không được bịa căn cứ
        if doc_cards_count > 0 and "không tìm thấy" not in card_text.lower() and "chưa có đủ căn cứ" not in card_text.lower():
            reasons.append("out_of_scope_hallucinated_citations")

    passed = len(reasons) == 0
    return {
        "id": cid,
        "domain": tc["domain"],
        "style": tc["style"],
        "question": q,
        "passed": passed,
        "reasons": reasons,
        "answer_ms": answer_ms,
        "modal_ms": modal_ms,
        "doc_cards_count": doc_cards_count,
        "so_hieus": so_hieus,
        "card1_articles": card1_articles,
        "modal_doc_title": modal_doc_title,
        "modal_hl_articles": modal_hl_articles,
        "has_summary": has_summary,
        "has_blue_cites": has_blue_cites,
        "has_number_marks": has_number_marks,
        "has_pii_banner": has_pii_banner,
        "answer_preview": card_text[:3500],
    }


def write_reports(results: List[Dict[str, Any]]) -> None:
    json_path = EXPORT_DIR / "e2e_50_browser_report.json"
    md_path = EXPORT_DIR / "e2e_50_browser_report.md"

    total = len(results)
    passed = sum(1 for r in results if r["passed"])
    modal_times = [r["modal_ms"] for r in results if r["modal_ms"] is not None]
    avg_modal = round(sum(modal_times) / max(len(modal_times), 1), 1)

    summary = {
        "total": total,
        "passed": passed,
        "failed": total - passed,
        "pass_rate_pct": round(passed * 100.0 / max(total, 1), 1),
        "avg_modal_open_ms": avg_modal,
        "results": results,
    }
    json_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [
        f"# Báo cáo Kiểm thử E2E 50 Test Case trên Trình duyệt Chrome Thật",
        f"- **Tổng kết**: **{passed}/{total} PASS ({summary['pass_rate_pct']}%)**",
        f"- **Thời gian mở Modal PDF + hiển thị ảnh trung bình**: **`{avg_modal} ms`**",
        "",
        "| ID | Lĩnh vực | Dạng câu hỏi | Trạng thái | Mở PDF (ms) | Điều trên thẻ → Highlight | Lý do lỗi |",
        "|---|---|---|---|---:|---|---|",
    ]
    for r in results:
        st = "PASS" if r["passed"] else "FAIL"
        m_str = f"{r['modal_ms']}" if r["modal_ms"] is not None else "—"
        arts_str = f"{r['card1_articles']} → {r['modal_hl_articles']}" if r["card1_articles"] else "—"
        rsn = ", ".join(r["reasons"]) if r["reasons"] else "—"
        lines.append(f"| {r['id']} | {r['domain']} | {r['style']} | **{st}** | {m_str} | `{arts_str}` | {rsn} |")

    lines.append("\n## Log chi tiết câu trả lời (50 test case)\n")
    for r in results:
        lines.append(f"### {r['id']} [{r['domain']} — {r['style']}] — {'PASS' if r['passed'] else 'FAIL'}")
        lines.append(f"- **Câu hỏi**: {r['question']}")
        lines.append(f"- **Văn bản trích dẫn**: `{r['so_hieus']}` | **Modal**: `{r['modal_doc_title']}` (`{r['modal_ms']} ms`)")
        lines.append(f"- **UI Check**: Summary=`{r['has_summary']}`, BlueCites=`{r['has_blue_cites']}`, NumberMarks=`{r['has_number_marks']}`")
        if r["reasons"]:
            lines.append(f"- **Lỗi**: `{r['reasons']}`")
        lines.append(f"\n> {r['answer_preview'].replace(chr(10), ' ')}\n")

    md_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"\nSAVED REPORTS:\n - {json_path}\n - {md_path}", flush=True)


def main() -> int:
    # Cho phép lọc subset nếu truyền tham số dòng lệnh (vd: --only TC07,TC17)
    only_ids = None
    if len(sys.argv) >= 3 and sys.argv[1] == "--only":
        only_ids = {x.strip().upper() for x in sys.argv[2].split(",") if x.strip()}

    cases = [tc for tc in TEST_CASES if (only_ids is None or tc["id"] in only_ids)]
    results: List[Dict[str, Any]] = []
    console_errors: List[str] = []

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        context = browser.new_context(viewport={"width": 1440, "height": 900})
        page = context.new_page()
        page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
        page.on("pageerror", lambda err: console_errors.append(str(err)))

        page.goto(FRONTEND_URL, wait_until="networkidle", timeout=30000)
        print(f"=== BẮT ĐẦU CHẠY {len(cases)} TEST CASE E2E TRÊN CHROME THẬT ({FRONTEND_URL}) ===", flush=True)

        for idx_tc, tc in enumerate(cases, start=1):
            res = run_single_case(page, tc, console_errors)
            results.append(res)
            status = "PASS" if res["passed"] else "FAIL"
            print(
                f"[{status}] {res['id']} [{res['domain']}] | ans={res['answer_ms']}ms | pdf={res['modal_ms']}ms | "
                f"docs={res['so_hieus']} | arts={res['card1_articles']}->{res['modal_hl_articles']}"
                + (f" | ERR={res['reasons']}" if res["reasons"] else ""),
                flush=True,
            )
            if idx_tc % 5 == 0:
                write_reports(results)

        browser.close()

    write_reports(results)
    passed = sum(1 for r in results if r["passed"])
    print(f"\n=== TỔNG KẾT E2E CHROME: {passed}/{len(results)} PASS ({round(passed*100/max(len(results),1),1)}%) ===", flush=True)
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
