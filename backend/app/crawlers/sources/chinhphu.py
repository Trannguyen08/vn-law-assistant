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

    def search(self, query: str, limit: int = 10) -> List[SearchResult]:
        results: List[SearchResult] = []
        search_url = "https://vanban.chinhphu.vn/he-thong-van-ban?classid=1&mode=1&typegroupid=3"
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

                self.rate_limiter.wait()
                r_post = client.post(search_url, data=payload)
                r_post.raise_for_status()
                soup_p = BeautifulSoup(r_post.text, "lxml")

                seen = set()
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

    def fetch_document(self, url: str, use_cache: bool = True) -> RawDocument:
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

    def parse(self, raw_doc: RawDocument) -> Dict[str, Any]:
        soup = BeautifulSoup(raw_doc.html, "lxml")
        for tag in soup(["script", "style", "noscript", "iframe", "header", "footer", "nav"]):
            tag.decompose()

        metadata: Dict[str, Any] = {
            "so_hieu": None,
            "ten": None,
            "loai_van_ban": "Luật",
            "co_quan_ban_hanh": "Quốc hội",
            "ngay_ban_hanh": None,
            "ngay_hieu_luc": None,
            "tinh_trang_hieu_luc": "Còn hiệu lực",
            "nam": None,
        }

        title_el = soup.select_one("h1, .doc-title, title")
        if title_el:
            metadata["ten"] = title_el.get_text(" ", strip=True)

        for tr in soup.select("table tr"):
            tds = [td.get_text(" ", strip=True) for td in tr.find_all(["td", "th"])]
            if len(tds) >= 2:
                k, v = tds[0].lower(), tds[1].strip()
                if not v:
                    continue
                if "số ký hiệu" in k or "số hiệu" in k:
                    metadata["so_hieu"] = v
                elif "ngày ban hành" in k:
                    metadata["ngay_ban_hanh"] = v
                elif "cơ quan ban hành" in k:
                    metadata["co_quan_ban_hanh"] = v
                elif "loại văn bản" in k:
                    metadata["loai_van_ban"] = v

        content_el = (
            soup.select_one(".doc-content, .detail-content, #content, article")
            or soup.body
            or soup
        )
        for br in content_el.find_all("br"):
            br.replace_with("\n")
        for blk in content_el.find_all(["p", "div", "li", "tr"]):
            blk.insert_before("\n")
            blk.insert_after("\n")

        raw_text = content_el.get_text()
        if metadata["so_hieu"]:
            ym = re.search(r"/(\d{4})/", metadata["so_hieu"])
            if ym:
                metadata["nam"] = int(ym.group(1))
        return {"metadata": metadata, "raw_text": raw_text}
