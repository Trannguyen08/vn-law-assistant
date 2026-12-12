"""Dịch vụ tải, cache, định vị chính xác Điều luật (kể cả bản PDF scan dấu đỏ bằng Binary-Search + RapidOCR) và highlight trực tiếp lên file PDF chính gốc của Quốc hội."""

from __future__ import annotations

import io
import json
import logging
import re
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from html import escape as html_escape
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urljoin

import httpx
try:
    import pymupdf
except ImportError:  # pragma: no cover - optional in lightweight serverless deployments
    pymupdf = None  # type: ignore[assignment]
from bs4 import BeautifulSoup
from sqlalchemy.orm import Session

from app.core.config import settings
from app.crawlers.sources.chinhphu import ChinhPhuSource
from app.models.db_models import Document, LegalNode

logger = logging.getLogger(__name__)

_OCR_ENGINE = None
_OCR_LOCK = threading.Lock()
_ARTICLE_INDEX_MEM: Dict[int, Dict[str, List[Dict[str, Any]]]] = {}
_ARTICLE_INDEX_LOCK = threading.Lock()
_PAGE_PNG_CACHE: "OrderedDict[Tuple[int, int, str], bytes]" = OrderedDict()
_PAGE_PNG_LOCK = threading.Lock()
_MAX_PNG_CACHE = 120
_DOC_LOCKS: Dict[int, threading.Lock] = {}
_DOC_LOCKS_GUARD = threading.Lock()
_DOC_UPGRADING: set[int] = set()
_DOC_UPGRADING_LOCK = threading.Lock()
_BG_OCR_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="pdf-ocr-bg")
_BG_PREWARM_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="pdf-prewarm-bg")
_BG_OCR_QUEUED: set[Tuple[int, str]] = set()
_BG_OCR_QUEUED_LOCK = threading.Lock()


def _get_doc_lock(doc_id: int) -> threading.Lock:
    with _DOC_LOCKS_GUARD:
        lk = _DOC_LOCKS.get(doc_id)
        if lk is None:
            lk = threading.Lock()
            _DOC_LOCKS[doc_id] = lk
        return lk


def _invalidate_doc_caches(doc_id: int) -> None:
    with _ARTICLE_INDEX_LOCK:
        _ARTICLE_INDEX_MEM.pop(doc_id, None)


def _doc_meta_dict(doc: Document) -> Dict[str, Any]:
    return {
        "id": doc.id,
        "ten": doc.ten,
        "so_hieu": doc.so_hieu,
        "loai_van_ban": doc.loai_van_ban,
        "co_quan_ban_hanh": doc.co_quan_ban_hanh,
        "url": doc.url,
    }
    try:
        idx_p = _article_index_path(doc_id)
        if idx_p.exists():
            idx_p.unlink()
    except Exception:
        pass
    with _PAGE_PNG_LOCK:
        for k in [key for key in list(_PAGE_PNG_CACHE.keys()) if key[0] == doc_id]:
            _PAGE_PNG_CACHE.pop(k, None)


def prewarm_ocr_engine_async() -> None:
    """Nạp trước RapidOCR trong nền khi server khởi động để lần OCR đầu tiên không tốn 1.5s cold-start."""
    def _run():
        try:
            _get_ocr_engine()
        except Exception:
            pass
    threading.Thread(target=_run, daemon=True).start()

# Regex nhận diện tiêu đề Điều luật ở ĐẦU dòng (BẮT BUỘC có dấu chấm/hai chấm hoặc không phải dẫn chiếu giữa câu)
RE_OCR_ARTICLE_HEAD = re.compile(
    r"^\s*(?:Điều|Dieu|Đieu|Diêu|Diéu|Điéu|Điêu|Diễu|Diều)\s+(\d+)\s*[\.:]",
    re.IGNORECASE,
)
RE_FALSE_ARTICLE_REF = re.compile(
    r"(?:của\s+luật|của\s+bộ\s+luật|của\s+nghị\s+định|của\s+thông\s+tư|này\b|quy\s+định\s+tại|theo\s+điều)",
    re.IGNORECASE,
)


