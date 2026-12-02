"""Xác thực tách biệt nghiêm ngặt giữa Admin Token và User JWT (Google OAuth).

Nguyên tắc bảo mật:
- API quản trị (`verify_admin_token`): CHỈ chấp nhận `X-Admin-Token` khớp `settings.admin_token`.
  Mọi JWT của người dùng (`Authorization: Bearer <user_jwt>` hoặc nhồi vào `X-Admin-Token`)
  đều bị từ chối rõ ràng với HTTP 403 Forbidden.
- API người dùng (`get_current_user` / `get_optional_current_user`): Xác thực JWT Access Token
  (`Authorization: Bearer <token>`) kèm kiểm tra tài khoản đang hoạt động trong SQLite.
"""

from __future__ import annotations

import hmac
from typing import Optional

import jwt
from fastapi import Depends, Header, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.jwt_utils import decode_access_token, is_user_jwt
from app.models.db_models import User


def _extract_bearer_token(authorization: Optional[str]) -> Optional[str]:
    if not authorization:
        return None
    parts = authorization.strip().split(" ", 1)
    if len(parts) == 2 and parts[0].lower() == "bearer" and parts[1].strip():
        return parts[1].strip()
    return None


def verify_admin_token(
    x_admin_token: Optional[str] = Header(default=None, alias="X-Admin-Token"),
    authorization: Optional[str] = Header(default=None, alias="Authorization"),
    token: Optional[str] = Query(default=None),
) -> str:
    """
    Kiểm tra token quản trị.
    - Chặn tuyệt đối User JWT (trả về 403 Forbidden) kể cả khi gửi qua Authorization: Bearer hay X-Admin-Token.
    """
    bearer = _extract_bearer_token(authorization)
    provided = x_admin_token or token

    # Nếu gửi User JWT vào X-Admin-Token hoặc chỉ gửi Bearer User JWT -> chặn 403 Forbidden ngay
    if provided and is_user_jwt(provided):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Token người dùng không có quyền truy cập API quản trị.",
        )
    if not provided and bearer and is_user_jwt(bearer):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Token người dùng không có quyền truy cập API quản trị.",
        )

    expected = settings.admin_token
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Chưa cấu hình ADMIN_TOKEN cho trang quản trị.",
        )
    if not provided or not hmac.compare_digest(provided, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token quản trị không hợp lệ. Vui lòng nhập đúng mã quản trị.",
        )
    return provided


def get_current_user(
    authorization: Optional[str] = Header(default=None, alias="Authorization"),
    db: Session = Depends(get_db),
) -> User:
    """Bắt buộc JWT Access Token hợp lệ trong header `Authorization: Bearer <token>`."""
    bearer = _extract_bearer_token(authorization)
    if not bearer:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Vui lòng đăng nhập bằng Google để sử dụng tính năng này.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        payload = decode_access_token(bearer)
        user_id = int(payload["sub"])
    except (jwt.ExpiredSignatureError,):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Phiên đăng nhập đã hết hạn, vui lòng làm mới token.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Access token không hợp lệ.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = db.query(User).filter(User.id == user_id, User.is_active == True).first()  # noqa: E712
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Tài khoản không tồn tại hoặc đã bị vô hiệu hóa.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def get_optional_current_user(
    authorization: Optional[str] = Header(default=None, alias="Authorization"),
    db: Session = Depends(get_db),
) -> Optional[User]:
    """Trả về User nếu có Bearer JWT hợp lệ; trả về None cho khách chưa đăng nhập."""
    bearer = _extract_bearer_token(authorization)
    if not bearer:
        return None
    try:
        payload = decode_access_token(bearer)
        user_id = int(payload["sub"])
    except Exception:
        return None
    return db.query(User).filter(User.id == user_id, User.is_active == True).first()  # noqa: E712
