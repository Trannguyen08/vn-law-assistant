"""Dịch vụ RAG Hỏi đáp pháp luật Việt Nam (Hybrid Retrieval + Claude API streaming / Extractive fallback + Highlight trích xuất)."""

from __future__ import annotations

import hashlib
import json
import logging
import os
from pathlib import Path
import re
import threading
import time
from typing import Any, Dict, Generator, List, Optional, Tuple

import httpx
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.db_models import Chunk, Document, LegalNode
from app.pipeline.index import VI_STOPWORDS, search_index
from app.retrieval.citation_verifier import verify_citations
from app.retrieval.clarifier import detect_clarifying_questions
from app.retrieval.config import get_retrieval_config
from app.retrieval.legal_calculators import detect_and_calculate
from app.retrieval.oos_gate import is_low_confidence_retrieval, predict_oos_pre_retrieval

logger = logging.getLogger(__name__)

DISCLAIMER = "Thông tin chỉ mang tính tham khảo, không thay thế tư vấn pháp lý chuyên nghiệp."

OUT_OF_SCOPE_MSG = (
    "Xin lỗi, tôi không tìm thấy căn cứ pháp lý phù hợp trong cơ sở dữ liệu văn bản luật hiện có "
    "để trả lời câu hỏi này. Hệ thống chỉ hỗ trợ tra cứu và giải đáp quy định pháp luật Việt Nam."
)

RE_NON_LEGAL_TOPIC = re.compile(
    r"(?:công\s+thức\s+nấu|cách\s+nấu\s+(?:phở|bún|cơm|canh|món)|cách\s+làm\s+món|"
    r"kể\s+chuyện\s+cười|dự\s+báo\s+thời\s+tiết|xem\s+bói|tử\s+vi\s+hôm\s+nay|"
    r"viết\s+code\s+python|viết\s+chương\s+trình|giải\s+phương\s+trình\s+toán)",
    re.IGNORECASE,
)
RE_LEGAL_INTENT = re.compile(
    r"(?:luật|nghị\s+định|thông\s+tư|quy\s+định|xử\s+phạt|mức\s+phạt|phạt\s+tiền|"
    r"vi\s+phạm|hợp\s+đồng|quyền\s+lợi|bồi\s+thường|khiếu\s+nại|khởi\s+kiện|tòa\s+án|"
    r"thuế|bảo\s+hiểm|an\s+toàn\s+thực\s+phẩm|vệ\s+sinh\s+thực\s+phẩm|kinh\s+doanh|giấy\s+phép)",
    re.IGNORECASE,
)


# --- Cache nhẹ trong RAM (Ý 3: loại bỏ COUNT(*) 198k dòng & query trạng thái lặp mỗi request) ---
_CACHE_LOCK = threading.Lock()
# Giới hạn số luồng RAG nặng (FAISS + E5 + Cross-Encoder) chạy đồng thời để không làm nghẽn CPU & fast-path
_RAG_CPU_SEMAPHORE = threading.BoundedSemaphore(value=4)
_HAS_CHUNKS_CACHE: Tuple[Optional[bool], float] = (None, 0.0)
_DOC_STATUS_CACHE: Dict[int, Tuple[str, float]] = {}
_DOC_META_CACHE: Dict[int, Tuple[Dict[str, Any], float]] = {}
_DOC_STATUS_TTL_SEC = 300.0
_HAS_CHUNKS_TTL_SEC = 60.0


def invalidate_doc_status_cache(doc_id: Optional[int] = None) -> None:
    """Xóa cache trạng thái hiệu lực khi Admin cập nhật văn bản."""
    global _HAS_CHUNKS_CACHE
    with _CACHE_LOCK:
        _HAS_CHUNKS_CACHE = (None, 0.0)
        if doc_id is None:
            _DOC_STATUS_CACHE.clear()
            _DOC_META_CACHE.clear()
        else:
            _DOC_STATUS_CACHE.pop(int(doc_id), None)
            _DOC_META_CACHE.pop(int(doc_id), None)


def _has_indexed_chunks(db: Session) -> bool:
    """Kiểm tra nhanh có chunk nào trong DB không (LIMIT 1 + cache 60s thay vì COUNT(*) 198k dòng)."""
    global _HAS_CHUNKS_CACHE
    now = time.monotonic()
    with _CACHE_LOCK:
        val, ts = _HAS_CHUNKS_CACHE
        if val is not None and (now - ts) < _HAS_CHUNKS_TTL_SEC:
            return val
    exists = db.query(Chunk.id).limit(1).first() is not None
    with _CACHE_LOCK:
        _HAS_CHUNKS_CACHE = (exists, now)
    return exists


def _get_doc_statuses_cached(db: Session, doc_ids: List[int]) -> Dict[int, str]:
    """Đọc `tinh_trang_hieu_luc` từ RAM cache (TTL 5 phút), chỉ query PostgreSQL cho ID chưa cache."""
    now = time.monotonic()
    result: Dict[int, str] = {}
    missing: List[int] = []
    with _CACHE_LOCK:
        for did in doc_ids:
            entry = _DOC_STATUS_CACHE.get(did)
            if entry is not None and (now - entry[1]) < _DOC_STATUS_TTL_SEC:
                result[did] = entry[0]
            else:
                missing.append(did)
    if missing:
        rows = db.query(Document.id, Document.tinh_trang_hieu_luc).filter(Document.id.in_(missing)).all()
        with _CACHE_LOCK:
            for did, status in rows:
                st = str(status or "")
                _DOC_STATUS_CACHE[int(did)] = (st, now)
                result[int(did)] = st
    return result


def _get_doc_meta_cached(db: Session, doc_ids: List[int]) -> Dict[int, Dict[str, Any]]:
    """Đọc ngày ban hành, ngày hiệu lực, cơ quan ban hành & tình trạng hiệu lực từ RAM cache (TTL 5 phút)."""
    now = time.monotonic()
    clean_ids = list({int(did) for did in doc_ids if did is not None})
    result: Dict[int, Dict[str, Any]] = {}
    missing: List[int] = []
    with _CACHE_LOCK:
        for did in clean_ids:
            entry = _DOC_META_CACHE.get(did)
            if entry is not None and (now - entry[1]) < _DOC_STATUS_TTL_SEC:
                result[did] = entry[0]
            else:
                missing.append(did)
    if missing:
        rows = (
            db.query(
                Document.id,
                Document.tinh_trang_hieu_luc,
                Document.ngay_ban_hanh,
                Document.ngay_hieu_luc,
                Document.co_quan_ban_hanh,
            )
            .filter(Document.id.in_(missing))
            .all()
        )
        with _CACHE_LOCK:
            for did, st, nbh, nhl, cq in rows:
                meta = {
                    "tinh_trang_hieu_luc": st or "Còn hiệu lực",
                    "ngay_ban_hanh": nbh,
                    "ngay_hieu_luc": nhl,
                    "co_quan_ban_hanh": cq,
                }
                _DOC_META_CACHE[int(did)] = (meta, now)
                result[int(did)] = meta
    return result


def _enrich_citations_with_doc_meta(db: Session, citations: List[Dict[str, Any]]) -> None:
    """Bổ sung ngay_ban_hanh, ngay_hieu_luc, co_quan_ban_hanh vào danh sách citations."""
    if not citations:
        return
    meta_map = _get_doc_meta_cached(db, [c["document_id"] for c in citations if c.get("document_id") is not None])
    for c in citations:
        did = c.get("document_id")
        if did is None:
            continue
        m = meta_map.get(int(did))
        if not m:
            continue
        if m.get("ngay_ban_hanh"):
            c["ngay_ban_hanh"] = m["ngay_ban_hanh"]
        if m.get("ngay_hieu_luc"):
            c["ngay_hieu_luc"] = m["ngay_hieu_luc"]
        if m.get("co_quan_ban_hanh"):
            c["co_quan_ban_hanh"] = m["co_quan_ban_hanh"]
        if m.get("tinh_trang_hieu_luc") and not c.get("tinh_trang_hieu_luc"):
            c["tinh_trang_hieu_luc"] = m["tinh_trang_hieu_luc"]


def _is_short_direct_question(question: str) -> bool:
    """
    Nhận diện câu hỏi tra cứu ngắn, trực diện (<= 18 từ, 1 vế đơn, không phải tình huống dài nhiều câu)
    để dùng model Gemini nhẹ hơn (giảm thinking latency), vẫn giữ nguyên 100% ngữ cảnh pháp lý.
    Câu hỏi trung bình / dài / phức hợp giữ nguyên model chính.
    """
    q = (question or "").strip()
    words = q.split()
    if len(words) > 18:
        return False
    if " và " in q.lower():
        return False
    if q.count(",") > 1 or q.count(".") > 1:
        return False
    return True


def _is_obviously_out_of_scope(question: str) -> bool:
    q = (question or "").strip()
    if not q:
        return True
    return bool(RE_NON_LEGAL_TOPIC.search(q) and not RE_LEGAL_INTENT.search(q))

# Regex nhận diện các con số/mốc pháp lý quan trọng để highlight nổi bật
RE_KEY_LEGAL_FACTS = re.compile(
    r"(?:\b\d+(?:[.,]\d+)?\s*(?:%|phần trăm|ngày làm việc|ngày|tháng|năm|giờ|tuổi|điểm|triệu đồng|tỷ đồng|đồng|thành viên|cổ đông)\b|"
    r"\b(?:không quá|ít nhất|từ đủ|tối đa|tối thiểu|nghiêm cấm|cấm|bị trừ|được hưởng|phải báo trước)\b)",
    re.IGNORECASE,
)


def extract_query_keywords(question: str) -> List[str]:
    """Trích xuất các từ khóa có nghĩa từ câu hỏi để highlight trong câu trả lời và file văn bản."""
    cleaned = re.sub(
        r"[^\w\sàáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ]",
        " ",
        (question or "").lower(),
    )
    words = [w for w in cleaned.split() if len(w) > 1 and w not in VI_STOPWORDS]
    # Ưu tiên cụm 2 từ (bigram) trước rồi đến từ đơn
    bigrams = [f"{words[i]} {words[i+1]}" for i in range(len(words) - 1)]
    seen = set()
    result = []
    for term in bigrams + words:
        if term not in seen and len(term) >= 3:
            seen.add(term)
            result.append(term)
    return result[:12]


def _extract_best_sentences(snippet: str, keywords: List[str], max_sentences: int = 3) -> List[str]:
    """Chọn ra các câu/khoản đầy đủ (đã nối dòng bị ngắt từ PDF) chứa thông tin trả lời trực tiếp nhất."""
    # Nối các dòng bị ngắt giữa câu trong PDF (không phải đầu Khoản/Điểm/Điều)
    raw_lines = [ln.strip() for ln in (snippet or "").split("\n") if ln.strip()]
    merged: List[str] = []
    for ln in raw_lines:
        is_struct_start = bool(re.match(r"^(?:Điều\s+\d+|Khoản\s+\d+|\d+\.\s+|[a-zđ]\)\s+)", ln, re.I))
        if merged and not is_struct_start and not merged[-1].endswith((".", ":", ";")):
            merged[-1] = f"{merged[-1]} {ln}"
        else:
            merged.append(ln)
    body_lines = merged[1:] if len(merged) > 1 and merged[0].lower().startswith("điều ") else merged
    scored = []
    for ln in body_lines:
        low = ln.lower()
        kw_hits = sum(2 if " " in kw and kw in low else (1 if kw in low else 0) for kw in keywords)
        fact_hits = len(RE_KEY_LEGAL_FACTS.findall(ln))
        score = kw_hits * 3 + fact_hits * 2 + (1 if len(ln) > 40 else 0)
        scored.append((score, ln))
    scored.sort(key=lambda x: x[0], reverse=True)
    top = [ln for _s, ln in scored[:max_sentences]]
    return [ln for ln in body_lines if ln in top][:max_sentences]


