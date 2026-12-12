"""Adapter nguồn Dự thảo VBQPPL chính thức từ Cổng TTĐT Chính phủ (chinhphu.vn/du-thao-vbqppl)."""

from __future__ import annotations

import hashlib
import io
import json
import logging
import re
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup

from app.crawlers.base import BaseSource, RawDocument, SearchResult

logger = logging.getLogger(__name__)


def _extract_docx_text(raw_bytes: bytes) -> str:
    """Trích xuất toàn văn tiếng Việt từ file .docx bằng python-docx."""
    from docx import Document as DocxDocument

    doc = DocxDocument(io.BytesIO(raw_bytes))
    parts: List[str] = []
    for p in doc.paragraphs:
        txt = (p.text or "").strip()
        if txt:
            parts.append(txt)
    for tbl in doc.tables:
        for row in tbl.rows:
            cells = [" ".join((c.text or "").split()) for c in row.cells]
            line = " | ".join([c for c in cells if c])
            if line:
                parts.append(line)
    return "\n".join(parts).strip()


def _extract_pdf_text(raw_bytes: bytes) -> str:
    """Trích xuất toàn văn tiếng Việt từ file .pdf bằng PyMuPDF."""
    import pymupdf

    pdf = pymupdf.open(stream=raw_bytes, filetype="pdf")
    parts: List[str] = []
    for page in pdf:
        t = (page.get_text("text") or "").strip()
        if t:
            parts.append(t)
    pdf.close()
    return "\n".join(parts).strip()


def _pick_best_attachment(urls: List[str]) -> Optional[str]:
    """Ưu tiên chọn file toàn văn dự thảo (.docx hoặc .pdf), tránh chọn tờ trình/bảng so sánh nếu có bản dự thảo."""
    valid = [u for u in urls if u and any(u.lower().endswith(ext) for ext in (".docx", ".pdf"))]
    if not valid:
        return None

    def _score(u: str) -> Tuple[int, int]:
        low = u.lower()
        name = low.rsplit("/", 1)[-1]
        is_docx = 1 if name.endswith(".docx") else 0
        # Điểm ưu tiên cao nhất cho file chứa 'du-thao' / 'duthao' và KHÔNG phải 'to-trinh', 'so-sanh', 'tong-hop', 'bao-cao'
        if any(k in name for k in ("du-thao", "duthao", "dt-", "dt_")) and not any(
            bad in name for bad in ("to-trinh", "totrinh", "so-sanh", "sosanh", "tong-hop", "tonghop", "bao-cao", "baocao", "giai-trinh", "thuyet-minh")
        ):
            return (3, is_docx)
        if not any(bad in name for bad in ("to-trinh", "totrinh", "so-sanh", "sosanh", "bao-cao", "baocao", "danh-gia")):
            return (2, is_docx)
        return (1, is_docx)

    valid.sort(key=_score, reverse=True)
    return valid[0]


def _infer_draft_domain(title: str) -> str:
    low = (title or "").lower()
    mapping = [
        ("Thuế", ("thuế", "hóa đơn", "phí", "lệ phí", "hải quan", "xuất khẩu", "nhập khẩu", "ngân sách")),
        ("Y tế", ("y tế", "khám bệnh", "chữa bệnh", "dược", "hiến", "ghép mô", "tạng", "bảo hiểm y tế", "kiểm dịch")),
        ("Lao động", ("lao động", "tiền lương", "bảo hiểm xã hội", "việc làm", "công đoàn")),
        ("Đất đai", ("đất đai", "nhà ở", "bất động sản", "xây dựng", "quy hoạch")),
        ("Giao thông", ("giao thông", "đường bộ", "hàng không", "hàng hải", "đường sắt", "xe cơ giới")),
        ("Doanh nghiệp", ("doanh nghiệp", "đầu tư", "đấu thầu", "thương mại", "chứng khoán", "ngân hàng")),
        ("Giáo dục", ("giáo dục", "đào tạo", "học sinh", "sinh viên", "nhà giáo", "đại học")),
        ("An ninh mạng", ("an ninh mạng", "dữ liệu cá nhân", "chuyển đổi số", "công nghệ thông tin", "viễn thông", "báo chí", "xuất bản")),
        ("Hình sự", ("hình sự", "tố tụng hình sự", "phòng, chống", "ma túy", "công an")),
        ("Hành chính", ("xử phạt", "hành chính", "công chức", "viên chức", "dịch vụ công", "tổ chức bộ máy")),
    ]
    for domain, kws in mapping:
        if any(k in low for k in kws):
            return domain
    return "Khác"


