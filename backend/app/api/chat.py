"""API công khai cho trang Chat Box RAG truy vấn văn bản pháp luật và xem file văn bản Quốc hội có highlight đa trang."""

from datetime import datetime, timezone
import json
import os
import queue
import threading
import time
from typing import Any, Dict, Generator, List, Optional
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.auth import get_current_user, get_optional_current_user
from app.core.config import settings
from app.core.database import get_db
from app.core.pii_redactor import redact_pii
from app.core.prompt_guard import BLOCKED_MESSAGE, check_prompt_injection
from app.core.rate_limiter import chat_rate_limiter, hash_ip
from app.exporters.exporter import run_export
from app.models.db_models import ChatFeedback, ChatMessage, ChatSession, Chunk, Document, QueryAuditLog, User
from app.models.schemas import (
    ChatRequest,
    ChatSessionCreate,
    ChatSessionDetailOut,
    ChatSessionSummaryOut,
    ChatSessionUpdate,
)
from app.services.official_pdf_service import (
    analyze_and_highlight_official_pdf,
    prewarm_citations_async,
    render_official_pdf_highlighted_bytes,
    render_official_pdf_page_png,
    search_official_pdf_text,
)
from app.services.pipeline_service import serialize_document_for_export
from app.services.rag_service import (
    build_paginated_official_document,
    extract_query_keywords,
    should_suppress_citations,
    stream_rag_answer,
)

router = APIRouter(prefix="/api/chat", tags=["Chat"])

# Hàng đợi nền ghi QueryAuditLog bất đồng bộ (không block SSE stream hay giữ khóa ghi SQLite trên hot-path)
_AUDIT_QUEUE: "queue.Queue[Dict[str, Any]]" = queue.Queue(maxsize=2000)
_AUDIT_WORKER_STARTED = False
_AUDIT_LOCK = threading.Lock()


def _audit_worker_loop() -> None:
    from app.core.database import SessionLocal

    while True:
        item = _AUDIT_QUEUE.get()
        db_bg = SessionLocal()
        try:
            db_bg.add(QueryAuditLog(**item))
            db_bg.commit()
        except Exception:
            db_bg.rollback()
        finally:
            db_bg.close()
            _AUDIT_QUEUE.task_done()


def _enqueue_audit_log(**kwargs: Any) -> None:
    global _AUDIT_WORKER_STARTED
    if settings.app_env == "test":
        return
    if not _AUDIT_WORKER_STARTED:
        with _AUDIT_LOCK:
            if not _AUDIT_WORKER_STARTED:
                threading.Thread(target=_audit_worker_loop, name="audit-log-writer", daemon=True).start()
                _AUDIT_WORKER_STARTED = True
    try:
        _AUDIT_QUEUE.put_nowait(kwargs)
    except queue.Full:
        pass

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