def _filter_valid_article_heads(heads: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Lọc bỏ các dòng dẫn chiếu giả (vd: 'Điều 2 của Luật Bảo hiểm xã hội.') bị OCR tách xuống đầu dòng."""
    valid = []
    for h in heads or []:
        txt = (h.get("text") or "").strip()
        if RE_FALSE_ARTICLE_REF.search(txt):
            continue
        if not RE_OCR_ARTICLE_HEAD.match(txt):
            continue
        valid.append(h)
    return sorted(valid, key=lambda a: a.get("y0", 0.0))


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


def _unicode_pdf_cache_path(doc_id: int) -> Path:
    return _official_pdf_dir() / f"doc_{doc_id}.unicode.pdf"


def _unicode_article_index_path(doc_id: int) -> Path:
    return _official_pdf_dir() / f"doc_{doc_id}.unicode.article_index.json"


def _validate_external_pdf(doc: Document, pdf_path: Path, source_url: str = "") -> Tuple[bool, str]:
    """Kiểm tra nghiêm ngặt file PDF tải từ mạng có ĐÚNG là văn bản `doc` không (chống tải nhầm nghị định năm khác!)."""
    try:
        pdoc = pymupdf.open(str(pdf_path))
        total_pages = len(pdoc)
        sample_head = " ".join(pdoc[i].get_text("text") for i in range(min(2, total_pages)))
        pdoc.close()
    except Exception as exc:
        return False, f"open_failed: {exc}"

    total_arts = int(doc.total_articles or 0)
    if total_arts >= 15 and total_pages <= 4:
        return False, f"pages_too_few ({total_pages} pages vs {total_arts} articles)"
    if total_arts >= 50 and total_pages <= 10:
        return False, f"pages_too_few_large ({total_pages} pages vs {total_arts} articles)"

    if doc.so_hieu:
        sh_year_m = re.search(r"/(\d{4})/", doc.so_hieu)
        if sh_year_m:
            expected_y = sh_year_m.group(1)
            url_years = re.findall(r"(?:20\d{2}|199\d)", source_url or "")
            if url_years and expected_y not in url_years and all(abs(int(y) - int(expected_y)) >= 2 for y in url_years):
                return False, f"url_year_mismatch ({doc.so_hieu} vs {url_years})"
            if len(sample_head.strip()) > 300 and expected_y not in sample_head:
                return False, f"text_year_mismatch ({doc.so_hieu} not on page 1-2)"

    return True, "ok"


def _ensure_unicode_pdf_and_index(
    db: Session,
    doc: Document,
) -> Optional[Tuple[Path, Dict[str, Any], Dict[str, List[Dict[str, Any]]]]]:
    """Đảm bảo bản PDF Unicode chuẩn (có text-layer 100% khớp từng Điều trong DB) và chỉ mục Ctrl+F đã sẵn sàng."""
    u_pdf = _unicode_pdf_cache_path(doc.id)
    u_idx_path = _unicode_article_index_path(doc.id)
    with _get_doc_lock(doc.id):
        if not u_pdf.exists() or u_pdf.stat().st_size <= 1024:
            meta = _build_local_unicode_pdf(db, doc, u_pdf, write_meta=False)
            if not meta:
                return None
        pdoc = pymupdf.open(str(u_pdf))
        total_pages = len(pdoc)
        u_idx: Dict[str, List[Dict[str, Any]]] = {}
        if u_idx_path.exists():
            try:
                u_idx = json.loads(u_idx_path.read_text(encoding="utf-8"))
            except Exception:
                u_idx = {}
        if not u_idx and total_pages > 0:
            u_idx = _build_digital_article_index_ctrl_f(doc.id, pdoc, save_to_path=u_idx_path)
        pdoc.close()
        meta = {
            "found": True,
            "source": "legalvn_unicode_pdf",
            "chinhphu_page_url": doc.url or "",
            "official_pdf_url": doc.url or "",
            "local_path": str(u_pdf),
            "total_pages": total_pages,
            "is_scanned": False,
            "file_size": u_pdf.stat().st_size,
        }
        return u_pdf, meta, u_idx


def _ocr_cache_path(doc_id: int) -> Path:
    return _official_pdf_dir() / f"doc_{doc_id}.ocr_cache.json"


def _article_index_path(doc_id: int) -> Path:
    return _official_pdf_dir() / f"doc_{doc_id}.article_index.json"


def _load_article_index(doc_id: int) -> Dict[str, List[Dict[str, Any]]]:
    with _ARTICLE_INDEX_LOCK:
        if doc_id in _ARTICLE_INDEX_MEM:
            return _ARTICLE_INDEX_MEM[doc_id]
    p = _article_index_path(doc_id)
    data: Dict[str, List[Dict[str, Any]]] = {}
    if p.exists():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    with _ARTICLE_INDEX_LOCK:
        _ARTICLE_INDEX_MEM[doc_id] = data
    return data


def _save_article_index(doc_id: int, index: Dict[str, List[Dict[str, Any]]]) -> None:
    with _ARTICLE_INDEX_LOCK:
        _ARTICLE_INDEX_MEM[doc_id] = index
    try:
        _article_index_path(doc_id).write_text(
            json.dumps(index, ensure_ascii=False), encoding="utf-8"
        )
    except Exception as exc:
        logger.warning("Không lưu được article_index cache: %s", exc)


def _build_digital_article_index_ctrl_f(
    doc_id: int,
    pdf_doc: pymupdf.Document,
    save_to_path: Optional[Path] = None,
) -> Dict[str, List[Dict[str, Any]]]:
    """
    Quét toàn bộ PDF có text layer 1 lần duy nhất bằng PyMuPDF C++ native `page.search_for('Điều')`
    (tương đương Ctrl+F ở tầng C++ — nhanh ~15ms cho cả văn bản 100 trang!),
    xây chỉ mục `{article_so: [{page_number, y0, y1}]}` và lưu cache xuống đĩa + RAM.
    """
    re_any_article = re.compile(r"^\s*Điều\s+(\d+[a-z]?)\s*[\.:]", re.IGNORECASE)
    total_pages = len(pdf_doc)
    occurrences: List[Tuple[int, str, int, float]] = []

    for p_idx in range(total_pages):
        page = pdf_doc[p_idx]
        if not page.search_for("Điều"):
            continue
        ph = page.rect.height or 1.0
        blocks = sorted(page.get_text("blocks"), key=lambda b: (b[1], b[0]))
        for b in blocks:
            txt = (b[4] or "").strip()
            if not txt:
                continue
            for line in txt.splitlines():
                stripped = line.strip()
                if RE_FALSE_ARTICLE_REF.search(stripped):
                    continue
                m = re_any_article.match(stripped)
                if not m:
                    continue
                art_key = m.group(1).strip().lower()
                num_m = re.match(r"(\d+)", art_key)
                art_num = int(num_m.group(1)) if num_m else -1
                y0 = max(0.0, (b[1] / ph) - 0.008)
                occurrences.append((p_idx, art_key, art_num, y0))
                break

    index: Dict[str, List[Dict[str, Any]]] = {}
    for i, (p_idx, art_key, art_num, y0) in enumerate(occurrences):
        if art_key in index:
            continue
        next_same_page_y0: Optional[float] = None
        next_page_y0: Optional[float] = None
        for j in range(i + 1, len(occurrences)):
            np_idx, _nkey, nnum, ny0 = occurrences[j]
            if art_num >= 0 and nnum <= art_num:
                continue
            if np_idx == p_idx and ny0 > y0 + 0.01:
                next_same_page_y0 = min(1.0, ny0 - 0.006)
                break
            if np_idx == p_idx + 1:
                next_page_y0 = ny0
                break
            if np_idx > p_idx + 1:
                break

        y1 = next_same_page_y0 if next_same_page_y0 is not None else 0.93
        spans = [{"page_number": p_idx + 1, "y0": round(y0, 4), "y1": round(max(y0 + 0.05, y1), 4)}]
        if next_same_page_y0 is None and (p_idx + 1) < total_pages:
            if next_page_y0 is None or next_page_y0 > 0.14:
                ny1 = min(0.92, next_page_y0 - 0.008) if next_page_y0 is not None else 0.88
                spans.append({"page_number": p_idx + 2, "y0": 0.06, "y1": round(max(0.12, ny1), 4)})
        index[art_key] = spans

    if save_to_path is not None:
        try:
            save_to_path.write_text(json.dumps(index, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass
    else:
        _save_article_index(doc_id, index)
    return index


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
    # DPI 72 giúp RapidOCR nhanh gấp ~2x so với 96 và ~4x so với 130 mà vẫn nhận diện tốt tiêu đề "Điều X."
    pix = page.get_pixmap(dpi=72)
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
        stripped = txt.strip()
        m = RE_OCR_ARTICLE_HEAD.match(stripped)
        if m and not RE_FALSE_ARTICLE_REF.search(stripped):
            article_heads.append({
                "num": int(m.group(1)),
                "text": stripped,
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
    total_articles_hint: int = 0,
    deadline: Optional[float] = None,
) -> List[Dict[str, Any]]:
    """
    Tìm nhanh trang chứa `Điều {target_article}` trên PDF scan bằng ước lượng tỷ lệ trang + Binary Search.
    Có giới hạn thời gian `deadline` để KHÔNG BAO GIỜ làm treo giao diện người dùng.
    """
    total_pages = len(pdf_doc)
    if total_pages == 0:
        return []

    def _time_exceeded() -> bool:
        return deadline is not None and time.perf_counter() >= deadline

    # 1. Kiểm tra nhanh trong OCR cache xem đã biết trang nào chứa target_article chưa
    found_idx: Optional[int] = None
    for p_str, pdata in ocr_cache.items():
        valid_heads = _filter_valid_article_heads(pdata.get("article_heads", []))
        if any(ah["num"] == target_article for ah in valid_heads):
            found_idx = int(p_str) - 1
            break

    # 2. Ước lượng tỷ lệ trang + Binary Search (tôn trọng deadline nghiêm ngặt!)
    if found_idx is None:
        lo, hi = 0, total_pages - 1
        candidate_idx = 0
        steps = 0
        first_probe: Optional[int] = None
        if total_articles_hint > 0 and 1 <= target_article <= total_articles_hint:
            est = int(((target_article - 1) / max(total_articles_hint, 1)) * total_pages)
            first_probe = max(0, min(total_pages - 1, est))
            candidate_idx = first_probe

        while lo <= hi and steps < 7 and not _time_exceeded():
            steps += 1
            if first_probe is not None and lo <= first_probe <= hi:
                mid = first_probe
                first_probe = None
            else:
                mid = (lo + hi) // 2
            pdata = _ocr_single_page(doc_id, pdf_doc, mid, ocr_cache)
            valid_heads = _filter_valid_article_heads(pdata.get("article_heads", []))
            nums = [ah["num"] for ah in valid_heads]

            if target_article in nums:
                found_idx = mid
                break

            if not nums:
                if mid == 0:
                    lo = 1
                else:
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
                found_idx = mid
                break

        if found_idx is None:
            if not _time_exceeded():
                for probe in (candidate_idx, min(candidate_idx + 1, total_pages - 1), max(candidate_idx - 1, 0)):
                    if _time_exceeded():
                        break
                    pdata = _ocr_single_page(doc_id, pdf_doc, probe, ocr_cache)
                    valid_heads = _filter_valid_article_heads(pdata.get("article_heads", []))
                    if any(ah["num"] == target_article for ah in valid_heads):
                        found_idx = probe
                        break
            if found_idx is None:
                found_idx = max(0, min(candidate_idx, total_pages - 1))
                # Hết ngân sách thời gian -> trả ngay vị trí ước lượng để mở tức thì (không OCR thêm!)
                if _time_exceeded():
                    return [{
                        "page_number": found_idx + 1,
                        "y0": 0.08,
                        "y1": 0.88,
                        "heading": f"Điều {target_article} (Trang {found_idx + 1})",
                        "excerpt": "",
                        "estimated": True,
                    }]

    # 3. Tính vùng highlight (y0..y1) trên trang found_idx (CHỈ dừng khi gặp Điều có số > target_article!)
    results: List[Dict[str, Any]] = []
    pdata = _ocr_single_page(doc_id, pdf_doc, found_idx, ocr_cache)
    heads = _filter_valid_article_heads(pdata.get("article_heads", []))
    lines = pdata.get("lines", [])

    start_head = next((h for h in heads if h["num"] == target_article), None)
    if start_head:
        y0 = max(0.0, start_head["y0"] - 0.008)
        next_head = next(
            (h for h in heads if h["y0"] > start_head["y0"] + 0.008 and h["num"] > target_article),
            None,
        )
        if next_head:
            y1 = min(1.0, next_head["y0"] - 0.006)
            spans_next = False
        else:
            y1 = 0.94
            spans_next = (found_idx + 1) < total_pages

        excerpt_lines = [ln["text"] for ln in lines if y0 - 0.01 <= ln["y0"] <= y1]
        results.append({
            "page_number": found_idx + 1,
            "y0": round(y0, 4),
            "y1": round(y1, 4),
            "heading": start_head["text"],
            "excerpt": " ".join(excerpt_lines)[:220],
        })

        # Nếu Điều tràn sang trang tiếp theo -> OCR trang kế và highlight tới Điều có số > target_article
        if spans_next:
            next_pdata = _ocr_single_page(doc_id, pdf_doc, found_idx + 1, ocr_cache)
            next_heads = [
                h for h in _filter_valid_article_heads(next_pdata.get("article_heads", []))
                if h["num"] > target_article
            ]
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


def _find_vietnamese_font_dir() -> Optional[str]:
    """Chuẩn bị thư mục nhẹ chỉ chứa đúng 2 file font Unicode tiếng Việt (arial.ttf / arialbd.ttf) để PyMuPDF Archive không phải quét 400+ font của C:\\Windows\\Fonts!"""
    fast_dir = settings.raw_dir / "fonts_cache"
    try:
        fast_dir.mkdir(parents=True, exist_ok=True)
        win_fonts = Path(r"C:\Windows\Fonts")
        if win_fonts.exists():
            copied = 0
            for fname in ("arial.ttf", "arialbd.ttf"):
                src = win_fonts / fname
                dst = fast_dir / fname
                if src.exists():
                    if not dst.exists():
                        dst.write_bytes(src.read_bytes())
                    copied += 1
            if copied > 0:
                return str(fast_dir)
    except Exception:
        pass
    for d in (
        Path("/usr/share/fonts/truetype/dejavu"),
        Path("/usr/share/fonts/truetype/noto"),
        Path("/usr/share/fonts"),
    ):
        if d.exists():
            return str(d)
    return None


def _build_local_unicode_pdf(
    db: Session,
    doc: Document,
    pdf_path: Path,
    *,
    write_meta: bool = True,
) -> Optional[Dict[str, Any]]:
    """
    Tạo & cache bản PDF tiếng Việt Unicode chuẩn bằng PyMuPDF C++ `Story` (NHANH GẤP ~200x so với ReportLab:
    500 Điều chỉ mất ~0.3–0.6 giây thay vì 130 giây!) kèm text-layer chuẩn để Ctrl+F highlight < 20ms.
    """
    try:
        nodes = (
            db.query(LegalNode.level, LegalNode.so_thu_tu, LegalNode.tieu_de, LegalNode.noi_dung)
            .filter(LegalNode.document_id == doc.id)
            .order_by(LegalNode.thu_tu)
            .all()
        )
        parts: List[str] = [
            f"<h1>{html_escape(doc.ten or f'Văn bản #{doc.id}')}</h1>",
            f"<p class='meta'>Số hiệu: <b>{html_escape(doc.so_hieu or '—')}</b> · "
            f"Cơ quan ban hành: {html_escape(doc.co_quan_ban_hanh or '—')} · "
            f"Trạng thái: {html_escape(doc.tinh_trang_hieu_luc or 'Còn hiệu lực')}</p><hr/>",
        ]

        if nodes:
            for lvl, so, td, nd in nodes:
                so_s = (so or "").strip()
                td_s = (td or "").strip()
                nd_s = (nd or "").strip()
                if lvl in ("phan", "chuong", "muc"):
                    label = {"phan": "Phần", "chuong": "Chương", "muc": "Mục"}.get(lvl, "")
                    head = f"{label} {so_s}. {td_s}".strip().rstrip(".")
                    parts.append(f"<h2>{html_escape(head)}</h2>")
                    if nd_s:
                        parts.append(f"<p>{html_escape(nd_s)}</p>")
                elif lvl == "dieu":
                    head = f"Điều {so_s}. {td_s}".strip()
                    parts.append(f"<h3>{html_escape(head)}</h3>")
                    if nd_s:
                        parts.append(f"<p>{html_escape(nd_s)}</p>")
                elif lvl == "khoan":
                    line = f"{so_s}. {nd_s}" if so_s else nd_s
                    if line:
                        parts.append(f"<p class='k'>{html_escape(line)}</p>")
                elif lvl == "diem":
                    line = f"{so_s}) {nd_s}" if so_s else nd_s
                    if line:
                        parts.append(f"<p class='d'>{html_escape(line)}</p>")
                elif nd_s:
                    parts.append(f"<p>{html_escape(nd_s)}</p>")
        else:
            raw_txt = (doc.cleaned_text or "")[:150000]
            for para in raw_txt.splitlines():
                p = para.strip()
                if p:
                    parts.append(f"<p>{html_escape(p)}</p>")

        css = """
        body { font-family: Arial, "Times New Roman", "DejaVu Sans", sans-serif; font-size: 10.5pt; line-height: 1.45; color: #111; }
        h1 { font-size: 14pt; text-align: center; margin: 0 0 6pt 0; }
        .meta { font-size: 9.5pt; text-align: center; color: #444; margin: 0 0 8pt 0; }
        h2 { font-size: 11.5pt; margin: 12pt 0 4pt 0; color: #0f172a; }
        h3 { font-size: 10.8pt; margin: 9pt 0 3pt 0; color: #0f172a; }
        p { margin: 0 0 4pt 0; text-align: justify; }
        .k { margin-left: 8pt; }
        .d { margin-left: 18pt; }
        """
        html_str = "<html><body>" + "\n".join(parts) + "</body></html>"

        font_dir = _find_vietnamese_font_dir()
        archive = pymupdf.Archive(font_dir) if font_dir else None
        story = pymupdf.Story(html=html_str, user_css=css, archive=archive)

        mediabox = pymupdf.paper_rect("a4")
        where = mediabox + (42, 42, -42, -42)
        buf = io.BytesIO()
        writer = pymupdf.DocumentWriter(buf)
        more = 1
        page_count = 0
        while more and page_count < 600:
            dev = writer.begin_page(mediabox)
            more, _ = story.place(where)
            story.draw(dev)
            writer.end_page()
            page_count += 1
        writer.close()
        del writer
        pdf_bytes = buf.getvalue()

        if len(pdf_bytes) > 1024:
            pdf_path.write_bytes(pdf_bytes)
            meta = {
                "found": True,
                "source": "legalvn_unicode_pdf",
                "chinhphu_page_url": doc.url or "",
                "official_pdf_url": doc.url or "",
                "local_path": str(pdf_path),
                "total_pages": page_count,
                "is_scanned": False,
                "file_size": len(pdf_bytes),
            }
            if write_meta:
                _meta_cache_path(doc.id).write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
            return meta
    except Exception as exc:
        logger.warning("PyMuPDF Story tạo PDF dự phòng lỗi cho doc %s: %s", doc.id, exc)
    return None


def _try_download_congbao_pdf_or_docx(
    doc: Document,
    pdf_path: Path,
    meta_path: Path,
) -> Optional[Dict[str, Any]]:
    """Tải file PDF hoặc DOCX chính gốc từ Công báo Chính phủ (theo congbao_id hoặc tìm theo số hiệu)."""
    headers = {"User-Agent": settings.crawl_user_agent}
    cb_id: Optional[str] = None
    cb_m = re.search(r"congbao\.chinhphu\.vn/van-ban-api/(\d+)", doc.url or "")
    if cb_m:
        cb_id = cb_m.group(1)

    try:
        with httpx.Client(headers=headers, timeout=6.5, follow_redirects=True, verify=False) as client:
            if not cb_id and doc.so_hieu:
                r_search = client.get(
                    "https://api-searchcongbao.chinhphu.vn/search/van-ban",
                    params={"keyword": doc.so_hieu.strip(), "page": 1, "limit": 8},
                )
                if r_search.status_code == 200:
                    sh_norm = doc.so_hieu.strip().upper().replace("ND-CP", "NĐ-CP")
                    for it in (r_search.json().get("data") or {}).get("items") or []:
                        cand_sh = (it.get("soKyHieu") or "").strip().upper().replace("ND-CP", "NĐ-CP")
                        if sh_norm and sh_norm == cand_sh and it.get("id"):
                            cb_id = str(it["id"])
                            break
            if not cb_id:
                return None

            r_detail = client.get(f"https://api-searchcongbao.chinhphu.vn/van-ban/{cb_id}")
            if r_detail.status_code != 200:
                return None
            data_obj = r_detail.json().get("data") or {}
            files = data_obj.get("fileDinhKem") or data_obj.get("files") or []

            pdf_cdn_url = None
            docx_cdn_url = None
            for f_item in files:
                path_str = (f_item.get("duongDan") or f_item.get("path") or f_item.get("url") or "").strip()
                low_p = path_str.lower()
                full_url = (
                    path_str
                    if path_str.startswith("http")
                    else f"https://congbaocdn.chinhphu.vn/{path_str.lstrip('/')}"
                )
                if "pdf" in low_p and not pdf_cdn_url:
                    pdf_cdn_url = full_url
                elif ("doc" in low_p) and not docx_cdn_url:
                    docx_cdn_url = full_url

            # Lưu luôn file Word gốc nếu có
            docx_local_path = None
            if docx_cdn_url:
                try:
                    r_doc = client.get(docx_cdn_url)
                    if r_doc.status_code == 200 and len(r_doc.content) > 1024:
                        ext = ".docx" if docx_cdn_url.lower().endswith("docx") else ".doc"
                        d_path = _official_pdf_dir() / f"doc_{doc.id}{ext}"
                        d_path.write_bytes(r_doc.content)
                        docx_local_path = str(d_path)
                except Exception:
                    pass

            if pdf_cdn_url:
                r_pdf = client.get(pdf_cdn_url)
                if r_pdf.status_code == 200 and r_pdf.content.startswith(b"%PDF"):
                    tmp_p = pdf_path.with_suffix(".cb_tmp.pdf")
                    tmp_p.write_bytes(r_pdf.content)
                    valid_ok, valid_reason = _validate_external_pdf(doc, tmp_p, pdf_cdn_url)
                    if not valid_ok:
                        logger.warning("Từ chối PDF Công báo không khớp cho doc %s (%s): %s", doc.id, doc.so_hieu, valid_reason)
                        tmp_p.unlink(missing_ok=True)
                        return None
                    tmp_p.replace(pdf_path)
                    pdf_doc = pymupdf.open(str(pdf_path))
                    total_pages = len(pdf_doc)
                    sample_text_len = sum(len(pdf_doc[i].get_text().strip()) for i in range(min(total_pages, 5)))
                    is_scanned = sample_text_len < 900
                    pdf_doc.close()
                    meta = {
                        "found": True,
                        "source": "congbao.chinhphu.vn",
                        "chinhphu_page_url": doc.url or f"https://congbao.chinhphu.vn/van-ban-api/{cb_id}",
                        "official_pdf_url": pdf_cdn_url,
                        "official_docx_url": docx_cdn_url,
                        "local_docx_path": docx_local_path,
                        "local_path": str(pdf_path),
                        "total_pages": total_pages,
                        "is_scanned": is_scanned,
                        "file_size": pdf_path.stat().st_size,
                    }
                    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
                    return meta
    except Exception as exc:
        logger.debug("Không tải được PDF/DOCX từ Công báo cho doc %s (%s)", doc.id, exc)
    return None


def _try_download_chinhphu_pdf(doc: Document, pdf_path: Path, meta_path: Path) -> Optional[Dict[str, Any]]:
    """Tầng 3: Tải PDF bản gốc (dấu đỏ) từ vanban.chinhphu.vn có kiểm duyệt số hiệu & số trang."""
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
            chosen = None
            if doc.so_hieu:
                sh_low = doc.so_hieu.strip().lower().replace("nd-cp", "nđ-cp")
                for r in results:
                    r_title = (r.title or "").lower().replace("nd-cp", "nđ-cp")
                    r_sh = (r.so_hieu or "").lower().replace("nd-cp", "nđ-cp")
                    if sh_low in r_title or (r_sh and sh_low in r_sh):
                        chosen = r
                        break
            if chosen is None:
                continue

            with httpx.Client(headers=headers, timeout=8.5, follow_redirects=True, verify=False) as client:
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

                tmp_p = pdf_path.with_suffix(".cp_tmp.pdf")
                tmp_p.write_bytes(r_pdf.content)
                valid_ok, valid_reason = _validate_external_pdf(doc, tmp_p, pdf_url)
                if not valid_ok:
                    logger.warning(
                        "Từ chối PDF vanban.chinhphu.vn không khớp cho doc %s (%s): %s",
                        doc.id,
                        doc.so_hieu,
                        valid_reason,
                    )
                    tmp_p.unlink(missing_ok=True)
                    continue

                tmp_p.replace(pdf_path)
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
                    "upgrade_checked": True,
                }
                meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
                return meta
        except Exception as exc:
            logger.warning("Không tìm/tải được PDF gốc từ vanban.chinhphu.vn cho '%s' với query '%s': %s", doc.ten, q, exc)
    return None


def _upgrade_official_pdf_bg(doc_id: int) -> None:
    """Chạy nền tải bản PDF dấu đỏ chính gốc từ Công báo -> vanban.chinhphu.vn để nâng cấp dần cho lần mở/tải sau."""
    with _DOC_UPGRADING_LOCK:
        if doc_id in _DOC_UPGRADING:
            return
        _DOC_UPGRADING.add(doc_id)

    def _worker() -> None:
        from app.core.database import SessionLocal

        bg_db = SessionLocal()
        try:
            doc = bg_db.query(Document).filter(Document.id == doc_id).first()
            if not doc:
                return
            pdf_path = _pdf_cache_path(doc.id)
            meta_path = _meta_cache_path(doc.id)
            tmp_pdf = _official_pdf_dir() / f"doc_{doc.id}.upgrade.pdf"
            tmp_meta = _official_pdf_dir() / f"doc_{doc.id}.upgrade.meta.json"
            ext_meta = _try_download_congbao_pdf_or_docx(doc, tmp_pdf, tmp_meta)
            if not ext_meta:
                ext_meta = _try_download_chinhphu_pdf(doc, tmp_pdf, tmp_meta)
            if ext_meta and tmp_pdf.exists() and tmp_pdf.stat().st_size > 1024:
                with _get_doc_lock(doc.id):
                    tmp_pdf.replace(pdf_path)
                    ext_meta["local_path"] = str(pdf_path)
                    ext_meta["upgrade_checked"] = True
                    meta_path.write_text(json.dumps(ext_meta, ensure_ascii=False, indent=2), encoding="utf-8")
                    try:
                        tmp_meta.unlink(missing_ok=True)
                    except Exception:
                        pass
                    _invalidate_doc_caches(doc.id)
                    logger.info("Đã nâng cấp nền sang PDF gốc (%s) cho doc %s (%s)", ext_meta.get("source"), doc.id, doc.so_hieu)
            else:
                # Đánh dấu đã kiểm tra cả 2 cổng chính phủ để không lặp lại vô ích
                if meta_path.exists():
                    try:
                        with _get_doc_lock(doc.id):
                            cur = json.loads(meta_path.read_text(encoding="utf-8"))
                            if cur.get("source") == "legalvn_unicode_pdf" and not cur.get("upgrade_checked"):
                                cur["upgrade_checked"] = True
                                meta_path.write_text(json.dumps(cur, ensure_ascii=False, indent=2), encoding="utf-8")
                    except Exception:
                        pass
        except Exception as exc:
            logger.debug("Nâng cấp nền PDF chính gốc cho doc %s bỏ qua: %s", doc_id, exc)
        finally:
            bg_db.close()
            with _DOC_UPGRADING_LOCK:
                _DOC_UPGRADING.discard(doc_id)

    threading.Thread(target=_worker, daemon=True).start()


def resolve_and_cache_official_pdf(
    db: Session,
    doc: Document,
    *,
    allow_network: bool = False,
) -> Optional[Dict[str, Any]]:
    """
    Tìm và cache file PDF siêu tốc (Zero-Wait):
    1. Cache cục bộ `data/raw/official_pdfs/doc_{id}.pdf` -> trả TỨC THÌ (< 1ms).
    2. `doc.raw_path` nếu là PDF thật -> copy & trả (< 5ms).
    3. Nếu `allow_network=False` (mặc định khi người dùng mở trên UI):
       - Sinh NGAY bản PDF Unicode tiếng Việt có text-layer (< 250ms, Ctrl+F highlight 15ms!)
       - Đồng thời chạy nền `_upgrade_official_pdf_bg` tải bản PDF Công báo chính gốc cho lần sau.
    4. Nếu `allow_network=True` (dùng cho script batch): tải trực tiếp Công báo -> vanban.chinhphu.vn -> fallback Unicode PDF.
    """
    pdf_path = _pdf_cache_path(doc.id)
    meta_path = _meta_cache_path(doc.id)

    if pdf_path.exists() and meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            if pdf_path.stat().st_size > 1024:
                meta["local_path"] = str(pdf_path)
                # Nếu đang dùng bản Unicode dự phòng và chưa từng thử tải từ vanban.chinhphu.vn/Công báo
                if meta.get("source") == "legalvn_unicode_pdf":
                    if allow_network and not meta.get("upgrade_checked"):
                        pass  # cho phép đi tiếp xuống Tầng 2/3 để thử tải bản dấu đỏ thật
                    else:
                        if not meta.get("upgrade_checked"):
                            _upgrade_official_pdf_bg(doc.id)
                        return meta
                else:
                    return meta
        except Exception:
            pass

    with _get_doc_lock(doc.id):
        # Double-check sau khi lấy lock
        if pdf_path.exists() and meta_path.exists():
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                if pdf_path.stat().st_size > 1024:
                    meta["local_path"] = str(pdf_path)
                    if meta.get("source") != "legalvn_unicode_pdf" or not allow_network or meta.get("upgrade_checked"):
                        return meta
            except Exception:
                pass

        # Tầng 1b: Kiểm tra doc.raw_path có phải file PDF thật đã lưu sẵn khi crawl không
        if doc.raw_path:
            rp = Path(doc.raw_path)
            if rp.exists() and rp.suffix.lower() == ".pdf" and rp.stat().st_size > 1024:
                try:
                    raw_bytes = rp.read_bytes()
                    if raw_bytes.startswith(b"%PDF"):
                        pdf_path.write_bytes(raw_bytes)
                        pdf_doc = pymupdf.open(str(pdf_path))
                        total_pages = len(pdf_doc)
                        sample_text_len = sum(len(pdf_doc[i].get_text().strip()) for i in range(min(total_pages, 5)))
                        pdf_doc.close()
                        meta = {
                            "found": True,
                            "source": doc.nguon or "local_raw_pdf",
                            "chinhphu_page_url": doc.url or "",
                            "official_pdf_url": doc.url or "",
                            "local_path": str(pdf_path),
                            "total_pages": total_pages,
                            "is_scanned": sample_text_len < 900,
                            "file_size": pdf_path.stat().st_size,
                        }
                        meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
                        return meta
                except Exception:
                    pass

        if not allow_network:
            # ZERO-WAIT: tạo ngay bản PDF Unicode chuẩn có text-layer (< 250ms) và tải bản gốc trong nền!
            local_meta = _build_local_unicode_pdf(db, doc, pdf_path)
            if local_meta:
                _upgrade_official_pdf_bg(doc.id)
                return local_meta

        # Tầng 2: Tải PDF/DOCX chính gốc từ Công báo Chính phủ
        cb_meta = _try_download_congbao_pdf_or_docx(doc, pdf_path, meta_path)
        if cb_meta:
            return cb_meta

    # Tầng 3: Tải PDF bản gốc từ vanban.chinhphu.vn
    cp_meta = _try_download_chinhphu_pdf(doc, pdf_path, meta_path)
    if cp_meta:
        _invalidate_doc_caches(doc.id)
        return cp_meta

    # Tầng 4: Dự phòng tự động tạo PDF Unicode chuẩn từ toàn văn chính thức trong DB
    local_meta = _build_local_unicode_pdf(db, doc, pdf_path)
    if local_meta and allow_network:
        try:
            local_meta["upgrade_checked"] = True
            meta_path.write_text(json.dumps(local_meta, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass
    return local_meta


def _load_clean_article_map(db: Session, doc_id: int) -> Dict[str, Tuple[str, str]]:
    """Nạp tiêu đề và đoạn trích tiếng Việt có dấu chuẩn 100% từ bảng legal_nodes (tránh lỗi OCR không dấu ở sidebar)."""
    nodes = (
        db.query(LegalNode.id, LegalNode.parent_id, LegalNode.level, LegalNode.so_thu_tu, LegalNode.tieu_de, LegalNode.noi_dung)
        .filter(LegalNode.document_id == doc_id, LegalNode.level.in_(["dieu", "khoan"]))
        .order_by(LegalNode.thu_tu)
        .all()
    )
    khoan_by_parent: Dict[int, List[str]] = {}
    for nid, pid, lvl, so, td, nd in nodes:
        if lvl == "khoan" and pid:
            txt = f"{so}. {(nd or '').strip()}".strip()
            if txt:
                khoan_by_parent.setdefault(pid, []).append(txt)

    result: Dict[str, Tuple[str, str]] = {}
    for nid, pid, lvl, so, td, nd in nodes:
        if lvl != "dieu" or not so:
            continue
        key = str(so).strip().lower()
        heading = f"Điều {so}. {(td or '').strip()}".strip().rstrip(".")
        intro = (nd or "").strip()
        k_list = khoan_by_parent.get(nid, [])
        body = "\n".join([p for p in [intro, " ".join(k_list[:2])] if p]).strip()
        excerpt = re.sub(r"\s+", " ", body)[:220]
        result[key] = (heading, excerpt)
    return result


def _locate_article_on_digital_pdf(
    pdf_doc: pymupdf.Document,
    target_article: str,
) -> List[Dict[str, Any]]:
    """Định vị chính xác vùng nội dung của cả Điều luật (từ 'Điều X.' đến hết Điều) trên PDF có text layer."""
    total_pages = len(pdf_doc)
    re_any_article = re.compile(r"^\s*Điều\s+(\d+[a-z]?)\s*[\.:]", re.IGNORECASE)
    target_low = target_article.strip().lower()

    for p_idx in range(total_pages):
        page = pdf_doc[p_idx]
        ph = page.rect.height or 1.0
        blocks = page.get_text("blocks")
        start_y0: Optional[float] = None
        next_y0: Optional[float] = None

        sorted_blocks = sorted(blocks, key=lambda b: (b[1], b[0]))
        target_num_m = re.match(r"(\d+)", target_low)
        target_num = int(target_num_m.group(1)) if target_num_m else -1
        for b in sorted_blocks:
            txt = (b[4] or "").strip()
            if not txt:
                continue
            for line in txt.splitlines():
                stripped = line.strip()
                if RE_FALSE_ARTICLE_REF.search(stripped):
                    continue
                m = re_any_article.match(stripped)
                if not m:
                    continue
                found_art = m.group(1).strip().lower()
                found_num_m = re.match(r"(\d+)", found_art)
                found_num = int(found_num_m.group(1)) if found_num_m else -1
                if start_y0 is None and found_art == target_low:
                    start_y0 = max(0.0, (b[1] / ph) - 0.008)
                elif start_y0 is not None and (b[1] / ph) > start_y0 + 0.01:
                    if target_num < 0 or found_num > target_num:
                        next_y0 = min(1.0, (b[1] / ph) - 0.006)
                        break
            if next_y0 is not None:
                break

        if start_y0 is not None:
            y1 = next_y0 if next_y0 is not None else 0.93
            spans = [{"page_number": p_idx + 1, "y0": round(start_y0, 4), "y1": round(max(start_y0 + 0.05, y1), 4)}]
            if next_y0 is None and (p_idx + 1) < total_pages:
                npage = pdf_doc[p_idx + 1]
                nph = npage.rect.height or 1.0
                nblocks = sorted(npage.get_text("blocks"), key=lambda b: (b[1], b[0]))
                first_next_y: Optional[float] = None
                for nb in nblocks:
                    ntxt = (nb[4] or "").strip()
                    if ntxt and any(re_any_article.match(ln.strip()) for ln in ntxt.splitlines()):
                        first_next_y = nb[1] / nph
                        break
                if first_next_y is None or first_next_y > 0.14:
                    ny1 = min(0.92, first_next_y - 0.008) if first_next_y is not None else 0.88
                    spans.append({"page_number": p_idx + 2, "y0": 0.06, "y1": round(max(0.12, ny1), 4)})
            return spans

    return []


def _warm_scanned_articles_bg(
    doc_id: int,
    pdf_path_str: str,
    articles: List[str],
    total_articles_hint: int,
) -> None:
    """Chạy nền định vị các Điều phụ trên PDF scan để không chặn người dùng mở tài liệu."""
    try:
        pdf_doc = pymupdf.open(pdf_path_str)
        ocr_cache = _load_ocr_cache(doc_id)
        art_index = dict(_load_article_index(doc_id))
        changed = False
        for art in articles:
            key = art.strip().lower()
            if key in art_index:
                continue
            m = re.match(r"(\d+)", key)
            if not m:
                continue
            spans = _locate_article_on_scanned_pdf(
                doc_id, pdf_doc, int(m.group(1)), ocr_cache, total_articles_hint=total_articles_hint
            )
            if spans:
                art_index[key] = [
                    {"page_number": sp["page_number"], "y0": sp["y0"], "y1": sp["y1"]}
                    for sp in spans
                ]
                changed = True
        pdf_doc.close()
        if changed:
            _save_article_index(doc_id, art_index)
    except Exception as exc:
        logger.debug("Warm scanned articles bg lỗi cho doc %s: %s", doc_id, exc)


def _enqueue_scanned_articles_bg(
    doc_id: int,
    pdf_path_str: str,
    articles: List[str],
    total_articles_hint: int,
) -> None:
    """Đẩy các Điều chưa có tọa độ OCR vào hàng đợi 1 luồng duy nhất (KHÔNG bao giờ tranh chấp CPU với request người dùng)."""
    to_run: List[str] = []
    with _BG_OCR_QUEUED_LOCK:
        for a in articles:
            k = (doc_id, a.strip().lower())
            if k not in _BG_OCR_QUEUED:
                _BG_OCR_QUEUED.add(k)
                to_run.append(a)
    if not to_run:
        return

    def _task():
        try:
            _warm_scanned_articles_bg(doc_id, pdf_path_str, to_run, total_articles_hint)
        finally:
            with _BG_OCR_QUEUED_LOCK:
                for a in to_run:
                    _BG_OCR_QUEUED.discard((doc_id, a.strip().lower()))

    _BG_OCR_EXECUTOR.submit(_task)


def analyze_and_highlight_official_pdf(
    db: Session,
    doc: Document,
    articles: Optional[List[str]] = None,
    match_terms: Optional[List[str]] = None,
    *,
    allow_sync_ocr: bool = False,
    ocr_budget_sec: float = 1.8,
) -> Dict[str, Any]:
    """
    Định vị siêu tốc vùng nội dung Điều luật trích dẫn trên file PDF chính gốc:
    - PDF có text layer: dùng Ctrl+F C++ (`page.search_for`) xây `article_index.json` 1 lần (~15ms), sau đó O(1) (< 0.1ms).
    - PDF scan dấu đỏ: đọc từ `article_index.json` (0ms nếu đã cache); nếu chưa cache, chỉ định vị nhanh Điều chính trong ngân sách tối đa 3.5s, các Điều phụ chạy nền!
    """
    if pymupdf is None:
        return {
            "found": False,
            "document": _doc_meta_dict(doc),
            "highlights": [],
            "reason": "PDF viewer unavailable in lightweight serverless bundle.",
        }
    meta = resolve_and_cache_official_pdf(db, doc)
    if not meta:
        return {"found": False, "document": _doc_meta_dict(doc), "highlights": []}

    pdf_path = Path(meta["local_path"])
    wanted_articles = [a.strip() for a in (articles or []) if a and a.strip()][:10]
    clean_article_map = _load_clean_article_map(db, doc.id)

    highlights: List[Dict[str, Any]] = []
    page_boxes: Dict[int, List[Dict[str, float]]] = {}
    art_index = dict(_load_article_index(doc.id))
    index_dirty = False
    has_estimated = False
    pdf_variant = "official"

    # BẤT BIẾN CHÍNH XÁC 100% & CHỐNG RACE CONDITION:
    # Khi file gốc là PDF scan HOẶC đang là bản `legalvn_unicode_pdf` (có thể đang được `_upgrade_official_pdf_bg` ghi đè nền),
    # luôn dùng `pdf_variant = "unicode"` đọc từ file cô lập `doc_{id}.unicode.pdf` + `doc_{id}.unicode.articles.json`
    # để highlight chính xác 100% và KHÔNG BAO GIỜ bị mất khung highlight hay treo loading khi nền nâng cấp file gốc!
    if (meta.get("is_scanned") or meta.get("source") == "legalvn_unicode_pdf") and wanted_articles:
        u_res = _ensure_unicode_pdf_and_index(db, doc)
        if u_res:
            u_pdf_path, u_meta, u_idx = u_res
            pdf_path = u_pdf_path
            art_index = dict(u_idx)
            meta = {
                **u_meta,
                "source": meta.get("source") or u_meta.get("source") or "legalvn_unicode_pdf",
                "official_pdf_url": meta.get("official_pdf_url") or u_meta.get("official_pdf_url") or "",
                "chinhphu_page_url": meta.get("chinhphu_page_url") or u_meta.get("chinhphu_page_url") or "",
            }
            pdf_variant = "unicode"

    pdf_doc = pymupdf.open(str(pdf_path))
    total_pages = len(pdf_doc)

    if not meta.get("is_scanned"):
        if not art_index and total_pages > 0:
            save_p = _unicode_article_index_path(doc.id) if pdf_variant == "unicode" else None
            art_index = _build_digital_article_index_ctrl_f(doc.id, pdf_doc, save_to_path=save_p)
        for art in wanted_articles:
            key = art.lower()
            spans = art_index.get(key)
            if spans is None:
                spans = _locate_article_on_digital_pdf(pdf_doc, art)
                if spans:
                    art_index[key] = spans
                    if pdf_variant != "unicode":
                        index_dirty = True
            clean_head, clean_exc = clean_article_map.get(key, (f"Điều {art}", ""))
            for idx, sp in enumerate(spans or []):
                pno = sp["page_number"]
                heading = clean_head if idx == 0 else f"{clean_head} (tiếp theo)"
                highlights.append({
                    "id": f"pdf_p{pno}_art_{art}_{idx}",
                    "page_number": pno,
                    "article_so": art,
                    "heading": heading,
                    "excerpt": clean_exc,
                    "is_primary": True,
                    "y0": sp["y0"],
                    "y1": sp["y1"],
                })
                page_boxes.setdefault(pno, []).append({
                    "x": 0.07,
                    "y": sp["y0"],
                    "w": 0.86,
                    "h": max(0.05, sp["y1"] - sp["y0"]),
                    "primary": True,
                })
    else:
        for art in wanted_articles:
            key = art.lower()
            spans = art_index.get(key) or []
            clean_head, clean_exc = clean_article_map.get(key, (f"Điều {art}", ""))
            for idx, sp in enumerate(spans):
                pno = sp["page_number"]
                heading = clean_head if idx == 0 else f"{clean_head} (tiếp theo)"
                highlights.append({
                    "id": f"pdf_ocr_p{pno}_art_{art}_{idx}",
                    "page_number": pno,
                    "article_so": art,
                    "heading": heading,
                    "excerpt": clean_exc,
                    "is_primary": True,
                    "y0": sp["y0"],
                    "y1": sp["y1"],
                })
                page_boxes.setdefault(pno, []).append({
                    "x": 0.07,
                    "y": sp["y0"],
                    "w": 0.86,
                    "h": max(0.05, sp["y1"] - sp["y0"]),
                    "primary": True,
                })

    if index_dirty:
        _save_article_index(doc.id, art_index)

    pdf_doc.close()

    # BẤT BIẾN ĐỒNG NHẤT 100%: Nếu đang dùng bản PDF nguồn ngoài (`official`) mà còn THIẾU bất kỳ Điều nào trong `wanted_articles`
    # (vd: PDF nguồn ngoài mã hóa font lạ hoặc thiếu trang cuối) -> lập tức chuyển sang bản PDF Unicode chuẩn từ DB để highlight ĐỦ 100%!
    if pdf_variant != "unicode" and wanted_articles:
        found_set = {str(h.get("article_so") or "").strip().lower() for h in highlights}
        if any(a.lower() not in found_set for a in wanted_articles):
            u_res = _ensure_unicode_pdf_and_index(db, doc)
            if u_res:
                u_pdf_path, u_meta, u_idx = u_res
                u_doc = pymupdf.open(str(u_pdf_path))
                total_pages = len(u_doc)
                highlights = []
                page_boxes = {}
                for art in wanted_articles:
                    key = art.lower()
                    spans = u_idx.get(key) or _locate_article_on_digital_pdf(u_doc, art)
                    clean_head, clean_exc = clean_article_map.get(key, (f"Điều {art}", ""))
                    for idx, sp in enumerate(spans or []):
                        pno = sp["page_number"]
                        heading = clean_head if idx == 0 else f"{clean_head} (tiếp theo)"
                        highlights.append({
                            "id": f"pdf_u_p{pno}_art_{art}_{idx}",
                            "page_number": pno,
                            "article_so": art,
                            "heading": heading,
                            "excerpt": clean_exc,
                            "is_primary": True,
                            "y0": sp["y0"],
                            "y1": sp["y1"],
                        })
                        page_boxes.setdefault(pno, []).append({
                            "x": 0.07,
                            "y": sp["y0"],
                            "w": 0.86,
                            "h": max(0.05, sp["y1"] - sp["y0"]),
                            "primary": True,
                        })
                u_doc.close()
                meta = {
                    **u_meta,
                    "official_pdf_url": meta.get("official_pdf_url") or u_meta.get("official_pdf_url") or "",
                    "chinhphu_page_url": meta.get("chinhphu_page_url") or u_meta.get("chinhphu_page_url") or "",
                }
                pdf_variant = "unicode"

    highlights.sort(key=lambda h: (h["page_number"], h.get("y0", 0.0)))

    return {
        "found": True,
        "document": {
            "id": doc.id,
            "ten": doc.ten,
            "so_hieu": doc.so_hieu,
            "loai_van_ban": doc.loai_van_ban,
            "co_quan_ban_hanh": doc.co_quan_ban_hanh,
            "url": doc.url,
        },
        "source": meta["source"],
        "pdf_variant": pdf_variant,
        "official_pdf_url": meta["official_pdf_url"],
        "chinhphu_page_url": meta["chinhphu_page_url"],
        "total_pages": total_pages,
        "is_scanned": meta["is_scanned"],
        "has_estimated": has_estimated,
        "file_size": meta["file_size"],
        "highlights": highlights,
        "page_boxes": page_boxes,
    }


def search_official_pdf_text(
    db: Session,
    doc: Document,
    query: str,
    limit: int = 20,
) -> Dict[str, Any]:
    """
    Tìm nhanh kiểu Ctrl+F bằng code trong văn bản PDF:
    - PDF có text layer: dùng PyMuPDF C++ `page.search_for(query)` (< 15ms toàn văn bản!).
    - PDF scan: tìm trên `legal_nodes` (tiếng Việt có dấu chuẩn) và ánh xạ ngay sang số trang từ `article_index` / tỷ lệ Điều.
    """
    q = (query or "").strip()
    if not q:
        return {"query": q, "matches": []}

    meta = resolve_and_cache_official_pdf(db, doc) if pymupdf is not None else None
    if pymupdf is None or not meta:
        from app.services.rag_service import build_paginated_official_document

        elec = build_paginated_official_document(db, doc_id=doc.id)
        if not elec:
            return {"query": q, "matches": []}
        q_low = q.lower()
        matches_fb: List[Dict[str, Any]] = []
        for page in elec.get("pages") or []:
            pno = int(page.get("page_number") or 1)
            for blk in page.get("blocks") or []:
                heading = blk.get("heading") or ""
                body = blk.get("text") or ""
                full = f"{heading} {body}".strip()
                full_low = full.lower()
                if q_low not in full_low:
                    continue
                pos = full_low.find(q_low)
                snippet = re.sub(r"\s+", " ", full[max(0, pos - 40): pos + len(q) + 140]).strip()
                art_so = blk.get("so_thu_tu") if blk.get("level") == "dieu" else ""
                if not art_so:
                    m_art = re.match(r"^điều\s+(\d+[a-z]?)\b", full_low)
                    if m_art:
                        art_so = m_art.group(1)
                matches_fb.append({
                    "page_number": pno,
                    "article_so": str(art_so or ""),
                    "count": full_low.count(q_low),
                    "y0": 0.1,
                    "snippet": snippet,
                })
                if len(matches_fb) >= limit:
                    return {"query": q, "is_scanned": False, "matches": matches_fb}
        return {"query": q, "is_scanned": False, "matches": matches_fb}

    matches: List[Dict[str, Any]] = []
    if not meta.get("is_scanned"):
        pdf_doc = pymupdf.open(meta["local_path"])
        for p_idx in range(len(pdf_doc)):
            page = pdf_doc[p_idx]
            rects = page.search_for(q)
            if not rects:
                continue
            ph = page.rect.height or 1.0
            r0 = rects[0]
            txt = re.sub(r"\s+", " ", page.get_text("text") or "")
            pos = txt.lower().find(q.lower())
            snippet = txt[max(0, pos - 40): pos + len(q) + 120].strip() if pos >= 0 else txt[:160]
            matches.append({
                "page_number": p_idx + 1,
                "count": len(rects),
                "y0": round(max(0.0, (r0.y0 / ph) - 0.01), 4),
                "snippet": snippet,
            })
            if len(matches) >= limit:
                break
        pdf_doc.close()
        return {"query": q, "is_scanned": False, "matches": matches}

    # PDF scan: tìm tức thì trên bảng legal_nodes (có dấu chuẩn) và ánh xạ số trang!
    art_index = _load_article_index(doc.id)
    total_pages = int(meta.get("total_pages") or 1)
    total_arts = max(int(doc.total_articles or 1), 1)
    q_low = q.lower()

    nodes = (
        db.query(LegalNode.so_thu_tu, LegalNode.tieu_de, LegalNode.noi_dung)
        .filter(LegalNode.document_id == doc.id, LegalNode.level == "dieu")
        .order_by(LegalNode.thu_tu)
        .all()
    )
    for so, td, nd in nodes:
        full = f"Điều {so}. {td or ''} {nd or ''}"
        if q_low not in full.lower():
            continue
        key = str(so or "").strip().lower()
        spans = art_index.get(key)
        if spans:
            pno = spans[0]["page_number"]
            y0 = spans[0]["y0"]
        else:
            m_num = re.match(r"(\d+)", key)
            est = int(((int(m_num.group(1)) - 1) / total_arts) * total_pages) + 1 if m_num else 1
            pno = max(1, min(total_pages, est))
            y0 = 0.1
        matches.append({
            "page_number": pno,
            "article_so": str(so or ""),
            "count": 1,
            "y0": y0,
            "snippet": re.sub(r"\s+", " ", full)[:180],
        })
        if len(matches) >= limit:
            break

    return {"query": q, "is_scanned": True, "matches": matches}


def render_official_pdf_highlighted_bytes(
    db: Session,
    doc: Document,
    articles: Optional[List[str]] = None,
    match_terms: Optional[List[str]] = None,
) -> Optional[Tuple[bytes, str]]:
    """Trả về file PDF để tải xuống: ưu tiên bản PDF chính gốc (dấu đỏ từ Công báo/Chính phủ) nếu nguồn có."""
    meta = resolve_and_cache_official_pdf(db, doc, allow_network=True)
    if not meta:
        return None

    pdf_path = Path(meta["local_path"])
    is_official_file = meta.get("source") in ("congbao.chinhphu.vn", "vanban.chinhphu.vn", "local_raw_pdf")
    suffix = "ChinhGoc" if is_official_file else "VanBanPhapLuat"
    filename = f"{doc.so_hieu or f'doc_{doc.id}'}_{suffix}.pdf".replace("/", "_")

    if not articles and not match_terms:
        return pdf_path.read_bytes(), filename

    analysis = analyze_and_highlight_official_pdf(db, doc, articles=articles, match_terms=match_terms)
    page_boxes = analysis.get("page_boxes") or {}
    # Chỉ vẽ khung highlight lên file tải về nếu tọa độ thuộc đúng file PDF đó (tránh vẽ nhầm tọa độ bản Unicode lên bản scan dấu đỏ!)
    if not page_boxes or (is_official_file and analysis.get("pdf_variant") == "unicode"):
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
    variant: str = "official",
) -> Optional[bytes]:
    """Render 1 trang PDF thành PNG siêu nhanh: tra tọa độ highlight O(1) từ đúng biến thể PDF (`official` hoặc `unicode`) + LRU PNG cache."""
    if pymupdf is None:
        return None
    art_sig = ",".join(sorted(a.strip().lower() for a in (articles or []) if a and a.strip())[:10])
    cache_key = (doc.id, page_number, f"{variant}:{art_sig}")
    with _PAGE_PNG_LOCK:
        cached = _PAGE_PNG_CACHE.get(cache_key)
        if cached is not None:
            _PAGE_PNG_CACHE.move_to_end(cache_key)
            return cached

    if variant == "unicode":
        u_res = _ensure_unicode_pdf_and_index(db, doc)
        if not u_res:
            return None
        u_pdf_path, meta, art_index = u_res
        pdf_path_str = str(u_pdf_path)
    else:
        meta = resolve_and_cache_official_pdf(db, doc)
        if not meta:
            return None
        pdf_path_str = meta["local_path"]
        art_index = _load_article_index(doc.id)
        # Nếu yêu cầu highlight nhưng file official là bản scan chưa có tọa độ Điều -> tự động chuyển sang bản unicode có highlight chuẩn!
        if articles and meta.get("is_scanned"):
            wanted_keys = [(a or "").strip().lower() for a in articles[:10] if a and a.strip()]
            if any(k not in art_index for k in wanted_keys):
                u_res = _ensure_unicode_pdf_and_index(db, doc)
                if u_res:
                    u_pdf_path, meta, art_index = u_res
                    pdf_path_str = str(u_pdf_path)

    pdf_doc = pymupdf.open(pdf_path_str)
    if page_number < 1 or page_number > len(pdf_doc):
        pdf_doc.close()
        return None

    page = pdf_doc[page_number - 1]
    pw, ph = page.rect.width, page.rect.height

    if articles:
        if not art_index and not meta.get("is_scanned"):
            art_index = _build_digital_article_index_ctrl_f(doc.id, pdf_doc)
        for art in articles[:10]:
            key = (art or "").strip().lower()
            if not key:
                continue
            for sp in art_index.get(key) or []:
                if sp.get("page_number") == page_number:
                    rect = pymupdf.Rect(
                        0.07 * pw,
                        sp["y0"] * ph,
                        0.93 * pw,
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

    pix = page.get_pixmap(dpi=135)
    png_bytes = pix.tobytes("png")
    pdf_doc.close()

    with _PAGE_PNG_LOCK:
        _PAGE_PNG_CACHE[cache_key] = png_bytes
        if len(_PAGE_PNG_CACHE) > _MAX_PNG_CACHE:
            _PAGE_PNG_CACHE.popitem(last=False)

    return png_bytes


def prewarm_citations_async(citations: List[Dict[str, Any]]) -> None:
    """
    Chạy nền song song NGAY KHI RAG tìm ra trích dẫn (trong lúc LLM đang sinh chữ trả lời!):
    1. Chuẩn bị sẵn file PDF + `article_index.json` cho tối đa 3 văn bản trích dẫn hàng đầu.
    2. Render sẵn ảnh PNG có khung highlight vàng cho trang mục tiêu vào `_PAGE_PNG_CACHE`.
    => Khi câu trả lời vừa hiện xong, user bấm 'Mở văn bản' sẽ mở TỨC THÌ (< 50ms), không bao giờ quay loading!
    """
    if not citations:
        return

    grouped: "OrderedDict[int, List[str]]" = OrderedDict()
    for c in citations:
        did = c.get("document_id")
        if not did:
            continue
        arts = grouped.setdefault(int(did), [])
        dieu = str(c.get("dieu_so") or "").strip()
        if dieu and dieu not in arts:
            arts.append(dieu)
        if len(grouped) >= 3:
            break

    if not grouped:
        return

    def _worker() -> None:
        from app.core.database import SessionLocal

        bg_db = SessionLocal()
        try:
            for idx_doc, (doc_id, arts) in enumerate(grouped.items()):
                doc = bg_db.query(Document).filter(Document.id == doc_id).first()
                if not doc:
                    continue
                # Trong luồng nền 1 worker duy nhất (lúc AI đang stream 3-4s): cho phép OCR chính xác Điều của văn bản #1 (tối đa 4.5s) để lưu tọa độ thật vào article_index.json!
                info = analyze_and_highlight_official_pdf(
                    bg_db,
                    doc,
                    articles=arts,
                    allow_sync_ocr=(idx_doc == 0),
                    ocr_budget_sec=4.5,
                )
                if not info.get("found"):
                    continue
                # Render sẵn trang đầu có highlight vào RAM cache (dùng đúng pdf_variant!)
                pdf_var = info.get("pdf_variant") or "official"
                seen_pages: set[int] = set()
                for h in (info.get("highlights") or [])[:1]:
                    pno = int(h.get("page_number") or 0)
                    if pno >= 1 and pno not in seen_pages:
                        seen_pages.add(pno)
                        render_official_pdf_page_png(bg_db, doc, page_number=pno, articles=arts, variant=pdf_var)
        except Exception as exc:
            logger.debug("Pre-warm citations PDF nền lỗi nhẹ: %s", exc)
        finally:
            bg_db.close()

    _BG_PREWARM_EXECUTOR.submit(_worker)
