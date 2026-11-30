"""Dịch vụ tải, cache, định vị chính xác Điều luật (kể cả bản PDF scan dấu đỏ bằng Binary-Search + RapidOCR) và highlight trực tiếp lên file PDF chính gốc của Quốc hội."""

from __future__ import annotations

import json
import logging
import re
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urljoin

import httpx
import pymupdf
from bs4 import BeautifulSoup
from sqlalchemy.orm import Session

from app.core.config import settings
from app.crawlers.sources.chinhphu import ChinhPhuSource
from app.models.db_models import Document

logger = logging.getLogger(__name__)

_OCR_ENGINE = None
_OCR_LOCK = threading.Lock()

# Regex nhận diện tiêu đề Điều luật ở ĐẦU dòng (tránh nhầm với dẫn chiếu 'theo Điều 5...' ở giữa câu)
RE_OCR_ARTICLE_HEAD = re.compile(
    r"^\s*(?:Điều|Dieu|Đieu|Diêu|Diéu|Điéu|Điêu|Diễu|Diều)\s+(\d+)\s*[\.:]?",
    re.IGNORECASE,
)


def _get_ocr_engine():
    global _OCR_ENGINE
    with _OCR_LOCK:
        if _OCR_ENGINE is None:
            from rapidocr_onnxruntime import RapidOCR

            _OCR_ENGINE = RapidOCR()
        return _OCR_ENGINE


def _official_pdf_dir() -> Path:
    p = settings.raw_dir / "official_pdfs"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _meta_cache_path(doc_id: int) -> Path:
    return _official_pdf_dir() / f"doc_{doc_id}.meta.json"


def _pdf_cache_path(doc_id: int) -> Path:
    return _official_pdf_dir() / f"doc_{doc_id}.pdf"


def _ocr_cache_path(doc_id: int) -> Path:
    return _official_pdf_dir() / f"doc_{doc_id}.ocr_cache.json"


def _load_ocr_cache(doc_id: int) -> Dict[str, Any]:
    p = _ocr_cache_path(doc_id)
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def _save_ocr_cache(doc_id: int, cache: Dict[str, Any]) -> None:
    try:
        _ocr_cache_path(doc_id).write_text(
            json.dumps(cache, ensure_ascii=False), encoding="utf-8"
        )
    except Exception as exc:
        logger.warning("Không lưu được OCR cache: %s", exc)


def _ocr_single_page(
    doc_id: int,
    pdf_doc: pymupdf.Document,
    page_idx: int,
    ocr_cache: Dict[str, Any],
) -> Dict[str, Any]:
    """OCR 1 trang PDF scan (dpi=130) và trả về danh sách dòng + tọa độ chuẩn hóa (0..1) + các tiêu đề Điều."""
    key = str(page_idx + 1)
    if key in ocr_cache:
        return ocr_cache[key]

    page = pdf_doc[page_idx]
    pix = page.get_pixmap(dpi=130)
    w, h = float(pix.width or 1), float(pix.height or 1)

    ocr = _get_ocr_engine()
    res, _ = ocr(pix.tobytes("png"))

    lines = []
    article_heads = []  # list of {num, y0, y1, text}
    for box, txt, _score in (res or []):
        xs = [pt[0] for pt in box]
        ys = [pt[1] for pt in box]
        x0, y0, x1, y1 = min(xs) / w, min(ys) / h, max(xs) / w, max(ys) / h
        lines.append({"text": txt, "x0": round(x0, 4), "y0": round(y0, 4), "x1": round(x1, 4), "y1": round(y1, 4)})
        m = RE_OCR_ARTICLE_HEAD.match(txt.strip())
        if m:
            article_heads.append({
                "num": int(m.group(1)),
                "text": txt.strip(),
                "x0": round(x0, 4),
                "y0": round(y0, 4),
                "x1": round(x1, 4),
                "y1": round(y1, 4),
            })

    page_data = {"page": page_idx + 1, "article_heads": article_heads, "lines": lines}
    ocr_cache[key] = page_data
    _save_ocr_cache(doc_id, ocr_cache)
    return page_data


