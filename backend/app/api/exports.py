"""API Xuất dữ liệu (JSON, CSV, Excel, Word, PDF, JSONL) và Lịch sử export."""

from pathlib import Path
from typing import List
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core.auth import verify_admin_token
from app.core.database import get_db
from app.exporters.exporter import run_export
from app.models.db_models import Document, ExportHistory
from app.models.schemas import ExportHistoryOut, ExportRequest
from app.services.pipeline_service import serialize_document_for_export

router = APIRouter(prefix="/api/exports", tags=["Exports"], dependencies=[Depends(verify_admin_token)])


@router.get("", response_model=List[ExportHistoryOut])
def list_export_history(limit: int = 50, db: Session = Depends(get_db)):
    return db.query(ExportHistory).order_by(ExportHistory.id.desc()).limit(limit).all()


@router.post("", response_model=List[ExportHistoryOut])
def create_export(payload: ExportRequest, db: Session = Depends(get_db)):
    if not payload.document_ids:
        raise HTTPException(status_code=400, detail="Vui lòng chọn ít nhất 1 văn bản để xuất.")

    docs = db.query(Document).filter(Document.id.in_(payload.document_ids)).all()
    if not docs:
        raise HTTPException(status_code=404, detail="Không tìm thấy văn bản nào khớp ID.")

    serialized = [serialize_document_for_export(db, d) for d in docs]
    scope_desc = (
        f"Điều {payload.article_start or 1} - {payload.article_end or 'hết'}"
        if (payload.article_start or payload.article_end)
        else "Toàn bộ nội dung đã lưu"
    )

    created_records: List[ExportHistory] = []
    for fmt in payload.formats:
        if payload.merged or len(serialized) == 1:
            out_path = run_export(
                serialized,
                fmt=fmt,
                article_start=payload.article_start,
                article_end=payload.article_end,
            )
            hist = ExportHistory(
                filename=out_path.name,
                file_path=str(out_path),
                format=fmt.lower(),
                document_ids=[d.id for d in docs],
                file_size=out_path.stat().st_size,
                scope_desc=scope_desc,
            )
            db.add(hist)
            db.commit()
            db.refresh(hist)
            created_records.append(hist)
        else:
            for item in serialized:
                out_path = run_export(
                    [item],
                    fmt=fmt,
                    article_start=payload.article_start,
                    article_end=payload.article_end,
                )
                hist = ExportHistory(
                    filename=out_path.name,
                    file_path=str(out_path),
                    format=fmt.lower(),
                    document_ids=[item["id"]],
                    file_size=out_path.stat().st_size,
                    scope_desc=scope_desc,
                )
                db.add(hist)
                db.commit()
                db.refresh(hist)
                created_records.append(hist)

    return created_records


@router.get("/{export_id}/download")
def download_export(export_id: int, db: Session = Depends(get_db)):
    hist = db.query(ExportHistory).filter(ExportHistory.id == export_id).first()
    if not hist:
        raise HTTPException(status_code=404, detail="Không tìm thấy file export.")
    p = Path(hist.file_path)
    if not p.exists():
        raise HTTPException(status_code=404, detail="File không còn tồn tại trên đĩa.")
    return FileResponse(path=str(p), filename=hist.filename, media_type="application/octet-stream")
