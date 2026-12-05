"""Unit & API tests cho Plan 1: Văn bản dưới luật, Legal Graph & LegalPostProcessor."""

import os

os.environ["APP_ENV"] = "test"

from fastapi.testclient import TestClient

from app.core.jwt_utils import create_access_token
from app.core.database import SessionLocal, init_db
from app.main import app
from app.models.db_models import CatalogItem, Document, DocumentRelation, User
from app.crawlers.base import SearchResult
from app.crawlers.sources.vbpl import _extract_so_hieu_from_slug
from app.retrieval.legal_postprocessor import LegalPostProcessor
from app.services.legal_graph_service import (
    discover_sublaws_from_source,
    extract_relations_from_document,
    get_related_documents_for_ids,
    link_unresolved_relations,
    normalize_so_hieu,
    rebuild_legal_graph,
    sync_sublaws_seed,
)


def _fresh_db():
    init_db()
    db = SessionLocal()
    return db


def test_normalize_so_hieu():
    assert normalize_so_hieu("Số 45/2019/QH14") == "45/2019/QH14"
    assert normalize_so_hieu("168/2024/ND-CP") == "168/2024/NĐ-CP"
    assert normalize_so_hieu("  111/2013/tt-btc ") == "111/2013/TT-BTC"


def test_sync_sublaws_seed_idempotent():
    db = _fresh_db()
    try:
        r1 = sync_sublaws_seed(db)
        assert r1["total_sublaws"] >= 20
        r2 = sync_sublaws_seed(db)
        assert r2["catalog_added"] == 0
        assert r2["relations_added"] == 0
        assert db.query(DocumentRelation).count() >= 20
        assert db.query(CatalogItem).filter(CatalogItem.so_hieu == "168/2024/NĐ-CP").first() is not None
    finally:
        db.close()


def test_extract_relations_and_postprocessor_warnings():
    db = _fresh_db()
    try:
        # Tạo 2 văn bản test: Luật cũ + Nghị định thay thế/hướng dẫn
        law_old = Document(
            so_hieu="99/2018/QH14",
            ten="Luật Thử nghiệm Cũ 2018",
            loai_van_ban="Luật",
            ngay_hieu_luc="2025-07-01",
            tinh_trang_hieu_luc="Còn hiệu lực",
            linh_vuc="Lao động",
            nguon="vbpl",
            url="https://vbpl.vn/test/luat-99-2018",
            clean_text="Điều 1. Phạm vi điều chỉnh của Luật Thử nghiệm Cũ.",
        )
        decree_new = Document(
            so_hieu="88/2024/NĐ-CP",
            ten="Nghị định 88/2024/NĐ-CP thay thế quy định cũ",
            loai_van_ban="Nghị định",
            ngay_hieu_luc="2024-08-01",
            tinh_trang_hieu_luc="Còn hiệu lực",
            linh_vuc="Lao động",
            nguon="vbpl",
            url="https://vbpl.vn/test/nd-88-2024",
            clean_text=(
                "Căn cứ Luật 45/2019/QH14 về lao động. "
                "Nghị định này thay thế toàn bộ quy định tại văn bản 99/2018/QH14 kể từ ngày có hiệu lực."
            ),
        )
        # Xóa trước nếu đã tồn tại từ lần test trước
        for u in (law_old.url, decree_new.url):
            old = db.query(Document).filter(Document.url == u).first()
            if old:
                db.delete(old)
        db.commit()

        db.add_all([law_old, decree_new])
        db.commit()
        db.refresh(law_old)
        db.refresh(decree_new)

        added = extract_relations_from_document(db, decree_new)
        db.commit()
        link_unresolved_relations(db)
        assert added >= 1

        # Kiểm tra 1-hop incoming trên law_old -> phải thấy decree_new (replaces)
        related = get_related_documents_for_ids(db, [law_old.id])
        assert any(r["so_hieu"] == "88/2024/NĐ-CP" and r["relation_type"] == "replaces" for r in related)

        # Kiểm tra LegalPostProcessor: cảnh báo replaced_by + cảnh báo mốc thời gian as_of_date
        pp = LegalPostProcessor()
        hits = [
            {
                "chunk_id": 1,
                "document_id": law_old.id,
                "document_name": law_old.ten,
                "so_hieu": law_old.so_hieu,
                "tinh_trang_hieu_luc": law_old.tinh_trang_hieu_luc,
                "score": 1.0,
                "level": "dieu",
            }
        ]
        processed, warnings, rel_docs = pp.process_with_relations(db, hits, as_of_date="2024-01-01")
        assert len(processed) == 1
        assert any("thay thế" in w for w in warnings)
        assert any("2024-01-01" in w for w in warnings)
        assert any(r["so_hieu"] == "88/2024/NĐ-CP" for r in rel_docs)

        # Dọn dữ liệu test
        db.query(DocumentRelation).filter(
            (DocumentRelation.source_so_hieu == "88/2024/NĐ-CP")
            | (DocumentRelation.target_so_hieu == "99/2018/QH14")
        ).delete()
        db.delete(decree_new)
        db.delete(law_old)
        db.commit()
    finally:
        db.close()


