"""Unit & End-to-End tests cho tầng Semantic Retrieval (Chunker, RRF, Query Understanding, Legal Rules, E2E văn nói)."""

from __future__ import annotations

import json
from typing import Any, Dict, List

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models.db_models import Chunk, Document, LegalNode
from app.retrieval.chunker import build_structured_chunks_for_document
from app.retrieval.config import RetrievalConfig
from app.retrieval.hybrid_retriever import reciprocal_rank_fusion
from app.retrieval.legal_postprocessor import LegalPostProcessor
from app.retrieval.query_understanding import QueryUnderstander, expand_query_with_synonyms, load_legal_synonyms


@pytest.fixture
def mem_db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    db = Session()
    try:
        yield db
    finally:
        db.close()


def _seed_sample_labor_doc(db) -> Document:
    doc = Document(
        so_hieu="45/2019/QH14",
        ten="Bộ luật Lao động 2019",
        loai_van_ban="Bộ luật",
        linh_vuc="Lao động",
        tinh_trang_hieu_luc="Còn hiệu lực",
        ngay_hieu_luc="01/01/2021",
        nam=2019,
        nguon="vbpl",
        url="https://vbpl.vn/demo/bll2019",
    )
    db.add(doc)
    db.flush()

    chuong = LegalNode(
        document_id=doc.id,
        level="chuong",
        so_thu_tu="III",
        tieu_de="HỢP ĐỒNG LAO ĐỘNG",
        noi_dung="",
        thu_tu=1,
    )
    db.add(chuong)
    db.flush()

    dieu = LegalNode(
        document_id=doc.id,
        parent_id=chuong.id,
        level="dieu",
        so_thu_tu="36",
        article_number=36,
        tieu_de="Quyền đơn phương chấm dứt hợp đồng lao động của người sử dụng lao động",
        noi_dung=(
            "1. Người sử dụng lao động có quyền đơn phương chấm dứt hợp đồng lao động trong trường hợp sau đây:\n"
            "a) Người lao động thường xuyên không hoàn thành công việc theo hợp đồng lao động.\n"
            "b) Người lao động bị ốm đau, tai nạn đã điều trị 12 tháng liên tục.\n"
            "2. Khi đơn phương chấm dứt hợp đồng lao động, người sử dụng lao động phải báo trước cho người lao động "
            "ít nhất 45 ngày đối với hợp đồng lao động không xác định thời hạn, ít nhất 30 ngày đối với hợp đồng xác định thời hạn."
        ),
        thu_tu=2,
    )
    db.add(dieu)
    db.flush()

    k1 = LegalNode(
        document_id=doc.id,
        parent_id=dieu.id,
        level="khoan",
        so_thu_tu="1",
        noi_dung="Người sử dụng lao động có quyền đơn phương chấm dứt hợp đồng lao động trong các trường hợp luật định.",
        thu_tu=3,
    )
    k2 = LegalNode(
        document_id=doc.id,
        parent_id=dieu.id,
        level="khoan",
        so_thu_tu="2",
        noi_dung="Khi đơn phương chấm dứt hợp đồng lao động phải báo trước ít nhất 45 ngày với hợp đồng không xác định thời hạn.",
        thu_tu=4,
    )
    db.add_all([k1, k2])
    db.flush()

    d1a = LegalNode(
        document_id=doc.id,
        parent_id=k1.id,
        level="diem",
        so_thu_tu="a",
        noi_dung="Người lao động thường xuyên không hoàn thành công việc theo hợp đồng lao động.",
        thu_tu=5,
    )
    d1b = LegalNode(
        document_id=doc.id,
        parent_id=k1.id,
        level="diem",
        so_thu_tu="b",
        noi_dung="Người lao động bị ốm đau, tai nạn đã điều trị 12 tháng liên tục mà khả năng lao động chưa hồi phục.",
        thu_tu=6,
    )
    db.add_all([d1a, d1b])
    db.commit()
    return doc


