"""Registry quản lý các nguồn crawl văn bản pháp luật."""

from typing import Dict, List, Optional, Type

from app.crawlers.base import BaseSource
from app.crawlers.sources.vbpl import VbplSource
from app.crawlers.sources.chinhphu import ChinhPhuSource
from app.crawlers.sources.duthao import DuThaoChinhPhuSource


_SOURCES: Dict[str, Type[BaseSource]] = {
    "vbpl": VbplSource,
    "chinhphu": ChinhPhuSource,
    "duthao_chinhphu": DuThaoChinhPhuSource,
}


def register_source(source_cls: Type[BaseSource]) -> None:
    """Đăng ký thêm một adapter nguồn mới."""
    _SOURCES[source_cls.name] = source_cls


def get_source(name: str, rps: Optional[float] = None) -> BaseSource:
    """Khởi tạo adapter theo tên nguồn."""
    cls = _SOURCES.get(name)
    if not cls:
        raise ValueError(f"Nguồn không được hỗ trợ: {name}. Các nguồn hợp lệ: {list(_SOURCES)}")
    return cls(rps=rps)


def list_sources() -> List[Dict[str, str]]:
    """Trả về danh sách các nguồn đã đăng ký."""
    return [
        {
            "name": cls.name,
            "display_name": cls.display_name,
            "base_url": cls.base_url,
        }
        for cls in _SOURCES.values()
    ]
