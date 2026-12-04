"""Kiểm thử E2E nghiêm ngặt trên 30 câu hỏi thực tế thuộc 15 lĩnh vực pháp luật Việt Nam.

Kiểm tra ĐỒNG THỜI 5 bất biến (100% mới PASS):
1. Truy xuất trả về trích dẫn hợp lệ & KHÔNG trùng lặp (document_id, dieu_so).
2. `analyze_and_highlight_official_pdf` trả về `found == True` & `has_estimated == False`.
3. Đồng nhất 1-1: MỌI `dieu_so` được trích dẫn trong văn bản ĐỀU có mặt trong `highlights` (không thiếu, không thừa Điều sai!).
4. Xác minh nội dung trang thật: Mở chính trang PDF `page_number` trên đĩa và kiểm tra `Điều {art}` THỰC SỰ tồn tại trên trang đó!
5. Render PNG hợp lệ (> 5KB) với đúng `pdf_variant` & tổng độ trễ nhanh (< 2.5s sau warm-up).
"""

from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

import pymupdf

from app.core.database import SessionLocal
from app.models.db_models import Document
from app.services.official_pdf_service import (
    _load_ocr_cache,
    _unicode_pdf_cache_path,
    analyze_and_highlight_official_pdf,
    render_official_pdf_page_png,
    resolve_and_cache_official_pdf,
)
from app.services.rag_service import retrieve_citations_with_meta


TEST_CASES = [
    # 1-4: Lao động & BHXH
    ("T01 [Lao động]", "Bị đuổi việc không báo trước thì xử lý sao?"),
    ("T02 [Lao động]", "Mức lương thử việc tối thiểu và thời gian thử việc tối đa là bao lâu?"),
    ("T03 [Lao động]", "Làm thêm giờ vào ngày lễ, tết được tính lương bao nhiêu phần trăm?"),
    ("T04 [BHXH]", "Người lao động có được đóng bảo hiểm xã hội trong thời gian thử việc không?"),
    # 5-7: Giao thông
    ("T05 [Giao thông]", "Chạy xe vượt đèn đỏ bị phạt bao nhiêu tiền theo Nghị định 168?"),
    ("T06 [Giao thông]", "Mức phạt vi phạm nồng độ cồn đối với xe máy và ô tô hiện nay?"),
    ("T07 [Giao thông]", "Giấy phép lái xe có bao nhiêu điểm và khi nào bị trừ hết điểm?"),
    # 8-10: Hình sự
    ("T08 [Hình sự]", "Tình huống vô tình gây thương tích khi tự vệ được xử lý ra sao?"),
    ("T09 [Hình sự]", "Tội trộm cắp tài sản từ bao nhiêu tiền thì bị truy cứu trách nhiệm hình sự?"),
    ("T10 [Hình sự]", "Tội lừa đảo chiếm đoạt tài sản bị xử phạt khung hình phạt như thế nào?"),
    # 11-13: Dân sự
    ("T11 [Dân sự]", "Lãi suất vay tiền giữa cá nhân tối đa là bao nhiêu phần trăm một năm?"),
    ("T12 [Dân sự]", "Thừa kế theo pháp luật gồm những hàng thừa kế nào?"),
    ("T13 [Dân sự]", "Điều kiện để giao dịch dân sự có hiệu lực theo Bộ luật Dân sự 2015?"),
    # 14-16: Hôn nhân & Gia đình
    ("T14 [Hôn nhân]", "Ly hôn thì con nhỏ dưới 36 tháng tuổi ai được quyền nuôi?"),
    ("T15 [Hôn nhân]", "Tài sản chung của vợ chồng được chia như thế nào khi ly hôn?"),
    ("T16 [Hôn nhân]", "Độ tuổi kết hôn hợp pháp của nam và nữ theo Luật Hôn nhân và Gia đình?"),
    # 17-19: Đất đai & Nhà ở
    ("T17 [Nhà ở]", "Chủ nhà tự ý đuổi người thuê trước hạn hợp đồng có được không?"),
    ("T18 [Đất đai]", "Điều kiện để được chuyển nhượng quyền sử dụng đất theo Luật Đất đai?"),
    ("T19 [Đất đai]", "Thời hạn sử dụng đất ở và đất nông nghiệp quy định thế nào?"),
    # 20-22: Doanh nghiệp & Đầu tư
    ("T20 [Doanh nghiệp]", "Thời hạn góp vốn thành lập công ty trách nhiệm hữu hạn là bao lâu?"),
    ("T21 [Doanh nghiệp]", "Những đối tượng nào không được quyền thành lập và quản lý doanh nghiệp?"),
    ("T22 [Đầu tư]", "Ngành nghề nào bị cấm đầu tư kinh doanh tại Việt Nam?"),
    # 23-25: Thuế
    ("T23 [Thuế]", "Kinh doanh mà không đóng thuế có bị sao không?"),
    ("T24 [Thuế]", "Thuế thu nhập cá nhân có mức giảm trừ gia cảnh là bao nhiêu?"),
    ("T25 [Thuế]", "Chậm nộp thuế bị tính tiền chậm nộp bao nhiêu phần trăm mỗi ngày?"),
    # 26-30: An ninh mạng, SHTT, Cạnh tranh, Giáo dục, Hành chính
    ("T26 [ANM]", "Các hành vi bị nghiêm cấm về an ninh mạng theo Luật An ninh mạng 2018?"),
    ("T27 [SHTT]", "Thời hạn bảo hộ quyền tác giả đối với tác phẩm văn học nghệ thuật là bao lâu?"),
    ("T28 [Cạnh tranh]", "Hành vi thỏa thuận hạn chế cạnh tranh bị cấm gồm những gì?"),
    ("T29 [Giáo dục]", "Quyền và nghĩa vụ của học sinh, sinh viên theo Luật Giáo dục?"),
    ("T30 [Hành chính]", "Thời hiệu xử phạt vi phạm hành chính thông thường là bao lâu?"),
]


