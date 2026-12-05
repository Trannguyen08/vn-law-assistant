"""API Bộ công cụ Pháp lý Đột phá (/api/tools/*):
1. So sánh Luật Cũ vs Mới / Dự thảo (Legal Diff)
2. Tạo Đơn từ Pháp lý chuẩn .DOCX (Nghị định 30/2020/NĐ-CP)
3. Máy quét Rủi ro Hợp đồng Redline (Contract Risk Scanner)
4. Bộ Công cụ Tính toán Pháp lý chính xác (Severance, PIT, BHXH 1 lần, Thừa kế)
"""

from __future__ import annotations

from typing import Any, List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.db_models import Document
from app.services.activity_service import log_client_event
from app.services.contract_scanner_service import scan_contract_text
from app.services.document_upload_service import MAX_UPLOAD_BYTES, extract_text_from_upload, validate_uploaded_file
from app.services.legal_calculator_service import (
    calculate_bhxh_once,
    calculate_illegal_dismissal,
    calculate_inheritance,
    calculate_pit_gross_net,
)
from app.services.legal_diff_service import (
    compute_custom_text_diff,
    compute_legal_diff,
    list_compatible_new_docs,
    list_suggested_diff_pairs,
)
from app.services.legal_form_service import (
    generate_legal_form_docx,
    generate_legal_form_preview_html,
    list_form_templates,
)

router = APIRouter(prefix="/api/tools", tags=["Legal Toolkit"])


# --- 1. LEGAL DIFF ---


class LegalDiffRequest(BaseModel):
    old_doc_id: int
    new_doc_id: int
    only_changed: bool = False


@router.get("/diff/pairs")
def get_suggested_diff_pairs(
    limit: int = Query(default=12, ge=1, le=30),
    db: Session = Depends(get_db),
):
    return {"pairs": list_suggested_diff_pairs(db, limit=limit)}


@router.get("/diff/candidates")
def get_compatible_new_docs(
    old_doc_id: int = Query(..., ge=1),
    limit: int = Query(default=30, ge=1, le=60),
    db: Session = Depends(get_db),
):
    """Tự động lọc danh sách văn bản MỚI cùng chủ đề / liên kết trực tiếp với văn bản CŨ đã chọn."""
    return {"candidates": list_compatible_new_docs(db, old_doc_id, limit=limit)}


@router.get("/documents/search")
def search_documents_for_tools(
    q: str = Query(default="", max_length=120),
    limit: int = Query(default=60, ge=1, le=200),
    db: Session = Depends(get_db),
):
    query = db.query(Document).filter(Document.total_articles > 0)
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(or_(Document.ten.ilike(like), Document.so_hieu.ilike(like)))
    rows = query.order_by(Document.total_articles.desc(), Document.id.desc()).limit(limit).all()
    return {
        "documents": [
            {
                "id": d.id,
                "so_hieu": d.so_hieu,
                "ten": d.ten,
                "loai_van_ban": d.loai_van_ban,
                "tinh_trang_hieu_luc": d.tinh_trang_hieu_luc,
                "total_articles": d.total_articles,
            }
            for d in rows
        ]
    }


