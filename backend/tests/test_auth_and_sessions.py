"""Tests toàn diện cho Google-only OAuth, JWT Access/Refresh Rotation, cách ly API Admin và lưu Chat Sessions."""

from __future__ import annotations

import json
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from app.api import auth as auth_api
from app.core.config import settings
from app.core.database import Base, SessionLocal, engine
from app.core.jwt_utils import create_access_token
from app.main import app
from app.models.db_models import ChatSession, User


@pytest.fixture
def client(monkeypatch):
    Base.metadata.create_all(bind=engine)
    monkeypatch.setattr(settings, "auth_google_client_id", "test-google-client-id.apps.googleusercontent.com")
    monkeypatch.setattr(settings, "auth_google_client_secret", "test-google-client-secret")
    monkeypatch.setattr(settings, "auth_google_redirect_uri", "http://localhost:5173/auth-api/google/callback")
    monkeypatch.setattr(settings, "frontend_url", "http://localhost:5173")
    monkeypatch.setattr(settings, "app_env", "test")
    with TestClient(app) as c:
        yield c


def _login_mock_google_user(client: TestClient, monkeypatch, *, sub: str, email: str, name: str):
    """Mô phỏng đầy đủ luồng Google OAuth2 callback (mock Google token exchange) -> trả về (access_token, user)."""
    monkeypatch.setattr(
        auth_api,
        "_exchange_google_code",
        lambda code: {
            "sub": sub,
            "email": email,
            "name": name,
            "picture": "https://example.com/avatar.png",
        },
    )

    # 1. Lấy state hợp lệ từ /api/auth/google/login
    login_resp = client.get("/api/auth/google/login", follow_redirects=False)
    assert login_resp.status_code == 302
    loc = login_resp.headers["location"]
    assert loc.startswith("https://accounts.google.com/o/oauth2/v2/auth")
    qs = parse_qs(urlparse(loc).query)
    state = qs["state"][0]
    assert qs["client_id"][0] == settings.auth_google_client_id
    assert qs["redirect_uri"][0] == settings.auth_google_redirect_uri

    # 2. Gọi /auth-api/google/callback với đúng state + cookie
    cb_resp = client.get(
        f"/auth-api/google/callback?code=fake-auth-code&state={state}",
        follow_redirects=False,
    )
    assert cb_resp.status_code == 302
    assert cb_resp.headers["location"] == "http://localhost:5173/?auth=success"
    # Đảm bảo KHÔNG lộ access_token trên URL redirect
    assert "access_token" not in cb_resp.headers["location"]
    assert auth_api.REFRESH_COOKIE_NAME in cb_resp.cookies

    # 3. Đổi HttpOnly refresh cookie lấy JWT access_token
    ref_resp = client.post("/api/auth/refresh")
    assert ref_resp.status_code == 200
    body = ref_resp.json()
    assert body["token_type"] == "bearer"
    assert body["user"]["email"] == email
    assert body["user"]["role"] == "user"
    return body["access_token"], body["user"], ref_resp.cookies.get(auth_api.REFRESH_COOKIE_NAME)


def test_google_only_auth_and_csrf_state_protection(client: TestClient):
    """Chỉ có duy nhất phương thức đăng nhập Google; state giả bị chặn."""
    cfg = client.get("/api/auth/config")
    assert cfg.status_code == 200
    assert cfg.json() == {"google_enabled": True, "providers": ["google"]}

    # Không tồn tại login/register bằng mật khẩu
    assert client.post("/api/auth/login", json={"email": "a@b.com", "password": "123"}).status_code == 404
    assert client.post("/api/auth/register", json={"email": "a@b.com", "password": "123"}).status_code == 404

    # State sai / giả mạo bị chặn
    bad_cb = client.get("/auth-api/google/callback?code=abc&state=tampered", follow_redirects=False)
    assert bad_cb.status_code == 302
    assert "auth_error=invalid_state" in bad_cb.headers["location"]
    assert auth_api.REFRESH_COOKIE_NAME not in bad_cb.cookies


def test_jwt_refresh_rotation_and_logout_revocation(client: TestClient, monkeypatch):
    """Kiểm tra xoay vòng Refresh Token (token cũ bị vô hiệu) và thu hồi khi logout."""
    access_token, user, refresh_1 = _login_mock_google_user(
        client, monkeypatch, sub="google-sub-rotate-1", email="rotate1@example.com", name="User Rotate"
    )
    assert refresh_1

    # /api/auth/me hoạt động với Bearer JWT
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {access_token}"})
    assert me.status_code == 200
    assert me.json()["email"] == "rotate1@example.com"

    # Refresh lần 2 -> cấp refresh_2 và thu hồi refresh_1
    r2 = client.post("/api/auth/refresh")
    assert r2.status_code == 200
    refresh_2 = r2.cookies.get(auth_api.REFRESH_COOKIE_NAME)
    assert refresh_2 and refresh_2 != refresh_1

    # Dùng lại refresh_1 đã xoay vòng -> bị từ chối 401
    client.cookies.clear()
    client.cookies.set(auth_api.REFRESH_COOKIE_NAME, refresh_1)
    r_reuse = client.post("/api/auth/refresh")
    assert r_reuse.status_code == 401

    # Khôi phục refresh_2 rồi logout -> thu hồi refresh_2 -> refresh sau logout bị 401
    client.cookies.clear()
    client.cookies.set(auth_api.REFRESH_COOKIE_NAME, refresh_2)
    out = client.post("/api/auth/logout")
    assert out.status_code == 200
    assert out.json()["logged_out"] is True

    client.cookies.clear()
    client.cookies.set(auth_api.REFRESH_COOKIE_NAME, refresh_2)
    assert client.post("/api/auth/refresh").status_code == 401


