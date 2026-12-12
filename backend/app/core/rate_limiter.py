"""Sliding-window Rate Limiter & Daily Quota (Plan 4 — Kiểm soát chi phí API & chống lạm dụng).

Hỗ trợ tách hạn mức cho khách vãng lai (theo IP hash) và người dùng đã đăng nhập (theo user_id).
Thiết kế giao diện sạch để dễ dàng thay thế backend bằng Redis khi scale đa worker.
"""

from __future__ import annotations

import hashlib
import os
import threading
import time
from collections import deque
from typing import Deque, Dict, Optional, Tuple


def hash_ip(ip: str) -> str:
    """Băm IP bằng SHA-256 rút gọn (không lưu IP thô trong audit log)."""
    raw = (ip or "unknown").strip()
    return hashlib.sha256(f"legalvn:{raw}".encode("utf-8")).hexdigest()[:16]


class SlidingWindowRateLimiter:
    """Bộ giới hạn tốc độ theo cửa sổ trượt (phút + ngày) an toàn đa luồng."""

    def __init__(
        self,
        *,
        guest_per_minute: int = 10,
        guest_per_day: int = 60,
        user_per_minute: int = 20,
        user_per_day: int = 200,
    ):
        self.guest_per_minute = int(os.getenv("RATE_LIMIT_GUEST_PER_MIN", str(guest_per_minute)))
        self.guest_per_day = int(os.getenv("RATE_LIMIT_GUEST_PER_DAY", str(guest_per_day)))
        self.user_per_minute = int(os.getenv("RATE_LIMIT_USER_PER_MIN", str(user_per_minute)))
        self.user_per_day = int(os.getenv("RATE_LIMIT_USER_PER_DAY", str(user_per_day)))

        self._lock = threading.Lock()
        self._minute_hits: Dict[str, Deque[float]] = {}
        self._day_hits: Dict[str, Deque[float]] = {}

    def reset(self) -> None:
        with self._lock:
            self._minute_hits.clear()
            self._day_hits.clear()

    def check_and_consume(
        self,
        *,
        user_id: Optional[int] = None,
        client_ip: str = "127.0.0.1",
        now: Optional[float] = None,
    ) -> Tuple[bool, int, str]:
        """Kiểm tra và ghi nhận 1 lượt gọi. Trả về (allowed, retry_after_seconds, message)."""
        ts = now if now is not None else time.time()
        if user_id is not None:
            key = f"user:{user_id}"
            max_min = self.user_per_minute
            max_day = self.user_per_day
            role_label = "tài khoản của bạn"
        else:
            key = f"ip:{hash_ip(client_ip)}"
            max_min = self.guest_per_minute
            max_day = self.guest_per_day
            role_label = "khách vãng lai"

        with self._lock:
            m_q = self._minute_hits.setdefault(key, deque())
            d_q = self._day_hits.setdefault(key, deque())

            # Dọn các mốc quá hạn
            while m_q and ts - m_q[0] >= 60.0:
                m_q.popleft()
            while d_q and ts - d_q[0] >= 86400.0:
                d_q.popleft()

            if len(m_q) >= max_min:
                retry_after = max(1, int(60.0 - (ts - m_q[0])) + 1)
                return (
                    False,
                    retry_after,
                    f"Bạn đã gửi quá {max_min} câu hỏi/phút ({role_label}). Vui lòng thử lại sau {retry_after} giây.",
                )

            if len(d_q) >= max_day:
                retry_after = max(60, int(86400.0 - (ts - d_q[0])))
                hint = " Hãy đăng nhập Google để nâng hạn mức miễn phí." if user_id is None else ""
                return (
                    False,
                    retry_after,
                    f"Bạn đã dùng hết hạn mức {max_day} câu hỏi/ngày ({role_label}).{hint}",
                )

            m_q.append(ts)
            d_q.append(ts)
            return True, 0, "ok"


# Singleton dùng chung cho chat API
chat_rate_limiter = SlidingWindowRateLimiter()
