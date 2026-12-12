"""Adapter nguồn Cổng TTĐT Chính phủ (vanban.chinhphu.vn)."""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup

from app.crawlers.base import BaseSource, RawDocument, SearchResult

logger = logging.getLogger(__name__)


class ChinhPhuSource(BaseSource):
    """Crawler adapter cho vanban.chinhphu.vn (hỗ trợ tìm kiếm ASP.NET WebForms)."""

    name = "chinhphu"
    display_name = "Cổng TTĐT Chính phủ (vanban.chinhphu.vn)"
    base_url = "https://vanban.chinhphu.vn"

    def search(self, query: str, limit: int = 10, doc_type: Optional[str] = None) -> List[SearchResult]:
        results: List[SearchResult] = []
        q_up = (query or "").upper()
        inferred_type = doc_type
        if not inferred_type:
            if "NĐ-CP" in q_up or "ND-CP" in q_up or "NGHỊ ĐỊNH" in q_up:
                inferred_type = "Nghị định"
            elif "/TT-" in q_up or "/TTLT-" in q_up or "THÔNG TƯ" in q_up:
                inferred_type = "Thông tư"
            elif "/NQ-" in q_up or "NGHỊ QUYẾT" in q_up:
                inferred_type = "Nghị quyết"
            elif "/QH" in q_up or "LUẬT" in q_up:
                inferred_type = "Luật"

        if inferred_type and inferred_type in self.DOC_TYPE_URLS:
            search_url = f"{self.base_url}{self.DOC_TYPE_URLS[inferred_type]}"
        else:
            search_url = f"{self.base_url}/he-thong-van-ban?classid=1&mode=1"

        try:
            self.rate_limiter.wait()
            with httpx.Client(
                headers=self._headers(),
                timeout=self.timeout,
                follow_redirects=True,
                verify=False,
            ) as client:
                r_get = client.get(search_url)
                r_get.raise_for_status()
                soup = BeautifulSoup(r_get.text, "lxml")
                form = soup.select_one("form")
                if not form:
                    return []

                payload: Dict[str, str] = {}
                for inp in form.select("input"):
                    name = inp.get("name")
                    if name:
                        payload[name] = inp.get("value", "")

                payload["ctrl_191017_163$txtSearchKeyword"] = query
                payload["ctrl_191017_163$btnSearch"] = "Tìm kiếm"
                payload["__EVENTTARGET"] = ""
                payload["__EVENTARGUMENT"] = ""

                self.rate_limiter.wait()
                r_post = client.post(search_url, data=payload)
                r_post.raise_for_status()
                soup_p = BeautifulSoup(r_post.text, "lxml")

                seen: set[str] = set()
                parsed = self._parse_grv_documents(soup_p, inferred_type or "Văn bản", seen)
                if parsed:
                    return parsed[:limit]

                for a_tag in soup_p.select("a[href*='docid=']"):
                    href = (a_tag.get("href") or "").strip()
                    full_url = urljoin(self.base_url, href)
                    if full_url in seen:
                        continue
                    title = a_tag.get_text(" ", strip=True)
                    if len(title) < 5:
                        continue
                    seen.add(full_url)
                    so_hieu_m = re.search(r"\b(\d+/\d{4}/[A-ZĐ0-9\-]+)\b", title)
                    results.append(
                        SearchResult(
                            title=title,
                            url=full_url,
                            source=self.name,
                            so_hieu=so_hieu_m.group(1) if so_hieu_m else None,
                        )
                    )
                    if len(results) >= limit:
                        break
        except Exception as exc:
            logger.warning("[chinhphu] Tìm kiếm '%s' thất bại: %s", query, exc)
        return results

    def list_documents(self, page: int = 1, limit: int = 20) -> List[SearchResult]:
        return self.search("Luật", limit=limit)

    DOC_TYPE_URLS: Dict[str, str] = {
        "Luật": "/he-thong-van-ban?classid=1&mode=1&typegroupid=3",
        "Nghị định": "/he-thong-van-ban?classid=1&mode=1&typegroupid=4",
        "Thông tư": "/he-thong-van-ban?classid=1&mode=1&typegroupid=6",
        "Nghị quyết": "/he-thong-van-ban?classid=509&mode=1",
    }

    @staticmethod
    def _extract_hidden_form_fields(soup: BeautifulSoup) -> Dict[str, str]:
        data: Dict[str, str] = {}
        for inp in soup.find_all("input"):
            name = inp.get("name")
            if name:
                data[name] = inp.get("value", "")
        return data

    def _parse_grv_documents(
        self,
        soup: BeautifulSoup,
        doc_type: str,
        seen_urls: set[str],
        keyword_low: str = "",
    ) -> List[SearchResult]:
        grv = soup.find(id=lambda x: x and "grvDocument" in x)
        if not grv:
            return []
        found: List[SearchResult] = []
        for tr in grv.find_all("tr"):
            tds = tr.find_all("td")
            if len(tds) < 3:
                continue
            a_sh = tds[0].find("a", href=True)
            if not a_sh or "docid=" not in a_sh["href"].lower():
                continue
            href = a_sh["href"].strip()
            full_url = href if href.startswith("http") else f"{self.base_url}{href}"
            if full_url in seen_urls:
                continue

            raw_sh_text = a_sh.get_text(" ", strip=True)
            so_hieu = raw_sh_text.split()[0] if raw_sh_text else None
            date_text = tds[1].get_text(" ", strip=True)
            m_year = re.search(r"((?:19|20)\d{2})", date_text) or re.search(r"/((?:19|20)\d{2})/", so_hieu or "")
            year_str = m_year.group(1) if m_year else None

            a_title = tds[2].find("a", href=True)
            raw_title = (a_title.get_text(" ", strip=True) if a_title else tds[2].get_text(" ", strip=True)).strip()
            if not raw_title:
                continue
            # Gắn tiền tố loại văn bản + số hiệu nếu tiêu đề chưa có
            title = f"{doc_type} {so_hieu}: {raw_title}" if (so_hieu and so_hieu.lower() not in raw_title.lower()) else raw_title

            if keyword_low:
                haystack = f"{title} {so_hieu or ''}".lower()
                if keyword_low not in haystack:
                    continue

            seen_urls.add(full_url)
            found.append(
                SearchResult(
                    title=title,
                    url=full_url,
                    source=self.name,
                    so_hieu=so_hieu,
                    snippet=year_str,
                )
            )
        return found

    CONGBAO_SEARCH_API = "https://api-searchcongbao.chinhphu.vn/search/van-ban"
    CONGBAO_TYPE_FILTERS: Dict[str, List[str]] = {
        "Luật": ["Luật", "Bộ luật"],
        "Nghị định": ["Nghị định"],
        "Thông tư": ["Thông tư", "Thông tư liên tịch"],
        "Nghị quyết": ["Nghị quyết"],
        "Quyết định": ["Quyết định"],
    }

    @staticmethod
    def _congbao_meta_dir():
        from app.core.config import settings

        d = settings.raw_dir / "congbao_meta"
        d.mkdir(parents=True, exist_ok=True)
        return d

    @staticmethod
    def _is_docx_file(f: Dict[str, Any]) -> bool:
        ext = str(f.get("file_extension") or "").lower().strip()
        url = str(f.get("duong_dan") or "").lower().strip()
        return ext == "docx" or url.endswith(".docx") or ".docx?" in url

    @staticmethod
    def _is_pdf_file(f: Dict[str, Any]) -> bool:
        ext = str(f.get("file_extension") or "").lower().strip()
        url = str(f.get("duong_dan") or "").lower().strip()
        # Lưu ý: các file Công báo năm 2013-2016 đôi khi không có dấu chấm trước pdf (vd: ...nd-cppdf)
        return ext == "pdf" or ext.endswith("pdf") or url.endswith("pdf") or ".pdf?" in url

    def discover_by_type(
        self,
        doc_type: str = "Nghị định",
        *,
        limit: Optional[int] = None,
        year_from: Optional[int] = None,
        keyword: Optional[str] = None,
        refresh: bool = False,
    ) -> List[SearchResult]:
        """
        Quét cạn 100% danh mục Nghị định / Thông tư / Luật / Nghị quyết theo từng năm từ API chính thức
        Công báo Chính phủ (api-searchcongbao.chinhphu.vn) — hỗ trợ mọi loại văn bản, cache sẵn metadata & file đính kèm.
        """
        from datetime import datetime
        import json

        type_filters = self.CONGBAO_TYPE_FILTERS.get(doc_type, [doc_type])
        current_year = datetime.now().year
        start_year = int(year_from) if year_from else max(2013, current_year - 10)
        years_to_scan = list(range(current_year, start_year - 1, -1))
        kw = (keyword or "").strip()

        all_results: List[SearchResult] = []
        seen_ids: set[int] = set()
        meta_dir = self._congbao_meta_dir()

        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        with httpx.Client(headers=headers, timeout=25.0, follow_redirects=True, verify=False) as client:
            for yr in years_to_scan:
                page = 1
                while page <= 80:
                    try:
                        resp = client.post(
                            self.CONGBAO_SEARCH_API,
                            json={
                                "query": kw,
                                "page": page,
                                "size": 20,
                                "filters": {
                                    "ten_loai_van_ban": type_filters,
                                    "nam": [str(yr)],
                                },
                            },
                        )
                        resp.raise_for_status()
                        payload = resp.json() or {}
                    except Exception as exc:
                        logger.warning("[congbao] Quét %s năm %d trang %d lỗi: %s", doc_type, yr, page, exc)
                        break

                    rows = payload.get("data") or []
                    if not rows:
                        break

                    added_on_page = 0
                    for it in rows:
                        vb_id = it.get("id_van_ban")
                        if not vb_id or vb_id in seen_ids:
                            continue
                        seen_ids.add(vb_id)

                        so_hieu = (it.get("so_ky_hieu") or "").strip() or None
                        trich_yeu = (it.get("trich_yeu") or "").strip()
                        loai = (it.get("loai_van_ban") or doc_type).strip()
                        if so_hieu and trich_yeu:
                            title = f"{loai} {so_hieu}: {trich_yeu}"
                        else:
                            title = trich_yeu or f"{loai} {so_hieu or vb_id}"

                        # Cache sẵn metadata + danh sách tệp đính kèm (.docx/.pdf) để bước crawl không phải gọi lại search API
                        try:
                            (meta_dir / f"{vb_id}.json").write_text(
                                json.dumps(it, ensure_ascii=False), encoding="utf-8"
                            )
                        except Exception:
                            pass

                        canonical_url = f"https://congbao.chinhphu.vn/van-ban-api/{vb_id}"
                        all_results.append(
                            SearchResult(
                                title=title,
                                url=canonical_url,
                                source=self.name,
                                so_hieu=so_hieu,
                                snippet=str(yr),
                            )
                        )
                        added_on_page += 1
                        if limit is not None and len(all_results) >= limit:
                            return all_results[:limit]

                    total_yr = int(payload.get("total") or 0)
                    if added_on_page == 0 or page * len(rows) >= total_yr:
                        break
                    page += 1

        return all_results if limit is None else all_results[:limit]

    def fetch_document(self, url: str, use_cache: bool = True) -> RawDocument:
        # Hỗ trợ URL chuẩn Công báo API (https://congbao.chinhphu.vn/van-ban-api/{id_van_ban})
        if "/van-ban-api/" in url:
            import hashlib
            import json

            vb_id = url.rsplit("/", 1)[-1].strip()
            meta_file = self._congbao_meta_dir() / f"{vb_id}.json"
            if meta_file.exists():
                raw_json = meta_file.read_text(encoding="utf-8", errors="ignore")
            else:
                raw_json = json.dumps({"id_van_ban": vb_id})
            h = hashlib.sha256(raw_json.encode("utf-8")).hexdigest()
            return RawDocument(
                url=url,
                source=self.name,
                html=raw_json,
                content_hash=h,
                raw_path=str(meta_file),
            )

        if use_cache:
            cached = self.load_cached_html(url)
            if cached:
                html, content_hash, raw_path = cached
                return RawDocument(
                    url=url,
                    source=self.name,
                    html=html,
                    content_hash=content_hash,
                    raw_path=raw_path,
                )
        resp = self.http_get(url)
        html = resp.text
        content_hash, raw_path = self.cache_raw_html(url, html)
        return RawDocument(
            url=url,
            source=self.name,
            html=html,
            content_hash=content_hash,
            raw_path=raw_path,
        )

    @staticmethod
    def _normalize_ocr_line(line: str) -> str:
        s = (line or "").strip()
        if not s:
            return ""
        # Chuẩn hóa lỗi OCR phổ biến ở đầu dòng Điều / Chương / Mục
        s = re.sub(
            r"^(?:Điều|Dieu|Đieu|Diêu|Diéu|Điéu|Điêu|Diễu|Diều)\s+(\d+)\s*[\.:]?",
            r"Điều \1.",
            s,
            flags=re.IGNORECASE,
        )
        s = re.sub(
            r"^(?:Chương|Chuong|Chưong|Chươn[gq])\s+([IVXLC]+|\d+)",
            r"Chương \1",
            s,
            flags=re.IGNORECASE,
        )
        return s

    def _extract_text_from_pdf_url(self, pdf_url: str, max_ocr_pages: int = 35) -> str:
        """
        Tải (có cache) và trích xuất toàn văn từ PDF chính thức tốc độ cao:
          - Ưu tiên text gốc PyMuPDF (0.01s/trang).
          - Với PDF scan ảnh: render ảnh xám dpi=100 + chạy RapidOCR song song đa luồng (4 threads CPU)
            + dừng sớm ngay khi đã qua phần 'Nơi nhận:' / sang 'PHỤ LỤC' (biểu mẫu).
        """
        from concurrent.futures import ThreadPoolExecutor
        import hashlib
        import os
        import pymupdf
        from app.core.config import settings

        pdf_dir = settings.raw_dir / "chinhphu_pdfs"
        pdf_dir.mkdir(parents=True, exist_ok=True)
        h = hashlib.sha256(pdf_url.encode("utf-8")).hexdigest()[:16]
        pdf_path = pdf_dir / f"{h}.pdf"
        txt_path = pdf_dir / f"{h}.txt"

        if txt_path.exists():
            cached_txt = txt_path.read_text(encoding="utf-8", errors="ignore")
            if len(cached_txt.strip()) >= 100:
                return cached_txt

        if not pdf_path.exists() or pdf_path.stat().st_size < 1000:
            self.rate_limiter.wait()
            with httpx.Client(
                headers=self._headers(),
                timeout=max(self.timeout, 45),
                follow_redirects=True,
                verify=False,
            ) as client:
                r = client.get(pdf_url)
                r.raise_for_status()
                pdf_path.write_bytes(r.content)

        doc = pymupdf.open(str(pdf_path))
        total_pages = len(doc)
        sig_re = re.compile(
            r"^(?:Người ký|Email|Cơ quan|Thời gian ký)\s*:.*$",
            re.IGNORECASE | re.MULTILINE,
        )

        # Bước 1: Quét nhanh text gốc & chuẩn bị ảnh xám (dpi=100) cho các trang scan cần OCR
        page_results: Dict[int, str] = {}
        ocr_inputs: List[tuple[int, bytes]] = []
        for idx in range(total_pages):
            page = doc[idx]
            native = sig_re.sub("", page.get_text("text") or "").strip()
            if len(native) >= 40:
                page_results[idx] = native
            elif len(ocr_inputs) < max_ocr_pages:
                pix = page.get_pixmap(dpi=100, colorspace=pymupdf.csGRAY)
                ocr_inputs.append((idx, pix.tobytes("png")))
        doc.close()

        # Bước 2: Chạy RapidOCR song song đa luồng (ONNXRuntime giải phóng GIL -> tăng tốc 3x-4x trên CPU nhiều nhân)
        if ocr_inputs:
            from app.services.official_pdf_service import _get_ocr_engine

            ocr_engine = _get_ocr_engine()
            workers = min(4, max(2, (os.cpu_count() or 2) // 2))

            def _ocr_one(item: tuple[int, bytes]) -> tuple[int, str]:
                p_idx, png_bytes = item
                res, _ = ocr_engine(png_bytes)
                if not res:
                    return p_idx, ""
                sorted_res = sorted(
                    res,
                    key=lambda it: (min(pt[1] for pt in it[0]), min(pt[0] for pt in it[0])),
                )
                lines = [self._normalize_ocr_line(txt) for _box, txt, _score in sorted_res if txt and txt.strip()]
                return p_idx, "\n".join(l for l in lines if l)

            with ThreadPoolExecutor(max_workers=workers) as pool:
                for p_idx, text_out in pool.map(_ocr_one, ocr_inputs):
                    if text_out:
                        page_results[p_idx] = text_out

        # Bước 3: Ghép lại đúng thứ tự trang (cắt bỏ phụ lục biểu mẫu nếu đã qua phần ký tên)
        ordered_pages: List[str] = []
        saw_signature_end = False
        for idx in sorted(page_results.keys()):
            txt = page_results[idx]
            if saw_signature_end and re.search(r"^\s*(?:PHỤ LỤC|PHU LUC|MẪU SỐ|MAU SO)\b", txt, re.IGNORECASE | re.MULTILINE):
                break
            ordered_pages.append(txt)
            if re.search(r"(?:Nơi nhận|Noi nhan)\s*:", txt, re.IGNORECASE):
                saw_signature_end = True

        full_text = "\n\n".join(p for p in ordered_pages if p.strip()).strip()
        if full_text:
            txt_path.write_text(full_text, encoding="utf-8")
        return full_text

    @staticmethod
    def _clean_congbao_headers(text: str) -> str:
        """Loại bỏ ký tự NUL (0x00), tiêu đề trang Công báo lặp lại và số trang đứng lẻ."""
        text = (text or "").replace("\x00", "")
        text = re.sub(
            r"(?m)^\s*CÔNG\s+BÁO\s*/\s*Số[^\n]*$",
            "",
            text,
            flags=re.IGNORECASE,
        )
        text = re.sub(r"(?m)^\s*\d{1,3}\s*$", "", text)
        return re.sub(r"\n{3,}", "\n\n", text).strip()

    def _extract_text_from_congbao_files(
        self,
        files: List[Dict[str, Any]],
        cache_key: str,
    ) -> str:
        """Tải & ghép toàn văn tiếng Việt Unicode 100% có dấu từ danh_sach_tep_van_ban (.docx / PDF điện tử Công báo)."""
        import hashlib
        import io
        import pymupdf
        from app.core.config import settings

        cache_dir = settings.raw_dir / "congbao_texts"
        cache_dir.mkdir(parents=True, exist_ok=True)
        h = hashlib.sha256(cache_key.encode("utf-8")).hexdigest()[:16]
        txt_cache = cache_dir / f"{h}.txt"
        if txt_cache.exists():
            cached = txt_cache.read_text(encoding="utf-8", errors="ignore").strip()
            if len(cached) >= 150:
                return cached

        ordered = sorted(files or [], key=lambda f: int(f.get("thu_tu") or 999))
        docx_urls = [f["duong_dan"] for f in ordered if f.get("duong_dan") and self._is_docx_file(f)]
        pdf_urls = [f["duong_dan"] for f in ordered if f.get("duong_dan") and self._is_pdf_file(f)]

        parts_text: List[str] = []
        with httpx.Client(
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36"},
            timeout=35.0,
            follow_redirects=True,
            verify=False,
        ) as client:
            if docx_urls:
                from docx import Document as DocxDocument

                for u in docx_urls:
                    try:
                        rd = client.get(u)
                        rd.raise_for_status()
                        d = DocxDocument(io.BytesIO(rd.content))
                        t = "\n".join(p.text.strip() for p in d.paragraphs if p.text and p.text.strip())
                        if t:
                            parts_text.append(t)
                    except Exception as exc:
                        logger.warning("[congbao] Lỗi đọc DOCX %s: %s", u, exc)

            if not parts_text and pdf_urls:
                for u in pdf_urls:
                    try:
                        rp = client.get(u)
                        rp.raise_for_status()
                        if rp.content[:4] != b"%PDF":
                            continue
                        pdf_doc = pymupdf.open(stream=rp.content, filetype="pdf")
                        pages = [pdf_doc[i].get_text("text") or "" for i in range(len(pdf_doc))]
                        pdf_doc.close()
                        t = self._clean_congbao_headers("\n".join(pages))
                        if len(t) >= 100:
                            parts_text.append(t)
                    except Exception as exc:
                        logger.warning("[congbao] Lỗi đọc PDF điện tử %s: %s", u, exc)

        full_text = "\n\n".join(parts_text).replace("\x00", "").strip()
        if len(full_text) >= 150:
            txt_cache.write_text(full_text, encoding="utf-8")
            return full_text
        return ""

    def _fetch_text_from_congbao_api(self, so_hieu: str) -> str:
        """
        Tra cứu văn bản trên API chính thức Công báo Chính phủ (api-searchcongbao.chinhphu.vn)
        và trích xuất text Unicode tiếng Việt gốc 100% chuẩn từ file .docx / PDF điện tử (không cần OCR).
        """
        from app.services.legal_graph_service import normalize_so_hieu

        target_sh = normalize_so_hieu(so_hieu)
        if not target_sh:
            return ""

        with httpx.Client(
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            timeout=25.0,
            follow_redirects=True,
            verify=False,
        ) as client:
            r = client.post(
                self.CONGBAO_SEARCH_API,
                json={"query": so_hieu.strip(), "page": 1, "size": 10, "filters": {}},
            )
            r.raise_for_status()
            items = (r.json() or {}).get("data") or []

        matched = None
        for it in items:
            if normalize_so_hieu(it.get("so_ky_hieu")) == target_sh:
                matched = it
                break
        if not matched:
            return ""

        return self._extract_text_from_congbao_files(
            matched.get("danh_sach_tep_van_ban") or [],
            cache_key=target_sh,
        )

    def _extract_text_from_docx_url(self, docx_url: str) -> str:
        """Tải và đọc trực tiếp file .docx đính kèm (0.05s, giữ 100% dấu tiếng Việt, không cần OCR)."""
        import io
        from docx import Document as DocxDocument

        self.rate_limiter.wait()
        with httpx.Client(
            headers=self._headers(),
            timeout=max(self.timeout, 30),
            follow_redirects=True,
            verify=False,
        ) as client:
            r = client.get(docx_url)
            r.raise_for_status()
            d = DocxDocument(io.BytesIO(r.content))
            return "\n".join(p.text.strip() for p in d.paragraphs if p.text and p.text.strip())

    def parse(self, raw_doc: RawDocument) -> Dict[str, Any]:
        # Nhánh 1: Dữ liệu chuẩn từ Công báo API (https://congbao.chinhphu.vn/van-ban-api/{id_van_ban})
        if "/van-ban-api/" in (raw_doc.url or ""):
            import json

            it = json.loads(raw_doc.html or "{}")
            so_hieu = (it.get("so_ky_hieu") or "").strip() or None
            loai = (it.get("loai_van_ban") or "Nghị định").strip()
            trich_yeu = (it.get("trich_yeu") or "").strip()
            ten = f"{loai} {so_hieu}: {trich_yeu}" if (so_hieu and trich_yeu) else (trich_yeu or so_hieu or "Văn bản")
            co_quan_list = it.get("ten_co_quan") or []
            co_quan = ", ".join(str(x).strip() for x in co_quan_list if x) or "Chính phủ"
            ngay_bh_raw = str(it.get("ngay_ban_hanh") or "").split("T")[0] or None
            ngay_hl_raw = str(it.get("ngay_co_hieu_luc") or "").split("T")[0] or None
            ngay_het_hl = it.get("ngay_het_hieu_luc")
            nam = None
            if ngay_bh_raw and len(ngay_bh_raw) >= 4 and ngay_bh_raw[:4].isdigit():
                nam = int(ngay_bh_raw[:4])
            elif so_hieu:
                ym = re.search(r"/((?:19|20)\d{2})/", so_hieu)
                if ym:
                    nam = int(ym.group(1))

            metadata: Dict[str, Any] = {
                "so_hieu": so_hieu,
                "ten": ten,
                "loai_van_ban": loai,
                "co_quan_ban_hanh": co_quan,
                "ngay_ban_hanh": ngay_bh_raw,
                "ngay_hieu_luc": ngay_hl_raw,
                "tinh_trang_hieu_luc": "Hết hiệu lực" if ngay_het_hl else "Còn hiệu lực",
                "nam": nam,
            }

            raw_text = self._extract_text_from_congbao_files(
                it.get("danh_sach_tep_van_ban") or [],
                cache_key=so_hieu or str(it.get("id_van_ban") or raw_doc.url),
            )
            if not raw_text and so_hieu:
                raw_text = self._fetch_text_from_congbao_api(so_hieu)
            if len((raw_text or "").strip()) < 100:
                raise RuntimeError(
                    f"Không trích xuất được toàn văn tiếng Việt từ file Công báo cho '{so_hieu or ten}'"
                )
            return {"metadata": metadata, "raw_text": raw_text}

        soup = BeautifulSoup(raw_doc.html, "lxml")
        for tag in soup(["script", "style", "noscript", "iframe", "header", "footer", "nav"]):
            tag.decompose()

        metadata: Dict[str, Any] = {
            "so_hieu": None,
            "ten": None,
            "loai_van_ban": "Nghị định",
            "co_quan_ban_hanh": "Chính phủ",
            "ngay_ban_hanh": None,
            "ngay_hieu_luc": None,
            "tinh_trang_hieu_luc": "Còn hiệu lực",
            "nam": None,
        }

        # 1. Tìm link file .docx (ưu tiên nhất - 0.05s, đủ dấu tiếng Việt) và .pdf đính kèm trên datafiles.chinhphu.vn
        docx_links: List[str] = []
        pdf_links: List[str] = []
        for a in soup.find_all("a", href=True):
            href = (a.get("href") or "").strip()
            low = href.lower()
            if low.endswith(".docx") or ".docx?" in low:
                full_docx = urljoin(self.base_url, href)
                if full_docx not in docx_links:
                    docx_links.append(full_docx)
            elif ".pdf" in low:
                full_pdf = urljoin(self.base_url, href)
                if full_pdf not in pdf_links:
                    pdf_links.append(full_pdf)
        # Ưu tiên file .signed.pdf trước
        pdf_links.sort(key=lambda u: (0 if "signed.pdf" in u.lower() else 1, len(u)))

        # 2. Đọc metadata từ bảng thông tin chi tiết văn bản
        title_el = soup.select_one("h1, .doc-title, title")
        if title_el:
            t = title_el.get_text(" ", strip=True)
            t = re.sub(r"\s*\|\s*Hệ thống văn bản.*$", "", t, flags=re.IGNORECASE).strip()
            if t:
                metadata["ten"] = t

        for tr in soup.select("table tr"):
            tds = [td.get_text(" ", strip=True) for td in tr.find_all(["td", "th"])]
            if len(tds) >= 2:
                k, v = tds[0].lower(), tds[1].strip()
                if not v or len(k) > 60:
                    continue
                if "số ký hiệu" in k or "số hiệu" in k:
                    metadata["so_hieu"] = v
                elif "ngày ban hành" in k:
                    metadata["ngay_ban_hanh"] = v
                elif "ngày có hiệu lực" in k or "ngày hiệu lực" in k:
                    metadata["ngay_hieu_luc"] = v
                elif "cơ quan ban hành" in k:
                    metadata["co_quan_ban_hanh"] = v
                elif "loại văn bản" in k:
                    metadata["loai_van_ban"] = v
                elif "tình trạng" in k:
                    metadata["tinh_trang_hieu_luc"] = v

        if metadata["so_hieu"]:
            ym = re.search(r"/(\d{4})/", metadata["so_hieu"])
            if ym:
                metadata["nam"] = int(ym.group(1))

        # 3. Trích xuất toàn văn theo thứ tự ưu tiên chất lượng & tốc độ:
        #    (a) API Công báo Chính phủ (.docx / PDF điện tử có sẵn lớp text tiếng Việt 100% có dấu, ~1s)
        #    (b) File .docx đính kèm trực tiếp trên trang
        #    (c) PDF đính kèm trên datafiles.chinhphu.vn (chỉ dùng lớp text gốc PyMuPDF, KHÔNG dùng RapidOCR lỗi dấu)
        raw_text = ""
        if metadata.get("so_hieu"):
            try:
                raw_text = self._fetch_text_from_congbao_api(metadata["so_hieu"])
            except Exception as exc:
                logger.warning("[congbao] Tra cứu %s thất bại: %s", metadata["so_hieu"], exc)
        if not raw_text and docx_links:
            try:
                raw_text = self._extract_text_from_docx_url(docx_links[0])
            except Exception as exc:
                logger.warning("[chinhphu] Không đọc được DOCX %s: %s", docx_links[0], exc)
        if not raw_text and pdf_links:
            try:
                # Chỉ lấy text gốc từ PDF nếu PDF có lớp text (max_ocr_pages=0 để tránh text không dấu/lỗi chính tả)
                raw_text = self._extract_text_from_pdf_url(pdf_links[0], max_ocr_pages=0)
            except Exception as exc:
                logger.warning("[chinhphu] Không trích xuất được PDF %s: %s", pdf_links[0], exc)

        # 4. Fallback HTML: CHỈ lấy đúng vùng nội dung văn bản (tuyệt đối KHÔNG lấy soup.body chứa sidebar Văn bản mới)
        if not raw_text:
            content_el = soup.select_one(".doc-content, .detail-content, #doc-content")
            if content_el:
                for br in content_el.find_all("br"):
                    br.replace_with("\n")
                for blk in content_el.find_all(["p", "div", "li", "tr"]):
                    blk.insert_before("\n")
                    blk.insert_after("\n")
                raw_text = content_el.get_text()

        return {"metadata": metadata, "raw_text": raw_text}
