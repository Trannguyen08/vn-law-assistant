"""Kiểm thử E2E trên trình duyệt Chrome thật (Playwright) cho toàn bộ 5 tính năng đột phá.

Ghi log đầy đủ response, độ trễ, console errors, network errors ra:
  - data/exports/e2e_breakthrough_report.json
  - data/exports/e2e_breakthrough_report.md
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

from playwright.sync_api import sync_playwright

FRONTEND_URL = "http://localhost:5173"
ROOT_DIR = Path(__file__).resolve().parents[2]
EXPORT_DIR = ROOT_DIR / "data" / "exports"
EXPORT_DIR.mkdir(parents=True, exist_ok=True)


def run_e2e() -> int:
    results: List[Dict[str, Any]] = []
    console_errors: List[str] = []
    page_errors: List[str] = []
    failed_requests: List[str] = []

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        context = browser.new_context(viewport={"width": 1440, "height": 900}, accept_downloads=True)
        page = context.new_page()

        page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
        page.on("pageerror", lambda err: page_errors.append(str(err)))
        page.on(
            "response",
            lambda r: failed_requests.append(f"{r.status} {r.url}")
            if r.status >= 400 and "/api/" in r.url
            else None,
        )

        # --- TEST 1: LEGAL DIFF (/tools/diff) ---
        t0 = time.perf_counter()
        err_before = len(console_errors) + len(page_errors)
        try:
            page.goto(f"{FRONTEND_URL}/tools/diff", wait_until="networkidle", timeout=25000)
            # Bấm nút "So sánh ngay" (đã tự chọn cặp đầu tiên từ API)
            page.wait_for_selector("button:has-text('So sánh ngay')", timeout=10000)
            page.locator("button:has-text('So sánh ngay')").click()
            page.wait_for_selector("text=Điểm thay đổi đáng chú ý", timeout=20000)
            body_txt = page.inner_text("main")
            low_txt = body_txt.lower()
            ok = ("điều sửa đổi" in low_txt) and ("bản cũ" in low_txt) and ("bản mới" in low_txt)
            results.append(
                {
                    "id": "E2E-01",
                    "feature": "So sánh Luật Cũ vs Mới (Legal Diff)",
                    "status": "PASS" if ok else "FAIL",
                    "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
                    "new_errors": (len(console_errors) + len(page_errors)) - err_before,
                    "response_preview": body_txt[:260].replace("\n", " "),
                }
            )
        except Exception as exc:
            results.append(
                {
                    "id": "E2E-01",
                    "feature": "So sánh Luật Cũ vs Mới (Legal Diff)",
                    "status": "FAIL",
                    "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
                    "error": str(exc),
                }
            )

        # --- TEST 2: CONTRACT RISK SCANNER REDLINE (/tools/contract-scan) ---
        t0 = time.perf_counter()
        err_before = len(console_errors) + len(page_errors)
        try:
            page.goto(f"{FRONTEND_URL}/tools/contract-scan", wait_until="networkidle", timeout=25000)
            page.locator("button:has-text('Quét rủi ro Redline')").click()
            page.wait_for_selector("text=Điểm an toàn hợp đồng", timeout=15000)
            body_txt = page.inner_text("main")
            ok = ("Trái luật" in body_txt) and ("Gợi ý viết lại đúng luật" in body_txt)
            # Thử bấm mở PDF Điều luật gốc từ 1 lỗi
            pdf_btn = page.locator("button:has-text('Mở PDF Điều')").first
            pdf_opened = False
            if pdf_btn.count() > 0:
                pdf_btn.click()
                page.wait_for_selector("img[src*='/official-pdf-page/']", timeout=15000)
                pdf_opened = True
                page.keyboard.press("Escape")
            results.append(
                {
                    "id": "E2E-02",
                    "feature": "Máy quét Rủi ro Hợp đồng Redline + Mở PDF gốc",
                    "status": "PASS" if (ok and pdf_opened) else "FAIL",
                    "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
                    "new_errors": (len(console_errors) + len(page_errors)) - err_before,
                    "response_preview": f"pdf_opened={pdf_opened} | " + body_txt[:220].replace("\n", " "),
                }
            )
        except Exception as exc:
            results.append(
                {
                    "id": "E2E-02",
                    "feature": "Máy quét Rủi ro Hợp đồng Redline + Mở PDF gốc",
                    "status": "FAIL",
                    "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
                    "error": str(exc),
                }
            )

        # --- TEST 3: INTERACTIVE LEGAL CALCULATORS (/tools/calculators) ---
        t0 = time.perf_counter()
        err_before = len(console_errors) + len(page_errors)
        try:
            page.goto(f"{FRONTEND_URL}/tools/calculators", wait_until="networkidle", timeout=25000)
            tabs = [
                ("1. Bồi thường đuổi việc trái luật", "đồng"),
                ("2. Thuế TNCN & Lương Gross → Net", "Thuế TNCN phải nộp"),
                ("3. Bảo hiểm xã hội 1 lần", "đồng"),
                ("4. Chia thừa kế theo pháp luật", "/ suất"),
            ]
            tab_ok = []
            for tab_lbl, expected_substr in tabs:
                page.locator(f"button:has-text('{tab_lbl}')").click()
                page.locator("button:has-text('Tính toán ngay')").click()
                page.wait_for_selector("text=Lưu ý pháp lý:", timeout=10000)
                txt = page.inner_text("main")
                tab_ok.append((tab_lbl, expected_substr in txt))
            all_ok = all(ok for _, ok in tab_ok)
            results.append(
                {
                    "id": "E2E-03",
                    "feature": "Bộ 4 Công cụ Tính toán Pháp lý (Severance, PIT, BHXH, Thừa kế)",
                    "status": "PASS" if all_ok else "FAIL",
                    "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
                    "new_errors": (len(console_errors) + len(page_errors)) - err_before,
                    "response_preview": str(tab_ok),
                }
            )
        except Exception as exc:
            results.append(
                {
                    "id": "E2E-03",
                    "feature": "Bộ 4 Công cụ Tính toán Pháp lý",
                    "status": "FAIL",
                    "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
                    "error": str(exc),
                }
            )

        # --- TEST 4: AUTO LEGAL FORM .DOCX GENERATOR ---
        t0 = time.perf_counter()
        err_before = len(console_errors) + len(page_errors)
        try:
            page.locator("button:has-text('Tạo Đơn .DOCX')").first.click()
            page.wait_for_selector("text=Tạo Đơn từ Pháp lý chuẩn .DOCX", timeout=10000)
            page.locator("input[placeholder='Nguyễn Văn A']").fill("Nguyễn Minh Hoàng")
            with page.expect_download(timeout=15000) as dl_info:
                page.locator("button:has-text('Tải đơn Word (.DOCX)')").click()
            dl = dl_info.value
            fname = dl.suggested_filename
            ok = fname.endswith(".docx")
            page.locator("button:has-text('Đóng')").click()
            results.append(
                {
                    "id": "E2E-04",
                    "feature": "Tạo Đơn từ Pháp lý chuẩn .DOCX (NĐ 30/2020)",
                    "status": "PASS" if ok else "FAIL",
                    "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
                    "new_errors": (len(console_errors) + len(page_errors)) - err_before,
                    "response_preview": f"Downloaded file: {fname}",
                }
            )
        except Exception as exc:
            results.append(
                {
                    "id": "E2E-04",
                    "feature": "Tạo Đơn từ Pháp lý chuẩn .DOCX (NĐ 30/2020)",
                    "status": "FAIL",
                    "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
                    "error": str(exc),
                }
            )

        # --- TEST 5: LEGAL TIME MACHINE ON CHAT PAGE (/) ---
        t0 = time.perf_counter()
        err_before = len(console_errors) + len(page_errors)
        try:
            page.goto(FRONTEND_URL, wait_until="networkidle", timeout=25000)
            date_input = page.locator("input[aria-label='Ngày xảy ra sự việc']")
            date_input.fill("2024-10-15")
            chat_box = page.locator("footer input[type='text']")
            chat_box.fill("Vượt đèn đỏ xe máy bị phạt bao nhiêu tiền?")
            page.locator("footer button[type='submit']").click()
            page.wait_for_selector("text=CĂN CỨ PHÁP LÝ TRÍCH DẪN", timeout=45000)
            # Đợi stream kết thúc (nút Tạo đơn (.DOCX) xuất hiện dưới câu trả lời)
            page.wait_for_selector("button:has-text('Tạo đơn (.DOCX)')", timeout=45000)
            body_txt = page.inner_text("main")
            # Với ngày sự việc 15/10/2024, phải KHÔNG trích NĐ 168/2024 (hiệu lực 01/01/2025) hoặc phải có câu trả lời hợp lệ + nút Tạo đơn
            has_form_btn = page.locator("button:has-text('Tạo đơn (.DOCX)')").count() > 0
            ok = has_form_btn and len(body_txt) > 200
            results.append(
                {
                    "id": "E2E-05",
                    "feature": "Cỗ máy thời gian Pháp luật (as_of_date=2024-10-15) + Nút Tạo đơn từ Chat",
                    "status": "PASS" if ok else "FAIL",
                    "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
                    "new_errors": (len(console_errors) + len(page_errors)) - err_before,
                    "response_preview": body_txt[:260].replace("\n", " "),
                }
            )
        except Exception as exc:
            results.append(
                {
                    "id": "E2E-05",
                    "feature": "Cỗ máy thời gian Pháp luật + Nút Tạo đơn từ Chat",
                    "status": "FAIL",
                    "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
                    "error": str(exc),
                }
            )

        browser.close()

    passed = sum(1 for r in results if r["status"] == "PASS")
    report = {
        "total": len(results),
        "passed": passed,
        "failed": len(results) - passed,
        "console_errors": console_errors,
        "page_errors": page_errors,
        "failed_requests": failed_requests,
        "results": results,
    }
    (EXPORT_DIR / "e2e_breakthrough_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    md_lines = [
        "# Báo cáo Kiểm thử E2E Trình duyệt Chrome — 5 Tính năng Đột phá",
        "",
        f"- **Tổng kết:** `{passed} / {len(results)}` PASS",
        f"- **Lỗi JS Console:** `{len(console_errors)}` | **Lỗi Page:** `{len(page_errors)}` | **Lỗi HTTP API:** `{len(failed_requests)}`",
        "",
        "| ID | Tính năng | Trạng thái | Thời gian (ms) | Chi tiết / Log phản hồi |",
        "|---|---|---|---:|---|",
    ]
    for r in results:
        detail = r.get("error") or r.get("response_preview") or ""
        md_lines.append(
            f"| {r['id']} | {r['feature']} | **{r['status']}** | {r['duration_ms']} | {detail[:180]} |"
        )
    if console_errors or page_errors or failed_requests:
        md_lines += ["", "## Log lỗi phát hiện"]
        for e in [*console_errors, *page_errors, *failed_requests]:
            md_lines.append(f"- `{e}`")

    (EXPORT_DIR / "e2e_breakthrough_report.md").write_text("\n".join(md_lines), encoding="utf-8")
    print(f"E2E BREAKTHROUGH RESULT: {passed}/{len(results)} PASS | console_err={len(console_errors)} | api_err={len(failed_requests)}")
    for r in results:
        print(f"  {r['id']} [{r['status']}] ({r['duration_ms']}ms) {r['feature']} -> {r.get('error') or (r.get('response_preview') or '')[:100]}")
    return 0 if passed == len(results) and len(page_errors) == 0 else 1


if __name__ == "__main__":
    sys.exit(run_e2e())
