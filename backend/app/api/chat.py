"""API công khai cho trang Chat Box RAG truy vấn văn bản pháp luật và xem file văn bản Quốc hội có highlight đa trang."""

from datetime import datetime, timezone
import json
from typing import Any, Dict, Generator, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, Response, StreamingResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.auth import get_current_user, get_optional_current_user
from app.core.config import settings
from app.core.database import get_db
from app.exporters.exporter import run_export
from app.models.db_models import ChatMessage, ChatSession, Chunk, Document, User
from app.models.schemas import (
    ChatRequest,
    ChatSessionCreate,
    ChatSessionDetailOut,
    ChatSessionSummaryOut,
    ChatSessionUpdate,
)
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
    docs = (
        db.query(Document.id, Document.ten, Document.so_hieu, Document.linh_vuc)
        .order_by(Document.ten.asc())
        .all()
    )
    total_chunks = int(db.query(func.count(Chunk.id)).scalar() or 0)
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


@router.get("/sessions", response_model=List[ChatSessionSummaryOut])
def list_chat_sessions(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Lấy danh sách phiên trò chuyện đã lưu của người dùng hiện tại."""
    rows = (
        db.query(ChatSession, func.count(ChatMessage.id).label("msg_count"))
        .outerjoin(ChatMessage, ChatMessage.session_id == ChatSession.id)
        .filter(ChatSession.user_id == current_user.id)
        .group_by(ChatSession.id)
        .order_by(ChatSession.updated_at.desc(), ChatSession.id.desc())
        .all()
    )
    return [
        ChatSessionSummaryOut(
            id=sess.id,
            title=sess.title,
            message_count=int(cnt or 0),
            created_at=sess.created_at,
            updated_at=sess.updated_at,
        )
        for sess, cnt in rows
    ]


@router.post("/sessions", response_model=ChatSessionSummaryOut)
def create_chat_session(
    payload: ChatSessionCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Tạo một phiên trò chuyện mới cho người dùng đã đăng nhập."""
    title = (payload.title or "").strip()[:200] or "Cuộc trò chuyện mới"
    sess = ChatSession(user_id=current_user.id, title=title)
    db.add(sess)
    db.commit()
    db.refresh(sess)
    return ChatSessionSummaryOut(
        id=sess.id,
        title=sess.title,
        message_count=0,
        created_at=sess.created_at,
        updated_at=sess.updated_at,
    )


@router.get("/sessions/{session_id}", response_model=ChatSessionDetailOut)
def get_chat_session_detail(
    session_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Lấy toàn bộ tin nhắn trong một phiên trò chuyện thuộc quyền sở hữu của người dùng."""
    sess = (
        db.query(ChatSession)
        .filter(ChatSession.id == session_id, ChatSession.user_id == current_user.id)
        .first()
    )
    if not sess:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên trò chuyện.")
    _ = sess.messages
    return sess


@router.patch("/sessions/{session_id}", response_model=ChatSessionSummaryOut)
def rename_chat_session(
    session_id: int,
    payload: ChatSessionUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Đổi tên phiên trò chuyện."""
    sess = (
        db.query(ChatSession)
        .filter(ChatSession.id == session_id, ChatSession.user_id == current_user.id)
        .first()
    )
    if not sess:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên trò chuyện.")
    new_title = payload.title.strip()[:200]
    if not new_title:
        raise HTTPException(status_code=400, detail="Tên phiên trò chuyện không được để trống.")
    sess.title = new_title
    sess.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(sess)
    msg_count = db.query(ChatMessage).filter(ChatMessage.session_id == sess.id).count()
    return ChatSessionSummaryOut(
        id=sess.id,
        title=sess.title,
        message_count=msg_count,
        created_at=sess.created_at,
        updated_at=sess.updated_at,
    )


@router.delete("/sessions/{session_id}")
def delete_chat_session(
    session_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Xóa phiên trò chuyện và toàn bộ tin nhắn bên trong."""
    sess = (
        db.query(ChatSession)
        .filter(ChatSession.id == session_id, ChatSession.user_id == current_user.id)
        .first()
    )
    if not sess:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên trò chuyện.")
    db.delete(sess)
    db.commit()
    return {"deleted": True, "id": session_id}


@router.post("/ask")
def ask_legal_question(
    payload: ChatRequest,
    current_user: Optional[User] = Depends(get_optional_current_user),
    db: Session = Depends(get_db),
):
    """Trả lời câu hỏi pháp luật dạng SSE streaming; tự động lưu vào ChatSession nếu đã đăng nhập."""
    active_session: Optional[ChatSession] = None
    history = list(payload.history or [])

    if current_user is not None:
        if payload.session_id is not None:
            active_session = (
                db.query(ChatSession)
                .filter(ChatSession.id == payload.session_id, ChatSession.user_id == current_user.id)
                .first()
            )
            if not active_session:
                raise HTTPException(status_code=404, detail="Không tìm thấy phiên trò chuyện.")
            if not history:
                prev_msgs = (
                    db.query(ChatMessage)
                    .filter(ChatMessage.session_id == active_session.id)
                    .order_by(ChatMessage.id.desc())
                    .limit(6)
                    .all()
                )
                history = [
                    {"role": m.role, "content": (m.content or "")[:400]}
                    for m in reversed(prev_msgs)
                ]
        else:
            title = (payload.question or "").strip()[:80] or "Cuộc trò chuyện mới"
            active_session = ChatSession(user_id=current_user.id, title=title)
            db.add(active_session)
            db.commit()
            db.refresh(active_session)

        # Lưu tin nhắn câu hỏi của user ngay lập tức
        db.add(
            ChatMessage(
                session_id=active_session.id,
                role="user",
                content=payload.question.strip(),
            )
        )
        if active_session.title == "Cuộc trò chuyện mới" and payload.question.strip():
            active_session.title = payload.question.strip()[:80]
        active_session.updated_at = datetime.now(timezone.utc)
        db.commit()

    def _event_stream() -> Generator[str, None, None]:
        acc_text: List[str] = []
        meta_snapshot: Dict[str, Any] = {}

        for raw_chunk in stream_rag_answer(
            db,
            question=payload.question,
            history=history,
            document_id=payload.document_id,
            linh_vuc=payload.linh_vuc,
            top_k=payload.top_k,
            as_of_date=payload.as_of_date,
        ):
            if active_session is not None and raw_chunk.startswith("data: "):
                try:
                    ev = json.loads(raw_chunk[6:].strip())
                    ev_type = ev.get("type")
                    if ev_type == "meta":
                        ev["session_id"] = active_session.id
                        ev["session_title"] = active_session.title
                        meta_snapshot = ev
                        yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
                        continue
                    if ev_type == "token":
                        acc_text.append(ev.get("text") or "")
                    elif ev_type == "done":
                        db.add(
                            ChatMessage(
                                session_id=active_session.id,
                                role="assistant",
                                content="".join(acc_text).strip(),
                                citations=meta_snapshot.get("citations") or [],
                                key_badges=meta_snapshot.get("key_badges") or [],
                                match_terms=meta_snapshot.get("match_terms") or [],
                                mode=meta_snapshot.get("mode"),
                            )
                        )
                        active_session.updated_at = datetime.now(timezone.utc)
                        db.commit()
                except Exception:
                    pass
            yield raw_chunk

    return StreamingResponse(
        _event_stream(),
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