def test_legal_graph_api_and_admin_isolation():
    init_db()
    client = TestClient(app)

    # Admin rebuild & stats phải trả 200 với X-Admin-Token
    r_stats = client.get("/api/admin/legal-graph/stats", headers={"X-Admin-Token": "admin123"})
    assert r_stats.status_code == 200
    data = r_stats.json()
    assert data["total_relations"] >= 20
    assert data["sublaws_in_catalog"] >= 20

    # User JWT thường phải bị chặn 403 trên API admin legal-graph
    db = SessionLocal()
    try:
        u = db.query(User).filter(User.email == "lg_user@example.com").first()
        if not u:
            u = User(google_sub="sub_lg_user", email="lg_user@example.com", name="LG User", role="user")
            db.add(u)
            db.commit()
            db.refresh(u)
        user_jwt, _ = create_access_token(user_id=u.id, email=u.email, role=u.role)
    finally:
        db.close()

    r_forbidden = client.get(
        "/api/admin/legal-graph/stats",
        headers={"Authorization": f"Bearer {user_jwt}"},
    )
    assert r_forbidden.status_code == 403

    r_discover_forbidden = client.post(
        "/api/admin/legal-graph/discover",
        json={"source": "vbpl", "doc_type": "Nghị định", "limit": 5},
        headers={"Authorization": f"Bearer {user_jwt}"},
    )
    assert r_discover_forbidden.status_code == 403


def test_vbpl_extract_so_hieu_sublaws():
    assert _extract_so_hieu_from_slug("nghi-dinh-so-168-2024-nd-cp-xu-phat") == "168/2024/NĐ-CP"
    assert _extract_so_hieu_from_slug("thong-tu-so-111-2013-tt-btc-thue-tncn") == "111/2013/TT-BTC"
    assert _extract_so_hieu_from_slug("nghi-quyet-so-01-2024-nq-hdtp-huong-dan") == "01/2024/NQ-HĐTP"
    assert _extract_so_hieu_from_slug("luat-dat-dai-so-31-2024-qh15") == "31/2024/QH15"


def test_discover_sublaws_from_source_idempotent(monkeypatch):
    db = _fresh_db()
    old_sh = "100/2019/NĐ-CP-TEST"
    new_sh = "168/2024/NĐ-CP-TEST"
    old_url = "https://vbpl.vn/van-ban/chi-tiet/nghi-dinh-100-2019-nd-cp-test"
    new_url = "https://vbpl.vn/van-ban/chi-tiet/nghi-dinh-168-2024-nd-cp-test"
    try:
        db.query(CatalogItem).filter(CatalogItem.url.in_([old_url, new_url])).delete(synchronize_session=False)
        db.commit()

        class _FakeSource:
            name = "vbpl"

            def discover_by_type(
                self,
                doc_type: str = "Nghị định",
                limit=None,
                year_from=None,
                keyword=None,
                refresh: bool = False,
            ):
                # Trả về 2 văn bản cùng chủ đề giao thông: bản cũ 2019 và bản mới 2024
                return [
                    SearchResult(
                        title="Nghị định số 100/2019/NĐ-CP quy định xử phạt vi phạm hành chính lĩnh vực giao thông đường bộ",
                        url=old_url,
                        so_hieu=old_sh,
                        snippet="2019",
                        source="vbpl",
                    ),
                    SearchResult(
                        title="Nghị định số 168/2024/NĐ-CP quy định xử phạt vi phạm hành chính lĩnh vực giao thông đường bộ",
                        url=new_url,
                        so_hieu=new_sh,
                        snippet="2024",
                        source="vbpl",
                    ),
                ]

        monkeypatch.setattr("app.crawlers.registry.get_source", lambda name: _FakeSource())

        r1 = discover_sublaws_from_source(db, source_name="vbpl", doc_type="Nghị định", limit=None)
        assert r1["discovered_raw"] == 2
        assert r1["deduplicated_older"] == 1
        assert r1["discovered"] == 1
        assert r1["added_to_catalog"] == 1
        assert r1["skipped_existing"] == 0

        saved = db.query(CatalogItem).filter(CatalogItem.url == new_url).first()
        assert saved is not None
        assert saved.nam == 2024
        assert saved.linh_vuc == "Giao thông"
        assert db.query(CatalogItem).filter(CatalogItem.url == old_url).first() is None

        # Chạy lần 2 phải idempotent (added_to_catalog == 0, skipped_existing == 1)
        r2 = discover_sublaws_from_source(db, source_name="vbpl", doc_type="Nghị định", limit=None)
        assert r2["discovered"] == 1
        assert r2["added_to_catalog"] == 0
        assert r2["skipped_existing"] == 1

        # Kiểm tra API /api/admin/legal-graph/discover ở chế độ sync (run_async=False)
        client = TestClient(app)
        resp = client.post(
            "/api/admin/legal-graph/discover",
            json={"source": "vbpl", "doc_type": "Nghị định", "deduplicate_older": True, "run_async": False},
            headers={"X-Admin-Token": "admin123"},
        )
        assert resp.status_code == 200
        assert resp.json()["discovered_raw"] == 2
        assert resp.json()["deduplicated_older"] == 1
        assert resp.json()["skipped_existing"] == 1

        # Kiểm tra API /api/admin/legal-graph/discover ở chế độ mặc định (run_async=True) -> tạo CrawlJob trong Giám sát Job
        resp_async = client.post(
            "/api/admin/legal-graph/discover",
            json={"source": "vbpl", "doc_type": "Nghị định", "deduplicate_older": True},
            headers={"X-Admin-Token": "admin123"},
        )
        assert resp_async.status_code == 200
        job_data = resp_async.json()
        assert job_data["job_id"] > 0
        assert job_data["loai_job"] == "discover"

        # Dọn dữ liệu test (bao gồm job test vừa tạo)
        from app.models.db_models import CrawlJob

        db.query(CrawlJob).filter(CrawlJob.id == job_data["job_id"]).delete()
        db.query(CatalogItem).filter(CatalogItem.url.in_([old_url, new_url])).delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()
