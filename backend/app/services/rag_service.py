"""Dịch vụ RAG Hỏi đáp pháp luật Việt Nam (Hybrid Retrieval + Claude API streaming / Extractive fallback + Highlight trích xuất)."""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Dict, Generator, List, Optional

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.db_models import Chunk, Document, LegalNode
from app.pipeline.index import VI_STOPWORDS, search_index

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
    """Chọn ra các câu/khoản chứa thông tin trả lời trực tiếp nhất trong đoạn luật."""
    lines = [ln.strip() for ln in (snippet or "").split("\n") if ln.strip()]
    # Bỏ dòng tiêu đề Điều đầu tiên nếu có dòng nội dung phía sau
    body_lines = lines[1:] if len(lines) > 1 and lines[0].lower().startswith("điều ") else lines
    scored = []
    for ln in body_lines:
        low = ln.lower()
        kw_hits = sum(2 if " " in kw and kw in low else (1 if kw in low else 0) for kw in keywords)
        fact_hits = len(RE_KEY_LEGAL_FACTS.findall(ln))
        score = kw_hits * 3 + fact_hits * 2 + (1 if len(ln) > 25 else 0)
        scored.append((score, ln))
    scored.sort(key=lambda x: x[0], reverse=True)
    top = [ln for _s, ln in scored[:max_sentences]]
    # Giữ nguyên thứ tự xuất hiện ban đầu cho dễ đọc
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


def retrieve_citations(
    db: Session,
    question: str,
    document_id: Optional[int] = None,
    linh_vuc: Optional[str] = None,
    top_k: int = 5,
) -> List[Dict[str, Any]]:
    """Truy xuất các đoạn luật liên quan kèm thông tin trích dẫn & từ khóa highlight."""
    hits = search_index.search(
        db,
        query=question,
        top_k=top_k,
        document_id=document_id,
        linh_vuc=linh_vuc,
    )
    keywords = extract_query_keywords(question)
    citations = []
    for h in hits:
        # Lấy số Điều từ citation (vd: "Điều 25 — Bộ luật Lao động 2019")
        dieu_m = re.search(r"Điều\s+(\d+[a-z]?)", h["citation"])
        dieu_so = dieu_m.group(1) if dieu_m else None
        key_lines = _extract_best_sentences(h["content"], keywords, max_sentences=2)
        citations.append({
            "chunk_id": h["chunk_id"],
            "document_id": h["document_id"],
            "document_name": h["document_name"],
            "so_hieu": h.get("so_hieu"),
            "co_quan_ban_hanh": "Quốc hội",
            "dieu_so": dieu_so,
            "citation": h["citation"],
            "url": h["url"],
            "snippet": h["content"],
            "key_excerpt": " ".join(key_lines) if key_lines else h["content"][:280],
            "match_terms": keywords[:8],
            "score": h["score"],
        })
    return citations


def _build_extractive_answer(question: str, citations: List[Dict[str, Any]], keywords: List[str]) -> str:
    """Sinh câu trả lời rõ ràng, cô đọng, nổi bật trọng tâm khi chạy chế độ Extractive."""
    if not citations:
        return OUT_OF_SCOPE_MSG

    top = citations[0]
    best_lines = _extract_best_sentences(top["snippet"], keywords, max_sentences=3)
    so_hieu_str = f" ({top['so_hieu']})" if top.get("so_hieu") else ""

    lines = [
        f"### Điểm chính cần lưu ý",
        f"Theo **{top['citation']}**{so_hieu_str}:",
    ]
    for bl in best_lines:
        lines.append(f"- {bl}")

    if len(citations) > 1:
        lines.append("\n### Căn cứ pháp lý liên quan khác")
        for idx, c in enumerate(citations[1:3], start=2):
            sh = f" ({c['so_hieu']})" if c.get("so_hieu") else ""
            sub_lines = _extract_best_sentences(c["snippet"], keywords, max_sentences=2)
            summary = " ".join(sub_lines) if sub_lines else c["snippet"][:300]
            lines.append(f"- **[{idx}] {c['citation']}**{sh}: {summary}")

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


