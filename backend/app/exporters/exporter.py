"""Bộ xuất dữ liệu 5 định dạng (JSON, CSV, Excel, Word, PDF) + JSONL huấn luyện, hỗ trợ tiếng Việt đầy đủ."""

from __future__ import annotations

import csv
import json
import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from docx import Document as DocxDocument
from docx.shared import Pt, RGBColor
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.core.config import settings

logger = logging.getLogger(__name__)

_VN_FONT_REGISTERED: Optional[str] = None


def _ensure_vietnamese_pdf_font() -> str:
    """Đăng ký font TrueType hỗ trợ tiếng Việt cho ReportLab."""
    global _VN_FONT_REGISTERED
    if _VN_FONT_REGISTERED:
        return _VN_FONT_REGISTERED

    candidates = [
        # Windows system fonts
        ("VnFont", "C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/arialbd.ttf"),
        ("VnFont", "C:/Windows/Fonts/tahoma.ttf", "C:/Windows/Fonts/tahomabd.ttf"),
        ("VnFont", "C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/segoeuib.ttf"),
        # Linux / Docker fonts
        ("VnFont", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        ("VnFont", "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf", "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf"),
        ("VnFont", "/usr/share/fonts/dejavu/DejaVuSans.ttf", "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf"),
    ]

    for font_name, regular_path, bold_path in candidates:
        if os.path.exists(regular_path):
            try:
                pdfmetrics.registerFont(TTFont(font_name, regular_path))
                bold_name = f"{font_name}-Bold"
                if os.path.exists(bold_path):
                    pdfmetrics.registerFont(TTFont(bold_name, bold_path))
                else:
                    pdfmetrics.registerFont(TTFont(bold_name, regular_path))
                _VN_FONT_REGISTERED = font_name
                logger.info("Đã đăng ký font PDF tiếng Việt: %s", regular_path)
                return font_name
            except Exception as exc:
                logger.warning("Không thể nạp font %s: %s", regular_path, exc)

    _VN_FONT_REGISTERED = "Helvetica"
    logger.warning("Không tìm thấy font TrueType tiếng Việt, fallback sang Helvetica.")
    return _VN_FONT_REGISTERED


def _safe_slug(text: str, max_len: int = 45) -> str:
    cleaned = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in (text or "van_ban"))
    while "__" in cleaned:
        cleaned = cleaned.replace("__", "_")
    return cleaned.strip("_")[:max_len] or "van_ban"


def _filter_doc_nodes(
    doc_payload: Dict[str, Any],
    article_start: Optional[int] = None,
    article_end: Optional[int] = None,
) -> Dict[str, Any]:
    """Lọc lại node theo khoảng Điều nếu người dùng yêu cầu khi export."""
    if article_start is None and article_end is None:
        return doc_payload

    start = article_start or 1
    end = article_end or 999999
    filtered_nodes = []
    for n in doc_payload.get("nodes", []):
        if n.get("level") in ("dieu", "khoan", "diem"):
            art = n.get("article_number")
            if art is not None and not (start <= art <= end):
                continue
        filtered_nodes.append(n)

    cloned = dict(doc_payload)
    cloned["nodes"] = filtered_nodes
    return cloned


def export_json(docs: List[Dict[str, Any]], out_path: Path) -> Path:
    payload = {
        "exported_at": datetime.utcnow().isoformat() + "Z",
        "total_documents": len(docs),
        "documents": docs,
    }
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return out_path


def export_jsonl_labels(docs: List[Dict[str, Any]], out_path: Path) -> Path:
    """Xuất tập dữ liệu đã gán nhãn dạng JSONL phục vụ huấn luyện ML/NLP."""
    lines: List[str] = []
    for doc in docs:
        doc_labels = [lb for lb in doc.get("labels", []) if lb.get("node_id") is None]
        for node in doc.get("nodes", []):
            if node.get("level") != "dieu":
                continue
            node_labels = [lb for lb in doc.get("labels", []) if lb.get("node_id") == node.get("id")]
            record = {
                "document_id": doc.get("id"),
                "ten_van_ban": doc.get("ten"),
                "so_hieu": doc.get("so_hieu"),
                "linh_vuc": doc.get("linh_vuc"),
                "dieu": node.get("so_thu_tu"),
                "tieu_de": node.get("tieu_de"),
                "noi_dung": node.get("noi_dung"),
                "doc_labels": doc_labels,
                "article_labels": node_labels,
            }
            lines.append(json.dumps(record, ensure_ascii=False))
    out_path.write_text("\n".join(lines), encoding="utf-8")
    return out_path


