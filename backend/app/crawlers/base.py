"""Lớp cơ sở cho plugin nguồn crawl văn bản pháp luật (BaseSource, RobotsChecker, RateLimiter)."""

from __future__ import annotations

import hashlib
import logging
import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)


@dataclass
class SearchResult:
    """Kết quả tìm kiếm một văn bản trên nguồn."""

    title: str
    url: str
    source: str
    so_hieu: Optional[str] = None
    ngay_ban_hanh: Optional[str] = None
    tinh_trang: Optional[str] = None
    snippet: Optional[str] = None


@dataclass
class RawDocument:
    """Dữ liệu thô thu được từ nguồn trước khi qua pipeline xử lý."""

    url: str
    source: str
    html: str
    content_hash: str
    raw_path: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    raw_text: str = ""


class RateLimiter:
    """Giới hạn tốc độ gửi request (thread-safe)."""

    def __init__(self, rps: float = 1.0):
        self._lock = threading.Lock()
        self._min_interval = 1.0 / max(rps, 0.1)
        self._last_time = 0.0

    def set_rps(self, rps: float) -> None:
        with self._lock:
            self._min_interval = 1.0 / max(rps, 0.1)

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            elapsed = now - self._last_time
            if elapsed < self._min_interval:
                time.sleep(self._min_interval - elapsed)
            self._last_time = time.monotonic()


class RobotsChecker:
    """Kiểm tra và tôn trọng robots.txt theo từng domain."""

    def __init__(self, user_agent: str):
        self.user_agent = user_agent
        self._cache: Dict[str, Optional[RobotFileParser]] = {}
        self._lock = threading.Lock()

    def can_fetch(self, url: str) -> bool:
        parsed = urlparse(url)
        base = f"{parsed.scheme}://{parsed.netloc}"
        with self._lock:
            if base not in self._cache:
                rp = RobotFileParser()
                robots_url = f"{base}/robots.txt"
                try:
                    resp = httpx.get(
                        robots_url,
                        headers={"User-Agent": self.user_agent},
                        timeout=10.0,
                        follow_redirects=True,
                    )
                    if resp.status_code == 200:
                        rp.parse(resp.text.splitlines())
                        self._cache[base] = rp
                    else:
                        self._cache[base] = None
                except Exception as exc:
                    logger.warning("Không đọc được robots.txt tại %s: %s", robots_url, exc)
                    self._cache[base] = None
            rp = self._cache[base]
        if rp is None:
            return True
        return rp.can_fetch(self.user_agent, url)


class BaseSource(ABC):
    """Interface chung cho mọi nguồn crawl văn bản pháp luật."""

    name: str = "base"
    display_name: str = "Base Source"
    base_url: str = ""

    def __init__(self, rps: Optional[float] = None):
        self.user_agent = settings.crawl_user_agent
        self.timeout = settings.crawl_timeout_seconds
        self.max_retries = settings.crawl_max_retries
        self.rate_limiter = RateLimiter(rps or settings.crawl_rate_limit_rps)
        self.robots = RobotsChecker(self.user_agent)

    def _headers(self) -> Dict[str, str]:
        return {
            "User-Agent": self.user_agent,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "vi-VN,vi;q=0.9,en;q=0.5",
        }

    def http_get(self, url: str, params: Optional[Dict[str, Any]] = None) -> httpx.Response:
        """Gửi GET request có kiểm tra robots.txt, rate limit và retry exponential backoff."""
        if not self.robots.can_fetch(url):
            raise PermissionError(f"robots.txt không cho phép truy cập: {url}")

        last_exc: Optional[Exception] = None
        for attempt in range(self.max_retries):
            self.rate_limiter.wait()
            try:
                with httpx.Client(
                    headers=self._headers(),
                    timeout=self.timeout,
                    follow_redirects=True,
                    verify=False,  # Một số cổng nhà nước có chain SSL cũ
                ) as client:
                    resp = client.get(url, params=params)
                    resp.raise_for_status()
                    return resp
            except Exception as exc:
                last_exc = exc
                backoff = min(2**attempt, 8)
                logger.warning(
                    "[%s] Lỗi tải %s (lần %d/%d): %s. Thử lại sau %ds",
                    self.name,
                    url,
                    attempt + 1,
                    self.max_retries,
                    exc,
                    backoff,
                )
                time.sleep(backoff)
        raise RuntimeError(f"Không thể tải {url} sau {self.max_retries} lần thử: {last_exc}")

    def cache_raw_html(self, url: str, html: str) -> tuple[str, str]:
        """Lưu HTML thô vào data/raw/ và trả về (sha256_hash, file_path)."""
        url_hash = hashlib.md5(url.encode("utf-8")).hexdigest()[:12]
        content_hash = hashlib.sha256(html.encode("utf-8", errors="ignore")).hexdigest()
        raw_file = settings.raw_dir / f"{self.name}_{url_hash}.html"
        raw_file.write_text(html, encoding="utf-8")
        return content_hash, str(raw_file)

    def load_cached_html(self, url: str) -> Optional[tuple[str, str, str]]:
        """Đọc HTML từ cache nếu đã tồn tại."""
        url_hash = hashlib.md5(url.encode("utf-8")).hexdigest()[:12]
        raw_file = settings.raw_dir / f"{self.name}_{url_hash}.html"
        if raw_file.exists():
            html = raw_file.read_text(encoding="utf-8", errors="ignore")
            content_hash = hashlib.sha256(html.encode("utf-8", errors="ignore")).hexdigest()
            return html, content_hash, str(raw_file)
        return None

    def check_health(self) -> Dict[str, Any]:
        """Kiểm tra nhanh trạng thái kết nối nguồn."""
        try:
            with httpx.Client(headers=self._headers(), timeout=8.0, verify=False) as client:
                r = client.head(self.base_url, follow_redirects=True)
                return {
                    "name": self.name,
                    "display_name": self.display_name,
                    "base_url": self.base_url,
                    "online": r.status_code < 500,
                    "status_code": r.status_code,
                }
        except Exception as exc:
            return {
                "name": self.name,
                "display_name": self.display_name,
                "base_url": self.base_url,
                "online": False,
                "error": str(exc)[:120],
            }

    @abstractmethod
    def search(self, query: str, limit: int = 10) -> List[SearchResult]:
        """Tìm kiếm văn bản theo từ khóa hoặc số hiệu."""

    @abstractmethod
    def list_documents(self, page: int = 1, limit: int = 20) -> List[SearchResult]:
        """Liệt kê danh sách văn bản mới/phổ biến từ nguồn."""

    @abstractmethod
    def fetch_document(self, url: str, use_cache: bool = True) -> RawDocument:
        """Tải nội dung thô của văn bản từ URL."""

    @abstractmethod
    def parse(self, raw_doc: RawDocument) -> Dict[str, Any]:
        """Trích xuất metadata và nội dung văn bản từ RawDocument."""
