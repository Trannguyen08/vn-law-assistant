"""Xác thực đơn giản cho các endpoint quản trị bằng Admin Token."""

from typing import Optional
from fastapi import Header, HTTPException, Query, status

from app.core.config import settings


def verify_admin_token(
    x_admin_token: Optional[str] = Header(default=None, alias="X-Admin-Token"),
    token: Optional[str] = Query(default=None),
) -> str:
    """Kiểm tra token quản trị qua header X-Admin-Token hoặc query param token."""
    provided = x_admin_token or token
    expected = settings.admin_token
    if not expected:
        return "anonymous"
    if provided != expected:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token quản trị không hợp lệ. Vui lòng nhập đúng mã quản trị.",
        )
    return provided