def _locate_article_on_scanned_pdf(
    doc_id: int,
    pdf_doc: pymupdf.Document,
    target_article: int,
    ocr_cache: Dict[str, Any],
) -> List[Dict[str, Any]]:
    """
    Tìm kiếm nhị phân (Binary Search) trang chứa `Điều {target_article}` trên PDF scan.
    Nếu Điều trải sang trang tiếp theo, tự động trả về vùng highlight trên CẢ hai trang!
    Trả về list các {page_number, y0, y1, heading, excerpt}.
    """
    total_pages = len(pdf_doc)
    if total_pages == 0:
        return []

    # 1. Kiểm tra nhanh trong OCR cache xem đã biết trang nào chứa target_article chưa
    found_idx: Optional[int] = None
    for p_str, pdata in ocr_cache.items():
        if any(ah["num"] == target_article for ah in pdata.get("article_heads", [])):
            found_idx = int(p_str) - 1
            break

    # 2. Binary Search nếu chưa có trong cache
    if found_idx is None:
        lo, hi = 0, total_pages - 1
        candidate_idx = 0
        steps = 0
        while lo <= hi and steps < 10:
            steps += 1
            mid = (lo + hi) // 2
            pdata = _ocr_single_page(doc_id, pdf_doc, mid, ocr_cache)
            nums = [ah["num"] for ah in pdata.get("article_heads", [])]

            if target_article in nums:
                found_idx = mid
                break

            if not nums:
                # Trang bìa hoặc trang không có tiêu đề Điều -> kiểm tra lân cận
                if mid == 0:
                    lo = 1
                else:
                    # Nếu ở nửa đầu và chưa có Điều, tiến lên; ngược lại lùi lại
                    lo = mid + 1 if mid < total_pages // 2 else lo
                    hi = mid - 1 if mid >= total_pages // 2 else hi
                continue

            min_a, max_a = min(nums), max(nums)
            if max_a < target_article:
                candidate_idx = mid
                lo = mid + 1
            elif min_a > target_article:
                hi = mid - 1
            else:
                # min_a < target_article < max_a -> nằm ngay trang này (hoặc OCR đọc thiếu số)
                found_idx = mid
                break

        if found_idx is None:
            # Kiểm tra 2 trang kề candidate_idx (trường hợp Điều nằm đầu trang kế tiếp)
            for probe in (candidate_idx, min(candidate_idx + 1, total_pages - 1), max(candidate_idx - 1, 0)):
                pdata = _ocr_single_page(doc_id, pdf_doc, probe, ocr_cache)
                if any(ah["num"] == target_article for ah in pdata.get("article_heads", [])):
                    found_idx = probe
                    break
            if found_idx is None:
                found_idx = min(candidate_idx + 1, total_pages - 1)

    # 3. Tính vùng highlight (y0..y1) trên trang found_idx và kiểm tra xem Điều có tràn sang trang sau không
    results: List[Dict[str, Any]] = []
    pdata = _ocr_single_page(doc_id, pdf_doc, found_idx, ocr_cache)
    heads = sorted(pdata.get("article_heads", []), key=lambda a: a["y0"])
    lines = pdata.get("lines", [])

    start_head = next((h for h in heads if h["num"] == target_article), None)
    if start_head:
        y0 = max(0.0, start_head["y0"] - 0.008)
        next_head = next((h for h in heads if h["y0"] > start_head["y0"] + 0.005), None)
        if next_head:
            y1 = min(1.0, next_head["y0"] - 0.006)
            spans_next = False
        else:
            y1 = 0.94
            spans_next = (found_idx + 1) < total_pages

        excerpt_lines = [
            ln["text"] for ln in lines if y0 - 0.01 <= ln["y0"] <= y1
        ]
        results.append({
            "page_number": found_idx + 1,
            "y0": round(y0, 4),
            "y1": round(y1, 4),
            "heading": start_head["text"],
            "excerpt": " ".join(excerpt_lines)[:220],
        })

        # Nếu Điều tràn sang trang tiếp theo -> OCR trang kế và highlight phần tiếp nối đến Điều kế tiếp
        if spans_next:
            next_pdata = _ocr_single_page(doc_id, pdf_doc, found_idx + 1, ocr_cache)
            next_heads = sorted(next_pdata.get("article_heads", []), key=lambda a: a["y0"])
            if not next_heads or next_heads[0]["y0"] > 0.14:
                ny1 = min(0.94, next_heads[0]["y0"] - 0.008) if next_heads else 0.90
                next_excerpt = [ln["text"] for ln in next_pdata.get("lines", []) if 0.04 <= ln["y0"] <= ny1]
                results.append({
                    "page_number": found_idx + 2,
                    "y0": 0.06,
                    "y1": round(ny1, 4),
                    "heading": f"Điều {target_article} (tiếp theo)",
                    "excerpt": " ".join(next_excerpt)[:220],
                })
    else:
        results.append({
            "page_number": found_idx + 1,
            "y0": 0.08,
            "y1": 0.90,
            "heading": f"Điều {target_article} (Trang {found_idx + 1})",
            "excerpt": " ".join(ln["text"] for ln in lines[:6])[:220],
        })

    return results


