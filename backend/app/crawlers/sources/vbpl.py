"""Adapter nguồn Cơ sở dữ liệu quốc gia về văn bản pháp luật (vbpl.vn - Bộ Tư pháp)."""

from __future__ import annotations

import json
import logging
import re
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional

from bs4 import BeautifulSoup

from app.core.config import settings
from app.crawlers.base import BaseSource, RawDocument, SearchResult

logger = logging.getLogger(__name__)


def _strip_accents(text: str) -> str:
    """Chuyển chuỗi tiếng Việt có dấu sang không dấu viết thường để so khớp slug."""
    text = (text or "").replace("đ", "d").replace("Đ", "D")
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch)).lower()


def _slug_to_tokens(slug: str) -> set[str]:
    return {t for t in re.split(r"[^a-z0-9]+", _strip_accents(slug)) if t}


def _extract_so_hieu_from_slug(slug: str) -> Optional[str]:
    low = slug.lower()
    m = re.search(
        r"(?:-so-|^|-)(\d{1,4}-\d{4}-(?:qh\d+|nd-cp|tt-[a-z0-9]+|ttlt-[a-z0-9]+(?:-[a-z0-9]+)?|ubtvqh\d+|nq-cp|nq-qh\d+|nq-hdtp|qd-ttg))(?:-|--|$)",
        low,
    )
    if m:
        parts = m.group(1).split("-")
        num, year = parts[0], parts[1]
        tail = (
            "-".join(parts[2:])
            .upper()
            .replace("ND-CP", "NĐ-CP")
            .replace("QD-TTG", "QĐ-TTg")
            .replace("NQ-HDTP", "NQ-HĐTP")
        )
        return f"{num}/{year}/{tail}"
    return None


def _extract_year_from_slug(slug: str) -> Optional[int]:
    m = re.search(r"(?:nam-|-)((?:19|20)\d{2})(?:-|--|$)", slug.lower())
    if m:
        y = int(m.group(1))
        if 1990 <= y <= 2030:
            return y
    return None


DOC_TYPE_SLUGS: Dict[str, tuple[str, ...]] = {
    "Luật": ("luat-", "bo-luat-", "hien-phap-"),
    "Nghị định": ("nghi-dinh-",),
    "Thông tư": ("thong-tu-", "thong-tu-lien-tich-"),
    "Nghị quyết": ("nghi-quyet-",),
}


