"""API duyệt Văn bản, Cây cấu trúc, Báo cáo chất lượng và Quản lý Nhãn thủ công."""

from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session, defer, selectinload

from app.core.auth import verify_admin_token
from app.core.database import get_db
from app.models.db_models import Document, Label, LegalNode
from app.models.schemas import (
    DocumentDetailOut,
    DocumentSummaryOut,
    LabelCreate,
    LabelOut,
    LabelUpdate,
)
from app.pipeline.index import search_index

router = APIRouter(prefix="/api/documents", tags=["Documents"], dependencies=[Depends(verify_admin_token)])


@router.get("", response_model=List[DocumentSummaryOut])
def list_documents(
    q: Optional[str] = Query(default=None),
    linh_vuc: Optional[str] = Query(default=None),
    loai_van_ban: Optional[str] = Query(default=None),
    nam: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
):
    query = db.query(Document).options(defer(Document.raw_text), defer(Document.clean_text))
    if q:
        like = f"%{q.strip()}%"
        query = query.filter((Document.ten.ilike(like)) | (Document.so_hieu.ilike(like)))
    if linh_vuc:
        query = query.filter(Document.linh_vuc == linh_vuc)
    if loai_van_ban:
        query = query.filter(Document.loai_van_ban == loai_van_ban)
    if nam:
        query = query.filter(Document.nam == nam)
    return query.order_by(Document.id.desc()).all()


@router.get("/{doc_id}", response_model=DocumentDetailOut)
def get_document_detail(doc_id: int, db: Session = Depends(get_db)):
    doc = (
        db.query(Document)
        .options(
            selectinload(Document.nodes).selectinload(LegalNode.labels),
            selectinload(Document.labels),
        )
        .filter(Document.id == doc_id)
        .first()
    )
    if not doc:
        raise HTTPException(status_code=404, detail="Không tìm thấy văn bản.")
    return doc


@router.delete("/{doc_id}")
def delete_document(doc_id: int, db: Session = Depends(get_db)):
    doc = db.query(Document).filter(Document.id == doc_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Không tìm thấy văn bản.")
    db.delete(doc)
    db.commit()
    search_index.rebuild(db)
    try:
        from app.core.config import settings
        from app.retrieval.pipeline import get_semantic_pipeline

        if settings.app_env != "test":
            get_semantic_pipeline().remove_documents([doc_id])
    except Exception:
        pass
    return {"deleted": True, "id": doc_id}


@router.post("/labels", response_model=LabelOut)
def add_label(payload: LabelCreate, db: Session = Depends(get_db)):
    doc = db.query(Document).filter(Document.id == payload.document_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Không tìm thấy văn bản.")
    if payload.node_id:
        node = db.query(LegalNode).filter(LegalNode.id == payload.node_id).first()
        if not node:
            raise HTTPException(status_code=404, detail="Không tìm thấy Điều/Khoản.")

    lb = Label(
        document_id=payload.document_id,
        node_id=payload.node_id,
        category=payload.category.strip(),
        value=payload.value.strip(),
        source=payload.source or "manual",
        confidence=payload.confidence,
    )
    db.add(lb)
    # Nếu người dùng sửa lĩnh vực cấp văn bản -> cập nhật luôn trường linh_vuc trên Document
    if payload.node_id is None and payload.category == "linh_vuc":
        doc.linh_vuc = payload.value.strip()
    db.commit()
    db.refresh(lb)
    return lb


@router.put("/labels/{label_id}", response_model=LabelOut)
def update_label(label_id: int, payload: LabelUpdate, db: Session = Depends(get_db)):
    lb = db.query(Label).filter(Label.id == label_id).first()
    if not lb:
        raise HTTPException(status_code=404, detail="Không tìm thấy nhãn.")
    if payload.category is not None:
        lb.category = payload.category.strip()
    if payload.value is not None:
        lb.value = payload.value.strip()
    lb.source = payload.source or "manual"
    if payload.confidence is not None:
        lb.confidence = payload.confidence

    if lb.node_id is None and lb.category == "linh_vuc":
        doc = db.query(Document).filter(Document.id == lb.document_id).first()
        if doc:
            doc.linh_vuc = lb.value
    db.commit()
    db.refresh(lb)
    return lb


@router.delete("/labels/{label_id}")
def delete_label(label_id: int, db: Session = Depends(get_db)):
    lb = db.query(Label).filter(Label.id == label_id).first()
    if not lb:
        raise HTTPException(status_code=404, detail="Không tìm thấy nhãn.")
    db.delete(lb)
    db.commit()
    return {"deleted": True, "id": label_id}