@router.post("/diff")
def run_legal_diff(payload: LegalDiffRequest, db: Session = Depends(get_db)):
    if payload.old_doc_id == payload.new_doc_id:
        raise HTTPException(status_code=400, detail="Vui lòng chọn 2 văn bản khác nhau để so sánh.")
    try:
        return compute_legal_diff(
            db,
            payload.old_doc_id,
            payload.new_doc_id,
            only_changed=payload.only_changed,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/diff/upload")
async def run_custom_diff_upload(
    old_file: Optional[UploadFile] = File(default=None),
    new_file: Optional[UploadFile] = File(default=None),
    old_text: str = Form(default=""),
    new_text: str = Form(default=""),
    old_title: str = Form(default="Tài liệu Cũ"),
    new_title: str = Form(default="Tài liệu Mới"),
    only_changed: bool = Form(default=False),
):
    """So sánh 2 file (PDF/DOCX/TXT/Ảnh <=5MB) hoặc 2 đoạn văn bản người dùng tự cung cấp."""
    async def _extract_side(f: Optional[UploadFile], pasted: str, fallback_title: str):
        if f is not None and f.filename:
            raw = await f.read()
            if len(raw) > MAX_UPLOAD_BYTES:
                raise HTTPException(status_code=413, detail=f"Tệp '{f.filename}' vượt quá giới hạn 5MB.")
            if f.filename.lower().endswith(".txt"):
                return raw.decode("utf-8", errors="ignore"), f.filename
            ok, err_or_ext = validate_uploaded_file(f.filename, len(raw))
            if not ok:
                raise HTTPException(status_code=400, detail=err_or_ext)
            try:
                ext = extract_text_from_upload(f.filename, raw)
                return ext.get("redacted_text") or "", f.filename
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc))
        return pasted or "", fallback_title

    t_old, lbl_old = await _extract_side(old_file, old_text, old_title)
    t_new, lbl_new = await _extract_side(new_file, new_text, new_title)
    if len(t_old.strip()) < 10 or len(t_new.strip()) < 10:
        raise HTTPException(
            status_code=400,
            detail="Vui lòng tải lên 2 tệp (PDF/DOCX/TXT) hoặc dán đủ nội dung cả 2 văn bản cần so sánh.",
        )
    return compute_custom_text_diff(
        t_old,
        t_new,
        old_title=lbl_old,
        new_title=lbl_new,
        only_changed=only_changed,
    )


# --- 2. AUTO LEGAL FORM (.DOCX) ---


class LegalFormGenerateRequest(BaseModel):
    template_id: str
    sender_name: str = Field(..., min_length=1, max_length=120)
    sender_id_number: str = ""
    sender_address: str = ""
    sender_phone: str = ""
    recipient: str = ""
    location: str = "TP. Hồ Chí Minh"
    incident_summary: str = ""
    custom_requests: Optional[List[str]] = None
    verified_citations: Optional[List[Any]] = None


@router.get("/forms/templates")
def get_form_templates():
    return {"templates": list_form_templates()}