def export_csv(docs: List[Dict[str, Any]], out_path: Path) -> Path:
    """Xuất CSV UTF-8 BOM để mở trực tiếp bằng Excel không lỗi font tiếng Việt."""
    fieldnames = [
        "document_id",
        "so_hieu",
        "ten_van_ban",
        "loai_van_ban",
        "linh_vuc",
        "nam",
        "tinh_trang_hieu_luc",
        "nguon",
        "url",
        "cap_do",
        "so_thu_tu",
        "tieu_de",
        "noi_dung",
        "nhan",
    ]
    with out_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for doc in docs:
            nodes = doc.get("nodes", [])
            labels_by_node: Dict[Optional[int], List[str]] = {}
            for lb in doc.get("labels", []):
                labels_by_node.setdefault(lb.get("node_id"), []).append(
                    f"{lb.get('category')}:{lb.get('value')}"
                )
            if not nodes:
                writer.writerow({
                    "document_id": doc.get("id"),
                    "so_hieu": doc.get("so_hieu") or "",
                    "ten_van_ban": doc.get("ten") or "",
                    "loai_van_ban": doc.get("loai_van_ban") or "",
                    "linh_vuc": doc.get("linh_vuc") or "",
                    "nam": doc.get("nam") or "",
                    "tinh_trang_hieu_luc": doc.get("tinh_trang_hieu_luc") or "",
                    "nguon": doc.get("nguon") or "",
                    "url": doc.get("url") or "",
                    "cap_do": "van_ban",
                    "so_thu_tu": "",
                    "tieu_de": doc.get("ten") or "",
                    "noi_dung": (doc.get("clean_text") or "")[:3000],
                    "nhan": "; ".join(labels_by_node.get(None, [])),
                })
                continue

            for node in nodes:
                writer.writerow({
                    "document_id": doc.get("id"),
                    "so_hieu": doc.get("so_hieu") or "",
                    "ten_van_ban": doc.get("ten") or "",
                    "loai_van_ban": doc.get("loai_van_ban") or "",
                    "linh_vuc": doc.get("linh_vuc") or "",
                    "nam": doc.get("nam") or "",
                    "tinh_trang_hieu_luc": doc.get("tinh_trang_hieu_luc") or "",
                    "nguon": doc.get("nguon") or "",
                    "url": doc.get("url") or "",
                    "cap_do": node.get("level") or "",
                    "so_thu_tu": node.get("so_thu_tu") or "",
                    "tieu_de": node.get("tieu_de") or "",
                    "noi_dung": node.get("noi_dung") or "",
                    "nhan": "; ".join(labels_by_node.get(node.get("id"), [])),
                })
    return out_path


def export_xlsx(docs: List[Dict[str, Any]], out_path: Path) -> Path:
    """Xuất Excel (.xlsx) gồm 3 sheet: Tổng quan văn bản, Điều khoản, Nhãn."""
    wb = Workbook()

    header_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True, name="Arial", size=10)
    body_font = Font(name="Arial", size=10)

    # Sheet 1: Văn bản
    ws_docs = wb.active
    ws_docs.title = "Van_ban"
    headers1 = [
        "ID", "Số hiệu", "Tên văn bản", "Loại", "Lĩnh vực", "Năm",
        "Cơ quan ban hành", "Ngày ban hành", "Hiệu lực", "Điểm chất lượng", "Số Điều", "Nguồn", "URL",
    ]
    ws_docs.append(headers1)
    for cell in ws_docs[1]:
        cell.fill = header_fill
        cell.font = header_font

    for d in docs:
        ws_docs.append([
            d.get("id"), d.get("so_hieu") or "", d.get("ten") or "", d.get("loai_van_ban") or "",
            d.get("linh_vuc") or "", d.get("nam") or "", d.get("co_quan_ban_hanh") or "",
            d.get("ngay_ban_hanh") or "", d.get("tinh_trang_hieu_luc") or "",
            d.get("quality_score", 0), d.get("total_articles", 0), d.get("nguon") or "", d.get("url") or "",
        ])

    # Sheet 2: Nội dung cấu trúc
    ws_nodes = wb.create_sheet(title="Noi_dung_cau_truc")
    headers2 = ["Doc ID", "Tên văn bản", "Cấp độ", "Số thứ tự", "Tiêu đề", "Nội dung"]
    ws_nodes.append(headers2)
    for cell in ws_nodes[1]:
        cell.fill = header_fill
        cell.font = header_font

    for d in docs:
        for n in d.get("nodes", []):
            ws_nodes.append([
                d.get("id"), d.get("ten") or "", n.get("level") or "",
                n.get("so_thu_tu") or "", n.get("tieu_de") or "", (n.get("noi_dung") or "")[:32000],
            ])

    # Sheet 3: Nhãn
    ws_labels = wb.create_sheet(title="Nhan_du_lieu")
    headers3 = ["Doc ID", "Tên văn bản", "Node ID", "Danh mục", "Giá trị", "Nguồn nhãn", "Độ tin cậy"]
    ws_labels.append(headers3)
    for cell in ws_labels[1]:
        cell.fill = header_fill
        cell.font = header_font

    for d in docs:
        for lb in d.get("labels", []):
            ws_labels.append([
                d.get("id"), d.get("ten") or "", lb.get("node_id") or "",
                lb.get("category") or "", lb.get("value") or "",
                lb.get("source") or "", lb.get("confidence", 1.0),
            ])

    for ws in (ws_docs, ws_nodes, ws_labels):
        for row in ws.iter_rows(min_row=2):
            for cell in row:
                cell.font = body_font
                cell.alignment = Alignment(vertical="top", wrap_text=True)
        for col in ws.columns:
            max_len = min(max((len(str(c.value or "")) for c in col), default=10) + 2, 55)
            ws.column_dimensions[col[0].column_letter].width = max(12, max_len)

    wb.save(str(out_path))
    return out_path


