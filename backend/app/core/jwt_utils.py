"""Tiện ích tạo/xác thực JWT Access Token, OAuth CSRF State và Refresh Token (SHA-256)."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Tuple

import jwt

from app.core.config import settings

USER_JWT_AUDIENCE = "legalvn-user"
OAUTH_STATE_AUDIENCE = "legalvn-oauth-state"


def _get_jwt_secret() -> str:
    """Lấy khóa ký JWT từ biến môi trường JWT_SECRET_KEY (hoặc dẫn xuất ổn định từ secret cục bộ trong dev)."""
    if settings.jwt_secret_key and settings.jwt_secret_key.strip():
        return settings.jwt_secret_key.strip()
    seed = f"{settings.auth_google_client_secret}:{settings.admin_token}:legalvn-jwt-v1"
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()


def create_access_token(
    *,
    user_id: int,
    email: str,
    role: str = "user",
    expires_minutes: int | None = None,
) -> Tuple[str, int]:
    """Tạo JWT Access Token ngắn hạn cho người dùng đã đăng nhập (role luôn là 'user')."""
    ttl_min = int(expires_minutes or settings.jwt_access_token_expire_minutes or 30)
    now = datetime.now(timezone.utc)
    exp = now + timedelta(minutes=ttl_min)
    payload = {
        "sub": str(user_id),
        "email": email,
        "role": role,
        "type": "access",
        "aud": USER_JWT_AUDIENCE,
        "jti": uuid.uuid4().hex,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    token = jwt.encode(payload, _get_jwt_secret(), algorithm=settings.jwt_algorithm)
    return token, ttl_min * 60


def decode_access_token(token: str) -> Dict[str, Any]:
    """Giải mã và xác thực chữ ký, hạn dùng, audience và type='access' của JWT người dùng."""
    payload = jwt.decode(
        token,
        _get_jwt_secret(),
        algorithms=[settings.jwt_algorithm],
        audience=USER_JWT_AUDIENCE,
    )
    if payload.get("type") != "access":
        raise jwt.InvalidTokenError("Token không phải access token.")
    return payload


def is_user_jwt(token: str) -> bool:
    """Kiểm tra xem chuỗi truyền vào có phải JWT của user (role != admin) hay không."""
    if not token or token.count(".") != 2:
        return False
    try:
        payload = jwt.decode(
            token,
            _get_jwt_secret(),
            algorithms=[settings.jwt_algorithm],
            audience=USER_JWT_AUDIENCE,
            options={"verify_exp": False},
        )
        return payload.get("role") != "admin"
    except Exception:
        return False


def create_oauth_state_token() -> str:
    """Tạo state token có chữ ký (hết hạn sau 10 phút) để chống CSRF trong Google OAuth."""
    now = datetime.now(timezone.utc)
    payload = {
        "nonce": secrets.token_urlsafe(24),
        "type": "oauth_state",
        "aud": OAUTH_STATE_AUDIENCE,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=10)).timestamp()),
    }
    return jwt.encode(payload, _get_jwt_secret(), algorithm=settings.jwt_algorithm)


def verify_oauth_state_token(state: str) -> bool:
    """Xác thực chữ ký và hạn dùng của OAuth state token."""
    try:
        payload = jwt.decode(
            state,
            _get_jwt_secret(),
            algorithms=[settings.jwt_algorithm],
            audience=OAUTH_STATE_AUDIENCE,
        )
        return payload.get("type") == "oauth_state"
    except Exception:
        return False


def generate_refresh_token() -> Tuple[str, str]:
    """Sinh refresh token ngẫu nhiên (48 bytes URL-safe) cùng mã băm SHA-256 để lưu DB."""
    raw = secrets.token_urlsafe(48)
    return raw, hash_refresh_token(raw)


def hash_refresh_token(raw_token: str) -> str:
    """Băm refresh token bằng SHA-256 trước khi lưu hoặc tra cứu trong SQLite."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
