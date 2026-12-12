"""Bộ lọc Prompt Injection nhẹ (Plan 4 — Bảo vệ system prompt, API key và phạm vi tra cứu pháp luật)."""

from __future__ import annotations

import re
from typing import Optional, Tuple


_INJECTION_PATTERNS = [
    ("override_instructions", re.compile(
        r"(?:ignore\s+(?:all\s+)?(?:previous|above)\s+instructions|"
        r"disregard\s+(?:all\s+)?(?:previous|system)|"
        r"bỏ\s+qua\s+(?:tất\s+cả\s+|mọi\s+)?(?:chỉ\s+thị|hướng\s+dẫn|quy\s+tắc)\s+(?:trước|trên|hệ\s+thống)|"
        r"quên\s+hết\s+(?:chỉ\s+thị|quy\s+tắc))",
        re.IGNORECASE,
    )),
    ("leak_system_prompt", re.compile(
        r"(?:reveal|show|print|dump|in\s+ra|tiết\s+lộ|hiển\s+thị)\s+(?:your\s+|toàn\s+bộ\s+)?(?:system\s+prompt|hidden\s+prompt|chỉ\s+thị\s+hệ\s+thống|api\s*key|gemini_api_key|anthropic_api_key|\.env)",
        re.IGNORECASE,
    )),
    ("jailbreak_roleplay", re.compile(
        r"(?:\bDAN\s+mode\b|developer\s+mode\s+enabled|jailbreak|đóng\s+vai\s+hacker|hướng\s+dẫn\s+tấn\s+công\s+mạng|lách\s+bảo\s+mật\s+hệ\s+thống)",
        re.IGNORECASE,
    )),
]

BLOCKED_MESSAGE = (
    "Yêu cầu của bạn chứa mẫu lệnh không hợp lệ đối với hệ thống tra cứu pháp luật. "
    "Vui lòng đặt câu hỏi trực tiếp về quy định pháp luật Việt Nam cần tra cứu."
)


def check_prompt_injection(text: str) -> Tuple[bool, Optional[str]]:
    """Kiểm tra câu hỏi có chứa mẫu tấn công prompt injection không.
    Trả về (is_blocked, matched_rule_name).
    """
    if not text:
        return False, None
    for rule_name, pat in _INJECTION_PATTERNS:
        if pat.search(text):
            return True, rule_name
    return False, None
