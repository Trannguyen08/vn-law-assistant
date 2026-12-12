"""API xác thực người dùng — CHỈ hỗ trợ duy nhất đăng nhập Google OAuth2 + JWT Access/Refresh Token.

Luồng bảo mật chuẩn SPA:
1. GET /api/auth/google/login -> sinh OAuth state (ký JWT + cookie HttpOnly) -> redirect Google.
2. GET /auth-api/google/callback (alias /api/auth/google/callback) -> kiểm tra state, đổi code lấy userinfo,
   upsert User (role='user'), tạo RefreshToken (lưu SHA-256 trong DB) & đặt HttpOnly cookie, redirect về frontend.
   KHÔNG bao giờ đưa access_token lên URL!
3. POST /api/auth/refresh -> kiểm tra HttpOnly refresh_token cookie, xoay vòng (rotation) token cũ -> mới,
   trả về JWT access_token ngắn hạn (30 phút) để frontend giữ trong RAM.
4. GET /api/auth/me -> trả về thông tin người dùng hiện tại.
5. POST /api/auth/logout -> thu hồi refresh_token trong DB và xóa cookie.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Cookie, Depends, HTTPException, Query, Response, status
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.core.auth import get_current_user
from app.core.config import settings
from app.core.database import get_db
from app.core.jwt_utils import (
    create_access_token,
    create_oauth_state_token,
    generate_refresh_token,
    hash_refresh_token,
    verify_oauth_state_token,
)
from app.models.db_models import RefreshToken, User
from app.models.schemas import TokenResponse, UserOut

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/auth", tags=["Auth"])
callback_router = APIRouter(tags=["Auth"])

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://www.googleapis.com/oauth2/v3/userinfo"

REFRESH_COOKIE_NAME = "legalvn_refresh_token"
STATE_COOKIE_NAME = "legalvn_oauth_state"


def _is_google_configured() -> bool:
    return bool(
        (settings.auth_google_client_id or "").strip()
        and (settings.auth_google_client_secret or "").strip()
        and (settings.auth_google_redirect_uri or "").strip()
    )


def _set_refresh_cookie(response: Response, raw_token: str) -> None:
    max_age = int(settings.jwt_refresh_token_expire_days or 7) * 86400
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=raw_token,
        httponly=True,
        samesite="lax",
        secure=settings.app_env == "production",
        max_age=max_age,
        path="/",
    )


def _exchange_google_code(code: str) -> Dict[str, Any]:
    """Đổi authorization code lấy access_token của Google rồi lấy thông tin userinfo."""
    token_resp = httpx.post(
        GOOGLE_TOKEN_URL,
        data={
            "code": code,
            "client_id": settings.auth_google_client_id,
            "client_secret": settings.auth_google_client_secret,
            "redirect_uri": settings.auth_google_redirect_uri,
            "grant_type": "authorization_code",
        },
        timeout=15.0,
    )
    token_resp.raise_for_status()
    google_access_token = token_resp.json().get("access_token")
    if not google_access_token:
        raise ValueError("Google không trả về access_token.")

    info_resp = httpx.get(
        GOOGLE_USERINFO_URL,
        headers={"Authorization": f"Bearer {google_access_token}"},
        timeout=15.0,
    )
    info_resp.raise_for_status()
    return info_resp.json()


def _upsert_google_user(db: Session, info: Dict[str, Any]) -> User:
    sub = str(info.get("sub") or "").strip()
    email = str(info.get("email") or "").strip().lower()
    name = str(info.get("name") or email.split("@")[0]).strip()
    avatar = info.get("picture")
    if not sub or not email:
        raise ValueError("Thông tin tài khoản Google thiếu sub hoặc email.")

    now = datetime.now(timezone.utc)
    user = db.query(User).filter((User.google_sub == sub) | (User.email == email)).first()
    if user:
        user.google_sub = sub
        user.email = email
        user.name = name
        user.avatar_url = avatar
        user.last_login_at = now
    else:
        user = User(
            google_sub=sub,
            email=email,
            name=name,
            avatar_url=avatar,
            role="user",  # Luôn là user thường, tuyệt đối không cấp quyền admin
            is_active=True,
            last_login_at=now,
        )
        db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _issue_refresh_token(db: Session, user: User) -> str:
    raw, token_hash = generate_refresh_token()
    expires_at = datetime.now(timezone.utc) + timedelta(
        days=int(settings.jwt_refresh_token_expire_days or 7)
    )
    db.add(
        RefreshToken(
            user_id=user.id,
            token_hash=token_hash,
            expires_at=expires_at,
        )
    )
    db.commit()
    return raw


@router.get("/config")
def auth_config():
    """Trả về phương thức đăng nhập được bật (chỉ duy nhất Google OAuth)."""
    return {
        "google_enabled": _is_google_configured(),
        "providers": ["google"],
    }


@router.get("/google/login")
def google_login():
    """Chuyển hướng người dùng tới trang đăng nhập Google OAuth2 (kèm CSRF state cookie)."""
    if not _is_google_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Chưa cấu hình Google OAuth (AUTH_GOOGLE_CLIENT_ID / AUTH_GOOGLE_CLIENT_SECRET).",
        )
    state = create_oauth_state_token()
    params = urlencode(
        {
            "client_id": settings.auth_google_client_id,
            "redirect_uri": settings.auth_google_redirect_uri,
            "response_type": "code",
            "scope": "openid email profile",
            "state": state,
            "access_type": "offline",
            "prompt": "select_account",
        }
    )
    resp = RedirectResponse(url=f"{GOOGLE_AUTH_URL}?{params}", status_code=status.HTTP_302_FOUND)
    resp.set_cookie(
        key=STATE_COOKIE_NAME,
        value=state,
        httponly=True,
        samesite="lax",
        secure=settings.app_env == "production",
        max_age=600,
        path="/",
    )
    return resp


def _handle_google_callback(
    db: Session,
    code: Optional[str],
    state: Optional[str],
    error: Optional[str],
    state_cookie: Optional[str],
) -> RedirectResponse:
    frontend_base = (settings.frontend_url or "http://localhost:5173").rstrip("/")
    if error:
        return RedirectResponse(url=f"{frontend_base}/?auth_error={error}", status_code=302)
    if not code or not state or not state_cookie or state != state_cookie or not verify_oauth_state_token(state):
        return RedirectResponse(url=f"{frontend_base}/?auth_error=invalid_state", status_code=302)

    try:
        userinfo = _exchange_google_code(code)
        user = _upsert_google_user(db, userinfo)
        raw_refresh = _issue_refresh_token(db, user)
    except Exception as exc:
        logger.warning("Google OAuth callback lỗi: %s", exc)
        return RedirectResponse(url=f"{frontend_base}/?auth_error=oauth_failed", status_code=302)

    resp = RedirectResponse(url=f"{frontend_base}/?auth=success", status_code=302)
    resp.delete_cookie(key=STATE_COOKIE_NAME, path="/")
    _set_refresh_cookie(resp, raw_refresh)
    return resp


@callback_router.get("/auth-api/google/callback")
def google_callback_primary(
    code: Optional[str] = Query(default=None),
    state: Optional[str] = Query(default=None),
    error: Optional[str] = Query(default=None),
    state_cookie: Optional[str] = Cookie(default=None, alias=STATE_COOKIE_NAME),
    db: Session = Depends(get_db),
):
    """Callback chính khớp AUTH_GOOGLE_REDIRECT_URI=/auth-api/google/callback."""
    return _handle_google_callback(db, code, state, error, state_cookie)


@router.get("/google/callback")
def google_callback_alias(
    code: Optional[str] = Query(default=None),
    state: Optional[str] = Query(default=None),
    error: Optional[str] = Query(default=None),
    state_cookie: Optional[str] = Cookie(default=None, alias=STATE_COOKIE_NAME),
    db: Session = Depends(get_db),
):
    """Callback alias tại /api/auth/google/callback."""
    return _handle_google_callback(db, code, state, error, state_cookie)


@router.post("/refresh", response_model=TokenResponse)
def refresh_access_token(
    response: Response,
    refresh_cookie: Optional[str] = Cookie(default=None, alias=REFRESH_COOKIE_NAME),
    db: Session = Depends(get_db),
):
    """Đổi HttpOnly refresh_token cookie lấy JWT access_token mới (kèm rotation thu hồi token cũ)."""
    if not refresh_cookie:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Chưa có phiên đăng nhập.",
        )

    now = datetime.now(timezone.utc)
    token_hash = hash_refresh_token(refresh_cookie)
    row = db.query(RefreshToken).filter(RefreshToken.token_hash == token_hash).first()

    if not row or row.revoked_at is not None:
        response.delete_cookie(key=REFRESH_COOKIE_NAME, path="/")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token không hợp lệ hoặc đã bị thu hồi.",
        )

    exp = row.expires_at
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    if exp <= now:
        row.revoked_at = now
        db.commit()
        response.delete_cookie(key=REFRESH_COOKIE_NAME, path="/")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Phiên đăng nhập đã hết hạn, vui lòng đăng nhập lại bằng Google.",
        )

    user = db.query(User).filter(User.id == row.user_id, User.is_active == True).first()  # noqa: E712
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Tài khoản không tồn tại hoặc đã bị khóa.",
        )

    # Xoay vòng (rotation): thu hồi refresh token cũ và cấp refresh token mới
    row.revoked_at = now
    db.commit()
    new_raw_refresh = _issue_refresh_token(db, user)
    _set_refresh_cookie(response, new_raw_refresh)

    access_token, expires_in = create_access_token(
        user_id=user.id,
        email=user.email,
        role=user.role,
    )
    return TokenResponse(
        access_token=access_token,
        token_type="bearer",
        expires_in=expires_in,
        user=UserOut.model_validate(user),
    )


@router.get("/me", response_model=UserOut)
def get_me(current_user: User = Depends(get_current_user)):
    """Lấy thông tin người dùng hiện tại từ JWT Access Token."""
    return current_user


@router.post("/logout")
def logout(
    response: Response,
    refresh_cookie: Optional[str] = Cookie(default=None, alias=REFRESH_COOKIE_NAME),
    db: Session = Depends(get_db),
):
    """Đăng xuất: thu hồi refresh_token trong SQLite và xóa HttpOnly cookie."""
    if refresh_cookie:
        token_hash = hash_refresh_token(refresh_cookie)
        row = db.query(RefreshToken).filter(RefreshToken.token_hash == token_hash).first()
        if row and row.revoked_at is None:
            row.revoked_at = datetime.now(timezone.utc)
            db.commit()
    response.delete_cookie(key=REFRESH_COOKIE_NAME, path="/")
    return {"logged_out": True}
