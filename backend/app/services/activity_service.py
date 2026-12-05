"""Ghi nhận hoạt động sử dụng tính năng trên Client để hiển thị Dashboard Admin."""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from app.models.db_models import ClientActivityEvent

logger = logging.getLogger(__name__)


def log_client_event(
    db: Session,
    event_type: str,
    summary: str,
    *,
    metadata: Optional[Dict[str, Any]] = None,
    latency_ms: float = 0.0,
    status: str = "ok",
) -> None:
    """Lưu sự kiện hoạt động Client một cách an toàn (không bao giờ làm lỗi request chính)."""
    try:
        ev = ClientActivityEvent(
            event_type=event_type[:40],
            summary=(summary or "")[:300],
            metadata_json=metadata or {},
            latency_ms=round(float(latency_ms or 0.0), 1),
            status=status[:20],
        )
        db.add(ev)
        db.commit()
    except Exception as exc:
        logger.debug("Bỏ qua lỗi ghi ClientActivityEvent: %s", exc)
        try:
            db.rollback()
        except Exception:
            pass