def resolve_and_cache_official_pdf(db: Session, doc: Document) -> Optional[Dict[str, Any]]:
    """
    Tìm và tải file PDF bản gốc chính thức của văn bản từ Cổng TTĐT Chính phủ (vanban.chinhphu.vn -> datafiles.chinhphu.vn).
    Cache cục bộ tại data/raw/official_pdfs/doc_{id}.pdf để không phải tải lại.
    """
    pdf_path = _pdf_cache_path(doc.id)
    meta_path = _meta_cache_path(doc.id)

    if pdf_path.exists() and meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            if pdf_path.stat().st_size > 1024:
                meta["local_path"] = str(pdf_path)
                return meta
        except Exception:
            pass

    queries = []
    if doc.so_hieu:
        queries.append(doc.so_hieu.strip())
    if doc.ten:
        queries.append(doc.ten.strip())

    src = ChinhPhuSource(rps=2.0)
    headers = {"User-Agent": settings.crawl_user_agent}

    for q in queries:
        try:
            results = src.search(q, limit=5)
            if not results:
                continue
            chosen = results[0]
            if doc.so_hieu:
                for r in results:
                    if doc.so_hieu.lower() in (r.title or "").lower() or (
                        r.so_hieu and doc.so_hieu.lower() in r.so_hieu.lower()
                    ):
                        chosen = r
                        break

            with httpx.Client(headers=headers, timeout=25.0, follow_redirects=True, verify=False) as client:
                r_page = client.get(chosen.url)
                r_page.raise_for_status()
                soup = BeautifulSoup(r_page.text, "lxml")
                pdf_links = [
                    urljoin("https://vanban.chinhphu.vn", a.get("href"))
                    for a in soup.select("a[href*='.pdf']")
                    if a.get("href")
                ]
                if not pdf_links:
                    continue

                pdf_url = pdf_links[0]
                r_pdf = client.get(pdf_url)
                r_pdf.raise_for_status()
                if not r_pdf.content.startswith(b"%PDF"):
                    continue

                pdf_path.write_bytes(r_pdf.content)
                pdf_doc = pymupdf.open(str(pdf_path))
                total_pages = len(pdf_doc)
                sample_text_len = sum(
                    len(pdf_doc[i].get_text().strip())
                    for i in range(min(total_pages, 5))
                )
                is_scanned = sample_text_len < 900
                pdf_doc.close()

                meta = {
                    "found": True,
                    "source": "vanban.chinhphu.vn",
                    "chinhphu_page_url": chosen.url,
                    "official_pdf_url": pdf_url,
                    "local_path": str(pdf_path),
                    "total_pages": total_pages,
                    "is_scanned": is_scanned,
                    "file_size": pdf_path.stat().st_size,
                }
                meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
                return meta
        except Exception as exc:
            logger.warning("Không tìm/tải được PDF gốc cho '%s' với query '%s': %s", doc.ten, q, exc)

    return None