def export_docx(docs: List[Dict[str, Any]], out_path: Path) -> Path:
    """Xuất Word (.docx) định dạng chuẩn tiếng Việt."""
    docx = DocxDocument()
    style = docx.styles["Normal"]
    style.font.name = "Arial"
    style.font.size = Pt(11)

    for idx, d in enumerate(docs):
        if idx > 0:
            docx.add_page_break()

        heading = docx.add_heading(d.get("ten") or "Văn bản pháp luật", level=1)
        for run in heading.runs:
            run.font.name = "Arial"
            run.font.color.rgb = RGBColor(0x1E, 0x3A, 0x8A)

        meta_lines = [
            f"Số hiệu: {d.get('so_hieu') or 'N/A'} | Loại: {d.get('loai_van_ban') or 'N/A'} | Lĩnh vực: {d.get('linh_vuc') or 'N/A'}",
            f"Cơ quan ban hành: {d.get('co_quan_ban_hanh') or 'N/A'} | Ngày ban hành: {d.get('ngay_ban_hanh') or 'N/A'} | Hiệu lực: {d.get('tinh_trang_hieu_luc') or 'N/A'}",
            f"Nguồn: {d.get('nguon') or ''} — {d.get('url') or ''}",
        ]
        for ml in meta_lines:
            p = docx.add_paragraph(ml)
            p.runs[0].font.size = Pt(9.5)
            p.runs[0].italic = True

        nodes = d.get("nodes", [])
        if not nodes:
            docx.add_paragraph(d.get("clean_text") or "")
            continue

        for n in nodes:
            lvl = n.get("level")
            so = n.get("so_thu_tu") or ""
            td = n.get("tieu_de") or ""
            nd = n.get("noi_dung") or ""

            if lvl in ("phan", "chuong", "muc"):
                label_prefix = {"phan": "PHẦN", "chuong": "CHƯƠNG", "muc": "MỤC"}[lvl]
                h = docx.add_heading(f"{label_prefix} {so}. {td}".strip(), level=2 if lvl != "muc" else 3)
                for run in h.runs:
                    run.font.name = "Arial"
            elif lvl == "dieu":
                p = docx.add_paragraph()
                r_title = p.add_run(f"Điều {so}. {td}".strip())
                r_title.bold = True
                if nd:
                    docx.add_paragraph(nd)
            elif lvl == "khoan":
                # Đã gộp trong Điều nếu Điều có nội dung, chỉ in riêng nếu cần
                continue

    docx.save(str(out_path))
    return out_path