def stream_rag_answer(
    db: Session,
    question: str,
    document_id: Optional[int] = None,
    linh_vuc: Optional[str] = None,
    top_k: int = 5,
) -> Generator[str, None, None]:
    """
    Generator phát sự kiện SSE (Server-Sent Events):
    - event: meta -> danh sách trích dẫn + key_badges + match_terms + trạng thái dữ liệu
    - event: token -> từng đoạn văn bản câu trả lời
    - event: done -> kết thúc
    """
    total_chunks = db.query(Chunk).count()
    if total_chunks == 0:
        yield f"data: {json.dumps({'type': 'meta', 'citations': [], 'has_data': False, 'key_badges': [], 'match_terms': []}, ensure_ascii=False)}\n\n"
        msg = "Hiện chưa có dữ liệu văn bản pháp luật nào được lập chỉ mục. Vui lòng vào Trang Quản trị để crawl hoặc nạp dữ liệu mẫu."
        yield f"data: {json.dumps({'type': 'token', 'text': msg}, ensure_ascii=False)}\n\n"
        yield f"data: {json.dumps({'type': 'done'}, ensure_ascii=False)}\n\n"
        return

    keywords = extract_query_keywords(question)
    citations = retrieve_citations(
        db,
        question=question,
        document_id=document_id,
        linh_vuc=linh_vuc,
        top_k=top_k,
    )
    key_badges = _extract_key_badges(citations, keywords)

    meta_payload = {
        "type": "meta",
        "citations": citations,
        "has_data": True,
        "mode": "claude" if settings.anthropic_api_key else "extractive",
        "key_badges": key_badges,
        "match_terms": keywords[:10],
        "disclaimer": DISCLAIMER,
    }
    yield f"data: {json.dumps(meta_payload, ensure_ascii=False)}\n\n"

    if not citations:
        yield f"data: {json.dumps({'type': 'token', 'text': OUT_OF_SCOPE_MSG}, ensure_ascii=False)}\n\n"
        yield f"data: {json.dumps({'type': 'done'}, ensure_ascii=False)}\n\n"
        return

    # Nếu có Claude API key -> gọi Claude streaming
    if settings.anthropic_api_key:
        try:
            from anthropic import Anthropic

            client = Anthropic(api_key=settings.anthropic_api_key)
            context_blocks = []
            for idx, c in enumerate(citations, start=1):
                context_blocks.append(
                    f"[Nguồn {idx}] {c['citation']} | Số hiệu: {c.get('so_hieu') or 'N/A'} | URL: {c['url']}\n{c['snippet']}"
                )
            context_text = "\n\n---\n\n".join(context_blocks)

            system_prompt = (
                "Bạn là trợ lý tra cứu văn bản pháp luật Việt Nam chính xác và trung thực.\n"
                "QUY TẮC BẮT BUỘC:\n"
                "1. Chỉ trả lời dựa trên các đoạn văn bản luật được cung cấp trong phần NGỮ CẢNH.\n"
                "2. Mở đầu bằng mục `### Điểm chính cần lưu ý` tóm tắt ngắn gọn, **in đậm** các con số/thời hạn/quy định quan trọng nhất.\n"
                "3. Mọi nhận định pháp lý bắt buộc trích dẫn rõ tên luật, số hiệu, Điều/Khoản tương ứng.\n"
                "4. Nếu ngữ cảnh không chứa căn cứ để trả lời câu hỏi, hãy nói rõ là không tìm thấy căn cứ trong dữ liệu hiện có, TUYỆT ĐỐI KHÔNG tự bịa đặt điều luật.\n"
                "5. Trình bày gọn đẹp bằng Markdown tiếng Việt."
            )

            with client.messages.stream(
                model=settings.claude_model,
                max_tokens=1500,
                system=system_prompt,
                messages=[
                    {
                        "role": "user",
                        "content": f"NGỮ CẢNH PHÁP LÝ:\n{context_text}\n\nCÂU HỎI CỦA NGƯỜI DÙNG:\n{question}",
                    }
                ],
            ) as stream:
                for text_delta in stream.text_stream:
                    yield f"data: {json.dumps({'type': 'token', 'text': text_delta}, ensure_ascii=False)}\n\n"

            yield f"data: {json.dumps({'type': 'done'}, ensure_ascii=False)}\n\n"
            return
        except Exception as exc:
            logger.warning("Claude API streaming lỗi, chuyển sang extractive fallback: %s", exc)

    # Extractive fallback (streaming mượt)
    answer = _build_extractive_answer(question, citations, keywords)
    chunk_size = 70
    for i in range(0, len(answer), chunk_size):
        piece = answer[i : i + chunk_size]
        yield f"data: {json.dumps({'type': 'token', 'text': piece}, ensure_ascii=False)}\n\n"
    yield f"data: {json.dumps({'type': 'done'}, ensure_ascii=False)}\n\n"
