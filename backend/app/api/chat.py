"""API công khai cho trang Chat Box RAG truy vấn văn bản pháp luật và xem file văn bản Quốc hội có highlight đa trang."""

from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, Response, StreamingResponse
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.exporters.exporter import run_export
from app.models.db_models import Chunk, Document
from app.models.schemas import ChatRequest
from app.services.official_pdf_service import (
    analyze_and_highlight_official_pdf,
    render_official_pdf_highlighted_bytes,
    render_official_pdf_page_png,
)
from app.services.pipeline_service import serialize_document_for_export
from app.services.rag_service import build_paginated_official_document, extract_query_keywords, stream_rag_answer

router = APIRouter(prefix="/api/chat", tags=["Chat"])

SAMPLE_QUESTIONS = [
    "Thời gian thử việc tối đa theo Bộ luật Lao động 2019 là bao lâu?",
    "Mức lương thử việc tối thiểu là bao nhiêu phần trăm?",
    "Người lao động đơn phương chấm dứt hợp đồng không xác định thời hạn phải báo trước bao nhiêu ngày?",
    "Số ngày nghỉ phép năm và nghỉ lễ tết theo Bộ luật Lao động là bao nhiêu?",
    "Độ tuổi kết hôn hợp pháp theo Luật Hôn nhân và Gia đình 2014 là bao nhiêu?",
    "Khi nào chồng không có quyền yêu cầu ly hôn?",
    "Lãi suất vay thỏa thuận tối đa theo Bộ luật Dân sự 2015 là bao nhiêu?",
    "Hàng thừa kế thứ nhất gồm những ai?",
    "Thời hạn góp vốn khi thành lập công ty TNHH theo Luật Doanh nghiệp 2020 là bao lâu?",
    "Giấy phép lái xe có bao nhiêu điểm theo Luật Trật tự, an toàn giao thông đường bộ 2024?",
]


@router.get("/info")
def chat_info(db: Session = Depends(get_db)):
    """Thông tin trạng thái dữ liệu, bộ lọc luật/lĩnh vực và câu hỏi gợi ý."""
    docs = db.query(Document).order_by(Document.ten.asc()).all()
    total_chunks = db.query(Chunk).count()
    domains = sorted({d.linh_vuc for d in docs if d.linh_vuc})
    return {
        "has_data": total_chunks > 0,
        "total_documents": len(docs),
        "total_chunks": total_chunks,
        "mode": (
            "gemini"
            if settings.gemini_api_key
            else ("claude" if settings.anthropic_api_key else "extractive")
        ),
        "domains": domains,
        "documents": [
            {"id": d.id, "ten": d.ten, "so_hieu": d.so_hieu, "linh_vuc": d.linh_vuc}
            for d in docs
        ],
        "sample_questions": SAMPLE_QUESTIONS,
    }


@router.post("/ask")
def ask_legal_question(payload: ChatRequest, db: Session = Depends(get_db)):
    """Trả lời câu hỏi pháp luật dạng SSE streaming kèm trích dẫn Điều/Khoản & từ khóa highlight."""
    return StreamingResponse(
        stream_rag_answer(
            db,
            question=payload.question,
            history=payload.history,
            document_id=payload.document_id,
            linh_vuc=payload.linh_vuc,
            top_k=payload.top_k,
        ),
        media_type="text/event-stream",
    )


@router.get("/document/{doc_id}/pages")
def get_official_document_pages(
    doc_id: int,
    articles: Optional[str] = Query(default=None, description="Danh sách số Điều cần highlight, cách nhau dấu phẩy"),
    q: Optional[str] = Query(default=None, description="Câu hỏi/từ khóa để highlight đa trang"),
    db: Session = Depends(get_db),
):
    """Trả về văn bản Quốc hội phân trang A4 kèm danh sách vị trí highlight trên nhiều trang."""
    art_list = [a.strip() for a in (articles or "").split(",") if a.strip()]
    data = build_paginated_official_document(
        db,
        doc_id=doc_id,
        highlight_articles=art_list,
        highlight_query=q,
    )
    if not data:
        raise HTTPException(status_code=404, detail="Không tìm thấy văn bản.")
    return data


@router.get("/document/{doc_id}/official-pdf-info")
def get_official_pdf_info(
    doc_id: int,
    articles: Optional[str] = Query(default=None),
    q: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    """Tải & phân tích file PDF chính gốc do Quốc hội ban hành từ vanban.chinhphu.vn (có highlight đa trang)."""
    doc = db.query(Document).filter(Document.id == doc_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Không tìm thấy văn bản.")
    art_list = [a.strip() for a in (articles or "").split(",") if a.strip()]
    terms = extract_query_keywords(q or "")
    return analyze_and_highlight_official_pdf(db, doc, articles=art_list, match_terms=terms)


@router.get("/document/{doc_id}/official-pdf-page/{page_number}")
def get_official_pdf_page_image(
    doc_id: int,
    page_number: int,
    articles: Optional[str] = Query(default=None),
    q: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    """Render 1 trang của file PDF chính gốc thành ảnh PNG (đã highlight trực tiếp bằng PyMuPDF nếu có text layer)."""
    doc = db.query(Document).filter(Document.id == doc_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Không tìm thấy văn bản.")
    art_list = [a.strip() for a in (articles or "").split(",") if a.strip()]
    terms = extract_query_keywords(q or "")
    png = render_official_pdf_page_png(db, doc, page_number=page_number, articles=art_list, match_terms=terms)
    if not png:
        raise HTTPException(status_code=404, detail="Không tìm thấy trang PDF chính gốc.")
    return Response(content=png, media_type="image/png")


@router.get("/document/{doc_id}/pdf")
def download_official_document_pdf(
    doc_id: int,
    articles: Optional[str] = Query(default=None),
    q: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    """Ưu tiên trả về file PDF chính gốc (bản có dấu đỏ của Quốc hội từ datafiles.chinhphu.vn, có gắn highlight); chỉ fallback sang PDF tổng hợp nếu nguồn không có bản PDF."""
    doc = db.query(Document).filter(Document.id == doc_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Không tìm thấy văn bản.")

    art_list = [a.strip() for a in (articles or "").split(",") if a.strip()]
    terms = extract_query_keywords(q or "")
    official = render_official_pdf_highlighted_bytes(db, doc, articles=art_list, match_terms=terms)
    if official:
        pdf_bytes, filename = official
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'inline; filename="{filename}"'},
        )

    serialized = serialize_document_for_export(db, doc)
    out_path = run_export([serialized], fmt="pdf", prefix=f"quoc_hoi_doc_{doc.id}")
    return FileResponse(
        path=str(out_path),
        filename=f"{doc.so_hieu or f'van_ban_{doc.id}'}.pdf".replace("/", "_"),
        media_type="application/pdf",
    )