def _xml_escape(text: str) -> str:
    return (
        (text or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace("\n", "<br/>")
    )


def export_pdf(docs: List[Dict[str, Any]], out_path: Path) -> Path:
    """Xuất PDF với font Unicode tiếng Việt chuẩn."""
    font_name = _ensure_vietnamese_pdf_font()
    bold_font = f"{font_name}-Bold" if font_name != "Helvetica" else "Helvetica-Bold"

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "VnTitle",
        parent=styles["Heading1"],
        fontName=bold_font,
        fontSize=14,
        leading=18,
        textColor=colors.HexColor("#1E3A8A"),
        spaceAfter=8,
    )
    meta_style = ParagraphStyle(
        "VnMeta",
        parent=styles["Normal"],
        fontName=font_name,
        fontSize=9,
        leading=13,
        textColor=colors.HexColor("#475569"),
        spaceAfter=6,
    )
    chapter_style = ParagraphStyle(
        "VnChapter",
        parent=styles["Heading2"],
        fontName=bold_font,
        fontSize=11.5,
        leading=15,
        textColor=colors.HexColor("#0F172A"),
        spaceBefore=10,
        spaceAfter=4,
    )
    article_style = ParagraphStyle(
        "VnArticle",
        parent=styles["Normal"],
        fontName=bold_font,
        fontSize=10.5,
        leading=14,
        spaceBefore=6,
        spaceAfter=2,
    )
    body_style = ParagraphStyle(
        "VnBody",
        parent=styles["Normal"],
        fontName=font_name,
        fontSize=10,
        leading=14,
        spaceAfter=4,
    )

    story = []
    for idx, d in enumerate(docs):
        if idx > 0:
            story.append(Spacer(1, 18))

        story.append(Paragraph(_xml_escape(d.get("ten") or "Văn bản pháp luật"), title_style))
        meta_table_data = [
            ["Số hiệu", d.get("so_hieu") or "N/A", "Loại", d.get("loai_van_ban") or "N/A"],
            ["Lĩnh vực", d.get("linh_vuc") or "N/A", "Hiệu lực", d.get("tinh_trang_hieu_luc") or "N/A"],
            ["Nguồn", d.get("nguon") or "N/A", "Ngày ban hành", d.get("ngay_ban_hanh") or str(d.get("nam") or "N/A")],
        ]
        tbl = Table(meta_table_data, colWidths=[75, 175, 85, 165])
        tbl.setStyle(
            TableStyle([
                ("FONTNAME", (0, 0), (-1, -1), font_name),
                ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#F1F5F9")),
                ("BACKGROUND", (2, 0), (2, -1), colors.HexColor("#F1F5F9")),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("PADDING", (0, 0), (-1, -1), 4),
            ])
        )
        story.append(tbl)
        story.append(Spacer(1, 6))
        story.append(Paragraph(f"Link nguồn: {_xml_escape(d.get('url') or '')}", meta_style))

        nodes = d.get("nodes", [])
        if not nodes:
            story.append(Paragraph(_xml_escape((d.get("clean_text") or "")[:12000]), body_style))
            continue

        for n in nodes:
            lvl = n.get("level")
            so = n.get("so_thu_tu") or ""
            td = n.get("tieu_de") or ""
            nd = n.get("noi_dung") or ""
            if lvl in ("phan", "chuong", "muc"):
                prefix = {"phan": "PHẦN", "chuong": "CHƯƠNG", "muc": "MỤC"}[lvl]
                story.append(Paragraph(_xml_escape(f"{prefix} {so}. {td}".strip()), chapter_style))
            elif lvl == "dieu":
                story.append(Paragraph(_xml_escape(f"Điều {so}. {td}".strip()), article_style))
                if nd:
                    story.append(Paragraph(_xml_escape(nd[:6000]), body_style))

    pdf = SimpleDocTemplate(
        str(out_path),
        pagesize=A4,
        leftMargin=40,
        rightMargin=40,
        topMargin=42,
        bottomMargin=42,
        title="LegalVN Export",
    )
    pdf.build(story)
    return out_path


def run_export(
    docs: List[Dict[str, Any]],
    fmt: str,
    prefix: Optional[str] = None,
    article_start: Optional[int] = None,
    article_end: Optional[int] = None,
    out_dir: Optional[Path] = None,
) -> Path:
    """Xuất danh sách văn bản theo định dạng yêu cầu và trả về đường dẫn file."""
    fmt_clean = fmt.lower().strip()
    target_dir = out_dir or settings.exports_dir
    target_dir.mkdir(parents=True, exist_ok=True)

    filtered_docs = [_filter_doc_nodes(d, article_start, article_end) for d in docs]
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    base_name = prefix or (
        _safe_slug(filtered_docs[0].get("ten", "van_ban"))
        if len(filtered_docs) == 1
        else f"tong_hop_{len(filtered_docs)}_van_ban"
    )
    out_path = target_dir / f"{base_name}_{stamp}.{fmt_clean}"

    exporters = {
        "json": export_json,
        "jsonl": export_jsonl_labels,
        "csv": export_csv,
        "xlsx": export_xlsx,
        "docx": export_docx,
        "pdf": export_pdf,
    }
    if fmt_clean not in exporters:
        raise ValueError(f"Định dạng không hỗ trợ: {fmt_clean}")

    return exporters[fmt_clean](filtered_docs, out_path)
