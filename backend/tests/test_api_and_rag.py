"""Integration tests cho FastAPI endpoints, Catalog ~100 luật, Manual Labeling, Export 5 định dạng và RAG Chat (10 câu mẫu + ngoài phạm vi)."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.database import SessionLocal, init_db
from app.main import app
from app.services.pipeline_service import ingest_demo_documents
from app.services.seed_service import load_seed_catalog
from app.pipeline.index import search_index
from app.api.chat import SAMPLE_QUESTIONS


AUTH_HEADERS = {"X-Admin-Token": settings.admin_token}


def test_full_backend_workflow():
    init_db()
    db = SessionLocal()
    try:
        seed_res = load_seed_catalog(db, force=False)
        assert seed_res["total"] >= 95
        docs = ingest_demo_documents(db, overwrite=True)
        assert len(docs) >= 7
        search_index.rebuild(db)
    finally:
        db.close()

    with TestClient(app) as client:
        # 1. Health & Auth check
        r = client.get("/api/health")
        assert r.status_code == 200
        assert client.get("/api/catalog").status_code == 401

        # 2. Catalog (~225 văn bản) & Domains Progress
        cat_resp = client.get("/api/catalog", headers=AUTH_HEADERS)
        assert cat_resp.status_code == 200
        assert len(cat_resp.json()) >= 95

        dom_resp = client.get("/api/catalog/domains-progress", headers=AUTH_HEADERS)
        assert dom_resp.status_code == 200
        dom_data = dom_resp.json()
        assert dom_data["overall"]["total"] >= 95
        assert len(dom_data["domains"]) >= 10
        assert "uncrawled_items" in dom_data["domains"][0]
        assert "percent" in dom_data["domains"][0]

        # 3. Documents & Tree detail
        docs_resp = client.get("/api/documents", headers=AUTH_HEADERS)
        assert docs_resp.status_code == 200
        docs_list = docs_resp.json()
        assert len(docs_list) >= 7
        first_doc_id = docs_list[0]["id"]

        detail_resp = client.get(f"/api/documents/{first_doc_id}", headers=AUTH_HEADERS)
        assert detail_resp.status_code == 200
        detail = detail_resp.json()
        assert len(detail["nodes"]) > 0
        assert len(detail["labels"]) > 0

        # 4. Manual Label CRUD
        lb_create = client.post(
            "/api/documents/labels",
            headers=AUTH_HEADERS,
            json={
                "document_id": first_doc_id,
                "category": "tu_khoa",
                "value": "Nhãn kiểm thử thủ công",
                "source": "manual",
            },
        )
        assert lb_create.status_code == 200
        lb_id = lb_create.json()["id"]

        lb_upd = client.put(
            f"/api/documents/labels/{lb_id}",
            headers=AUTH_HEADERS,
            json={"value": "Nhãn đã cập nhật"},
        )
        assert lb_upd.status_code == 200
        assert lb_upd.json()["value"] == "Nhãn đã cập nhật"

        assert client.delete(f"/api/documents/labels/{lb_id}", headers=AUTH_HEADERS).status_code == 200

        # 5. Export 5 formats via API & download
        exp_resp = client.post(
            "/api/exports",
            headers=AUTH_HEADERS,
            json={
                "document_ids": [first_doc_id],
                "formats": ["json", "csv", "xlsx", "docx", "pdf"],
                "merged": True,
            },
        )
        assert exp_resp.status_code == 200
        exp_items = exp_resp.json()
        assert len(exp_items) == 5
        dl = client.get(f"/api/exports/{exp_items[0]['id']}/download", headers=AUTH_HEADERS)
        assert dl.status_code == 200
        assert len(dl.content) > 50

        # 6. Dashboard summary
        dash = client.get("/api/dashboard/summary", headers=AUTH_HEADERS)
        assert dash.status_code == 200
        assert dash.json()["totals"]["documents"] >= 7

        # 7. RAG Chat: 10 sample questions must return citations
        for q in SAMPLE_QUESTIONS:
            chat_r = client.post("/api/chat/ask", json={"question": q, "top_k": 3})
            assert chat_r.status_code == 200
            lines = [ln[6:] for ln in chat_r.text.splitlines() if ln.startswith("data: ")]
            events = [json.loads(ln) for ln in lines]
            meta_ev = next(ev for ev in events if ev.get("type") == "meta")
            assert len(meta_ev["citations"]) >= 1, f"Không tìm thấy trích dẫn cho câu hỏi: {q}"
            full_text = "".join(ev.get("text", "") for ev in events if ev.get("type") == "token")
            assert "Điều" in full_text

        # 8. RAG Chat: Out-of-scope question politely refused
        oos_r = client.post(
            "/api/chat/ask",
            json={"question": "Cách nấu phở bò Nam Định ngon nhất thế giới?"},
        )
        assert oos_r.status_code == 200
        assert "không tìm thấy căn cứ" in oos_r.text.lower()

        # 9. Official National Assembly Document Pages (multi-page highlights) & PDF download
        pages_r = client.get(
            f"/api/chat/document/{first_doc_id}/pages",
            params={"articles": "1,25", "q": "thời gian thử việc hợp đồng lao động"},
        )
        assert pages_r.status_code == 200
        pdata = pages_r.json()
        assert pdata["total_pages"] >= 1
        assert len(pdata["pages"]) == pdata["total_pages"]
        assert len(pdata["highlights"]) >= 1
        assert "page_number" in pdata["highlights"][0]

        pdf_r = client.get(f"/api/chat/document/{first_doc_id}/pdf")
        assert pdf_r.status_code == 200
        assert pdf_r.content.startswith(b"%PDF")