def _extract_key_badges(citations: List[Dict[str, Any]], keywords: List[str]) -> List[str]:
    """Trích xuất các mốc số liệu / quy tắc ngắn gọn nhất để hiển thị dạng badge nổi bật."""
    badges: List[str] = []
    seen = set()
    for c in citations[:2]:
        for sent in _extract_best_sentences(c["snippet"], keywords, max_sentences=3):
            for m in RE_KEY_LEGAL_FACTS.findall(sent):
                val = m.strip()
                low = val.lower()
                if len(val) >= 3 and low not in seen and any(ch.isdigit() for ch in val):
                    seen.add(low)
                    badges.append(val)
                if len(badges) >= 6:
                    return badges
    return badges


def _infer_issuer(so_hieu: Optional[str], doc_name: Optional[str]) -> str:
    sh = (so_hieu or "").upper()
    name = (doc_name or "").lower()
    if "NĐ-CP" in sh or "ND-CP" in sh or "nghị định" in name:
        return "Chính phủ"
    if "TT-" in sh or "TTLT" in sh or "thông tư" in name:
        return "Bộ / Cơ quan ngang Bộ"
    if "QĐ-TTG" in sh or "quyết định" in name:
        return "Thủ tướng Chính phủ"
    return "Quốc hội"


def _format_hits_to_citations(hits: List[Dict[str, Any]], keywords: List[str]) -> List[Dict[str, Any]]:
    citations = []
    seen_doc_article: set[Tuple[Any, str]] = set()
    for h in hits:
        dieu_m = re.search(r"Điều\s+(\d+[a-z]?)", h.get("citation") or "")
        dieu_so = h.get("dieu") or (dieu_m.group(1) if dieu_m else None)
        # Loại trùng thẻ trích dẫn cùng (document_id, dieu_so) để không hiển thị 2 mục trùng nội dung & trùng highlight
        if dieu_so:
            dedup_key = (h.get("document_id"), str(dieu_so).strip().lower())
            if dedup_key in seen_doc_article:
                continue
            seen_doc_article.add(dedup_key)
        key_lines = _extract_best_sentences(h.get("content") or "", keywords, max_sentences=2)
        citations.append({
            "chunk_id": h["chunk_id"],
            "document_id": h["document_id"],
            "document_name": h["document_name"],
            "so_hieu": h.get("so_hieu"),
            "co_quan_ban_hanh": _infer_issuer(h.get("so_hieu"), h.get("document_name")),
            "dieu_so": dieu_so,
            "citation": h["citation"],
            "structure_path": h.get("structure_path") or h["citation"],
            "tinh_trang_hieu_luc": h.get("tinh_trang_hieu_luc") or "Còn hiệu lực",
            "effective_warning": h.get("effective_warning"),
            "parent_article_content": h.get("parent_article_content"),
            "url": h["url"],
            "snippet": h["content"],
            "key_excerpt": " ".join(key_lines) if key_lines else (h["content"] or "")[:280],
            "match_terms": keywords[:8],
            "score": h["score"],
        })
    return citations


