"""API quản lý và truy vấn Legal Graph (đồ thị văn bản hướng dẫn, sửa đổi, thay thế)."""

from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.auth import verify_admin_token
from app.core.database import get_db
from app.models.db_models import Document, DocumentRelation
from app.services.legal_graph_service import (
    VALID_RELATION_TYPES,
    _upsert_relation,
    discover_sublaws_from_source,
    get_legal_graph_stats,
    get_related_documents_for_ids,
    link_unresolved_relations,
    normalize_so_hieu,
    rebuild_legal_graph,
    sync_sublaws_seed,
)

# Public read-only router cho trang Chatbox (xem văn bản liên quan của 1 văn bản luật)
public_router = APIRouter(prefix="/api/legal-graph", tags=["Legal Graph"])

# Admin router (bắt buộc admin token, chặn user JWT bằng 403)
router = APIRouter(
    prefix="/api/admin/legal-graph",
    tags=["Admin Legal Graph"],
    dependencies=[Depends(verify_admin_token)],
)


class RelationCreatePayload(BaseModel):
    source_so_hieu: str = Field(..., min_length=2, max_length=120)
    source_ten: Optional[str] = Field(default=None, max_length=500)
    target_so_hieu: str = Field(..., min_length=2, max_length=120)
    target_ten: Optional[str] = Field(default=None, max_length=500)
    relation_type: str = Field(default="guides")
    note: Optional[str] = Field(default=None, max_length=1000)


def _serialize_relation(rel: DocumentRelation) -> dict:
    return {
        "id": rel.id,
        "source_document_id": rel.source_document_id,
        "source_so_hieu": rel.source_so_hieu,
        "source_ten": rel.source_ten,
        "target_document_id": rel.target_document_id,
        "target_so_hieu": rel.target_so_hieu,
        "target_ten": rel.target_ten,
        "relation_type": rel.relation_type,
        "note": rel.note,
        "source": rel.source,
        "confidence": rel.confidence,
        "created_at": rel.created_at.isoformat() if rel.created_at else None,
    }


@public_router.get("/documents/{doc_id}")
def get_document_relations(doc_id: int, db: Session = Depends(get_db)):
    """Lấy danh sách văn bản hướng dẫn/sửa đổi/thay thế liên quan tới văn bản `doc_id`."""
    doc = db.query(Document).filter(Document.id == doc_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Không tìm thấy văn bản.")
    related = get_related_documents_for_ids(db, [doc_id], limit=20)
    return {
        "document_id": doc.id,
        "so_hieu": doc.so_hieu,
        "ten": doc.ten,
        "related_documents": related,
    }


@router.get("/stats")
def legal_graph_stats(db: Session = Depends(get_db)):
    """Thống kê tổng quan Legal Graph & văn bản dưới luật."""
    return get_legal_graph_stats(db)


@router.get("/relations")
def list_relations(
    relation_type: Optional[str] = Query(default=None),
    q: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
):
    """Liệt kê và lọc các quan hệ trong Legal Graph."""
    query = db.query(DocumentRelation)
    if relation_type:
        query = query.filter(DocumentRelation.relation_type == relation_type)
    if q:
        like = f"%{q.strip()}%"
        query = query.filter(
            (DocumentRelation.source_so_hieu.ilike(like))
            | (DocumentRelation.target_so_hieu.ilike(like))
            | (DocumentRelation.source_ten.ilike(like))
            | (DocumentRelation.target_ten.ilike(like))
        )
    rels = query.order_by(DocumentRelation.id.desc()).limit(limit).all()
    return [_serialize_relation(r) for r in rels]


@router.post("/relations")
def create_relation(payload: RelationCreatePayload, db: Session = Depends(get_db)):
    """Thêm thủ công một quan hệ pháp lý vào Legal Graph."""
    rel_type = payload.relation_type.strip().lower()
    if rel_type not in VALID_RELATION_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"relation_type phải thuộc: {', '.join(VALID_RELATION_TYPES)}",
        )
    s_norm = normalize_so_hieu(payload.source_so_hieu)
    t_norm = normalize_so_hieu(payload.target_so_hieu)
    if not s_norm or not t_norm or s_norm == t_norm:
        raise HTTPException(status_code=400, detail="Số hiệu nguồn và đích không hợp lệ.")

    rel, created = _upsert_relation(
        db,
        source_so_hieu=s_norm,
        source_ten=payload.source_ten,
        target_so_hieu=t_norm,
        target_ten=payload.target_ten,
        relation_type=rel_type,
        note=payload.note,
        source="manual",
        confidence=1.0,
    )
    db.commit()
    link_unresolved_relations(db)
    db.refresh(rel)
    return {"created": created, "relation": _serialize_relation(rel)}


@router.delete("/relations/{rel_id}")
def delete_relation(rel_id: int, db: Session = Depends(get_db)):
    """Xóa một quan hệ khỏi Legal Graph."""
    rel = db.query(DocumentRelation).filter(DocumentRelation.id == rel_id).first()
    if not rel:
        raise HTTPException(status_code=404, detail="Không tìm thấy quan hệ.")
    db.delete(rel)
    db.commit()
    return {"deleted": True, "id": rel_id}


@router.post("/import-sublaws")
def import_sublaws(db: Session = Depends(get_db)):
    """Nạp danh mục Nghị định/Thông tư hạt giống vào Catalog & Legal Graph (idempotent)."""
    return sync_sublaws_seed(db)


class DiscoverSublawsPayload(BaseModel):
    source: str = Field(default="vbpl")
    doc_type: str = Field(default="Nghị định")
    limit: Optional[int] = Field(default=None, ge=1)
    year_from: Optional[int] = Field(default=None, ge=1990, le=2030)
    keyword: Optional[str] = Field(default=None, max_length=200)
    refresh: bool = Field(default=False)
    deduplicate_older: bool = Field(default=True)
    run_async: bool = Field(default=True)


@router.post("/discover")
def discover_sublaws(payload: DiscoverSublawsPayload, db: Session = Depends(get_db)):
    """Quét cạn toàn bộ Nghị định / Thông tư / Luật từ nguồn chính thống, tạo CrawlJob chạy nền để theo dõi."""
    if payload.run_async:
        from app.services.job_runner import job_manager

        job = job_manager.create_discover_job(
            db,
            source=payload.source.strip().lower(),
            doc_type=payload.doc_type.strip(),
            limit=payload.limit,
            year_from=payload.year_from,
            keyword=payload.keyword,
            refresh=payload.refresh,
            deduplicate_older=payload.deduplicate_older,
        )
        return {
            "job_id": job.id,
            "ten_job": job.ten_job,
            "loai_job": job.loai_job,
            "trang_thai": job.trang_thai,
        }

    try:
        return discover_sublaws_from_source(
            db,
            source_name=payload.source.strip().lower(),
            doc_type=payload.doc_type.strip(),
            limit=payload.limit,
            year_from=payload.year_from,
            keyword=payload.keyword,
            refresh=payload.refresh,
            deduplicate_older=payload.deduplicate_older,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/rebuild")
def rebuild_graph(db: Session = Depends(get_db)):
    """Xây dựng lại toàn bộ Legal Graph từ seed dưới luật và văn bản đã crawl."""
    return rebuild_legal_graph(db)