class DuThaoChinhPhuSource(BaseSource):
    """Crawler adapter cho chuyên mục Lấy ý kiến dự thảo VBQPPL trên chinhphu.vn."""

    name = "duthao_chinhphu"
    display_name = "Cổng TTĐT Chính phủ — Dự thảo VBQPPL (chinhphu.vn/du-thao-vbqppl)"
    base_url = "https://chinhphu.vn"
    # Cache metadata & link file .docx/.pdf từ trang danh sách theo URL chi tiết để fetch_document luôn tải đúng toàn văn .docx!
    _DRAFT_META_CACHE: Dict[str, Dict[str, Any]] = {}

    def _headers(self) -> Dict[str, str]:
        return {"User-Agent": "LegalVN-Crawler/1.0"}

    def _parse_listing_html(self, html: str) -> List[Dict[str, Any]]:
        soup = BeautifulSoup(html, "lxml")
        items: List[Dict[str, Any]] = []
        seen_urls: set[str] = set()

        # Quét mọi hàng có nút 'Xem toàn văn' (bao phủ CẢ bảng 'Đang lấy ý kiến' lẫn 'Đã hết hạn lấy ý kiến')
        for a in soup.find_all("a", href=True):
            if "xem toàn văn" not in a.get_text(" ", strip=True).lower():
                continue
            href = (a.get("href") or "").strip()
            if not href or "du-thao-vbqppl/" not in href:
                continue
            full_url = urljoin(self.base_url + "/", href.lstrip("/"))
            if full_url in seen_urls:
                continue

            tr = a.find_parent("tr")
            if tr is None:
                continue
            tds = tr.find_all("td", recursive=False)
            title = " ".join(tds[0].get_text(" ", strip=True).split()) if tds else ""
            if len(title) < 15:
                continue

            # Bỏ qua các file chỉ là 'Bản tổng hợp ý kiến / tiếp thu giải trình' (không phải văn bản dự thảo có Điều/Khoản)
            t_low = title.lower()
            if t_low.startswith("bản tổng hợp") or t_low.startswith("tổng hợp ý kiến"):
                continue

            attachments: List[str] = []
            for fa in tr.find_all("a", href=True):
                fh = (fa.get("href") or "").strip()
                if any(fh.lower().endswith(ext) for ext in (".docx", ".pdf")):
                    attachments.append(urljoin(self.base_url, fh))
            attachments = list(dict.fromkeys(attachments))
            best_att = _pick_best_attachment(attachments)
            if not best_att:
                continue

            seen_urls.add(full_url)
            tr_text = tr.get_text(" ", strip=True).lower()
            status = "Dự thảo — Đang lấy ý kiến" if "gửi góp ý" in tr_text else "Dự thảo — Đã hoàn tất lấy ý kiến"

            id_m = re.search(r"-(\d+)(?:$|[/?#])", full_url)
            draft_id = id_m.group(1) if id_m else str(abs(hash(full_url)) % 100000)

            entry = {
                "draft_id": draft_id,
                "title": title,
                "url": full_url,
                "so_hieu": f"DT-{draft_id}",
                "status": status,
                "attachments": attachments,
                "best_attachment": best_att,
                "linh_vuc": _infer_draft_domain(title),
            }
            self._DRAFT_META_CACHE[full_url] = entry
            items.append(entry)
        return items

    def _fetch_page_html(self, client: httpx.Client, url: str) -> str:
        """Tải HTML bằng httpx (nhanh); tự động fallback sang Playwright nếu trang yêu cầu JS cookie."""
        self.rate_limiter.wait()
        r = client.get(url)
        if r.status_code == 200 and len(r.text) > 5000:
            return r.text
        try:
            from playwright.sync_api import sync_playwright

            with sync_playwright() as p:
                browser = p.chromium.launch(channel="chrome", headless=True)
                page = browser.new_page()
                page.goto(url, wait_until="domcontentloaded", timeout=25000)
                page.wait_for_timeout(1500)
                html = page.content()
                browser.close()
                return html
        except Exception as exc:
            logger.warning("Playwright fallback cho %s thất bại: %s", url, exc)
            return r.text if r.status_code == 200 else ""

    def list_documents(self, limit: int = 30, **kwargs: Any) -> List[SearchResult]:
        """Lấy danh sách các Dự thảo VBQPPL mới nhất trên chinhphu.vn/du-thao-vbqppl."""
        max_pages = int(kwargs.get("max_pages", 2))
        results: List[SearchResult] = []
        seen: set[str] = set()

        with httpx.Client(
            headers=self._headers(),
            timeout=self.timeout,
            follow_redirects=True,
            verify=False,
        ) as client:
            for page_idx in range(1, max_pages + 1):
                url = (
                    f"{self.base_url}/du-thao-vbqppl"
                    if page_idx == 1
                    else f"{self.base_url}/du-thao-vbqppl/trang-{page_idx}.htm"
                )
                try:
                    html = self._fetch_page_html(client, url)
                    if not html:
                        break
                    rows = self._parse_listing_html(html)
                    if not rows:
                        break
                    for it in rows:
                        if it["url"] in seen:
                            continue
                        seen.add(it["url"])
                        results.append(
                            SearchResult(
                                title=it["title"],
                                url=it["url"],
                                source=self.name,
                                so_hieu=it["so_hieu"],
                                tinh_trang=it["status"],
                                snippet=json.dumps(it, ensure_ascii=False),
                            )
                        )
                        if len(results) >= limit:
                            return results
                except Exception as exc:
                    logger.warning("Lỗi lấy danh sách dự thảo trang %s: %s", page_idx, exc)
                    break
        return results

    def search(self, query: str, limit: int = 10) -> List[SearchResult]:
        """Tìm dự thảo theo từ khóa trong danh sách mới nhất."""
        q_low = (query or "").strip().lower()
        all_items = self.list_documents(limit=60, max_pages=3)
        if not q_low:
            return all_items[:limit]
        tokens = [t for t in re.split(r"\s+", q_low) if len(t) >= 2]
        scored: List[Tuple[int, SearchResult]] = []
        for item in all_items:
            t_low = item.title.lower()
            sc = sum(1 for tok in tokens if tok in t_low)
            if sc > 0:
                scored.append((sc, item))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [x[1] for x in scored[:limit]]

    def fetch_document(self, url: str, extra: Optional[Dict[str, Any]] = None) -> RawDocument:
        """Tải trực tiếp file .docx/.pdf toàn văn dự thảo từ datafiles.chinhphu.vn (fallback sang trang chi tiết nếu cần)."""
        cached_meta = self._DRAFT_META_CACHE.get(url) or {}
        eff_extra = {**cached_meta, **(extra or {})}
        att_urls: List[str] = list(eff_extra.get("attachments") or [])
        if eff_extra.get("best_attachment") and eff_extra["best_attachment"] not in att_urls:
            att_urls.insert(0, eff_extra["best_attachment"])

        extracted_text = ""
        html = ""
        best_att = _pick_best_attachment(list(dict.fromkeys(att_urls)))

        with httpx.Client(
            headers=self._headers(),
            timeout=max(self.timeout, 25.0),
            follow_redirects=True,
            verify=False,
        ) as client:
            # Nếu chưa có link file đính kèm trong cache -> mới tải trang chi tiết để quét link
            if not best_att:
                html = self._fetch_page_html(client, url)
                soup = BeautifulSoup(html, "lxml")
                for a in soup.select("a[href]"):
                    fh = (a.get("href") or "").strip()
                    if any(fh.lower().endswith(ext) for ext in (".docx", ".pdf")):
                        att_urls.append(urljoin(self.base_url, fh))
                best_att = _pick_best_attachment(list(dict.fromkeys(att_urls)))

            # Thử tải toàn văn từ file dự thảo tốt nhất (nếu file đầu không có cấu trúc Điều -> thử tiếp file .docx khác!)
            ordered_atts = [u for u in list(dict.fromkeys([best_att] + att_urls)) if u and u.lower().endswith((".docx", ".pdf"))]
            for cand_att in ordered_atts[:3]:
                try:
                    self.rate_limiter.wait()
                    rf = client.get(cand_att)
                    if rf.status_code == 200 and len(rf.content) > 512:
                        txt = ""
                        if cand_att.lower().endswith(".docx"):
                            txt = _extract_docx_text(rf.content)
                        elif cand_att.lower().endswith(".pdf") and rf.content.startswith(b"%PDF"):
                            txt = _extract_pdf_text(rf.content)
                        if len(txt) > len(extracted_text):
                            extracted_text = txt
                            best_att = cand_att
                        # Nếu đã trích xuất được toàn văn có cấu trúc Điều luật rõ ràng -> dừng luôn!
                        if len(re.findall(r"(?im)^\s*Điều\s+\d+[\.\:\s]", extracted_text)) >= 3:
                            break
                except Exception as exc:
                    logger.warning("Không trích xuất được file dự thảo %s: %s", cand_att, exc)

            # Fallback sang nội dung HTML trang chi tiết nếu file đính kèm trống
            if len(extracted_text) < 200:
                if not html:
                    html = self._fetch_page_html(client, url)
                soup = BeautifulSoup(html, "lxml")
                main_el = soup.select_one(".detail-content, .content-detail, .article-content, #content, main") or soup.body
                if main_el:
                    for tag in main_el.select("script, style, nav, header, footer"):
                        tag.decompose()
                    extracted_text = main_el.get_text("\n", strip=True)

            title = eff_extra.get("title") or ""
            if not title and html:
                soup = BeautifulSoup(html, "lxml")
                h1 = soup.select_one("h1, h2, .title-detail")
                title = " ".join(h1.get_text(" ", strip=True).split()) if h1 else url
            if not title:
                title = url

            id_m = re.search(r"-(\d+)(?:$|[/?#])", url)
            draft_id = id_m.group(1) if id_m else str(abs(hash(url)) % 100000)

            body_text = extracted_text or html
            c_hash = hashlib.sha256(body_text.encode("utf-8", errors="ignore")).hexdigest()
            return RawDocument(
                url=url,
                source=self.name,
                html=body_text,
                content_hash=c_hash,
                metadata={
                    "title": title,
                    "so_hieu": eff_extra.get("so_hieu") or f"DT-{draft_id}",
                    "loai_van_ban": "Dự thảo",
                    "co_quan_ban_hanh": "Cổng TTĐT Chính phủ (Dự thảo VBQPPL)",
                    "tinh_trang_hieu_luc": eff_extra.get("status") or "Dự thảo — Đang lấy ý kiến",
                    "linh_vuc": eff_extra.get("linh_vuc") or _infer_draft_domain(title),
                    "attachment_url": best_att or "",
                    "is_plain_text": bool(extracted_text),
                },
            )

    def parse(self, raw: RawDocument) -> Dict[str, Any]:
        meta = raw.metadata or {}
        text = raw.html or ""
        if not meta.get("is_plain_text") and "<html" in text[:400].lower():
            soup = BeautifulSoup(text, "lxml")
            for tag in soup.select("script, style, nav, header, footer"):
                tag.decompose()
            text = soup.get_text("\n", strip=True)

        return {
            "ten": meta.get("title") or "Dự thảo văn bản pháp luật",
            "so_hieu": meta.get("so_hieu") or "",
            "loai_van_ban": "Dự thảo",
            "co_quan_ban_hanh": meta.get("co_quan_ban_hanh") or "Chính phủ / Bộ ngành (Dự thảo)",
            "ngay_ban_hanh": None,
            "ngay_hieu_luc": None,
            "tinh_trang_hieu_luc": meta.get("tinh_trang_hieu_luc") or "Dự thảo — Đang lấy ý kiến",
            "linh_vuc": meta.get("linh_vuc") or "Khác",
            "nguon": self.name,
            "url": raw.url,
            "text": text,
        }
