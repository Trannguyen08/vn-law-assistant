"""Dịch vụ RAG Hỏi đáp pháp luật Việt Nam (Hybrid Retrieval + Claude API streaming / Extractive fallback + Highlight trích xuất)."""

from __future__ import annotations

import json
import logging
import os
import re
import time
from typing import Any, Dict, Generator, List, Optional, Tuple

import httpx
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.db_models import Chunk, Document, LegalNode
from app.pipeline.index import VI_STOPWORDS, search_index
from app.retrieval.citation_verifier import verify_citations
from app.retrieval.clarifier import detect_clarifying_questions
from app.retrieval.config import get_retrieval_config
from app.retrieval.legal_calculators import detect_and_calculate

logger = logging.getLogger(__name__)

DISCLAIMER = "Thông tin chỉ mang tính tham khảo, không thay thế tư vấn pháp lý chuyên nghiệp."

OUT_OF_SCOPE_MSG = (
    "Xin lỗi, tôi không tìm thấy căn cứ pháp lý phù hợp trong cơ sở dữ liệu văn bản luật hiện có "
    "để trả lời câu hỏi này. Bạn vui lòng thử diễn đạt lại câu hỏi, kiểm tra bộ lọc lĩnh vực, "
    "hoặc crawl thêm văn bản liên quan trong trang Quản trị."
)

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
    for h in hits:
        dieu_m = re.search(r"Điều\s+(\d+[a-z]?)", h.get("citation") or "")
        dieu_so = h.get("dieu") or (dieu_m.group(1) if dieu_m else None)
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
    rcfg = get_retrieval_config()
    keywords = extract_query_keywords(question)
    use_semantic = (rcfg.mode or "semantic").lower() == "semantic" and settings.app_env != "test"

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
            if blk["level"] == "dieu" and (blk["so_thu_tu"] or "").lower() in wanted_articles:
                is_primary = True
                is_highlighted = True

            for term in match_terms:
                if term in combined_low:
                    matched_in_block.append(term)

            # Nếu không chỉ định Điều cụ thể hoặc block có độ khớp từ khóa cao (>= 2 từ khóa) thì cũng highlight
            if not is_highlighted and blk["level"] == "dieu" and len(matched_in_block) >= 2:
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
                    "article_so": blk["so_thu_tu"],
                    "heading": blk["heading"],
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
    "4. **Lọc nhiễu tuyệt đối:** Nếu trong NGỮ CẢNH PHÁP LÝ có lẫn 1-2 đoạn luật không liên quan đến câu hỏi, hãy **BỎ QUA HOÀN TOÀN** — TUYỆT ĐỐI KHÔNG nhắc tên hay giải thích các điều luật/tội danh không liên quan vào câu trả lời.\n"
    "5. Nếu ngữ cảnh có nhiều văn bản cùng chủ đề (ví dụ Nghị định cũ và Nghị định mới hơn), ưu tiên nêu quy định của văn bản mới hơn trước và nhắc rõ nếu có cảnh báo hiệu lực.\n"
    "6. Nếu ngữ cảnh hoàn toàn không có căn cứ liên quan, hãy nói thẳng trong mục Tóm tắt nhanh: 'Hiện chưa có đủ căn cứ trực tiếp trong dữ liệu để kết luận chính xác câu hỏi này' và không suy đoán.\n"
    "7. LUÔN trình bày đúng theo cấu trúc Markdown sau (giữ nguyên chính xác tiêu đề `### ...`):\n\n"
    "### Tóm tắt nhanh\n"
    "(1–2 câu trả lời TRỰC TIẾP vào câu hỏi: kết luận cốt lõi, khung xử lý hoặc các hướng chính có thể áp dụng; **in đậm** các con số/mốc quan trọng nhất.)\n\n"
    "### Chi tiết theo quy định\n"
    "(Chia rõ theo **từng trường hợp** bằng gạch đầu dòng `- **Trường hợp 1 (...):** ...`, tối đa 4–6 ý ngắn gọn, dễ đối chiếu. Mỗi ý nêu rõ căn cứ Điều, Khoản, Số hiệu văn bản.)\n\n"
    "### Cần làm rõ thêm\n"
    "(CHỈ viết mục này khi câu hỏi còn thiếu dữ kiện quan trọng ảnh hưởng trực tiếp đến kết quả/mức phạt. Viết 1–2 câu hỏi ngắn dạng gạch đầu dòng `- ...`. Nếu câu hỏi đã đủ rõ thì BỎ HẲN mục này.)\n\n"
    "### Có thể bạn cũng quan tâm\n"
    "(LUÔN gợi ý đúng 3 câu hỏi ngắn gọn, thực tế dạng gạch đầu dòng `- ...` xoay quanh cùng lĩnh vực/vấn đề người dùng vừa hỏi để họ có thể bấm hỏi tiếp ngay.)\n\n"
    f"Cuối cùng kết thúc bằng dòng lưu ý: *{DISCLAIMER}*"
)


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
        header = (
            f"[Nguồn {idx}] {c['citation']} | Số hiệu: {c.get('so_hieu') or 'N/A'} | "
            f"Tình trạng: {status} | URL: {c['url']}"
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
    timeout = min(float(rcfg.llm.get("timeout_seconds", 18.0)), 18.0)
    temperature = float(rcfg.llm.get("temperature", 0.1))
    max_tokens = max(int(rcfg.llm.get("max_tokens", 1600)), 1400)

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

    payload = {
        "systemInstruction": {"parts": [{"text": GROUNDED_SYSTEM_PROMPT}]},
        "contents": contents,
        "generationConfig": {
            "temperature": temperature,
            "maxOutputTokens": max_tokens,
            "thinkingConfig": {"thinkingBudget": 0},
        },
    }
    full_acc: List[str] = []
    with httpx.stream("POST", url, headers=headers, json=payload, timeout=timeout) as resp:
        resp.raise_for_status()
        for line in resp.iter_lines():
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
    - event: meta -> danh sách trích dẫn + related_documents + key_badges + match_terms + warnings + timings_ms
    - event: token -> từng đoạn văn bản câu trả lời
    - event: done -> kết thúc
    """
    total_chunks = db.query(Chunk).count()
    if total_chunks == 0:
        yield f"data: {json.dumps({'type': 'meta', 'citations': [], 'related_documents': [], 'has_data': False, 'key_badges': [], 'match_terms': []}, ensure_ascii=False)}\n\n"
        msg = "Hiện chưa có dữ liệu văn bản pháp luật nào được lập chỉ mục. Vui lòng vào Trang Quản trị để crawl hoặc nạp dữ liệu mẫu."
        yield f"data: {json.dumps({'type': 'token', 'text': msg}, ensure_ascii=False)}\n\n"
        yield f"data: {json.dumps({'type': 'done'}, ensure_ascii=False)}\n\n"
        return

    keywords = extract_query_keywords(question)
    citations, r_meta = retrieve_citations_with_meta(
        db,
        question=question,
        history=history,
        document_id=document_id,
        linh_vuc=linh_vuc,
        top_k=top_k,
        as_of_date=as_of_date,
    )
    key_badges = _extract_key_badges(citations, keywords)
    warnings = r_meta.get("warnings") or []
    related_documents = r_meta.get("related_documents") or []
    timings = dict(r_meta.get("timings_ms") or {})

    # Plan 2: Tool-use tính toán pháp lý thuần Python + phát hiện thiếu dữ kiện (< 2ms, 0 LLM latency)
    calculations = detect_and_calculate(question)
    clarifying_questions = detect_clarifying_questions(question, citations)

    has_gemini = bool(os.getenv("GEMINI_API_KEY", "").strip() or (settings.gemini_api_key or "").strip())
    active_mode = "gemini" if has_gemini else ("claude" if settings.anthropic_api_key else "extractive")

    meta_payload = {
        "type": "meta",
        "citations": citations,
        "related_documents": related_documents,
        "calculations": calculations,
        "clarifying_questions": clarifying_questions,
        "has_data": True,
        "mode": active_mode,
        "retrieval_mode": r_meta.get("retrieval_mode", "legacy"),
        "warnings": warnings,
        "timings_ms": timings,
        "key_badges": key_badges,
        "match_terms": keywords[:10],
        "disclaimer": DISCLAIMER,
    }
    yield f"data: {json.dumps(meta_payload, ensure_ascii=False)}\n\n"

    if not citations and not calculations:
        no_basis_text = f"{OUT_OF_SCOPE_MSG}\n\n---\n*{DISCLAIMER}*"
        yield f"data: {json.dumps({'type': 'token', 'text': no_basis_text}, ensure_ascii=False)}\n\n"
        yield f"data: {json.dumps({'type': 'done'}, ensure_ascii=False)}\n\n"
        return

    context_text = _build_llm_context(citations, warnings, related_documents, calculations=calculations)

    # 1. Ưu tiên Gemini API streaming thực (tự động chuyển sang gemini-3-flash-preview nếu model chính gặp 503/timeout)
    if has_gemini and settings.app_env != "test":
        rcfg = get_retrieval_config()
        primary_model = str(rcfg.llm.get("gemini_model") or settings.gemini_model or "gemini-3.1-flash-lite")
        fallback_models = [primary_model]
        if "gemini-3-flash-preview" not in fallback_models:
            fallback_models.append("gemini-3-flash-preview")
        for m_name in fallback_models:
            try:
                t_gen = time.perf_counter()
                emitted_parts: List[str] = []
                for delta in _stream_gemini_answer(question, context_text, history=history, model_override=m_name):
                    emitted_parts.append(delta)
                    yield f"data: {json.dumps({'type': 'token', 'text': delta}, ensure_ascii=False)}\n\n"
                if emitted_parts:
                    gen_ms = round((time.perf_counter() - t_gen) * 1000.0, 2)
                    logger.info("RAG generate (Gemini stream %s) xong trong %.1fms", m_name, gen_ms)
                    verification = verify_citations("".join(emitted_parts), citations, calculations=calculations)
                    yield f"data: {json.dumps({'type': 'verification', 'verification': verification}, ensure_ascii=False)}\n\n"
                    yield f"data: {json.dumps({'type': 'done'}, ensure_ascii=False)}\n\n"
                    return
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
            verification = verify_citations("".join(emitted_parts_c), citations, calculations=calculations)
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
    yield f"data: {json.dumps({'type': 'verification', 'verification': verification}, ensure_ascii=False)}\n\n"
    yield f"data: {json.dumps({'type': 'done'}, ensure_ascii=False)}\n\n"