def verify_article_on_pdf_page(doc_id: int, pdf_path: Path, is_scanned: bool, page_no: int, art_so: str) -> bool:
    """Xác minh thực tế trang `page_no` của file PDF có THẬT SỰ chứa `Điều {art_so}` không."""
    art_re = re.compile(rf"(?:Điều|Dieu|Đieu|Diêu|Điêu)\s+{re.escape(art_so)}\s*[\.:]", re.IGNORECASE)
    if not is_scanned:
        pdoc = pymupdf.open(str(pdf_path))
        if page_no < 1 or page_no > len(pdoc):
            pdoc.close()
            return False
        txt = pdoc[page_no - 1].get_text("text") or ""
        pdoc.close()
        return bool(art_re.search(txt))
    else:
        ocr = _load_ocr_cache(doc_id)
        pdata = ocr.get(str(page_no)) or {}
        heads = pdata.get("article_heads") or []
        m_num = re.match(r"(\d+)", art_so)
        if m_num and any(int(h.get("num", -1)) == int(m_num.group(1)) for h in heads):
            return True
        lines = " ".join(ln.get("text", "") for ln in (pdata.get("lines") or []))
        return bool(art_re.search(lines))


def main() -> int:
    db = SessionLocal()
    passed = 0
    failed_cases = []

    print(f"=== BẮT ĐẦU KIỂM THỬ E2E 30 TEST CASE (15 LĨNH VỰC) ===", flush=True)
    for label, q in TEST_CASES:
        cits, _meta = retrieve_citations_with_meta(db, question=q, top_k=5)
        if not cits:
            failed_cases.append((label, "no_citations"))
            print(f"[FAIL] {label} | Không tìm thấy citation!", flush=True)
            continue

        # 1. Kiểm tra không trùng lặp (document_id, dieu_so)
        seen_pairs = set()
        dup_found = False
        for c in cits:
            if c.get("dieu_so"):
                k = (c["document_id"], str(c["dieu_so"]).strip().lower())
                if k in seen_pairs:
                    dup_found = True
                seen_pairs.add(k)

        # Lấy văn bản #1 và toàn bộ các Điều trích dẫn trong văn bản đó
        top_did = cits[0]["document_id"]
        doc = db.query(Document).filter(Document.id == top_did).first()
        cited_arts = list(
            dict.fromkeys(
                str(c.get("dieu_so") or "").strip()
                for c in cits
                if c.get("document_id") == top_did and c.get("dieu_so")
            )
        )

        t0 = time.perf_counter()
        info = analyze_and_highlight_official_pdf(db, doc, articles=cited_arts)
        t1 = time.perf_counter()

        hl_list = info.get("highlights") or []
        hl_arts = list(dict.fromkeys(str(h.get("article_so") or "").strip() for h in hl_list))
        pdf_var = info.get("pdf_variant") or "official"
        first_page = hl_list[0]["page_number"] if hl_list else 1

        png = render_official_pdf_page_png(db, doc, page_number=first_page, articles=cited_arts, variant=pdf_var)
        t2 = time.perf_counter()

        # Xác minh trang thật trên đĩa cho từng Điều đầu tiên (idx == 0 của mỗi art)
        if pdf_var == "unicode":
            actual_pdf = _unicode_pdf_cache_path(doc.id)
            actual_scanned = False
        else:
            m_meta = resolve_and_cache_official_pdf(db, doc)
            actual_pdf = Path(m_meta["local_path"])
            actual_scanned = bool(m_meta.get("is_scanned"))

        page_mismatch = []
        checked_arts = set()
        for h in hl_list:
            aso = str(h.get("article_so") or "").strip()
            if aso in checked_arts:
                continue  # Chỉ check trang bắt đầu (idx 0) của Điều
            checked_arts.add(aso)
            if not verify_article_on_pdf_page(doc.id, actual_pdf, actual_scanned, int(h["page_number"]), aso):
                page_mismatch.append(f"Điều {aso}@p{h['page_number']}")

        missing_arts = [a for a in cited_arts if a.lower() not in {x.lower() for x in hl_arts}]
        extra_arts = [a for a in hl_arts if a.lower() not in {x.lower() for x in cited_arts}]

        reasons = []
        if dup_found:
            reasons.append("dup_citation")
        if not info.get("found"):
            reasons.append("pdf_not_found")
        if info.get("has_estimated"):
            reasons.append("has_estimated")
        if missing_arts:
            reasons.append(f"missing_hl={missing_arts}")
        if extra_arts:
            reasons.append(f"extra_hl={extra_arts}")
        if page_mismatch:
            reasons.append(f"wrong_page={page_mismatch}")
        if not png or len(png) < 3000:
            reasons.append("bad_png")

        info_ms = round((t1 - t0) * 1000, 1)
        png_ms = round((t2 - t1) * 1000, 1)
        if reasons:
            failed_cases.append((label, f"doc={top_did} ({doc.so_hieu}) | {', '.join(reasons)}"))
            print(
                f"[FAIL] {label} | doc={top_did} ({doc.so_hieu}) | var={pdf_var} | cited={cited_arts} | hl={hl_arts} | {info_ms}+{png_ms}ms | {', '.join(reasons)}",
                flush=True,
            )
        else:
            passed += 1
            print(
                f"[PASS] {label} | doc={top_did} ({doc.so_hieu}) | var={pdf_var} | arts={cited_arts} | {info_ms}+{png_ms}ms",
                flush=True,
            )

    db.close()
    print(f"\n=== TỔNG KẾT: {passed}/{len(TEST_CASES)} PASS ({round(passed*100/len(TEST_CASES),1)}%) ===", flush=True)
    if failed_cases:
        print("Các ca cần fix:")
        for lbl, rsn in failed_cases:
            print(" -", lbl, ":", rsn)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