def test_structural_chunker_metadata_and_idempotency(mem_db):
    """Kiểm tra chia chunk theo Điều/Khoản/Điểm, metadata đầy đủ, tiền tố ngữ cảnh và tính idempotent."""
    doc = _seed_sample_labor_doc(mem_db)
    cfg = RetrievalConfig(
        chunking={
            "max_article_chars": 200,  # Ép tách Điều 36 thành Khoản
            "max_clause_chars": 120,   # Ép tách Khoản 1 thành Điểm a, b
            "keep_parent_article_chunk": True,
        }
    )

    c1 = build_structured_chunks_for_document(mem_db, doc, config=cfg)
    c2 = build_structured_chunks_for_document(mem_db, doc, config=cfg)
    assert c1 == c2 and c1 == 4  # 1 Điều cha + 2 Điểm (a, b của Khoản 1) + 1 Khoản 2

    chunks = mem_db.query(Chunk).filter(Chunk.document_id == doc.id).order_by(Chunk.id).all()
    parent_chunk = chunks[0]
    assert parent_chunk.meta["level"] == "dieu"
    assert "Chương III" in parent_chunk.meta["structure_path"]
    assert "Điều 36" in parent_chunk.meta["structure_path"]
    assert parent_chunk.meta["so_hieu"] == "45/2019/QH14"
    assert parent_chunk.meta["loai_van_ban"] == "Bộ luật"
    assert parent_chunk.meta["tinh_trang_hieu_luc"] == "Còn hiệu lực"
    assert parent_chunk.meta["ngay_hieu_luc"] == "01/01/2021"

    # Kiểm tra tiền tố ngữ cảnh chỉ nằm trong embed_text, không sửa content gốc
    child_chunks = [c for c in chunks if c.meta["level"] in ("khoan", "diem")]
    assert len(child_chunks) == 3
    for ch in child_chunks:
        assert ch.meta["parent_chunk_id"] == parent_chunk.id
        assert ch.meta["embed_text"].startswith("Bộ luật Lao động 2019 > Chương III")
        assert not ch.content.startswith("Bộ luật Lao động 2019 >")


def test_reciprocal_rank_fusion_formula_and_ordering():
    """Kiểm tra RRF gộp chính xác nhiều danh sách xếp hạng với k=60."""
    vec_hits = [
        {"chunk_id": 10, "citation": "Điều 36", "vector_score": 0.91},
        {"chunk_id": 20, "citation": "Điều 35", "vector_score": 0.85},
        {"chunk_id": 30, "citation": "Điều 25", "vector_score": 0.80},
    ]
    bm25_hits = [
        {"chunk_id": 20, "citation": "Điều 35", "bm25_score": 12.4},
        {"chunk_id": 40, "citation": "Điều 112", "bm25_score": 10.1},
        {"chunk_id": 10, "citation": "Điều 36", "bm25_score": 8.0},
    ]
    fused = reciprocal_rank_fusion([(vec_hits, 1.0), (bm25_hits, 1.0)], rrf_k=60, top_k=4)
    # chunk 20: 1/62 + 1/61 = 0.032522; chunk 10: 1/61 + 1/63 = 0.032266
    assert fused[0]["chunk_id"] == 20
    assert fused[1]["chunk_id"] == 10
    assert "vector_score" in fused[0] and "bm25_score" in fused[0]
    expected_20 = round(1.0 / 62.0 + 1.0 / 61.0, 6)
    assert fused[0]["rrf_score"] == expected_20


