"""Cấu hình logging thống nhất cho toàn hệ thống."""

import logging
import sys


def setup_logging(level: int = logging.INFO) -> None:
    """Thiết lập định dạng log chuẩn."""
    logging.basicConfig(
        level=level,
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        stream=sys.stdout,
        force=True,
    )