def retrieve_citations_with_meta(
    db: Session,
    question: str,
    *,
    history: Optional[List[Dict[str, str]]] = None,
    document_id: Optional[int] = None,
    linh_vuc: Optional[str] = None,
    top_k: int = 5,
    as_of_date: Optional[str] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Truy xuất các đoạn luật liên quan theo cấu hình `semantic` hoặc `legacy` (giữ code cũ để rollback)."""
    is_oos_pre, _p_legal, oos_reason = predict_oos_pre_retrieval(question)
    if _is_obviously_out_of_scope(question) or is_oos_pre:
        return [], {
            "retrieval_mode": "out_of_scope_guard",
            "query_info": {"original_question": question, "oos_reason": oos_reason},
            "warnings": [],
            "related_documents": [],
            "timings_ms": {"total_retrieval_ms": 0.2},
        }
    rcfg = get_retrieval_config()
    keywords = extract_query_keywords(question)
    mode_override = os.getenv("RETRIEVAL_MODE", "").strip().lower()
    effective_mode = mode_override or (rcfg.mode or "semantic").lower()
    use_semantic = effective_mode == "semantic" and settings.app_env != "test" and not settings.is_serverless

    if use_semantic:
        try:
            from app.retrieval.pipeline import get_semantic_pipeline

            pipeline = get_semantic_pipeline()
            res = pipeline.retrieve(
                db,
                question=question,
                history=history,
                document_id=document_id,
                linh_vuc=linh_vuc,
                top_k=top_k,
                as_of_date=as_of_date,
            )
            citations = _format_hits_to_citations(res["hits"], keywords)
            # Lọc bỏ các văn bản vừa được cập nhật 'Hết hiệu lực' trong DB (dùng RAM cache TTL 5 phút — Ý 3)
            if citations and not document_id:
                c_doc_ids = list({int(c["document_id"]) for c in citations if c.get("document_id") is not None})
                live_statuses = _get_doc_statuses_cached(db, c_doc_ids)
                q_low = (question or "").lower()
                filtered = [
                    c for c in citations
                    if (live_statuses.get(int(c["document_id"])) or "").strip().lower() != "hết hiệu lực"
                    or (c.get("so_hieu") and str(c["so_hieu"]).lower() in q_low)
                ]
                if filtered:
                    citations = filtered
            _enrich_citations_with_doc_meta(db, citations)
            low_conf, low_reason = is_low_confidence_retrieval(question, citations, keywords)
            if low_conf and not document_id:
                logger.info("Post-retrieval OOS Gate chặn câu hỏi ngoài phạm vi (%s): '%s'", low_reason, question[:60])
                return [], {
                    "retrieval_mode": "out_of_scope_post_gate",
                    "query_info": {**(res.get("query_info") or {}), "oos_reason": low_reason},
                    "warnings": [],
                    "related_documents": [],
                    "timings_ms": res.get("timings_ms") or {},
                }
            return citations, {
                "retrieval_mode": "semantic",
                "query_info": res.get("query_info") or {},
                "warnings": res.get("warnings") or [],
                "related_documents": res.get("related_documents") or [],
                "timings_ms": res.get("timings_ms") or {},
            }
        except Exception as exc:
            logger.warning("Semantic retrieval lỗi (%s) -> fallback sang legacy BM25.", exc)

    t0 = time.perf_counter()
    hits = search_index.search(
        db,
        query=question,
        top_k=top_k,
        document_id=document_id,
        linh_vuc=linh_vuc,
    )
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    citations = _format_hits_to_citations(hits, keywords)
    _enrich_citations_with_doc_meta(db, citations)
    related_docs: List[Dict[str, Any]] = []
    if citations:
        try:
            from app.services.legal_graph_service import get_related_documents_for_ids

            doc_ids = list({int(c["document_id"]) for c in citations if c.get("document_id") is not None})
            related_docs = get_related_documents_for_ids(db, doc_ids)
        except Exception:
            related_docs = []
    return citations, {
        "retrieval_mode": "legacy",
        "query_info": {"original_question": question},
        "warnings": [],
        "related_documents": related_docs,
        "timings_ms": {"search_ms": elapsed_ms, "total_retrieval_ms": elapsed_ms},
    }


def retrieve_citations(
    db: Session,
    question: str,
    document_id: Optional[int] = None,
    linh_vuc: Optional[str] = None,
    top_k: int = 5,
) -> List[Dict[str, Any]]:
    """Truy xuất các đoạn luật liên quan kèm thông tin trích dẫn & từ khóa highlight."""
    citations, _meta = retrieve_citations_with_meta(
        db,
        question=question,
        document_id=document_id,
        linh_vuc=linh_vuc,
        top_k=top_k,
    )
    return citations


def _suggest_fallback_followups(question: str, citations: List[Dict[str, Any]]) -> List[str]:
    """Sinh 3 câu hỏi gợi ý theo lĩnh vực khi chạy chế độ extractive fallback."""
    combined = (question + " " + " ".join(c.get("document_name") or "" for c in citations[:3])).lower()
    if any(k in combined for k in ("thuế", "hóa đơn", "trốn thuế")):
        return [
            "Chậm nộp thuế bị tính tiền chậm nộp bao nhiêu phần trăm mỗi ngày?",
            "Mức phạt hành vi trốn thuế đối với hộ kinh doanh và doanh nghiệp khác nhau thế nào?",
            "Trốn thuế từ bao nhiêu tiền thì bị truy cứu trách nhiệm hình sự?",
        ]
    if any(k in combined for k in ("giao thông", "đèn đỏ", "nồng độ cồn", "giấy phép lái xe", "xe máy", "ô tô")):
        return [
            "Mức phạt vi phạm nồng độ cồn đối với xe máy và ô tô hiện nay là bao nhiêu?",
            "Giấy phép lái xe có bao nhiêu điểm và khi nào bị trừ hết điểm?",
            "Không mang theo giấy phép lái xe hoặc đăng ký xe bị phạt bao nhiêu tiền?",
        ]
    if any(k in combined for k in ("lao động", "thai sản", "thử việc", "bảo hiểm xã hội", "sa thải", "hợp đồng lao động")):
        return [
            "Người lao động nghỉ việc không báo trước có bị mất trợ cấp hay phải bồi thường không?",
            "Mức lương thử việc tối thiểu và thời gian thử việc tối đa là bao lâu?",
            "Điều kiện hưởng trợ cấp thất nghiệp và bảo hiểm xã hội một lần mới nhất là gì?",
        ]
    if any(k in combined for k in ("hôn nhân", "ly hôn", "kết hôn", "nuôi con", "tài sản chung")):
        return [
            "Tài sản chung của vợ chồng được chia như thế nào khi ly hôn?",
            "Quyền nuôi con dưới 36 tháng tuổi khi ly hôn thuộc về ai?",
            "Thủ tục ly hôn đơn phương và thời gian giải quyết mất bao lâu?",
        ]
    if any(k in combined for k in ("đất đai", "sổ đỏ", "nhà ở", "thuê nhà", "chuyển nhượng")):
        return [
            "Điều kiện cấp giấy chứng nhận quyền sử dụng đất (sổ đỏ) theo Luật Đất đai mới nhất?",
            "Khi mua bán, chuyển nhượng đất cần đóng những loại thuế, phí nào?",
            "Thời hạn sử dụng đất ở và đất nông nghiệp được quy định như thế nào?",
        ]
    if any(k in combined for k in ("doanh nghiệp", "công ty", "góp vốn", "hộ kinh doanh")):
        return [
            "Thời hạn góp vốn điều lệ khi thành lập công ty TNHH là bao lâu?",
            "Hộ kinh doanh khi nào bắt buộc phải đăng ký kinh doanh và xuất hóa đơn điện tử?",
            "Thủ tục tạm ngừng kinh doanh hoặc giải thể doanh nghiệp gồm những bước nào?",
        ]
    return [
        "Mức xử phạt hành chính cụ thể cho hành vi vi phạm trong trường hợp này là bao nhiêu?",
        "Thời hiệu xử lý hoặc thời hạn giải quyết theo quy định hiện hành là bao lâu?",
        "Cần chuẩn bị hồ sơ, thủ tục gì để thực hiện quyền và nghĩa vụ theo quy định này?",
    ]


def _build_extractive_answer(question: str, citations: List[Dict[str, Any]], keywords: List[str]) -> str:
    """Sinh câu trả lời rõ ràng, cô đọng, nổi bật trọng tâm khi chạy chế độ Extractive."""
    if not citations:
        return OUT_OF_SCOPE_MSG

    top = citations[0]
    best_lines = _extract_best_sentences(top["snippet"], keywords, max_sentences=3)
    so_hieu_str = f" ({top['so_hieu']})" if top.get("so_hieu") else ""

    summary_line = best_lines[0] if best_lines else (top["snippet"] or "")[:240]
    lines = [
        "### Tóm tắt nhanh",
        f"Theo **{top['citation']}**{so_hieu_str}: {summary_line}",
        "",
        "### Chi tiết theo quy định",
    ]
    for bl in best_lines:
        lines.append(f"- {bl}")

    if len(citations) > 1:
        for idx, c in enumerate(citations[1:3], start=2):
            sh = f" ({c['so_hieu']})" if c.get("so_hieu") else ""
            sub_lines = _extract_best_sentences(c["snippet"], keywords, max_sentences=2)
            summary = " ".join(sub_lines) if sub_lines else c["snippet"][:260]
            lines.append(f"- **{c['citation']}**{sh}: {summary}")

    followups = _suggest_fallback_followups(question, citations)
    lines.append("")
    lines.append("### Có thể bạn cũng quan tâm")
    for fq in followups:
        lines.append(f"- {fq}")

    return "\n".join(lines)


def build_paginated_official_document(
    db: Session,
    doc_id: int,
    highlight_articles: Optional[List[str]] = None,
    highlight_query: Optional[str] = None,
    chars_per_page: int = 2400,
) -> Optional[Dict[str, Any]]:
    """
    Tạo cấu trúc văn bản chính thức của Quốc hội được phân trang A4,
    kèm danh sách toàn bộ vị trí highlight trải trên một hoặc nhiều trang để người dùng bấm nhảy tới đúng trang.
    """
    doc = db.query(Document).filter(Document.id == doc_id).first()
    if not doc:
        return None

    nodes = (
        db.query(LegalNode)
        .filter(LegalNode.document_id == doc.id)
        .order_by(LegalNode.thu_tu)
        .all()
    )

    wanted_articles = {a.strip().lower() for a in (highlight_articles or []) if a and a.strip()}
    match_terms = extract_query_keywords(highlight_query or "")

    # Tạo danh sách các block văn bản (Chương, Mục, Điều) — chia nhỏ các Điều dài để có thể trải qua nhiều trang
    blocks: List[Dict[str, Any]] = []
    if nodes:
        for n in nodes:
            if n.level not in ("phan", "chuong", "muc", "dieu"):
                continue
            if n.level == "dieu":
                heading = f"Điều {n.so_thu_tu}. {n.tieu_de or ''}".strip()
                body = (n.noi_dung or "").strip()
                # Chia Điều rất dài thành nhiều đoạn theo dòng để phân trang mượt mà (có thể highlight trên nhiều trang)
                if len(body) > chars_per_page * 0.75:
                    paras = [p.strip() for p in body.split("\n") if p.strip()]
                    cur_chunk: List[str] = []
                    cur_len = 0
                    part_idx = 0
                    for p in paras:
                        if cur_chunk and cur_len + len(p) > int(chars_per_page * 0.65):
                            blocks.append({
                                "level": "dieu",
                                "so_thu_tu": n.so_thu_tu,
                                "heading": heading if part_idx == 0 else f"Điều {n.so_thu_tu} (tiếp theo)",
                                "text": "\n".join(cur_chunk),
                            })
                            part_idx += 1
                            cur_chunk = [p]
                            cur_len = len(p)
                        else:
                            cur_chunk.append(p)
                            cur_len += len(p) + 1
                    if cur_chunk:
                        blocks.append({
                            "level": "dieu",
                            "so_thu_tu": n.so_thu_tu,
                            "heading": heading if part_idx == 0 else f"Điều {n.so_thu_tu} (tiếp theo)",
                            "text": "\n".join(cur_chunk),
                        })
                else:
                    blocks.append({
                        "level": "dieu",
                        "so_thu_tu": n.so_thu_tu,
                        "heading": heading,
                        "text": body,
                    })
            else:
                prefix = {"phan": "PHẦN", "chuong": "CHƯƠNG", "muc": "MỤC"}[n.level]
                blocks.append({
                    "level": n.level,
                    "so_thu_tu": n.so_thu_tu,
                    "heading": f"{prefix} {n.so_thu_tu}. {n.tieu_de or ''}".strip(),
                    "text": "",
                })
    else:
        # Fallback theo clean_text
        raw_paras = [p.strip() for p in (doc.clean_text or "").split("\n") if p.strip()]
        for idx, p in enumerate(raw_paras, start=1):
            blocks.append({"level": "para", "so_thu_tu": str(idx), "heading": "", "text": p})

    # Phân trang A4
    pages: List[Dict[str, Any]] = []
    current_blocks: List[Dict[str, Any]] = []
    current_chars = 420  # Trang 1 chừa chỗ cho Quốc hiệu + Tiêu đề văn bản Quốc hội

    for blk in blocks:
        blk_len = len(blk["heading"]) + len(blk["text"]) + 40
        if current_blocks and current_chars + blk_len > chars_per_page:
            pages.append({"page_number": len(pages) + 1, "blocks": current_blocks})
            current_blocks = [blk]
            current_chars = blk_len
        else:
            current_blocks.append(blk)
            current_chars += blk_len

    if current_blocks or not pages:
        pages.append({"page_number": len(pages) + 1, "blocks": current_blocks})

    # Đánh dấu highlight trên từng block & tổng hợp danh sách vị trí highlight theo trang
    highlights: List[Dict[str, Any]] = []
    for page in pages:
        pno = page["page_number"]
        for b_idx, blk in enumerate(page["blocks"]):
            is_primary = False
            is_highlighted = False
            matched_in_block: List[str] = []

            combined_low = f"{blk['heading']} {blk['text']}".lower()
            block_article_so = blk["so_thu_tu"] if blk["level"] == "dieu" else ""
            if blk["level"] == "para" and not block_article_so:
                m_para_art = re.match(r"^điều\s+(\d+[a-z]?)\b", combined_low.strip())
                if m_para_art:
                    block_article_so = m_para_art.group(1)
            if block_article_so and block_article_so.lower() in wanted_articles:
                is_primary = True
                is_highlighted = True

            for term in match_terms:
                if term in combined_low:
                    matched_in_block.append(term)

            # Nếu không chỉ định Điều cụ thể hoặc block có độ khớp từ khóa cao (>= 2 từ khóa) thì cũng highlight
            if not is_highlighted and blk["level"] in ("dieu", "para") and len(matched_in_block) >= 2:
                is_highlighted = True

            blk["block_id"] = f"p{pno}_b{b_idx}"
            blk["is_highlighted"] = is_highlighted
            blk["is_primary"] = is_primary
            blk["matched_terms"] = matched_in_block[:6]

            if is_highlighted:
                excerpt_source = blk["text"] or blk["heading"]
                highlights.append({
                    "id": f"hl_{pno}_{b_idx}",
                    "page_number": pno,
                    "block_id": blk["block_id"],
                    "article_so": block_article_so or blk["so_thu_tu"],
                    "heading": blk["heading"] or (f"Điều {block_article_so}" if block_article_so else f"Đoạn {blk['so_thu_tu']}"),
                    "excerpt": excerpt_source[:180] + ("..." if len(excerpt_source) > 180 else ""),
                    "is_primary": is_primary,
                    "matched_terms": matched_in_block[:5],
                })

    # Sắp xếp danh sách highlight: ưu tiên mục trích dẫn chính trước, sau đó theo thứ tự trang
    highlights.sort(key=lambda h: (0 if h["is_primary"] else 1, h["page_number"]))

    return {
        "document": {
            "id": doc.id,
            "ten": doc.ten,
            "so_hieu": doc.so_hieu,
            "loai_van_ban": doc.loai_van_ban,
            "co_quan_ban_hanh": doc.co_quan_ban_hanh or "Quốc hội",
            "ngay_ban_hanh": doc.ngay_ban_hanh,
            "ngay_hieu_luc": doc.ngay_hieu_luc,
            "nam": doc.nam,
            "tinh_trang_hieu_luc": doc.tinh_trang_hieu_luc,
            "linh_vuc": doc.linh_vuc,
            "nguon": doc.nguon,
            "url": doc.url,
            "total_articles": doc.total_articles,
        },
        "total_pages": len(pages),
        "match_terms": match_terms,
        "highlights": highlights,
        "pages": pages,
    }


GROUNDED_SYSTEM_PROMPT = (
    "Bạn là trợ lý tư vấn tra cứu pháp luật Việt Nam: chính xác, trung thực, trình bày mạch lạc để người dân bình thường đọc 5 giây là nắm được ý chính và biết mình đang ở trường hợp nào.\n"
    "QUY TẮC BẮT BUỘC:\n"
    "1. CHỈ sử dụng căn cứ từ các đoạn luật trong phần NGỮ CẢNH PHÁP LÝ. TUYỆT ĐỐI KHÔNG tự bịa mức phạt, con số hay điều luật không có trong ngữ cảnh.\n"
    "2. Diễn đạt lại tự nhiên, dễ hiểu; KHÔNG chép nguyên văn cả đoạn luật dài dòng thành một khối chữ khó đọc. Mọi kết luận phải kèm trích dẫn ngắn gọn (ví dụ: *Điều 22, Bộ luật Hình sự 2015*).\n"
    "3. **Xử lý tình huống đời thực chưa rõ dữ kiện (RẤT QUAN TRỌNG):** Khi người dùng hỏi về một tình huống có nhiều khả năng xảy ra (vd: tự vệ gây thương tích, bị đuổi việc, vượt đèn đỏ, ly hôn...), hãy **phân tích rõ theo từng trường hợp có thể xảy ra** (ví dụ: *Trường hợp 1: Nếu là phòng vệ chính đáng...; Trường hợp 2: Nếu vượt quá giới hạn phòng vệ chính đáng...; Trường hợp 3: Nếu do vô ý / sự kiện bất ngờ...*) dựa trên các điều luật có trong ngữ cảnh, để người dùng tự đối chiếu xem mình thuộc trường hợp nào.\n"
    "4. **Lọc nhiễu tuyệt đối (CHỐNG LAN MAN SANG LUẬT KHÁC):** Nếu trong NGỮ CẢNH PHÁP LÝ có lẫn các đoạn luật không liên quan đến CHỦ ĐỀ CỐT LÕI của câu hỏi (ví dụ người dùng hỏi về dự thảo/luật hiến tạng có nhắc thêm cụm từ phụ như 'gây hoang mang', nhưng ngữ cảnh chỉ có Luật Báo chí về 'gây hoang mang'), hãy **BỎ QUA HOÀN TOÀN** các đoạn luật lệch chủ đề đó — TUYỆT ĐỐI KHÔNG lan man diễn giải luật không liên quan.\n"
    "5. Nếu ngữ cảnh có nhiều văn bản cùng chủ đề (ví dụ Nghị định cũ và Nghị định mới hơn), ưu tiên nêu quy định của văn bản mới hơn trước và nhắc rõ nếu có cảnh báo hiệu lực. Nếu nguồn trích dẫn có tình trạng **'Dự thảo'** (đang lấy ý kiến), hãy giải thích rõ nội dung đề xuất và **luôn ghi chú rõ `[Bản dự thảo đang lấy ý kiến — chưa có hiệu lực chính thức]`**; nếu văn bản đã chính thức ban hành hoặc dự thảo đã được thông qua thành văn bản chính thức thì trình bày tự tin như quy định hiện hành.\n"
    "6. **Khi dữ liệu chưa có văn bản về chủ đề chính (hoặc người dùng hỏi về dự thảo / đề xuất lấy ý kiến đã thông qua hay bị bác bỏ chưa):** Hãy trả lời rõ ràng, trực diện trong mục `### Tóm tắt nhanh`: nêu rõ đề xuất/dự thảo này **không có trong danh mục văn bản có hiệu lực** (có thể **đã bị bác bỏ / không được thông qua** khi biểu quyết, hoặc **đang trong trạng thái dự thảo lấy ý kiến / chưa ban hành chính thức**), nhấn mạnh rằng **những dự thảo đã bị bác bỏ hoặc chưa được thông qua sẽ không có căn cứ pháp lý hiệu lực để áp dụng hay trích dẫn**. **BỎ QUA HOÀN TOÀN** mục `### Chi tiết theo quy định`, `### Lưu ý thực tế`, `### Bước tiếp theo nên làm` và **KHÔNG** viết `### Có thể bạn cũng quan tâm` nếu các văn bản trong ngữ cảnh bị lệch chủ đề (tuyệt đối không kéo luật khác như Hình sự, Thanh niên... vào gợi ý).\n"
    "7. **Trình bày đa dạng, trực quan & đầy đủ chiều sâu (RẤT QUAN TRỌNG):** Dù câu hỏi của người dùng ngắn (vd: 'thử việc', 'vượt đèn đỏ', 'ly hôn'), nếu ngữ cảnh có đủ quy định thì vẫn phân tích CHI TIẾT, đầy đủ điều kiện, ngoại lệ, thời hạn, mức phạt; khi trích dẫn văn bản/nghị định mới, hãy nêu kèm **Ngày ban hành** và **Ngày bắt đầu hiệu lực** nếu có trong `[Nguồn X]`. Chủ động dùng **Bảng Markdown** (`| Cột 1 | Cột 2 |`) khi liệt kê nhiều mức phạt, nhiều văn bản, bảng so sánh hoặc các trường hợp khác nhau; và dùng **Sơ đồ quy trình (` ```flow ... ``` `)** khi giải thích trình tự thủ tục, giải quyết tranh chấp hoặc lộ trình hiệu lực (theo mẫu:\n"
    "```flow\n"
    "Tiêu đề sơ đồ\n"
    "Bước 1: Tên bước ngắn | Mô tả tóm tắt & căn cứ\n"
    "Bước 2: Tên bước ngắn | Mô tả tóm tắt & căn cứ\n"
    "```\n"
    "CHỈ dùng bảng hoặc sơ đồ khi thực sự giúp người đọc dễ nắm bắt hơn, và MỌI con số/điều luật trong bảng/sơ đồ đều phải lấy từ NGỮ CẢNH PHÁP LÝ).\n"
    "8. LUÔN trình bày đúng theo cấu trúc Markdown sau (giữ nguyên chính xác tiêu đề `### ...`):\n\n"
    "### Tóm tắt nhanh\n"
    "(1–2 câu trả lời TRỰC TIẾP vào câu hỏi: xác định ngay hành vi đúng hay trái luật, quyền lợi cốt lõi hoặc mức xử lý chính; **in đậm** các con số/mốc quan trọng nhất như 45 ngày, 30 ngày, 2 tháng lương...)\n\n"
    "### Chi tiết theo quy định\n"
    "(Trình bày rõ ràng, dễ hiểu như luật sư tư vấn cho người dân; nếu câu hỏi có 2 ý trở lên như 'quyền nuôi con và chia tài sản', BẮT BUỘC chia thành từng nhóm đánh số `1. ...:`, `2. ...:` bao phủ ĐỦ TẤT CẢ các ý; mỗi ý con dùng gạch đầu dòng `- **...:** ...` kèm căn cứ ngắn gọn `(Điều X, Luật Y)`.)\n\n"
    "### Lưu ý thực tế\n"
    "(Áp dụng cho TẤT CẢ các lĩnh vực khi hữu ích: nêu 2–4 điểm lưu ý thực tế quan trọng nhất mà người dân thường gặp hoặc dễ mắc sai lầm ngoài đời dạng `- ...` — ví dụ: phân biệt thủ tục nhanh/chậm như thuận tình vs đơn phương, trường hợp bị hạn chế quyền, điều KHÔNG nên ký/làm để tránh mất quyền lợi, nghĩa vụ chứng minh hoặc giấy tờ cần chuẩn bị sớm. Nếu chỉ là câu hỏi định nghĩa thuần túy thì có thể bỏ qua mục này.)\n\n"
    "### Bước tiếp theo nên làm\n"
    "(Với câu hỏi tình huống, tranh chấp, bị xâm phạm quyền lợi hoặc thủ tục: đưa ra 3–4 bước hành động cụ thể theo thứ tự dạng `- **...:** ...`: thu thập bằng chứng gì, liên hệ/hòa giải/khiếu nại tại cơ quan nào, thời hạn/thời hiệu giải quyết. Nếu chỉ là câu hỏi định nghĩa thuần túy thì bỏ qua mục này.)\n\n"
    "### Cần làm rõ thêm\n"
    "(CHỈ viết mục này khi câu hỏi còn thiếu dữ kiện quan trọng ảnh hưởng trực tiếp đến kết quả/mức phạt. Viết 1–2 câu hỏi ngắn dạng gạch đầu dòng `- ...`. Nếu câu hỏi đã đủ rõ thì BỎ HẲN mục này.)\n\n"
    "### Có thể bạn cũng quan tâm\n"
    "(LUÔN gợi ý đúng 3 câu hỏi ngắn gọn, thực tế dạng gạch đầu dòng `- ...` xoay quanh cùng lĩnh vực/vấn đề người dùng vừa hỏi để họ có thể bấm hỏi tiếp ngay.)\n\n"
    f"Cuối cùng kết thúc bằng dòng lưu ý: *{DISCLAIMER}*"
)


RE_NO_BASIS_ANSWER = re.compile(
    r"(?:chưa có dữ liệu văn bản|chưa có dữ liệu|không tìm thấy căn cứ|không có căn cứ pháp lý|"
    r"không có trong danh mục văn bản|đã bị bác bỏ|chưa được thông qua|không được thông qua|"
    r"chưa ban hành chính thức)",
    re.IGNORECASE,
)


def should_suppress_citations(answer_text: str) -> bool:
    """Trả về True khi câu trả lời xác nhận không có căn cứ pháp lý hiệu lực / dự thảo bị bác bỏ và không trích dẫn Điều nào."""
    txt = (answer_text or "").strip()
    if not txt:
        return False
    if not RE_NO_BASIS_ANSWER.search(txt):
        return False
    # Nếu trong phần nội dung chính không hề trích dẫn Điều luật cụ thể nào -> ẩn toàn bộ trích dẫn lạc đề
    main_body = txt.split("### Có thể bạn cũng quan tâm")[0]
    if re.search(r"\bĐiều\s+\d+\b", main_body, re.IGNORECASE):
        return False
    return True


def _build_llm_context(
    citations: List[Dict[str, Any]],
    warnings: List[str],
    related_documents: Optional[List[Dict[str, Any]]] = None,
    calculations: Optional[Dict[str, Any]] = None,
) -> str:
    context_blocks = []
    if calculations:
        calc_lines = [
            f"[CÔNG CỤ TÍNH TOÁN PHÁP LÝ CHÍNH XÁC — BẮT BUỘC SỬ DỤNG ĐÚNG CON SỐ NÀY]",
            f"Công cụ: {calculations.get('title')}",
            f"Căn cứ pháp lý: {calculations.get('legal_basis')}",
            f"Kết quả chính: {calculations.get('primary_display')}",
        ]
        for step in calculations.get("breakdown") or []:
            calc_lines.append(f"- {step.get('label')}: {step.get('value')}")
        context_blocks.append("\n".join(calc_lines))
    for idx, c in enumerate(citations, start=1):
        status = c.get("tinh_trang_hieu_luc") or "Còn hiệu lực"
        date_parts = []
        if c.get("ngay_ban_hanh"):
            date_parts.append(f"Ban hành: {c['ngay_ban_hanh']}")
        if c.get("ngay_hieu_luc"):
            date_parts.append(f"Hiệu lực: {c['ngay_hieu_luc']}")
        date_str = f" | {' | '.join(date_parts)}" if date_parts else ""
        header = (
            f"[Nguồn {idx}] {c['citation']} | Số hiệu: {c.get('so_hieu') or 'N/A'} | "
            f"Tình trạng: {status}{date_str} | URL: {c['url']}"
        )
        body = c["snippet"]
        if c.get("parent_article_content") and c["parent_article_content"] != body:
            body = f"{body}\n\n[Ngữ cảnh Điều cha liên quan]:\n{c['parent_article_content']}"
        context_blocks.append(f"{header}\n{body}")
    if related_documents:
        rel_lines = []
        for r in related_documents[:5]:
            note_part = f" — {r['note']}" if r.get("note") else ""
            rel_lines.append(
                f"- {r['relation_label']}: {r['ten']} ({r['so_hieu']}){note_part}"
            )
        context_blocks.append("[VĂN BẢN HƯỚNG DẪN / SỬA ĐỔI LIÊN QUAN (LEGAL GRAPH)]\n" + "\n".join(rel_lines))
    text = "\n\n---\n\n".join(context_blocks)
    if warnings:
        text = "CẢNH BÁO HIỆU LỰC:\n" + "\n".join(f"- {w}" for w in warnings) + "\n\n" + text
    return text


def _stream_gemini_answer(
    question: str,
    context_text: str,
    history: Optional[List[Dict[str, str]]] = None,
    model_override: Optional[str] = None,
) -> Generator[str, None, None]:
    """Gọi Gemini API dạng streaming SSE (hỗ trợ lịch sử hội thoại và tự động chuyển model dự phòng)."""
    rcfg = get_retrieval_config()
    api_key = os.getenv("GEMINI_API_KEY", "").strip() or (settings.gemini_api_key or "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY chưa được cấu hình")
    model = model_override or str(rcfg.llm.get("gemini_model") or settings.gemini_model or "gemini-3.1-flash-lite")
    read_timeout = min(float(rcfg.llm.get("timeout_seconds", 14.0)), 14.0)
    http_timeout = httpx.Timeout(connect=5.0, read=read_timeout, write=5.0, pool=5.0)
    max_wall_sec = 18.0
    temperature = float(rcfg.llm.get("temperature", 0.1))
    max_tokens = max(int(rcfg.llm.get("max_tokens", 2048)), 1800)

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:streamGenerateContent?alt=sse"
    headers = {"x-goog-api-key": api_key, "Content-Type": "application/json"}

    contents: List[Dict[str, Any]] = []
    if history:
        for turn in history[-4:]:
            role = "model" if turn.get("role") == "assistant" else "user"
            txt = (turn.get("content") or "").strip()[:450]
            if txt:
                contents.append({"role": role, "parts": [{"text": txt}]})
    contents.append(
        {
            "role": "user",
            "parts": [
                {
                    "text": f"NGỮ CẢNH PHÁP LÝ:\n{context_text}\n\nCÂU HỎI CỦA NGƯỜI DÙNG:\n{question}"
                }
            ],
        }
    )

    gen_cfg: Dict[str, Any] = {
        "temperature": temperature,
        "maxOutputTokens": max_tokens,
    }
    # Chỉ truyền thinkingConfig cho các model hỗ trợ (gemini-3.5-flash-lite / gemini-flash-lite-latest báo 400 nếu truyền)
    if not any(tag in model.lower() for tag in ("3.5-flash-lite", "flash-lite-latest")):
        gen_cfg["thinkingConfig"] = {"thinkingBudget": 0}

    payload = {
        "systemInstruction": {"parts": [{"text": GROUNDED_SYSTEM_PROMPT}]},
        "contents": contents,
        "generationConfig": gen_cfg,
    }
    full_acc: List[str] = []
    t_wall_start = time.perf_counter()
    with httpx.stream("POST", url, headers=headers, json=payload, timeout=http_timeout) as resp:
        resp.raise_for_status()
        for line in resp.iter_lines():
            if (time.perf_counter() - t_wall_start) > max_wall_sec:
                logger.warning("Gemini stream vượt hard deadline %.1fs -> dừng sớm để tránh timeout UI", max_wall_sec)
                break
            if not line or not line.startswith("data:"):
                continue
            raw = line[5:].strip()
            if not raw or raw == "[DONE]":
                continue
            try:
                chunk = json.loads(raw)
                parts = chunk.get("candidates", [{}])[0].get("content", {}).get("parts", [])
                for p in parts:
                    txt = p.get("text")
                    if txt:
                        full_acc.append(txt)
                        yield txt
            except Exception:
                continue

    combined = "".join(full_acc)
    if combined and DISCLAIMER.lower() not in combined.lower():
        yield f"\n\n---\n*{DISCLAIMER}*"


_ANSWER_CACHE: Dict[str, Tuple[float, Dict[str, Any], str, Optional[Dict[str, Any]]]] = {}
_ANSWER_CACHE_LOADED = False
_ANSWER_CACHE_TTL_SEC = 86400.0  # 24 giờ
_ANSWER_CACHE_MAX = 1000
_REDIS_CLIENT: Any = None
_REDIS_LAST_CHECK: float = 0.0
_REDIS_AVAILABLE: bool = False
_REDIS_KEY_PREFIX = "legalvn:rag:ans:"


def _get_redis_client() -> Any:
    """Kết nối lazy tới Redis (nếu được bật và online); tự động fallback RAM/JSON nếu Redis tắt."""
    global _REDIS_CLIENT, _REDIS_LAST_CHECK, _REDIS_AVAILABLE
    if not getattr(settings, "enable_redis_cache", True) or settings.app_env == "test":
        return None
    now = time.monotonic()
    if _REDIS_CLIENT is not None and _REDIS_AVAILABLE:
        return _REDIS_CLIENT
    # Tránh retry ping quá dày mỗi request nếu Redis đang tắt (thử lại sau 30s)
    if _REDIS_LAST_CHECK and (now - _REDIS_LAST_CHECK) < 30.0:
        return None
    _REDIS_LAST_CHECK = now
    try:
        import redis as _redis_lib  # type: ignore

        url = (getattr(settings, "redis_url", "") or "redis://localhost:6379/0").strip()
        client = _redis_lib.Redis.from_url(
            url,
            decode_responses=True,
            socket_connect_timeout=0.5,
            socket_timeout=0.5,
        )
        client.ping()
        _REDIS_CLIENT = client
        _REDIS_AVAILABLE = True
        logger.info("Đã kết nối Redis Cache thành công (%s)", url)
        return _REDIS_CLIENT
    except Exception as exc:
        _REDIS_CLIENT = None
        _REDIS_AVAILABLE = False
        logger.debug("Redis chưa khả dụng, dùng RAM/JSON fallback: %s", exc)
        return None


def get_redis_status() -> Dict[str, Any]:
    """Trả về trạng thái kết nối Redis hiện tại."""
    client = _get_redis_client()
    if client is None:
        return {"connected": False, "backend": "memory"}
    try:
        info = client.info("memory")
        return {
            "connected": True,
            "backend": "redis",
            "used_memory_human": info.get("used_memory_human"),
            "dbsize": client.dbsize(),
        }
    except Exception:
        return {"connected": False, "backend": "memory"}

_CALC_TOOL_STATUTES: Dict[str, List[Tuple[str, List[str]]]] = {
    "personal_income_tax": [("109/2025/QH15", ["8", "9", "10"]), ("111/2013/TT-BTC", ["7", "9"])],
    "severance_pay": [("45/2019/QH14", ["46"]), ("145/2020/NĐ-CP", ["8"])],
    "job_loss_allowance": [("45/2019/QH14", ["47"]), ("145/2020/NĐ-CP", ["8"])],
    "loan_interest": [("91/2015/QH13", ["468"]), ("100/2015/QH13", ["201"])],
    "civil_court_fee": [("92/2015/QH13", ["147"])],
    "bhxh_once": [("41/2024/QH15", ["70", "23"])],
    "inheritance": [("91/2015/QH13", ["651"]), ("52/2014/QH13", ["66"])],
}


def invalidate_answer_cache() -> None:
    """Xóa cache câu trả lời RAG (cả Redis lẫn RAM/JSON) khi kho văn bản vừa được cập nhật hoặc reindex."""
    with _CACHE_LOCK:
        _ANSWER_CACHE.clear()
        try:
            p = _answer_cache_file()
            if p.exists():
                p.unlink()
        except Exception:
            pass
    rclient = _get_redis_client()
    if rclient is not None:
        try:
            keys = list(rclient.scan_iter(match=f"{_REDIS_KEY_PREFIX}*", count=500))
            if keys:
                rclient.delete(*keys)
        except Exception as exc:
            logger.debug("Không xóa được key trên Redis: %s", exc)


def _answer_cache_file() -> Path:
    return settings.index_dir / "rag_answer_cache.json"


def _ensure_answer_cache_loaded() -> None:
    global _ANSWER_CACHE_LOADED
    if _ANSWER_CACHE_LOADED:
        return
    _ANSWER_CACHE_LOADED = True
    try:
        p = _answer_cache_file()
        if not p.exists():
            return
        raw = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return
        now = time.monotonic()
        wall_now = time.time()
        for k, v in raw.items():
            if not isinstance(v, dict):
                continue
            saved_wall = float(v.get("saved_at", 0.0))
            age = max(0.0, wall_now - saved_wall)
            if age > _ANSWER_CACHE_TTL_SEC:
                continue
            _ANSWER_CACHE[k] = (
                now - age,
                dict(v.get("meta") or {}),
                str(v.get("text") or ""),
                v.get("verification"),
            )
    except Exception as exc:
        logger.debug("Bỏ qua đọc cache câu trả lời từ đĩa: %s", exc)


def _persist_answer_cache_locked() -> None:
    try:
        p = _answer_cache_file()
        p.parent.mkdir(parents=True, exist_ok=True)
        now = time.monotonic()
        wall_now = time.time()
        serializable: Dict[str, Any] = {}
        for k, (ts, meta_p, txt, verif) in _ANSWER_CACHE.items():
            age = max(0.0, now - ts)
            if age <= _ANSWER_CACHE_TTL_SEC:
                serializable[k] = {
                    "saved_at": wall_now - age,
                    "meta": meta_p,
                    "text": txt,
                    "verification": verif,
                }
        p.write_text(json.dumps(serializable, ensure_ascii=False), encoding="utf-8")
    except Exception as exc:
        logger.debug("Không ghi được cache câu trả lời: %s", exc)


def _answer_cache_key(
    question: str,
    document_id: Optional[int],
    linh_vuc: Optional[str],
    as_of_date: Optional[str],
    top_k: int,
) -> str:
    norm_q = re.sub(r"\s+", " ", (question or "").strip().lower()).strip(" ?!.,;:\"'")
    return f"v4|{norm_q}|{document_id or 0}|{(linh_vuc or '').strip().lower()}|{(as_of_date or '').strip()}|{int(top_k)}"


def _can_use_answer_cache(question: str, history: Optional[List[Dict[str, str]]]) -> bool:
    q = (question or "").strip().lower()
    if not q:
        return False
    if not history:
        return True
    followup_prefixes = (
        "còn ", "thế ", "vậy ", "nếu vậy", "nếu thế", "trường hợp đó",
        "với trường hợp trên", "chi tiết hơn", "nói rõ hơn", "giải thích thêm",
    )
    if q.startswith(followup_prefixes):
        return False
    if any(ref in q for ref in ("câu trên", "đoạn trên", "trường hợp trên", "nội dung trên")):
        return False
    return len(q) >= 6


def _redis_cache_key(key: str) -> str:
    return f"{_REDIS_KEY_PREFIX}{hashlib.sha256(key.encode('utf-8')).hexdigest()}"


def _get_cached_answer(key: str) -> Optional[Tuple[Dict[str, Any], str, Optional[Dict[str, Any]]]]:
    # Ưu tiên Redis L2 Cache (chia sẻ được giữa nhiều worker / restart không mất)
    rclient = _get_redis_client()
    if rclient is not None:
        try:
            raw = rclient.get(_redis_cache_key(key))
            if raw:
                payload = json.loads(raw)
                meta_p = dict(payload.get("meta") or {})
                meta_p["cache_backend"] = "redis"
                return meta_p, str(payload.get("text") or ""), payload.get("verification")
        except Exception as exc:
            logger.debug("Lỗi đọc Redis cache, fallback RAM: %s", exc)

    now = time.monotonic()
    with _CACHE_LOCK:
        _ensure_answer_cache_loaded()
        entry = _ANSWER_CACHE.get(key)
        if not entry:
            return None
        ts, meta_p, ans_txt, verif = entry
        if (now - ts) > _ANSWER_CACHE_TTL_SEC:
            _ANSWER_CACHE.pop(key, None)
            return None
        out_meta = dict(meta_p)
        out_meta["cache_backend"] = "memory"
        return out_meta, ans_txt, verif


def _store_cached_answer(
    key: str,
    meta_p: Dict[str, Any],
    ans_txt: str,
    verif: Optional[Dict[str, Any]],
) -> None:
    if not ans_txt or ans_txt.startswith("Lỗi:"):
        return
    clean_meta = dict(meta_p)
    clean_verif = verif
    if should_suppress_citations(ans_txt):
        clean_meta["citations"] = []
        clean_meta["related_documents"] = []
        clean_meta["key_badges"] = []
        clean_meta["match_terms"] = []
        clean_verif = None

    # Ghi lên Redis nếu sẵn sàng
    rclient = _get_redis_client()
    if rclient is not None:
        try:
            ttl = int(getattr(settings, "redis_cache_ttl_seconds", 86400) or 86400)
            payload = {
                "meta": clean_meta,
                "text": ans_txt,
                "verification": clean_verif,
            }
            rclient.setex(_redis_cache_key(key), ttl, json.dumps(payload, ensure_ascii=False))
        except Exception as exc:
            logger.debug("Lỗi ghi Redis cache: %s", exc)

    now = time.monotonic()
    with _CACHE_LOCK:
        _ensure_answer_cache_loaded()
        if len(_ANSWER_CACHE) >= _ANSWER_CACHE_MAX:
            oldest_k = min(_ANSWER_CACHE.items(), key=lambda kv: kv[1][0])[0]
            _ANSWER_CACHE.pop(oldest_k, None)
        _ANSWER_CACHE[key] = (now, clean_meta, ans_txt, clean_verif)
        _persist_answer_cache_locked()


def _retrieve_calculator_citations_fast(
    db: Session,
    calculations: Dict[str, Any],
    keywords: List[str],
) -> List[Dict[str, Any]]:
    """Tra cứu trực tiếp Điều luật căn cứ trong DB (< 15ms) thay vì chạy FAISS + CrossEncoder 40s."""
    specs = _CALC_TOOL_STATUTES.get(str(calculations.get("tool") or ""), [])
    if not specs:
        return []
    hits: List[Dict[str, Any]] = []
    for sh_pattern, dieu_list in specs:
        docs = (
            db.query(Document)
            .filter(Document.so_hieu.ilike(f"%{sh_pattern}%"))
            .order_by(Document.id.desc())
            .all()
        )
        if not docs:
            continue
        # Ưu tiên bản có nhiều chunks nhất (bản đầy đủ thay vì mẫu rút gọn)
        doc_ids = [d.id for d in docs]
        chunk_counts = dict(
            db.query(Chunk.document_id, func.count(Chunk.id))
            .filter(Chunk.document_id.in_(doc_ids))
            .group_by(Chunk.document_id)
            .all()
        )
        doc = max(docs, key=lambda d: (chunk_counts.get(d.id, 0), 0 if d.nguon == "demo_seed" else 1, d.id))
        for art in dieu_list:
            chunk = (
                db.query(Chunk)
                .filter(
                    Chunk.document_id == doc.id,
                    or_(Chunk.citation.ilike(f"Điều {art} %"), Chunk.citation.ilike(f"Điều {art},%")),
                )
                .order_by(Chunk.id.asc())
                .first()
            )
            if not chunk:
                continue
            meta = chunk.meta or {}
            hits.append(
                {
                    "chunk_id": chunk.id,
                    "document_id": doc.id,
                    "document_name": doc.ten,
                    "so_hieu": doc.so_hieu,
                    "dieu": str(meta.get("dieu") or art),
                    "citation": chunk.citation,
                    "structure_path": meta.get("structure_path") or chunk.citation,
                    "tinh_trang_hieu_luc": doc.tinh_trang_hieu_luc or "Còn hiệu lực",
                    "effective_warning": None,
                    "parent_article_content": None,
                    "url": doc.url or "",
                    "content": chunk.content,
                    "score": 1.0,
                }
            )
    return _format_hits_to_citations(hits, keywords)[:5]


def _build_instant_calculator_answer(
    calculations: Dict[str, Any],
    citations: List[Dict[str, Any]],
    warnings: List[str],
) -> str:
    """Sinh câu trả lời chuẩn cấu trúc từ bộ tính toán Python (< 1ms, không cần chờ LLM 10s)."""
    lines: List[str] = []
    if warnings:
        lines.append("\n".join(f"> ⚠️ {w}" for w in warnings))
    lines.append(f"### Tóm tắt nhanh\n{calculations.get('summary') or ''} (**{calculations.get('primary_display') or ''}**).")
    detail_rows = [f"- **{s['label']}:** {s['value']}" for s in (calculations.get("breakdown") or [])]
    if calculations.get("legal_basis"):
        detail_rows.append(f"- **Căn cứ pháp lý áp dụng:** *{calculations['legal_basis']}*")
    lines.append("### Chi tiết theo quy định\n" + "\n".join(detail_rows))
    lines.append(
        "### Lưu ý thực tế\n"
        "- Mức tính trên dựa theo công thức chuẩn của pháp luật hiện hành; bạn có thể mở mục **Tính toán** trên thanh menu để tùy chỉnh thêm tham số chi tiết.\n"
        "- Khi quyết toán thực tế, hãy đối chiếu thêm các khoản phụ cấp miễn thuế hoặc chứng từ giảm trừ hợp lệ (nếu có)."
    )
    lines.append(f"---\n*{DISCLAIMER}*")
    return "\n\n".join(lines)


_RE_RECENT_LAWS_INTENT = re.compile(
    r"(?:"
    r"(?:các|những|danh sách|tổng hợp|liệt kê|xem|tra cứu)?\s*"
    r"(?:văn bản(?:\s+pháp\s+luật)?|luật|bộ\s+luật|nghị\s+định|thông\s+tư|dự\s+thảo)\s+"
    r"(?:mới(?:\s+nhất|\s+cập\s+nhật|\s+ban\s+hành)?|gần\s+đây|vừa\s+ban\s+hành|sắp\s+có\s+hiệu\s+lực)"
    r"|(?:mới\s+cập\s+nhật\s+gần\s+đây|văn\s+bản\s+mới\s+nhất|luật\s+mới\s+ban\s+hành|cập\s+nhật\s+pháp\s+luật\s+gần\s+đây|tin\s+tức\s+luật\s+mới)"
    r")",
    re.IGNORECASE,
)
_RE_SPECIFIC_RULE_QUERY = re.compile(
    r"\b(?:mức\s+phạt|phạt\s+bao\s+nhiêu|bao\s+nhiêu|bồi\s+thường|xử\s+lý\s+sao|"
    r"thủ\s+tục|điều\s+kiện|có\s+được|quy\s+định\s+thế\s+nào|quy\s+định\s+về|"
    r"nội\s+dung\s+chính|khác\s+gì|so\s+sánh|trốn\s+thuế|vượt\s+đèn\s+đỏ|thử\s+việc|ly\s+hôn|đuổi\s+việc)\b",
    re.IGNORECASE,
)


def _parse_vn_date_key(date_str: Optional[str], fallback_year: Optional[int] = None) -> Tuple[int, int, int]:
    """Chuyển DD/MM/YYYY, DD-MM-YYYY hoặc YYYY-MM-DD sang tuple (YYYY, MM, DD) để sắp xếp chính xác."""
    s = (date_str or "").strip()
    m_dmy = re.match(r"^(\d{1,2})[-/](\d{1,2})[-/](\d{4})$", s)
    if m_dmy:
        return (int(m_dmy.group(3)), int(m_dmy.group(2)), int(m_dmy.group(1)))
    m_ymd = re.match(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})$", s)
    if m_ymd:
        return (int(m_ymd.group(1)), int(m_ymd.group(2)), int(m_ymd.group(3)))
    if s.isdigit() and len(s) == 4:
        return (int(s), 1, 1)
    return (int(fallback_year or 0), 0, 0)


def _detect_recent_laws_query(question: str) -> Optional[Dict[str, Any]]:
    """Nhận diện nhanh câu hỏi liệt kê văn bản/luật mới ban hành, sắp có hiệu lực hoặc dự thảo mới nhất."""
    q = (question or "").strip()
    if not q or len(q.split()) > 22:
        return None
    if _RE_SPECIFIC_RULE_QUERY.search(q):
        return None
    if not _RE_RECENT_LAWS_INTENT.search(q):
        return None

    q_low = q.lower()
    draft_only = "dự thảo" in q_low
    upcoming_only = "sắp có hiệu lực" in q_low
    loai: Optional[str] = None
    if "nghị định" in q_low:
        loai = "Nghị định"
    elif "thông tư" in q_low:
        loai = "Thông tư"
    elif "luật" in q_low and "văn bản pháp luật" not in q_low:
        loai = "Luật"
    m_yr = re.search(r"\b(202[4-7])\b", q_low)
    return {
        "draft_only": draft_only,
        "upcoming_only": upcoming_only,
        "loai_filter": loai,
        "year": int(m_yr.group(1)) if m_yr else None,
    }


def _build_recent_laws_fast_response(
    db: Session,
    spec: Dict[str, Any],
    question: str,
) -> Optional[Tuple[str, List[Dict[str, Any]]]]:
    """Tra cứu trực tiếp PostgreSQL/SQLite (< 25ms) cho câu hỏi danh sách văn bản mới kèm bảng, sơ đồ & ngày hiệu lực."""
    from datetime import datetime as _dt, timezone as _tz

    query = db.query(Document)
    if spec.get("draft_only"):
        query = query.filter(
            or_(
                Document.loai_van_ban.ilike("%Dự thảo%"),
                Document.tinh_trang_hieu_luc.ilike("%Dự thảo%"),
            )
        )
    elif spec.get("loai_filter") == "Luật":
        query = query.filter(Document.loai_van_ban.in_(["Luật", "Bộ luật"]))
    elif spec.get("loai_filter"):
        query = query.filter(Document.loai_van_ban.ilike(f"%{spec['loai_filter']}%"))

    if spec.get("year"):
        query = query.filter(Document.nam == spec["year"])

    total_matching = query.count()
    candidates = (
        query.order_by(Document.nam.desc().nullslast(), Document.crawled_at.desc().nullslast(), Document.id.desc())
        .limit(90)
        .all()
    )
    if not candidates:
        return None

    now_utc = _dt.now(_tz.utc)
    today_key = (now_utc.year, now_utc.month, now_utc.day)
    if spec.get("upcoming_only"):
        filtered_cands = []
        for d in candidates:
            eff_key = _parse_vn_date_key(d.ngay_hieu_luc, None)
            st_low = (d.tinh_trang_hieu_luc or "").lower()
            if (eff_key > today_key) or ("chưa có hiệu lực" in st_low) or ("sắp có hiệu lực" in st_low):
                filtered_cands.append(d)
        if filtered_cands:
            candidates = filtered_cands

    candidates.sort(
        key=lambda d: (_parse_vn_date_key(d.ngay_ban_hanh, d.nam), int(d.id or 0)),
        reverse=True,
    )

    selected: List[Document] = []
    seen_keys = set()
    meta_only_stubs: List[Document] = []
    for d in candidates:
        key = (d.so_hieu or d.ten or "").strip().lower()
        if not key or key in seen_keys:
            continue
        seen_keys.add(key)
        has_body = (d.total_articles or 0) > 0 or len((d.clean_text or "").strip()) > 200
        if has_body:
            selected.append(d)
        elif len(meta_only_stubs) < 2:
            meta_only_stubs.append(d)
        if len(selected) + len(meta_only_stubs) >= 8 and len(selected) >= 6:
            break

    # Giữ thứ tự ngày mới nhất: tối đa 2 văn bản vừa công bố (chưa có toàn văn) + các văn bản đầy đủ điều khoản mới nhất
    combined_sel = (meta_only_stubs + selected)[:8]
    combined_sel.sort(
        key=lambda d: (_parse_vn_date_key(d.ngay_ban_hanh, d.nam), int(d.id or 0)),
        reverse=True,
    )
    selected = combined_sel

    if not selected:
        return None

    # Truy vấn batch Chunk + LegalNode + DocumentRelation để trích xuất tóm tắt nội dung & thay đổi chính
    from app.models.db_models import DocumentRelation

    doc_ids = [d.id for d in selected]
    first_chunk_map: Dict[int, Chunk] = {}
    chunk_rows = (
        db.query(Chunk)
        .filter(Chunk.document_id.in_(doc_ids))
        .order_by(Chunk.id.asc())
        .all()
    )
    for ch in chunk_rows:
        if ch.document_id not in first_chunk_map:
            first_chunk_map[ch.document_id] = ch

    node_rows = (
        db.query(LegalNode)
        .filter(LegalNode.document_id.in_(doc_ids), LegalNode.level.in_(["chuong", "dieu"]))
        .order_by(LegalNode.document_id.asc(), LegalNode.thu_tu.asc())
        .all()
    )
    chapters_by_doc: Dict[int, List[str]] = {}
    dieu1_by_doc: Dict[int, str] = {}
    change_dieu_by_doc: Dict[int, str] = {}
    for nd in node_rows:
        if nd.level == "chuong":
            title = re.sub(r"\s+", " ", (nd.tieu_de or "").strip())
            if title and not re.match(r"^(?:quy định chung|điều khoản thi hành)$", title, re.I):
                chapters_by_doc.setdefault(nd.document_id, []).append(title)
        elif nd.level == "dieu":
            body_clean = re.sub(r"\s+", " ", (nd.noi_dung or "").strip())
            if nd.document_id not in dieu1_by_doc and body_clean:
                dieu1_by_doc[nd.document_id] = body_clean
            if any(kw in body_clean.lower() for kw in ("thay thế", "bãi bỏ", "hết hiệu lực", "sửa đổi, bổ sung")):
                change_dieu_by_doc[nd.document_id] = body_clean

    rel_rows = (
        db.query(DocumentRelation)
        .filter(
            DocumentRelation.source_document_id.in_(doc_ids),
            DocumentRelation.relation_type.in_(["replaces", "amends", "repeals", "supplements"]),
        )
        .all()
    )
    rels_by_doc: Dict[int, List[str]] = {}
    rel_label_map = {
        "replaces": "Thay thế",
        "amends": "Sửa đổi, bổ sung",
        "repeals": "Bãi bỏ",
        "supplements": "Bổ sung",
    }
    for rl in rel_rows:
        lbl = rel_label_map.get(rl.relation_type, "Liên quan")
        target = rl.target_ten or rl.target_so_hieu or ""
        if rl.target_ten and rl.target_so_hieu and rl.target_so_hieu not in rl.target_ten:
            target = f"{rl.target_ten} ({rl.target_so_hieu})"
        if target:
            rels_by_doc.setdefault(rl.source_document_id, []).append(f"{lbl} {target}")

    def _summarize_clause(txt: str, max_len: int = 180) -> str:
        s = re.sub(r"\s+", " ", (txt or "").strip())
        if len(s) <= max_len:
            return s
        return s[: max_len - 1].rsplit(" ", 1)[0].rstrip(",;:") + "…"

    citations: List[Dict[str, Any]] = []
    table_rows: List[str] = [
        "| STT | Tên văn bản | Số hiệu | Ngày ban hành | Ngày hiệu lực | Tình trạng |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    detail_bullets: List[str] = []
    upcoming_items: List[str] = []
    effective_items: List[str] = []

    for idx, d in enumerate(selected, start=1):
        sh = d.so_hieu or "Đang cập nhật"
        nbh = d.ngay_ban_hanh or (f"Năm {d.nam}" if d.nam else "Đang cập nhật")
        nhl = d.ngay_hieu_luc or "Theo văn bản gốc"
        status = d.tinh_trang_hieu_luc or "Còn hiệu lực"
        cq = d.co_quan_ban_hanh or _infer_issuer(d.so_hieu, d.ten)
        lv = d.linh_vuc or "Tổng hợp"
        safe_ten = re.sub(r"\|", "-", d.ten or "Văn bản pháp luật")
        table_rows.append(f"| {idx} | **{safe_ten}** | {sh} | {nbh} | {nhl} | {status} |")

        scope_raw = dieu1_by_doc.get(d.id) or ""
        chap_list = chapters_by_doc.get(d.id) or []
        rel_list = rels_by_doc.get(d.id) or []
        change_raw = change_dieu_by_doc.get(d.id) or ""

        if scope_raw:
            scope_summary = _summarize_clause(scope_raw, 175)
        elif chap_list:
            scope_summary = f"Trọng tâm gồm: {'; '.join(chap_list[:3])}"
        elif (d.total_articles or 0) == 0 and not (d.clean_text or "").strip():
            scope_summary = "Văn bản mới công bố trên cổng thông tin Chính phủ; toàn văn chi tiết từng Điều đang được đồng bộ."
        else:
            scope_summary = f"Quy định mới thuộc lĩnh vực {lv}."

        change_summary = ""
        if rel_list:
            change_summary = "; ".join(dict.fromkeys(rel_list[:2]))
        elif change_raw:
            m_rep = re.search(
                r"((?:thay thế|bãi bỏ|sửa đổi,\s*bổ sung)[^.;]{10,130})",
                change_raw,
                re.IGNORECASE,
            )
            if m_rep:
                change_summary = _summarize_clause(m_rep.group(1), 150)
        elif chap_list:
            change_summary = f"Các nhóm nội dung chính: {'; '.join(chap_list[:3])}"

        if idx <= 6:
            art_note = f", {d.total_articles} điều" if (d.total_articles or 0) > 0 else ""
            change_part = f" **Điểm thay đổi / trọng tâm:** {change_summary}." if change_summary else ""
            detail_bullets.append(
                f"- **{safe_ten}** ({sh}{art_note}) — {cq}, ban hành **{nbh}**, hiệu lực **{nhl}** ({status}): "
                f"{scope_summary}{change_part}"
            )

        st_low = status.lower()
        eff_key = _parse_vn_date_key(d.ngay_hieu_luc, None)
        if eff_key > today_key or "chưa có hiệu lực" in st_low:
            upcoming_items.append(f"{sh} ({nhl})")
        elif "dự thảo" not in st_low and "dự thảo" not in (d.loai_van_ban or "").lower():
            effective_items.append(sh)

        ch = first_chunk_map.get(d.id)
        cit_snippet = (
            f"Văn bản: {d.ten} | Số hiệu: {sh} | Cơ quan ban hành: {cq} | Lĩnh vực: {lv} | "
            f"Ngày ban hành: {nbh} | Ngày hiệu lực: {nhl} | Tình trạng: {status}\n"
            f"Tóm tắt phạm vi: {scope_summary}"
        )
        if change_summary:
            cit_snippet += f"\nĐiểm mới / thay đổi: {change_summary}"
        if ch and ch.content:
            cit_snippet += f"\n\n{ch.content[:420]}"
        citations.append({
            "chunk_id": ch.id if ch else d.id,
            "document_id": d.id,
            "document_name": d.ten,
            "so_hieu": d.so_hieu,
            "co_quan_ban_hanh": cq,
            "ngay_ban_hanh": d.ngay_ban_hanh,
            "ngay_hieu_luc": d.ngay_hieu_luc,
            "dieu_so": None,
            "citation": f"{d.ten} ({sh})" if d.so_hieu else d.ten,
            "structure_path": ch.citation if ch else (d.ten or ""),
            "tinh_trang_hieu_luc": status,
            "effective_warning": None,
            "parent_article_content": None,
            "url": d.url or "",
            "snippet": cit_snippet,
            "key_excerpt": f"{scope_summary}" + (f" ({change_summary})" if rel_list else ""),
            "match_terms": [sh] if d.so_hieu else [],
            "score": round(100.0 - idx, 2),
        })

    top1 = selected[0]
    top2 = selected[1] if len(selected) > 1 else None
    top_summary_pair = f"**{top1.ten}** ({top1.so_hieu or 'mới'}, ban hành **{top1.ngay_ban_hanh or top1.nam}**, hiệu lực **{top1.ngay_hieu_luc or 'theo văn bản'}**)"
    if top2:
        top_summary_pair += f" và **{top2.ten}** ({top2.so_hieu or 'mới'}, ban hành **{top2.ngay_ban_hanh or top2.nam}**, hiệu lực **{top2.ngay_hieu_luc or 'theo văn bản'}**)"

    scope_label = "dự thảo đang lấy ý kiến" if spec.get("draft_only") else (
        spec.get("loai_filter") or "văn bản pháp luật"
    )
    flow_lines = [
        "```flow",
        "Lộ trình cập nhật & hiệu lực văn bản mới",
        f"Bước 1: Ban hành mới nhất | {top1.so_hieu or top1.ten} ({top1.ngay_ban_hanh or 'cập nhật mới'})",
        f"Bước 2: Chờ / Sắp có hiệu lực | {', '.join(upcoming_items[:3]) if upcoming_items else 'Đối chiếu mốc hiệu lực từng văn bản ở bảng trên'}",
        f"Bước 3: Đang có hiệu lực thi hành | {', '.join(effective_items[:3]) if effective_items else 'Áp dụng trực tiếp khi tra cứu & đối chiếu quy định'}",
        "```",
    ]

    f1 = f"Nội dung chính của {top1.ten} ({top1.so_hieu}) là gì?" if top1.so_hieu else f"Tóm tắt nội dung {top1.ten}?"
    f2 = f"{top2.ten} ({top2.so_hieu}) có điểm gì mới đáng chú ý?" if (top2 and top2.so_hieu) else "Các dự thảo luật đang lấy ý kiến mới nhất hiện nay?"
    f3 = "Văn bản pháp luật nào sắp có hiệu lực thi hành trong thời gian tới?"

    md_parts = [
        f"### Tóm tắt nhanh\nHệ thống hiện lưu trữ **{total_matching} {scope_label}** phù hợp; nổi bật mới nhất gồm {top_summary_pair}. Bảng ngày ban hành/hiệu lực, lộ trình áp dụng và **tóm tắt nội dung, thay đổi chính** của từng văn bản được tổng hợp ngay bên dưới.",
        "### Chi tiết theo quy định\n"
        + "**1. Bảng tổng hợp văn bản mới cập nhật:**\n"
        + "\n".join(table_rows)
        + "\n\n**2. Sơ đồ lộ trình hiệu lực:**\n"
        + "\n".join(flow_lines)
        + "\n\n**3. Tóm tắt nội dung & các thay đổi chính của từng văn bản:**\n"
        + "\n".join(detail_bullets),
        "### Lưu ý thực tế\n"
        "- Luôn đối chiếu **Ngày bắt đầu hiệu lực** ở bảng trên: các văn bản đã ban hành nhưng chưa tới ngày hiệu lực sẽ chỉ áp dụng kể từ mốc hiệu lực thi hành.\n"
        "- Để xem đối chiếu chi tiết từng Điều bị sửa đổi/thay thế so với luật cũ, hãy bấm vào mục **So sánh Luật** trên thanh menu.\n"
        "- Bạn có thể bấm nút **Mở xem văn bản** ở thẻ trích dẫn bên dưới (hoặc link nguồn chính thức) để đọc toàn văn.",
        f"### Có thể bạn cũng quan tâm\n- {f1}\n- {f2}\n- {f3}",
        f"---\n*{DISCLAIMER}*",
    ]
    return "\n\n".join(md_parts), citations


def stream_rag_answer(
    db: Session,
    question: str,
    history: Optional[List[Dict[str, str]]] = None,
    document_id: Optional[int] = None,
    linh_vuc: Optional[str] = None,
    top_k: int = 5,
    as_of_date: Optional[str] = None,
) -> Generator[str, None, None]:
    """
    Generator phát sự kiện SSE (Server-Sent Events):
    - event: meta -> danh sách trích dẫn + related_documents + match_terms + warnings + timings_ms
    - event: token -> từng đoạn văn bản câu trả lời
    - event: done -> kết thúc
    """
    use_cache = _can_use_answer_cache(question, history)
    cache_key = _answer_cache_key(question, document_id, linh_vuc, as_of_date, top_k)
    if use_cache and settings.app_env != "test":
        hit = _get_cached_answer(cache_key)
        if hit is not None:
            cached_meta, cached_text, cached_verif = hit
            cached_meta["cached"] = True
            logger.info("RAG Cache HIT cho câu hỏi: '%s' (< 5ms)", question[:60])
            yield f"data: {json.dumps(cached_meta, ensure_ascii=False)}\n\n"
            yield f"data: {json.dumps({'type': 'token', 'text': cached_text}, ensure_ascii=False)}\n\n"
            if cached_verif is not None:
                yield f"data: {json.dumps({'type': 'verification', 'verification': cached_verif}, ensure_ascii=False)}\n\n"
            yield f"data: {json.dumps({'type': 'done'}, ensure_ascii=False)}\n\n"
            return

    keywords = extract_query_keywords(question)

    # Fast-path 0: Câu hỏi liệt kê văn bản/luật mới ban hành gần đây -> query SQL < 25ms kèm bảng & ngày hiệu lực!
    recent_spec = _detect_recent_laws_query(question) if (not document_id and not as_of_date) else None
    if recent_spec is not None:
        t_recent = time.perf_counter()
        recent_res = _build_recent_laws_fast_response(db, recent_spec, question)
        if recent_res is not None:
            recent_answer, recent_cits = recent_res
            recent_ms = round((time.perf_counter() - t_recent) * 1000.0, 2)
            recent_meta = {
                "type": "meta",
                "citations": recent_cits,
                "related_documents": [],
                "calculations": None,
                "clarifying_questions": [],
                "has_data": True,
                "mode": "recent_laws_fast",
                "retrieval_mode": "recent_laws_sql_fast",
                "warnings": [],
                "timings_ms": {"recent_laws_fast_ms": recent_ms},
                "key_badges": [],
                "match_terms": [],
                "disclaimer": DISCLAIMER,
            }
            verification = verify_citations(recent_answer, recent_cits)
            if use_cache:
                _store_cached_answer(cache_key, recent_meta, recent_answer, verification)
            yield f"data: {json.dumps(recent_meta, ensure_ascii=False)}\n\n"
            yield f"data: {json.dumps({'type': 'token', 'text': recent_answer}, ensure_ascii=False)}\n\n"
            yield f"data: {json.dumps({'type': 'verification', 'verification': verification}, ensure_ascii=False)}\n\n"
            yield f"data: {json.dumps({'type': 'done'}, ensure_ascii=False)}\n\n"
            return

    if not _has_indexed_chunks(db):
        yield f"data: {json.dumps({'type': 'meta', 'citations': [], 'related_documents': [], 'has_data': False, 'key_badges': [], 'match_terms': []}, ensure_ascii=False)}\n\n"
        msg = "Hiện chưa có dữ liệu văn bản pháp luật nào được lập chỉ mục. Vui lòng vào Trang Quản trị để crawl hoặc nạp dữ liệu mẫu."
        yield f"data: {json.dumps({'type': 'token', 'text': msg}, ensure_ascii=False)}\n\n"
        yield f"data: {json.dumps({'type': 'done'}, ensure_ascii=False)}\n\n"
        return

    # Fast-path TRƯỚC retrieval nặng: nếu là câu hỏi tính toán và không lọc ngày quá khứ / văn bản riêng -> tra cứu SQL < 15ms!
    calculations = detect_and_calculate(question)
    if calculations and not document_id and not as_of_date:
        t_calc = time.perf_counter()
        citations = _retrieve_calculator_citations_fast(db, calculations, keywords)
        if not citations:
            citations, r_meta = retrieve_citations_with_meta(
                db,
                question=question,
                history=history,
                document_id=document_id,
                linh_vuc=linh_vuc,
                top_k=top_k,
                as_of_date=as_of_date,
            )
            warnings = r_meta.get("warnings") or []
            related_documents = r_meta.get("related_documents") or []
            timings = dict(r_meta.get("timings_ms") or {})
            retrieval_mode = r_meta.get("retrieval_mode", "legacy")
        else:
            warnings = []
            related_documents = []
            timings = {"calculator_fast_ms": round((time.perf_counter() - t_calc) * 1000.0, 2)}
            retrieval_mode = "calculator_sql_fast"
        clarifying_questions: List[Dict[str, Any]] = []
    else:
        with _RAG_CPU_SEMAPHORE:
            citations, r_meta = retrieve_citations_with_meta(
                db,
                question=question,
                history=history,
                document_id=document_id,
                linh_vuc=linh_vuc,
                top_k=top_k,
                as_of_date=as_of_date,
            )
        warnings = r_meta.get("warnings") or []
        related_documents = r_meta.get("related_documents") or []
        timings = dict(r_meta.get("timings_ms") or {})
        retrieval_mode = r_meta.get("retrieval_mode", "legacy")
        clarifying_questions = detect_clarifying_questions(question, citations)

    key_badges: List[str] = []
    has_gemini = bool(os.getenv("GEMINI_API_KEY", "").strip() or (settings.gemini_api_key or "").strip())
    active_mode = "calculator_fast" if calculations else ("gemini" if has_gemini else ("claude" if settings.anthropic_api_key else "extractive"))

    meta_payload = {
        "type": "meta",
        "citations": citations,
        "related_documents": related_documents,
        "calculations": calculations,
        "clarifying_questions": clarifying_questions,
        "has_data": True,
        "mode": active_mode,
        "retrieval_mode": retrieval_mode,
        "warnings": warnings,
        "timings_ms": timings,
        "key_badges": key_badges,
        "match_terms": keywords[:10],
        "disclaimer": DISCLAIMER,
    }
    yield f"data: {json.dumps(meta_payload, ensure_ascii=False)}\n\n"

    # Fast-path cho câu hỏi tính toán (Thuế TNCN, BHXH, Bồi thường, Thừa kế...): phản hồi ngay < 20ms, không chờ LLM 10s!
    if calculations:
        calc_answer = _build_instant_calculator_answer(calculations, citations, warnings)
        verification = verify_citations(calc_answer, citations, calculations=calculations)
        if use_cache:
            _store_cached_answer(cache_key, meta_payload, calc_answer, verification)
        yield f"data: {json.dumps({'type': 'token', 'text': calc_answer}, ensure_ascii=False)}\n\n"
        yield f"data: {json.dumps({'type': 'verification', 'verification': verification}, ensure_ascii=False)}\n\n"
        yield f"data: {json.dumps({'type': 'done'}, ensure_ascii=False)}\n\n"
        return

    if not citations and not calculations:
        no_basis_text = f"{OUT_OF_SCOPE_MSG}\n\n---\n*{DISCLAIMER}*"
        if use_cache:
            _store_cached_answer(cache_key, meta_payload, no_basis_text, None)
        yield f"data: {json.dumps({'type': 'token', 'text': no_basis_text}, ensure_ascii=False)}\n\n"
        yield f"data: {json.dumps({'type': 'done'}, ensure_ascii=False)}\n\n"
        return

    context_text = _build_llm_context(citations, warnings, related_documents, calculations=calculations)

    # 1. Dùng thống nhất 1 model chính gemini-3.5-flash-lite cho mọi câu hỏi (nhanh, ổn định, giữ 100% context đầy đủ)
    if has_gemini and settings.app_env != "test":
        rcfg = get_retrieval_config()
        primary_model = str(rcfg.llm.get("gemini_model") or "gemini-3.5-flash-lite")
        fallback_models = list(dict.fromkeys([primary_model, "gemini-flash-lite-latest"]))
        for m_name in fallback_models:
            try:
                t_gen = time.perf_counter()
                emitted_parts: List[str] = []
                for delta in _stream_gemini_answer(question, context_text, history=history, model_override=m_name):
                    emitted_parts.append(delta)
                    yield f"data: {json.dumps({'type': 'token', 'text': delta}, ensure_ascii=False)}\n\n"
                if emitted_parts:
                    full_emitted = "".join(emitted_parts)
                    gen_ms = round((time.perf_counter() - t_gen) * 1000.0, 2)
                    logger.info("RAG generate (Gemini stream %s) xong trong %.1fms", m_name, gen_ms)
                    if should_suppress_citations(full_emitted):
                        yield f"data: {json.dumps({'type': 'clear_citations'}, ensure_ascii=False)}\n\n"
                        if use_cache:
                            _store_cached_answer(cache_key, meta_payload, full_emitted, None)
                        yield f"data: {json.dumps({'type': 'done'}, ensure_ascii=False)}\n\n"
                        return
                    verification = verify_citations(full_emitted, citations, calculations=calculations)
                    if use_cache:
                        _store_cached_answer(cache_key, meta_payload, full_emitted, verification)
                    yield f"data: {json.dumps({'type': 'verification', 'verification': verification}, ensure_ascii=False)}\n\n"
                    yield f"data: {json.dumps({'type': 'done'}, ensure_ascii=False)}\n\n"
                    return
            except httpx.HTTPStatusError as exc:
                sc = exc.response.status_code if exc.response is not None else 0
                logger.warning("Gemini API (%s) HTTP %s -> chuyển nhanh sang fallback", m_name, sc)
                if sc == 429:
                    break
            except httpx.TimeoutException as exc:
                logger.warning("Gemini API (%s) timeout (%s) -> chuyển nhanh sang fallback", m_name, exc)
                break
            except Exception as exc:
                logger.warning("Gemini API (%s) lỗi (%s), thử model dự phòng...", m_name, exc)

    # 2. Claude API nếu có key
    if settings.anthropic_api_key:
        try:
            from anthropic import Anthropic

            t_gen = time.perf_counter()
            client = Anthropic(api_key=settings.anthropic_api_key)
            emitted_parts_c: List[str] = []
            with client.messages.stream(
                model=settings.claude_model,
                max_tokens=1500,
                system=GROUNDED_SYSTEM_PROMPT,
                messages=[
                    {
                        "role": "user",
                        "content": f"NGỮ CẢNH PHÁP LÝ:\n{context_text}\n\nCÂU HỎI CỦA NGƯỜI DÙNG:\n{question}",
                    }
                ],
            ) as stream:
                for text_delta in stream.text_stream:
                    emitted_parts_c.append(text_delta)
                    yield f"data: {json.dumps({'type': 'token', 'text': text_delta}, ensure_ascii=False)}\n\n"
            logger.info("RAG generate (Claude) xong trong %.1fms", (time.perf_counter() - t_gen) * 1000.0)
            full_emitted_c = "".join(emitted_parts_c)
            verification = verify_citations(full_emitted_c, citations, calculations=calculations)
            if use_cache:
                _store_cached_answer(cache_key, meta_payload, full_emitted_c, verification)
            yield f"data: {json.dumps({'type': 'verification', 'verification': verification}, ensure_ascii=False)}\n\n"
            yield f"data: {json.dumps({'type': 'done'}, ensure_ascii=False)}\n\n"
            return
        except Exception as exc:
            logger.warning("Claude API streaming lỗi, chuyển sang extractive fallback: %s", exc)

    # 3. Extractive fallback (luôn kèm kết quả tính toán nếu có + cảnh báo hiệu lực + disclaimer)
    answer = _build_extractive_answer(question, citations, keywords) if citations else ""
    if calculations:
        calc_md = (
            f"### Tóm tắt nhanh\n{calculations['summary']}\n\n"
            f"### Chi tiết theo quy định\n"
            + "\n".join(f"- **{s['label']}:** {s['value']}" for s in calculations.get("breakdown") or [])
            + f"\n- **Căn cứ áp dụng:** *{calculations['legal_basis']}*"
        )
        answer = calc_md if not answer else f"{calc_md}\n\n{answer}"
    if warnings:
        warn_block = "\n".join(f"> ⚠️ {w}" for w in warnings)
        answer = f"{warn_block}\n\n{answer}"
    answer = f"{answer}\n\n---\n*{DISCLAIMER}*"

    chunk_size = 70
    for i in range(0, len(answer), chunk_size):
        piece = answer[i : i + chunk_size]
        yield f"data: {json.dumps({'type': 'token', 'text': piece}, ensure_ascii=False)}\n\n"
    verification = verify_citations(answer, citations, calculations=calculations)
    if use_cache:
        _store_cached_answer(cache_key, meta_payload, answer, verification)
    yield f"data: {json.dumps({'type': 'verification', 'verification': verification}, ensure_ascii=False)}\n\n"
    yield f"data: {json.dumps({'type': 'done'}, ensure_ascii=False)}\n\n"