class VbplSource(BaseSource):
    """Crawler adapter cho vbpl.vn (phiên bản Next.js SSR + sitemap chính thức)."""

    name = "vbpl"
    display_name = "CSDL Quốc gia về VBPL (vbpl.vn)"
    base_url = "https://vbpl.vn"

    @property
    def _sitemap_cache_file(self) -> Path:
        return settings.raw_dir / "vbpl_sitemap_laws.json"

    def _sitemap_cache_for_type(self, doc_type: str) -> Path:
        key = _strip_accents(doc_type).replace(" ", "_")
        return settings.raw_dir / f"vbpl_sitemap_{key}.json"

    def _load_sitemap_by_type(self, doc_type: str = "Luật", refresh: bool = False) -> List[str]:
        """Đọc danh sách URL theo loại văn bản (Luật / Nghị định / Thông tư / Nghị quyết) từ sitemap vbpl.vn."""
        prefixes = DOC_TYPE_SLUGS.get(doc_type, DOC_TYPE_SLUGS["Luật"])
        cache_file = self._sitemap_cache_file if doc_type == "Luật" else self._sitemap_cache_for_type(doc_type)

        if not refresh and cache_file.exists():
            try:
                data = json.loads(cache_file.read_text(encoding="utf-8"))
                if isinstance(data, list) and len(data) > 10:
                    return data
            except Exception:
                pass

        matched: List[str] = []
        for idx in range(1, 13):
            url = f"https://vbpl.vn/sitemap/{idx}.xml"
            try:
                resp = self.http_get(url)
                locs = re.findall(r"<loc>([^<]+)</loc>", resp.text)
                for loc in locs:
                    slug = loc.rsplit("/", 1)[-1].lower()
                    if slug.startswith(prefixes):
                        matched.append(loc)
            except Exception as exc:
                logger.warning("[vbpl] Không tải được %s: %s", url, exc)

        if matched:
            cache_file.write_text(
                json.dumps(matched, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        return matched

    def _load_sitemap_laws(self, refresh: bool = False) -> List[str]:
        """Đọc danh sách URL Hiến pháp / Bộ luật / Luật từ sitemap chính thức của vbpl.vn (có cache)."""
        return self._load_sitemap_by_type("Luật", refresh=refresh)

    def discover_by_type(
        self,
        doc_type: str = "Nghị định",
        *,
        limit: Optional[int] = None,
        year_from: Optional[int] = None,
        keyword: Optional[str] = None,
        refresh: bool = False,
    ) -> List[SearchResult]:
        """Quét cạn toàn bộ danh mục Nghị định / Thông tư / Luật / Nghị quyết từ sitemap chính thức vbpl.vn."""
        urls = self._load_sitemap_by_type(doc_type, refresh=refresh)
        if not urls:
            return []

        kw_tokens = _slug_to_tokens(keyword) if keyword else set()
        candidates: List[tuple[int, str]] = []
        for url in urls:
            slug = url.rsplit("/", 1)[-1].lower()
            base_slug = slug.split("--")[0]
            year = _extract_year_from_slug(base_slug) or 0
            if year_from and year and year < year_from:
                continue
            if kw_tokens:
                s_tokens = _slug_to_tokens(base_slug)
                if not (kw_tokens & s_tokens):
                    continue
            candidates.append((year, url))

        # Ưu tiên văn bản ban hành mới nhất trước; limit=None => quét cạn toàn bộ
        candidates.sort(key=lambda x: x[0], reverse=True)
        selected = candidates if limit is None else candidates[:limit]
        results: List[SearchResult] = []
        for year, url in selected:
            slug = url.rsplit("/", 1)[-1]
            base_slug = slug.split("--")[0]
            so_hieu = _extract_so_hieu_from_slug(base_slug)
            title = base_slug.replace("-", " ").title()
            results.append(
                SearchResult(
                    title=title,
                    url=url,
                    source=self.name,
                    so_hieu=so_hieu,
                    snippet=str(year) if year else None,
                )
            )
        return results

    def search(self, query: str, limit: int = 10) -> List[SearchResult]:
        """Tìm kiếm văn bản trên chỉ mục sitemap chính thức của vbpl.vn (hỗ trợ Luật, Nghị định, Thông tư)."""
        q_clean = _strip_accents(query)
        target_type = "Luật"
        if "nghi dinh" in q_clean or "nd-cp" in q_clean:
            target_type = "Nghị định"
        elif "thong tu" in q_clean or "/tt-" in q_clean or "-tt-" in q_clean:
            target_type = "Thông tư"
        elif "nghi quyet" in q_clean or "nq-cp" in q_clean:
            target_type = "Nghị quyết"

        laws = self._load_sitemap_by_type(target_type)
        if not laws and target_type != "Luật":
            laws = self._load_sitemap_laws()
        if not laws:
            return []

        q_tokens = _slug_to_tokens(query)
        if not q_tokens:
            return []

        # Nhận diện số hiệu trong query nếu có (vd: 09/2017/QH14, 168/2024/NĐ-CP -> 168-2024-nd-cp)
        so_hieu_m = re.search(r"(\d+)[/-](\d{4})[/-](qh\d+|nd-cp|tt-[a-z0-9-]+|nq-cp)", q_clean)
        so_hieu_slug = f"{so_hieu_m.group(1)}-{so_hieu_m.group(2)}-{so_hieu_m.group(3)}" if so_hieu_m else None

        scored: List[tuple[float, str]] = []
        for url in laws:
            slug = url.rsplit("/", 1)[-1].lower()
            base_slug = slug.split("--")[0]
            if so_hieu_slug and so_hieu_slug in base_slug:
                scored.append((100.0, url))
                continue

            s_tokens = _slug_to_tokens(base_slug)
            overlap = len(q_tokens & s_tokens)
            if overlap == 0:
                continue
            ratio = overlap / max(len(q_tokens), 1)
            # Ưu tiên khớp chính xác tỉ lệ cao và không phải luật sửa đổi trừ khi query có 'sua doi'
            penalty = 0.0
            if "sua-doi" in base_slug and "sua" not in q_tokens:
                penalty = 0.25
            score = ratio * 10.0 + overlap * 0.5 - penalty * 5.0
            if ratio >= 0.5:
                scored.append((score, url))

        scored.sort(key=lambda x: x[0], reverse=True)
        results: List[SearchResult] = []
        for _score, url in scored[:limit]:
            slug = url.rsplit("/", 1)[-1]
            base_slug = slug.split("--")[0]
            so_hieu = _extract_so_hieu_from_slug(base_slug)
            title = base_slug.replace("-", " ").title()
            results.append(
                SearchResult(
                    title=title,
                    url=url,
                    source=self.name,
                    so_hieu=so_hieu,
                )
            )
        return results

    def list_documents(self, page: int = 1, limit: int = 20) -> List[SearchResult]:
        """Liệt kê danh sách Hiến pháp / Bộ luật / Luật từ sitemap vbpl.vn."""
        laws = self._load_sitemap_laws()
        start = max(0, (page - 1) * limit)
        results: List[SearchResult] = []
        for url in laws[start : start + limit]:
            base_slug = url.rsplit("/", 1)[-1].split("--")[0]
            results.append(
                SearchResult(
                    title=base_slug.replace("-", " ").title(),
                    url=url,
                    source=self.name,
                    so_hieu=_extract_so_hieu_from_slug(base_slug),
                )
            )
        return results

    def fetch_document(self, url: str, use_cache: bool = True) -> RawDocument:
        """Tải HTML SSR của văn bản từ vbpl.vn (có cache vào data/raw/)."""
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

    def _extract_rsc_chunks(self, html: str) -> List[str]:
        """Giải mã các chuỗi trong Next.js RSC payload (self.__next_f.push)."""
        decoded_chunks: List[str] = []
        for raw_str in re.findall(r'self\.__next_f\.push\(\[1,"(.*?)"\]\)', html, re.S):
            try:
                decoded_chunks.append(json.loads('"' + raw_str + '"'))
            except Exception:
                continue
        return decoded_chunks

    def _html_to_structured_text(self, html_fragment: str) -> str:
        soup = BeautifulSoup(html_fragment, "lxml")
        for tag in soup(["script", "style", "noscript", "iframe", "header", "footer", "nav"]):
            tag.decompose()
        for br in soup.find_all("br"):
            br.replace_with("\n")
        for block in soup.find_all(["p", "div", "li", "tr", "h1", "h2", "h3", "h4"]):
            block.insert_before("\n")
            block.insert_after("\n")
        return soup.get_text()

    def parse(self, raw_doc: RawDocument) -> Dict[str, Any]:
        """Trích xuất metadata (Schema.org Legislation JSON-LD) và toàn văn từ HTML SSR của vbpl.vn."""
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

        rsc_chunks = self._extract_rsc_chunks(raw_doc.html)
        best_html_body: Optional[str] = None

        force_map = {
            "InForce": "Còn hiệu lực",
            "NotInForce": "Hết hiệu lực",
            "PartiallyInForce": "Hết hiệu lực một phần",
        }

        for chunk in rsc_chunks:
            # 1. Tìm Schema.org Legislation JSON-LD trong __html
            if "Legislation" in chunk:
                for m in re.finditer(r'"__html"\s*:\s*"((?:\\.|[^"\\])*)"', chunk):
                    try:
                        inner_json = json.loads('"' + m.group(1) + '"')
                        obj = json.loads(inner_json)
                        if isinstance(obj, dict) and obj.get("@type") == "Legislation":
                            self._apply_legislation_json(metadata, obj, force_map)
                    except Exception:
                        pass

            # 2. Tìm chunk chứa toàn văn HTML của văn bản
            if ("<html" in chunk or "prov-article" in chunk or "Điều 1." in chunk) and len(chunk) > 800:
                if best_html_body is None or len(chunk) > len(best_html_body):
                    best_html_body = chunk

        if best_html_body:
            raw_text = self._html_to_structured_text(best_html_body)
        else:
            # Fallback cho HTML DOM cổ điển
            soup = BeautifulSoup(raw_doc.html, "lxml")
            for tag in soup(["script", "style", "noscript", "iframe", "header", "footer", "nav"]):
                tag.decompose()
            content_el = (
                soup.select_one("#toanvancontent")
                or soup.select_one("div.fulltext")
                or soup.select_one("article")
                or soup.body
                or soup
            )
            raw_text = self._html_to_structured_text(str(content_el))

        # Bổ sung metadata từ title/nội dung nếu thiếu
        if not metadata["ten"]:
            soup_t = BeautifulSoup(raw_doc.html, "lxml")
            if soup_t.title:
                t = re.sub(r"\s*\|\s*CSDL.*$", "", soup_t.title.get_text(" ", strip=True)).strip()
                if t:
                    metadata["ten"] = t

        if not metadata["so_hieu"]:
            m = re.search(r"Số:\s*([0-9]+/\d{4}/[A-ZĐ0-9\-]+)", raw_text)
            if m:
                metadata["so_hieu"] = m.group(1)
            else:
                metadata["so_hieu"] = _extract_so_hieu_from_slug(raw_doc.url)

        if not metadata["nam"]:
            if metadata["ngay_ban_hanh"]:
                ym = re.search(r"(\d{4})", metadata["ngay_ban_hanh"])
                if ym:
                    metadata["nam"] = int(ym.group(1))
            elif metadata["so_hieu"]:
                ym = re.search(r"/(\d{4})/", metadata["so_hieu"])
                if ym:
                    metadata["nam"] = int(ym.group(1))

        if metadata["ten"]:
            low = metadata["ten"].lower()
            if "hiến pháp" in low:
                metadata["loai_van_ban"] = "Hiến pháp"
            elif "bộ luật" in low:
                metadata["loai_van_ban"] = "Bộ luật"

        return {
            "metadata": metadata,
            "raw_text": raw_text,
        }

    def _apply_legislation_json(
        self,
        metadata: Dict[str, Any],
        obj: Dict[str, Any],
        force_map: Dict[str, str],
    ) -> None:
        if obj.get("name"):
            metadata["ten"] = obj["name"]
        if obj.get("legislationIdentifier"):
            metadata["so_hieu"] = obj["legislationIdentifier"]
        if obj.get("legislationType"):
            metadata["loai_van_ban"] = obj["legislationType"]
        if obj.get("legislationDate"):
            d_str = str(obj["legislationDate"])[:10]
            if re.match(r"\d{4}-\d{2}-\d{2}", d_str):
                y, m, d = d_str.split("-")
                metadata["ngay_ban_hanh"] = f"{d}/{m}/{y}"
                metadata["nam"] = int(y)
        if obj.get("legislationLegalForce"):
            metadata["tinh_trang_hieu_luc"] = force_map.get(
                obj["legislationLegalForce"], obj["legislationLegalForce"]
            )
        passed_by = obj.get("legislationPassedBy")
        if isinstance(passed_by, dict) and passed_by.get("name"):
            metadata["co_quan_ban_hanh"] = passed_by["name"]