def analyze_and_highlight_official_pdf(
    db: Session,
    doc: Document,
    articles: Optional[List[str]] = None,
    match_terms: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Định vị chính xác trang và vùng highlight trên file PDF chính gốc của Quốc hội:
    - PDF text: dùng PyMuPDF search_for chính xác.
    - PDF scan dấu đỏ: dùng Binary Search + RapidOCR định vị ĐÚNG trang (kể cả khi Điều trải qua 2 trang) và lưu cache tọa độ highlight!
    """
    meta = resolve_and_cache_official_pdf(db, doc)
    if not meta:
        return {"found": False}

    pdf_path = Path(meta["local_path"])
    pdf_doc = pymupdf.open(str(pdf_path))
    total_pages = len(pdf_doc)
    wanted_articles = [a.strip() for a in (articles or []) if a and a.strip()]
    terms = [t.strip() for t in (match_terms or []) if t and len(t.strip()) >= 3][:8]

    highlights: List[Dict[str, Any]] = []
    page_boxes: Dict[int, List[Dict[str, float]]] = {}

    if not meta.get("is_scanned"):
        for p_idx in range(total_pages):
            page = pdf_doc[p_idx]
            pno = p_idx + 1
            pw = page.rect.width or 1.0
            ph = page.rect.height or 1.0
            boxes_on_page: List[Dict[str, float]] = []

            for art in wanted_articles:
                for pattern in (f"Điều {art}.", f"Điều {art}:", f"Điều {art} "):
                    rects = page.search_for(pattern)
                    if rects:
                        for r in rects:
                            boxes_on_page.append({
                                "x": round(r.x0 / pw, 4),
                                "y": round(r.y0 / ph, 4),
                                "w": round((r.x1 - r.x0) / pw, 4),
                                "h": round((r.y1 - r.y0) / ph, 4),
                                "primary": True,
                            })
                        highlights.append({
                            "id": f"pdf_p{pno}_art_{art}",
                            "page_number": pno,
                            "article_so": art,
                            "heading": f"Điều {art} (Trang {pno} bản PDF gốc)",
                            "excerpt": page.get_text("text").strip()[:220],
                            "is_primary": True,
                        })
                        break

            for term in terms:
                for r in page.search_for(term)[:6]:
                    boxes_on_page.append({
                        "x": round(r.x0 / pw, 4),
                        "y": round(r.y0 / ph, 4),
                        "w": round((r.x1 - r.x0) / pw, 4),
                        "h": round((r.y1 - r.y0) / ph, 4),
                        "primary": False,
                    })
            if boxes_on_page:
                page_boxes[pno] = boxes_on_page
    else:
        # PDF scan dấu đỏ -> dùng Binary Search + RapidOCR (giới hạn tối đa 3 Điều trích dẫn chính để siêu nhanh)
        ocr_cache = _load_ocr_cache(doc.id)
        for art in wanted_articles[:3]:
            m = re.match(r"(\d+)", art)
            if not m:
                continue
            art_num = int(m.group(1))
            spans = _locate_article_on_scanned_pdf(doc.id, pdf_doc, art_num, ocr_cache)
            for idx, sp in enumerate(spans):
                pno = sp["page_number"]
                highlights.append({
                    "id": f"pdf_ocr_p{pno}_art_{art}_{idx}",
                    "page_number": pno,
                    "article_so": art,
                    "heading": sp["heading"],
                    "excerpt": sp["excerpt"],
                    "is_primary": True,
                    "y0": sp["y0"],
                    "y1": sp["y1"],
                })
                page_boxes.setdefault(pno, []).append({
                    "x": 0.08,
                    "y": sp["y0"],
                    "w": 0.84,
                    "h": max(0.04, sp["y1"] - sp["y0"]),
                    "primary": True,
                })

    pdf_doc.close()
    highlights.sort(key=lambda h: h["page_number"])

    return {
        "found": True,
        "source": meta["source"],
        "official_pdf_url": meta["official_pdf_url"],
        "chinhphu_page_url": meta["chinhphu_page_url"],
        "total_pages": total_pages,
        "is_scanned": meta["is_scanned"],
        "file_size": meta["file_size"],
        "highlights": highlights,
        "page_boxes": page_boxes,
    }


def render_official_pdf_highlighted_bytes(
    db: Session,
    doc: Document,
    articles: Optional[List[str]] = None,
    match_terms: Optional[List[str]] = None,
) -> Optional[Tuple[bytes, str]]:
    """Trả về file PDF chính gốc (có vẽ vùng highlight vàng thật lên các Điều được trích dẫn)."""
    meta = resolve_and_cache_official_pdf(db, doc)
    if not meta:
        return None

    pdf_path = Path(meta["local_path"])
    filename = f"{doc.so_hieu or f'doc_{doc.id}'}_QuocHoi_ChinhGoc.pdf".replace("/", "_")

    if not articles and not match_terms:
        return pdf_path.read_bytes(), filename

    analysis = analyze_and_highlight_official_pdf(db, doc, articles=articles, match_terms=match_terms)
    page_boxes = analysis.get("page_boxes") or {}
    if not page_boxes:
        return pdf_path.read_bytes(), filename

    pdf_doc = pymupdf.open(str(pdf_path))
    for pno, boxes in page_boxes.items():
        if 1 <= pno <= len(pdf_doc):
            page = pdf_doc[pno - 1]
            pw, ph = page.rect.width, page.rect.height
            for b in boxes:
                rect = pymupdf.Rect(
                    b["x"] * pw,
                    b["y"] * ph,
                    (b["x"] + b["w"]) * pw,
                    (b["y"] + b["h"]) * ph,
                )
                shape = page.new_shape()
                shape.draw_rect(rect)
                shape.finish(
                    color=(0.95, 0.65, 0.0),
                    fill=(1.0, 0.93, 0.2),
                    fill_opacity=0.28,
                    width=1.2,
                )
                shape.commit()

    data = pdf_doc.tobytes()
    pdf_doc.close()
    return data, filename


def render_official_pdf_page_png(
    db: Session,
    doc: Document,
    page_number: int,
    articles: Optional[List[str]] = None,
    match_terms: Optional[List[str]] = None,
) -> Optional[bytes]:
    """Render 1 trang của file PDF chính gốc thành ảnh PNG sắc nét, vẽ highlight vàng bán trong suốt trực tiếp lên đúng Điều luật (hỗ trợ cả PDF text lẫn PDF scan dấu đỏ!)."""
    meta = resolve_and_cache_official_pdf(db, doc)
    if not meta:
        return None

    pdf_doc = pymupdf.open(meta["local_path"])
    if page_number < 1 or page_number > len(pdf_doc):
        pdf_doc.close()
        return None

    page = pdf_doc[page_number - 1]
    pw, ph = page.rect.width, page.rect.height

    if not meta.get("is_scanned"):
        for art in (articles or []):
            if not art:
                continue
            for pattern in (f"Điều {art}.", f"Điều {art}:", f"Điều {art} "):
                for r in page.search_for(pattern):
                    annot = page.add_highlight_annot(r)
                    annot.set_colors(stroke=(1, 0.82, 0.05))
                    annot.update()
        for term in (match_terms or [])[:6]:
            if len(term) >= 3:
                for r in page.search_for(term)[:5]:
                    annot = page.add_highlight_annot(r)
                    annot.set_colors(stroke=(1, 0.95, 0.35))
                    annot.update()
    elif articles:
        # Dùng OCR cache để vẽ vùng highlight vàng bán trong suốt trực tiếp lên đúng Điều trên trang scan
        ocr_cache = _load_ocr_cache(doc.id)
        for art in articles[:3]:
            m = re.match(r"(\d+)", art.strip())
            if not m:
                continue
            spans = _locate_article_on_scanned_pdf(doc.id, pdf_doc, int(m.group(1)), ocr_cache)
            for sp in spans:
                if sp["page_number"] == page_number:
                    rect = pymupdf.Rect(
                        0.08 * pw,
                        sp["y0"] * ph,
                        0.92 * pw,
                        sp["y1"] * ph,
                    )
                    shape = page.new_shape()
                    shape.draw_rect(rect)
                    shape.finish(
                        color=(0.92, 0.58, 0.0),
                        fill=(1.0, 0.92, 0.18),
                        fill_opacity=0.28,
                        width=1.5,
                    )
                    shape.commit()

    pix = page.get_pixmap(dpi=150)
    png_bytes = pix.tobytes("png")
    pdf_doc.close()
    return png_bytes