def test_query_understanding_with_mock_llm_colloquial_and_history():
    """Kiểm tra Query Understanding với mock LLM: gộp history, rewrite văn nói, multi-query, lọc lĩnh vực theo ngưỡng."""

    def mock_llm_high_conf(prompt: str, timeout: float) -> str:
        assert "LỊCH SỬ HỘI THOẠI" in prompt
        return json.dumps(
            {
                "standalone_question": "Sếp đuổi việc không báo trước khi đang làm hợp đồng không thời hạn thì sao?",
                "legal_query": "Người sử dụng lao động đơn phương chấm dứt hợp đồng lao động không báo trước",
                "multi_queries": [
                    "Thời hạn báo trước khi công ty cho nhân viên nghỉ việc",
                    "Xử lý khi doanh nghiệp sa thải người lao động trái pháp luật",
                    "Quyền lợi người lao động bị đơn phương chấm dứt hợp đồng",
                ],
                "predicted_domain": "Lao động",
                "domain_confidence": 0.95,
                "sub_questions": [],
            },
            ensure_ascii=False,
        )

    cfg = RetrievalConfig.load()
    qu = QueryUnderstander(cfg, llm_callable=mock_llm_high_conf)
    res = qu.understand(
        "thế còn sếp đuổi việc không báo trước thì sao?",
        history=[{"role": "user", "content": "Tôi ký hợp đồng không xác định thời hạn với công ty"}],
    )
    assert res["used_fallback"] is False
    assert res["predicted_domain"] == "Lao động"
    assert res["applied_domain_filter"] is None
    assert "đơn phương chấm dứt hợp đồng lao động" in res["legal_query"].lower()
    assert len(res["search_queries"]) >= 3

    res_explicit = qu.understand(
        "thế còn sếp đuổi việc không báo trước thì sao?",
        history=[{"role": "user", "content": "Tôi ký hợp đồng không xác định thời hạn với công ty"}],
        explicit_domain="Lao động",
    )
    assert res_explicit["applied_domain_filter"] == "Lao động"

    # Test độ tin cậy thấp -> KHÔNG filter domain
    def mock_llm_low_conf(prompt: str, timeout: float) -> str:
        return json.dumps(
            {
                "standalone_question": "Hỏi chung về thủ tục hành chính",
                "legal_query": "Quy định chung về thủ tục hành chính",
                "multi_queries": ["Thủ tục hành chính cơ bản"],
                "predicted_domain": "Hành chính & Tố tụng",
                "domain_confidence": 0.45,
                "sub_questions": [],
            },
            ensure_ascii=False,
        )

    qu_low = QueryUnderstander(cfg, llm_callable=mock_llm_low_conf)
    res_low = qu_low.understand("cho hỏi thủ tục chung chung")
    assert res_low["predicted_domain"] == "Hành chính & Tố tụng"
    assert res_low["applied_domain_filter"] is None

    # Test fallback khi LLM lỗi/timeout -> vẫn chạy và mở rộng bằng từ điển đồng nghĩa
    def mock_llm_error(prompt: str, timeout: float) -> str:
        raise TimeoutError("simulated timeout")

    qu_err = QueryUnderstander(cfg, llm_callable=mock_llm_error)
    res_err = qu_err.understand("sếp đuổi việc ngang không báo trước thì sao")
    assert res_err["used_fallback"] is True
    assert any("đơn phương chấm dứt hợp đồng lao động" in q.lower() for q in res_err["search_queries"])


def test_legal_postprocessor_effectiveness_and_parent_expansion(mem_db):
    """Kiểm tra cảnh báo văn bản hết hiệu lực và tự động kéo Điều cha khi chọn Khoản/Điểm."""
    doc = _seed_sample_labor_doc(mem_db)
    cfg = RetrievalConfig(
        chunking={"max_article_chars": 200, "max_clause_chars": 120, "keep_parent_article_chunk": True},
        legal_rules={
            "prefer_effective_documents": True,
            "effective_boost": 1.15,
            "expired_penalty": 0.85,
            "expand_parent_article": True,
            "max_parent_chars": 2000,
        },
    )
    build_structured_chunks_for_document(mem_db, doc, config=cfg)
    clause_chunk = (
        mem_db.query(Chunk)
        .filter(Chunk.document_id == doc.id)
        .all()[-1]
    )

    hits = [
        {
            "chunk_id": 99999,
            "document_id": 999,
            "document_name": "Luật Cũ 2005",
            "tinh_trang_hieu_luc": "Hết hiệu lực",
            "level": "dieu",
            "content": "Nội dung cũ",
            "score": 5.0,
        },
        {
            "chunk_id": clause_chunk.id,
            "document_id": doc.id,
            "document_name": doc.ten,
            "tinh_trang_hieu_luc": "Còn hiệu lực",
            "level": clause_chunk.meta["level"],
            "parent_chunk_id": clause_chunk.meta["parent_chunk_id"],
            "parent_node_id": clause_chunk.meta["parent_node_id"],
            "content": clause_chunk.content,
            "score": 4.5,
        },
    ]

    pp = LegalPostProcessor(cfg)
    processed, warnings = pp.process(mem_db, hits)
    # Văn bản còn hiệu lực phải được đẩy lên đầu, văn bản hết hiệu lực có cảnh báo
    assert processed[0]["document_name"] == "Bộ luật Lao động 2019"
    assert processed[0].get("parent_article_content") is not None
    assert "Điều 36" in processed[0]["parent_article_content"]
    assert processed[1]["effective_warning"] is not None
    assert len(warnings) == 1