def test_user_jwt_strictly_blocked_from_admin_apis(client: TestClient, monkeypatch):
    """Token JWT của user TUYỆT ĐỐI không được phép truy cập bất kỳ API quản trị nào (403 Forbidden)."""
    user_jwt, _user, _ref = _login_mock_google_user(
        client, monkeypatch, sub="google-sub-nonadmin", email="normaluser@example.com", name="Normal User"
    )

    admin_endpoints = [
        ("GET", "/api/catalog"),
        ("GET", "/api/jobs"),
        ("GET", "/api/documents"),
        ("GET", "/api/exports"),
        ("GET", "/api/dashboard/summary"),
        ("GET", "/api/settings"),
    ]
    for method, url in admin_endpoints:
        # 1. Gửi User JWT qua Authorization: Bearer -> 403 Forbidden
        r_bearer = client.request(method, url, headers={"Authorization": f"Bearer {user_jwt}"})
        assert r_bearer.status_code == 403, f"{url} với Bearer user JWT phải trả 403, nhận {r_bearer.status_code}"

        # 2. Nhồi User JWT vào header X-Admin-Token -> 403 Forbidden
        r_header = client.request(method, url, headers={"X-Admin-Token": user_jwt})
        assert r_header.status_code == 403, f"{url} với X-Admin-Token=user JWT phải trả 403, nhận {r_header.status_code}"

        # 3. Không gửi token -> 401 Unauthorized
        r_none = client.request(method, url)
        assert r_none.status_code == 401

    # 4. Đúng ADMIN_TOKEN vẫn truy cập bình thường (200 OK)
    ok = client.get("/api/dashboard/summary", headers={"X-Admin-Token": settings.admin_token})
    assert ok.status_code == 200


def test_chat_session_persistence_and_user_ownership_isolation(client: TestClient, monkeypatch):
    """Kiểm tra lưu phiên trò chuyện khi đã login + User B không thể đọc/sửa/xóa phiên của User A."""
    # Guest không gọi được /api/chat/sessions
    assert client.get("/api/chat/sessions").status_code == 401

    token_a, user_a, _ = _login_mock_google_user(
        client, monkeypatch, sub="google-sub-alice", email="alice@example.com", name="Alice"
    )
    headers_a = {"Authorization": f"Bearer {token_a}"}

    # Tạo phiên tự động khi gửi câu hỏi qua /api/chat/ask
    ask_resp = client.post(
        "/api/chat/ask",
        headers=headers_a,
        json={"question": "Thời gian thử việc tối đa là bao lâu?", "top_k": 3},
    )
    assert ask_resp.status_code == 200
    session_id = None
    for line in ask_resp.text.splitlines():
        if line.startswith("data: "):
            ev = json.loads(line[6:])
            if ev.get("type") == "meta" and ev.get("session_id"):
                session_id = ev["session_id"]
    assert session_id is not None

    # Kiểm tra phiên đã được lưu kèm cả tin nhắn user & assistant
    sess_list = client.get("/api/chat/sessions", headers=headers_a)
    assert sess_list.status_code == 200
    assert any(s["id"] == session_id and s["message_count"] >= 2 for s in sess_list.json())

    detail = client.get(f"/api/chat/sessions/{session_id}", headers=headers_a)
    assert detail.status_code == 200
    msgs = detail.json()["messages"]
    assert len(msgs) >= 2
    assert msgs[0]["role"] == "user"
    assert msgs[1]["role"] == "assistant"

    # Đổi tên phiên
    renamed = client.patch(
        f"/api/chat/sessions/{session_id}",
        headers=headers_a,
        json={"title": "Hỏi về thử việc 2019"},
    )
    assert renamed.status_code == 200
    assert renamed.json()["title"] == "Hỏi về thử việc 2019"

    # Tạo User B độc lập -> kiểm tra User B KHÔNG thể xem, đổi tên, gửi tiếp hay xóa phiên của User A
    db = SessionLocal()
    try:
        user_b = db.query(User).filter(User.email == "bob@example.com").first()
        if not user_b:
            user_b = User(google_sub="google-sub-bob", email="bob@example.com", name="Bob", role="user")
            db.add(user_b)
            db.commit()
            db.refresh(user_b)
        token_b, _ = create_access_token(user_id=user_b.id, email=user_b.email, role="user")
    finally:
        db.close()

    headers_b = {"Authorization": f"Bearer {token_b}"}
    assert client.get(f"/api/chat/sessions/{session_id}", headers=headers_b).status_code == 404
    assert client.patch(f"/api/chat/sessions/{session_id}", headers=headers_b, json={"title": "Hack"}).status_code == 404
    assert client.delete(f"/api/chat/sessions/{session_id}", headers=headers_b).status_code == 404
    assert client.post(
        "/api/chat/ask",
        headers=headers_b,
        json={"question": "Đọc trộm session", "session_id": session_id},
    ).status_code == 404

    # User A tự xóa phiên thành công
    del_resp = client.delete(f"/api/chat/sessions/{session_id}", headers=headers_a)
    assert del_resp.status_code == 200
    assert client.get(f"/api/chat/sessions/{session_id}", headers=headers_a).status_code == 404
