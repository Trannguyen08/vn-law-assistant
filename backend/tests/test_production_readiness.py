"""Kiểm thử Production Readiness: Bảo mật cấu hình, CORS, Public Updates API + Cache, Admin Activity, Worker & Fast-Path Calculator."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

os.environ["APP_ENV"] = "test"

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.api.public_updates import invalidate_public_updates_cache  # noqa: E402
from app.core.config import Settings, settings  # noqa: E402
from app.core.database import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.models.db_models import Document  # noqa: E402
from app.retrieval.legal_calculators import detect_and_calculate  # noqa: E402
from app.services.legal_calculator_service import calculate_bhxh_once  # noqa: E402
from app.services.rag_service import (  # noqa: E402
    _answer_cache_key,
    _can_use_answer_cache,
    _get_cached_answer,
    _store_cached_answer,
    invalidate_answer_cache,
    should_suppress_citations,
)

client = TestClient(app)


def test_production_security_guards_and_cors():
    weak = Settings(
        app_env="production",
        admin_token="admin123",
        jwt_secret_key="short",
        postgres_password="legalvn_secret",
    )
    with pytest.raises(RuntimeError, match="ADMIN_TOKEN"):
        weak.validate_production_security()

    weak_jwt = Settings(
        app_env="production",
        admin_token="StrongAdminToken_2026_Prod!",
        jwt_secret_key="too_short",
        postgres_password="StrongPostgresPassword_2026!",
    )
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        weak_jwt.validate_production_security()

    weak_pg = Settings(
        app_env="production",
        admin_token="StrongAdminToken_2026_Prod!",
        jwt_secret_key="SuperSecretJwtKey_2026_Production_MinimumLength!",
        postgres_password="legalvn_secret",
    )
    with pytest.raises(RuntimeError, match="POSTGRES_PASSWORD"):
        weak_pg.validate_production_security()

    strong = Settings(
        app_env="production",
        admin_token="StrongAdminToken_2026_Prod!",
        jwt_secret_key="SuperSecretJwtKey_2026_Production_MinimumLength!",
        postgres_password="StrongPostgresPassword_2026!",
        allowed_origins="https://legalvn.vn/, https://app.legalvn.vn",
    )
    strong.validate_production_security()
    assert strong.cors_origins == ["https://legalvn.vn", "https://app.legalvn.vn"]

    # Dev mode allows local convenience without crashing
    dev_cfg = Settings(app_env="development")
    dev_cfg.validate_production_security()
    assert "http://localhost:5173" in dev_cfg.cors_origins


def test_public_updates_list_detail_and_cache():
    invalidate_public_updates_cache()
    resp = client.get("/api/public/updates?page=1&page_size=5&category=all")
    assert resp.status_code == 200
    body = resp.json()
    assert body["page"] == 1
    assert body["page_size"] == 5
    assert "stats" in body and "facets" in body
    assert isinstance(body["items"], list)

    if body["items"]:
        doc_id = body["items"][0]["id"]
        d1 = client.get(f"/api/public/updates/{doc_id}")
        assert d1.status_code == 200
        detail = d1.json()
        assert detail["document"]["id"] == doc_id
        assert "overview" in detail and "articles" in detail
        # Second call hits TTL cache
        d2 = client.get(f"/api/public/updates/{doc_id}")
        assert d2.status_code == 200
        assert d2.json()["document"]["id"] == doc_id

    missing = client.get("/api/public/updates/999999999")
    assert missing.status_code == 404
    invalidate_public_updates_cache()


def test_admin_activity_and_worker_endpoints_require_auth():
    unauth = client.get("/api/dashboard/activity")
    assert unauth.status_code == 401

    headers = {"X-Admin-Token": settings.admin_token}
    act = client.get("/api/dashboard/activity?page=1&page_size=5&jobs_page=1&jobs_page_size=5", headers=headers)
    assert act.status_code == 200
    data = act.json()
    assert "client" in data and "crawl" in data and "worker" in data
    assert data["worker"]["architecture"]["zero_idle"] is True

    ws = client.get("/api/worker/status", headers=headers)
    assert ws.status_code == 200
    assert ws.json()["architecture"]["zero_idle"] is True


def test_calculators_bhxh_periods_and_chat_fastpath_cache():
    db = SessionLocal()
    try:
        # Multi-period BHXH + July 2025 cutoff check
        res_pre = calculate_bhxh_once(
            db,
            periods=[
                {"from_month": 1, "from_year": 2019, "to_month": 12, "to_year": 2021, "monthly_salary": 10_000_000},
                {"from_month": 1, "from_year": 2022, "to_month": 12, "to_year": 2024, "monthly_salary": 15_000_000},
            ],
            apply_inflation=True,
        )
        assert res_pre["total_amount"] > 140_000_000
        labels = [b["label"] for b in res_pre["breakdown"]]
        assert any("trợ cấp hằng tháng" in lbl.lower() for lbl in labels)

        # Participating >= 01/07/2025 -> not eligible for normal resignation lump-sum
        res_post = calculate_bhxh_once(
            db,
            periods=[
                {"from_month": 7, "from_year": 2025, "to_month": 6, "to_year": 2026, "monthly_salary": 15_000_000},
            ],
            apply_inflation=False,
        )
        assert any("Không rút 1 lần" in str(b.get("display")) for b in res_post["breakdown"])
    finally:
        db.close()

    # Chatbox router detection for BHXH & Inheritance
    bhxh = detect_and_calculate("Đóng BHXH 6 năm lương 12 triệu rút 1 lần được bao nhiêu?")
    assert bhxh is not None and bhxh["tool"] == "bhxh_once"
    assert bhxh["primary_value"] == 144_000_000

    inh = detect_and_calculate("Chia thừa kế tài sản chung 4 tỷ có vợ và 2 con thì mỗi người nhận bao nhiêu?")
    assert inh is not None and inh["tool"] == "inheritance"
    assert inh["primary_value"] > 0

    # Suppression check for rejected/unpassed drafts
    assert should_suppress_citations("Đề xuất này đã bị bác bỏ và không có căn cứ pháp lý hiệu lực.") is True
    assert should_suppress_citations("Theo Điều 128 Bộ luật Lao động 2019, NLĐ nghỉ 12 ngày.") is False

    # Answer cache roundtrip + persistence
    invalidate_answer_cache()
    q = "Lương gross 30 triệu/tháng, có 1 người phụ thuộc, tính thuế TNCN?"
    assert _can_use_answer_cache(q, [{"role": "user", "content": "Câu trước"}]) is True
    assert _can_use_answer_cache("Còn trường hợp 2 người?", [{"role": "user", "content": q}]) is False

    key = _answer_cache_key(q, None, None, None, 5)
    _store_cached_answer(key, {"type": "meta", "citations": [], "key_badges": []}, "Kết quả test", None)
    hit = _get_cached_answer(key)
    assert hit is not None and hit[1] == "Kết quả test"
    invalidate_answer_cache()