@router.post("/forms/generate")
def generate_form_docx_endpoint(payload: LegalFormGenerateRequest, db: Session = Depends(get_db)):
    try:
        docx_bytes, filename = generate_legal_form_docx(
            payload.template_id,
            sender_name=payload.sender_name,
            sender_id_number=payload.sender_id_number,
            sender_address=payload.sender_address,
            sender_phone=payload.sender_phone,
            recipient=payload.recipient,
            location=payload.location,
            incident_summary=payload.incident_summary,
            custom_requests=payload.custom_requests,
            verified_citations=payload.verified_citations,
            db=db,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    log_client_event(db, "form_docx", f"Tạo đơn pháp lý .DOCX ({payload.template_id})")
    return Response(
        content=docx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/forms/preview")
def preview_form_html_endpoint(payload: LegalFormGenerateRequest, db: Session = Depends(get_db)):
    """Trả về trang HTML khổ A4 chuẩn NĐ 30/2020 để người dùng xem trước trên tab mới trước khi tải .DOCX."""
    try:
        html = generate_legal_form_preview_html(
            payload.template_id,
            sender_name=payload.sender_name,
            sender_id_number=payload.sender_id_number,
            sender_address=payload.sender_address,
            sender_phone=payload.sender_phone,
            recipient=payload.recipient,
            location=payload.location,
            incident_summary=payload.incident_summary,
            custom_requests=payload.custom_requests,
            verified_citations=payload.verified_citations,
            db=db,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return HTMLResponse(content=html)


# --- 3. CONTRACT RISK SCANNER (REDLINE) ---


class ContractScanRequest(BaseModel):
    text: str = Field(..., min_length=20, max_length=50000)
    contract_type: str = "auto"


@router.post("/contract-scan")
def scan_contract_endpoint(payload: ContractScanRequest, db: Session = Depends(get_db)):
    res = scan_contract_text(db, payload.text, contract_type=payload.contract_type)
    log_client_event(db, "contract_scan", f"Quét rủi ro hợp đồng ({payload.contract_type}) — {res.get('total_risks', 0)} rủi ro")
    return res


@router.post("/contract-scan/upload")
async def scan_contract_upload_endpoint(
    file: UploadFile = File(...),
    contract_type: str = Form(default="auto"),
    db: Session = Depends(get_db),
):
    content = await file.read()
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Dung lượng tệp vượt quá giới hạn 5MB.")
    ok, err_or_ext = validate_uploaded_file(file.filename or "", len(content))
    if not ok:
        raise HTTPException(status_code=400, detail=err_or_ext)
    try:
        extracted = extract_text_from_upload(file.filename or "contract", content)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not extracted.get("redacted_text"):
        raise HTTPException(status_code=422, detail="Không trích xuất được chữ từ tệp hợp đồng tải lên.")

    result = scan_contract_text(db, extracted["redacted_text"], contract_type=contract_type)
    result["filename"] = extracted["filename"]
    result["extract_method"] = extracted["method"]
    return result


# --- 4. INTERACTIVE LEGAL CALCULATORS ---


class SeveranceCalcRequest(BaseModel):
    monthly_salary: float = Field(..., gt=0)
    months_unworked: float = Field(default=1.0, ge=0)
    years_worked: float = Field(default=2.0, ge=0)
    contract_type: str = "khong_xac_dinh"
    notice_days_violated: int = Field(default=45, ge=0, le=120)
    return_to_work: bool = False


class PitCalcRequest(BaseModel):
    gross_salary: float = Field(..., gt=0)
    dependents: int = Field(default=0, ge=0, le=20)
    insurance_salary: Optional[float] = Field(default=None, gt=0)


class BhxhPeriodItem(BaseModel):
    from_month: int = Field(..., ge=1, le=12)
    from_year: int = Field(..., ge=1990, le=2030)
    to_month: int = Field(..., ge=1, le=12)
    to_year: int = Field(..., ge=1990, le=2030)
    monthly_salary: float = Field(..., gt=0)


class BhxhOnceCalcRequest(BaseModel):
    avg_salary: Optional[float] = Field(default=None, gt=0)
    years_before_2014: float = Field(default=0.0, ge=0)
    years_from_2014: float = Field(default=5.0, ge=0)
    periods: Optional[List[BhxhPeriodItem]] = None
    apply_inflation: bool = True


class InheritanceCalcRequest(BaseModel):
    total_estate: float = Field(..., gt=0)
    spouse_alive: bool = True
    parents_alive: int = Field(default=1, ge=0, le=4)
    children_count: int = Field(default=2, ge=0, le=20)
    is_common_property: bool = True


@router.post("/calculate/severance")
def calc_severance_endpoint(payload: SeveranceCalcRequest, db: Session = Depends(get_db)):
    try:
        res = calculate_illegal_dismissal(db, **payload.model_dump())
        log_client_event(db, "calculator", "Tính bồi thường đuổi việc trái luật")
        return res
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/calculate/pit")
def calc_pit_endpoint(payload: PitCalcRequest, db: Session = Depends(get_db)):
    try:
        res = calculate_pit_gross_net(db, **payload.model_dump())
        log_client_event(db, "calculator", "Tính Thuế TNCN & Lương Gross → Net")
        return res
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/calculate/bhxh_once")
def calc_bhxh_once_endpoint(payload: BhxhOnceCalcRequest, db: Session = Depends(get_db)):
    try:
        res = calculate_bhxh_once(db, **payload.model_dump())
        log_client_event(db, "calculator", "Tính mức hưởng Bảo hiểm xã hội 1 lần")
        return res
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/calculate/inheritance")
def calc_inheritance_endpoint(payload: InheritanceCalcRequest, db: Session = Depends(get_db)):
    try:
        res = calculate_inheritance(db, **payload.model_dump())
        log_client_event(db, "calculator", "Tính chia thừa kế theo pháp luật")
        return res
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