@router.delete("/sessions")
def delete_all_chat_sessions(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Xóa toàn bộ lịch sử trò chuyện của người dùng hiện tại (Quyền xóa dữ liệu theo NĐ 13/2023/NĐ-CP)."""
    sessions = db.query(ChatSession).filter(ChatSession.user_id == current_user.id).all()
    count = len(sessions)
    for s in sessions:
        db.delete(s)
    db.commit()
    return {"deleted_all": True, "deleted_count": count}


class ChatFeedbackIn(BaseModel):
    message_id: Optional[str] = None
    session_id: Optional[int] = None
    question: Optional[str] = None
    answer_preview: Optional[str] = None
    rating: str = Field(..., pattern="^(up|down)$")
    reason: Optional[str] = None
    comment: Optional[str] = None


@router.post("/feedback")
def submit_chat_feedback(
    payload: ChatFeedbackIn,
    current_user: Optional[User] = Depends(get_optional_current_user),
    db: Session = Depends(get_db),
):
    """Ghi nhận đánh giá 👍 / 👎 từ người dùng để giám sát và cải thiện chất lượng RAG."""
    safe_q, _ = redact_pii((payload.question or "")[:500])
    safe_comment, _ = redact_pii((payload.comment or "")[:500])
    fb = ChatFeedback(
        message_id=payload.message_id,
        session_id=payload.session_id,
        user_id=current_user.id if current_user else None,
        question=safe_q or None,
        answer_preview=(payload.answer_preview or "")[:400] or None,
        rating=payload.rating,
        reason=(payload.reason or "")[:120] or None,
        comment=safe_comment or None,
    )
    db.add(fb)
    db.commit()
    db.refresh(fb)
    return {"saved": True, "id": fb.id, "rating": fb.rating}


@router.post("/analyze-file")
async def analyze_uploaded_document(
    request: Request,
    file: UploadFile = File(...),
    question: str = Form(default="Hãy rà soát các điều khoản quan trọng hoặc bất lợi/trái luật trong tài liệu này so với pháp luật hiện hành."),
    current_user: Optional[User] = Depends(get_optional_current_user),
    db: Session = Depends(get_db),
):
    """Upload PDF/DOCX/Ảnh hợp đồng hoặc biên bản (<= 5MB) -> trích xuất văn bản, che PII tự động & đối chiếu luật."""
    client_ip = (request.client.host if request.client else "127.0.0.1")
    if settings.app_env != "test":
        allowed, retry_after, msg = chat_rate_limiter.check_and_consume(
            user_id=current_user.id if current_user else None,
            client_ip=client_ip,
        )
        if not allowed:
            raise HTTPException(status_code=429, detail=msg, headers={"Retry-After": str(retry_after)})

    from app.services.document_upload_service import MAX_UPLOAD_BYTES, extract_text_from_upload, validate_uploaded_file
    from app.services.rag_service import retrieve_citations_with_meta

    content = await file.read()
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Dung lượng tệp vượt quá giới hạn 5MB.")
    ok, err_or_ext = validate_uploaded_file(file.filename or "", len(content))
    if not ok:
        raise HTTPException(status_code=400, detail=err_or_ext)

    try:
        extracted = extract_text_from_upload(file.filename or "upload", content)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    if not extracted["redacted_text"]:
        raise HTTPException(
            status_code=422,
            detail="Không trích xuất được chữ từ tệp tải lên (ảnh quá mờ hoặc PDF trống). Vui lòng thử ảnh/PDF rõ nét hơn.",
        )

    safe_user_q, _ = redact_pii(question)
    citations, r_meta = retrieve_citations_with_meta(
        db,
        question=f"{extracted['doc_type_hint']}: {extracted['search_focus']} {safe_user_q}",
        top_k=5,
    )
    return {
        "filename": extracted["filename"],
        "method": extracted["method"],
        "doc_type_hint": extracted["doc_type_hint"],
        "extracted_chars": extracted["extracted_chars"],
        "extracted_preview": extracted["redacted_text"][:1200],
        "pii_redacted_types": extracted["pii_redacted_types"],
        "suggested_prompt": (
            f"Tôi vừa tải lên {extracted['doc_type_hint']} ({extracted['filename']}). "
            f"{safe_user_q}\n\nNội dung trích xuất (đã ẩn danh PII):\n{extracted['redacted_text'][:2200]}"
        ),
        "citations": citations[:5],
        "related_documents": r_meta.get("related_documents") or [],
    }


@router.post("/ask")
def ask_legal_question(
    request: Request,
    payload: ChatRequest,
    current_user: Optional[User] = Depends(get_optional_current_user),
    db: Session = Depends(get_db),
):
    """Trả lời câu hỏi pháp luật dạng SSE streaming; bảo vệ bởi Rate Limiter, Prompt Guard, PII Redactor & Audit Log."""
    t_req_start = time.perf_counter()
    client_ip = request.client.host if request.client else "127.0.0.1"
    ip_h = hash_ip(client_ip)

    # 1. Rate Limiting & Quota (Plan 4)
    if settings.app_env != "test" and os.getenv("DISABLE_RATE_LIMIT", "0") != "1":
        allowed, retry_after, limit_msg = chat_rate_limiter.check_and_consume(
            user_id=current_user.id if current_user else None,
            client_ip=client_ip,
        )
        if not allowed:
            raise HTTPException(
                status_code=429,
                detail=limit_msg,
                headers={"Retry-After": str(retry_after)},
            )

    # 2. Prompt Injection Guard (Plan 4)
    is_blocked, _rule = check_prompt_injection(payload.question)
    if is_blocked:
        try:
            db.add(
                QueryAuditLog(
                    user_id=current_user.id if current_user else None,
                    ip_hash=ip_h,
                    domain=payload.linh_vuc,
                    latency_ms=round((time.perf_counter() - t_req_start) * 1000.0, 2),
                    citations_count=0,
                    is_out_of_scope=True,
                    pii_redacted=False,
                    blocked_injection=True,
                )
            )
            db.commit()
        except Exception:
            db.rollback()

        def _blocked_stream() -> Generator[str, None, None]:
            blocked_text = "### Tóm tắt nhanh\n" + BLOCKED_MESSAGE
            yield f"data: {json.dumps({'type': 'meta', 'citations': [], 'related_documents': [], 'has_data': True, 'mode': 'guard', 'pii_redacted_types': []}, ensure_ascii=False)}\n\n"
            yield f"data: {json.dumps({'type': 'token', 'text': blocked_text}, ensure_ascii=False)}\n\n"
            yield f"data: {json.dumps({'type': 'done'}, ensure_ascii=False)}\n\n"

        return StreamingResponse(_blocked_stream(), media_type="text/event-stream")

    # 3. PII Redaction theo Nghị định 13/2023/NĐ-CP (che trước khi lưu DB & gửi sang LLM!)
    safe_question, pii_types = redact_pii(payload.question.strip())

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
            title = safe_question[:80] or "Cuộc trò chuyện mới"
            active_session = ChatSession(user_id=current_user.id, title=title)
            db.add(active_session)
            db.commit()
            db.refresh(active_session)

        db.add(
            ChatMessage(
                session_id=active_session.id,
                role="user",
                content=safe_question,
            )
        )
        if active_session.title == "Cuộc trò chuyện mới" and safe_question:
            active_session.title = safe_question[:80]
        active_session.updated_at = datetime.now(timezone.utc)
        db.commit()

    def _event_stream() -> Generator[str, None, None]:
        acc_text: List[str] = []
        meta_snapshot: Dict[str, Any] = {}

        for raw_chunk in stream_rag_answer(
            db,
            question=safe_question,
            history=history,
            document_id=payload.document_id,
            linh_vuc=payload.linh_vuc,
            top_k=payload.top_k,
            as_of_date=payload.as_of_date,
        ):
            if raw_chunk.startswith("data: "):
                try:
                    ev = json.loads(raw_chunk[6:].strip())
                    ev_type = ev.get("type")
                    if ev_type == "meta":
                        if pii_types:
                            ev["pii_redacted_types"] = pii_types
                        if active_session is not None:
                            ev["session_id"] = active_session.id
                            ev["session_title"] = active_session.title
                        meta_snapshot = ev
                        # Kích hoạt pre-warm PDF + highlight + PNG trang trích dẫn NGAY LÚC AI bắt đầu stream!
                        if settings.app_env != "test":
                            prewarm_citations_async(ev.get("citations") or [])
                        yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
                        continue
                    if ev_type == "token":
                        acc_text.append(ev.get("text") or "")
                    elif ev_type == "done":
                        full_answer = "".join(acc_text).strip()
                        if should_suppress_citations(full_answer):
                            meta_snapshot["citations"] = []
                            meta_snapshot["key_badges"] = []
                            meta_snapshot["match_terms"] = []
                            meta_snapshot["related_documents"] = []
                            yield f"data: {json.dumps({'type': 'clear_citations'}, ensure_ascii=False)}\n\n"
                        if active_session is not None:
                            db.add(
                                ChatMessage(
                                    session_id=active_session.id,
                                    role="assistant",
                                    content=full_answer,
                                    citations=meta_snapshot.get("citations") or [],
                                    key_badges=meta_snapshot.get("key_badges") or [],
                                    match_terms=meta_snapshot.get("match_terms") or [],
                                    mode=meta_snapshot.get("mode"),
                                )
                            )
                            active_session.updated_at = datetime.now(timezone.utc)
                            db.commit()
                        # Ghi QueryAuditLog bất đồng bộ trong nền (không giữ khóa DB trên hot-path SSE!)
                        cits = meta_snapshot.get("citations") or []
                        _enqueue_audit_log(
                            user_id=current_user.id if current_user else None,
                            ip_hash=ip_h,
                            domain=payload.linh_vuc or (cits[0].get("linh_vuc") if cits else None),
                            latency_ms=round((time.perf_counter() - t_req_start) * 1000.0, 2),
                            citations_count=len(cits),
                            is_out_of_scope=len(cits) == 0,
                            pii_redacted=bool(pii_types),
                            blocked_injection=False,
                        )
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


@router.get("/document/{doc_id}/search")
def search_official_document_ctrl_f(
    doc_id: int,
    q: str = Query(..., min_length=1),
    db: Session = Depends(get_db),
):
    """Tìm nhanh kiểu Ctrl+F bằng code trong văn bản PDF (PyMuPDF C++ search_for cho PDF text, legal_nodes + article_index cho PDF scan)."""
    doc = db.query(Document).filter(Document.id == doc_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Không tìm thấy văn bản.")
    return search_official_pdf_text(db, doc, query=q)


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
    variant: str = Query(default="official"),
    db: Session = Depends(get_db),
):
    """Render 1 trang của file PDF thành ảnh PNG có highlight đúng 100% Điều luật."""
    doc = db.query(Document).filter(Document.id == doc_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Không tìm thấy văn bản.")
    art_list = [a.strip() for a in (articles or "").split(",") if a.strip()]
    terms = extract_query_keywords(q or "")
    png = render_official_pdf_page_png(
        db, doc, page_number=page_number, articles=art_list, match_terms=terms, variant=variant
    )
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
