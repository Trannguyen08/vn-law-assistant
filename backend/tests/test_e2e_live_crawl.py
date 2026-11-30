"""Live E2E tests: crawl thật từ vbpl.vn (Luật Du lịch 2017, Hiến pháp 2013 với phạm vi Điều 10-30), xuất 5 định dạng và hỏi đáp RAG."""

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.database import SessionLocal, init_db
from app.main import app
from app.models.db_models import CatalogItem

AUTH_HEADERS = {"X-Admin-Token": settings.admin_token}


def _wait_job_done(client: TestClient, job_id: int, timeout_s: int = 60) -> dict:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        r = client.get(f"/api/jobs/{job_id}", headers=AUTH_HEADERS)
        assert r.status_code == 200
        job = r.json()
        if job["trang_thai"] in ("done", "failed", "cancelled"):
            return job
        time.sleep(0.5)
    raise TimeoutError(f"Job #{job_id} quá thời gian chờ {timeout_s}s")


def test_e2e_live_crawl_luat_du_lich_and_scope_range():
    init_db()
    with TestClient(app) as client:
        # 1. Tìm Luật Du lịch 2017 trong danh mục (chính là mục từng lỗi ở ảnh chụp)
        cat_r = client.get("/api/catalog", params={"q": "Du lịch"}, headers=AUTH_HEADERS)
        assert cat_r.status_code == 200
        matches = [c for c in cat_r.json() if "09/2017/QH14" in (c.get("so_hieu") or "")]
        assert len(matches) >= 1, "Không tìm thấy Luật Du lịch 09/2017/QH14 trong danh mục"
        du_lich = matches[0]

        # 2. Tạo Job crawl thật từ vbpl.vn kèm xuất tự động JSON + PDF
        job_r = client.post(
            "/api/jobs",
            headers=AUTH_HEADERS,
            json={
                "ten_job": "E2E Live Crawl Luật Du lịch 2017",
                "loai_job": "crawl",
                "source": "vbpl",
                "scope_mode": "selected",
                "catalog_ids": [du_lich["id"]],
                "detail_mode": "full",
                "do_clean": True,
                "do_label_rule": True,
                "do_index": True,
                "export_formats": ["json", "pdf"],
                "overwrite": True,
                "rate_limit_rps": 2.0,
            },
        )
        assert job_r.status_code == 200
        job = _wait_job_done(client, job_r.json()["id"], timeout_s=60)
        assert job["trang_thai"] == "done", f"Job lỗi: {job['log']}"
        assert job["so_van_ban_ok"] == 1
        assert job["so_van_ban_loi"] == 0
        assert len(job.get("export_files") or []) == 2

        # 3. Kiểm tra Document đã lưu có đầy đủ Điều/Khoản & nhãn
        docs_r = client.get("/api/documents", params={"q": "Du lịch"}, headers=AUTH_HEADERS)
        assert docs_r.status_code == 200
        dl_docs = [d for d in docs_r.json() if "09/2017/QH14" in (d.get("so_hieu") or "")]
        assert len(dl_docs) == 1
        dl_doc = dl_docs[0]
        assert dl_doc["total_articles"] >= 70, f"Luật Du lịch phải có >=70 Điều, hiện có {dl_doc['total_articles']}"

        # 4. Test RAG Chat hỏi về Luật Du lịch vừa crawl xong
        chat_r = client.post(
            "/api/chat/ask",
            json={
                "question": "Phạm vi điều chỉnh và tài nguyên du lịch trong Luật Du lịch là gì?",
                "document_id": dl_doc["id"],
                "top_k": 3,
            },
        )
        assert chat_r.status_code == 200
        events = [json.loads(ln[6:]) for ln in chat_r.text.splitlines() if ln.startswith("data: ")]
        meta_ev = next(ev for ev in events if ev.get("type") == "meta")
        assert len(meta_ev["citations"]) >= 1
        assert any("Du lịch" in c["document_name"] for c in meta_ev["citations"])

        # 5. Test Live Crawl với phạm vi "Điều 10–30" trên Hiến pháp năm 2013
        hp_r = client.get("/api/catalog", params={"q": "Hiến pháp"}, headers=AUTH_HEADERS)
        assert hp_r.status_code == 200
        hp_matches = [c for c in hp_r.json() if "Hiến pháp" in c["ten"]]
        assert len(hp_matches) >= 1
        hp = hp_matches[0]

        job_hp_r = client.post(
            "/api/jobs",
            headers=AUTH_HEADERS,
            json={
                "ten_job": "E2E Live Crawl Hiến pháp 2013 (Điều 10-30)",
                "loai_job": "crawl",
                "source": "vbpl",
                "scope_mode": "selected",
                "catalog_ids": [hp["id"]],
                "detail_mode": "range",
                "article_start": 10,
                "article_end": 30,
                "do_clean": True,
                "do_label_rule": True,
                "do_index": True,
                "overwrite": True,
                "rate_limit_rps": 2.0,
            },
        )
        assert job_hp_r.status_code == 200
        job_hp = _wait_job_done(client, job_hp_r.json()["id"], timeout_s=60)
        assert job_hp["trang_thai"] == "done", f"Job HP lỗi: {job_hp['log']}"
        assert job_hp["so_van_ban_ok"] == 1
        assert job_hp["so_van_ban_loi"] == 0

        # Kiểm tra đúng đúng 21 Điều (Điều 10..30)
        hp_docs = client.get("/api/documents", params={"q": "Hiến pháp"}, headers=AUTH_HEADERS).json()
        assert len(hp_docs) >= 1
        hp_detail = client.get(f"/api/documents/{hp_docs[0]['id']}", headers=AUTH_HEADERS).json()
        dieu_nums = [n["article_number"] for n in hp_detail["nodes"] if n["level"] == "dieu"]
        assert dieu_nums == list(range(10, 31)), f"Kỳ vọng Điều 10..30, thực tế: {dieu_nums}"