@pytest.mark.parametrize(
    "colloquial_q,expected_legal_terms",
    [
        ("sếp đuổi việc ngang không báo trước thì có được đòi bồi thường không?", ["đơn phương chấm dứt hợp đồng lao động", "người sử dụng lao động"]),
        ("chồng đòi ly dị lúc vợ đang mang bầu thì tòa có giải quyết không?", ["ly hôn", "vợ đang có thai"]),
        ("nhà mình muốn bán đất mà chưa làm sổ đỏ thì có sang tên được không?", ["chuyển nhượng quyền sử dụng đất", "giấy chứng nhận quyền sử dụng đất"]),
        ("tôi đang làm công chức thì có được tự mở công ty kinh doanh riêng không?", ["thành lập doanh nghiệp"]),
        ("uống bia xong lái xe máy ra đường thì bị phạt hay trừ điểm bằng lái thế nào?", ["nồng độ cồn", "giấy phép lái xe"]),
    ],
)
def test_e2e_colloquial_everyday_questions_synonym_and_understanding(colloquial_q: str, expected_legal_terms: List[str]):
    """Kiểm tra 5 câu hỏi theo văn nói đời thường tự nhiên của người dùng đều được ánh xạ đúng sang thuật ngữ pháp lý."""
    synonyms = load_legal_synonyms()
    expanded = expand_query_with_synonyms(colloquial_q, synonyms, max_terms=6)
    assert expanded is not None
    low = expanded.lower()
    for term in expected_legal_terms:
        assert term.lower() in low, f"Thiếu thuật ngữ '{term}' khi mở rộng câu '{colloquial_q}' -> '{expanded}'"


def test_faiss_incremental_upsert_and_remove(mem_db, tmp_path, monkeypatch):
    """Kiểm tra cập nhật tăng dần FAISS (chỉ encode văn bản mới, giữ nguyên văn bản cũ) và xóa văn bản."""
    import numpy as np
    from app.retrieval.vector_store import FaissVectorStore

    cfg = RetrievalConfig(
        embedding={"model_name": "mock-e5-small", "device": "cpu", "normalize": True},
        vector_store={"backend": "faiss", "index_filename": "test.index", "meta_filename": "test_meta.json"},
    )
    monkeypatch.setattr(RetrievalConfig, "faiss_index_path", property(lambda self: tmp_path / "test.index"))
    monkeypatch.setattr(RetrievalConfig, "faiss_meta_path", property(lambda self: tmp_path / "test_meta.json"))

    encoded_calls: List[int] = []

    def fake_encode(self, texts, *, show_progress=False):
        encoded_calls.append(len(texts))
        rng = np.random.default_rng(42 + len(encoded_calls))
        vecs = rng.normal(size=(len(texts), 16)).astype("float32")
        norms = np.linalg.norm(vecs, axis=1, keepdims=True)
        return vecs / np.maximum(norms, 1e-8)

    monkeypatch.setattr(FaissVectorStore, "encode_passages", fake_encode)

    # 1. Tạo văn bản 1 và build full lần đầu
    doc1 = _seed_sample_labor_doc(mem_db)
    build_structured_chunks_for_document(mem_db, doc1, config=cfg)

    store = FaissVectorStore(cfg)
    s1 = store.rebuild_from_db(mem_db)
    assert s1["total_vectors"] >= 1
    initial_count = s1["total_vectors"]

    # 2. Thêm văn bản 2 mới -> upsert_documents CHỈ encode chunks của doc2
    doc2 = Document(
        so_hieu="36/2024/QH15",
        ten="Luật Trật tự, an toàn giao thông đường bộ 2024",
        loai_van_ban="Luật",
        linh_vuc="Giao thông",
        tinh_trang_hieu_luc="Còn hiệu lực",
        nam=2024,
        nguon="vbpl",
        url="https://vbpl.vn/demo/gt2024",
    )
    mem_db.add(doc2)
    mem_db.flush()
    mem_db.add(
        LegalNode(
            document_id=doc2.id,
            level="dieu",
            so_thu_tu="9",
            article_number=9,
            tieu_de="Các hành vi bị nghiêm cấm",
            noi_dung="Điều khiển phương tiện tham gia giao thông đường bộ mà trong máu hoặc hơi thở có nồng độ cồn.",
            thu_tu=1,
        )
    )
    mem_db.commit()
    c2 = build_structured_chunks_for_document(mem_db, doc2, config=cfg)
    assert c2 == 1

    s2 = store.upsert_documents(mem_db, [doc2.id])
    assert s2["mode"] == "incremental"
    assert s2["encoded_chunks"] == 1  # Chỉ encode đúng 1 chunk mới, KHÔNG encode lại doc1
    assert s2["total_vectors"] == initial_count + 1
    assert encoded_calls[-1] == 1

    # 3. Xóa văn bản 2 khỏi FAISS -> không gọi encode thêm lần nào
    calls_before_rm = len(encoded_calls)
    s3 = store.remove_documents([doc2.id])
    assert s3["removed_chunks"] == 1
    assert s3["total_vectors"] == initial_count
    assert len(encoded_calls) == calls_before_rm
