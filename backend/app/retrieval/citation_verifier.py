"""Bộ hậu kiểm trích dẫn & đối chiếu số liệu pháp lý (Plan 2 — Citation Verification / Grounding Check).

Chạy sau khi LLM sinh câu trả lời (hoặc extractive fallback) trong < 5ms:
1. Trích xuất toàn bộ số Điều (vd: 'Điều 25', 'Điều 468') và số hiệu văn bản (vd: '168/2024/NĐ-CP') được nhắc trong câu trả lời.
2. Đối chiếu với tập ngữ cảnh đã truy hồi (citations + parent_article_content + legal_basis của calculator).
3. Trích xuất & đối chiếu các mốc số liệu pháp lý quan trọng (%, ngày, tháng, năm, tuổi, triệu/tỷ đồng).
4. Gán trạng thái tin cậy: 'verified' | 'partial' | 'unverified' kèm danh sách cảnh báo nếu phát hiện trích dẫn ngoài nguồn.
"""

from __future__ import annotations

import re
import time
from typing import Any, Dict, List, Optional, Set


RE_CITED_ARTICLE = re.compile(r"\bĐiều\s+(\d+[a-z]?)\b", re.IGNORECASE)
RE_CITED_SO_HIEU = re.compile(
    r"\b(\d{1,4}/\d{4}/(?:QH\d+|NĐ-CP|ND-CP|TT-[A-ZĐ]+|TTLT-[A-ZĐ-]+|NQ-UBTVQH\d+|QĐ-TTg))\b",
    re.IGNORECASE,
)
RE_LEGAL_NUMBER = re.compile(
    r"\b(\d+(?:[.,]\d+)?)\s*(%|phần trăm|ngày làm việc|ngày|tháng|năm|tuổi|điểm|triệu đồng|triệu|tỷ đồng|tỷ|lần)\b",
    re.IGNORECASE,
)


def _norm_article(art: str) -> str:
    return (art or "").strip().lower().lstrip("0") or "0"


def _norm_so_hieu(sh: str) -> str:
    return (sh or "").strip().upper().replace("ND-CP", "NĐ-CP")


def _norm_number_token(num_str: str, unit_str: str) -> str:
    """Chuẩn hóa cặp (số, đơn vị) để đối chiếu linh hoạt: '06 tháng' == '6 tháng', '18.000.000 đồng' <-> '18 triệu'."""
    s = num_str.strip().replace(",", ".")
    if s.count(".") > 1:
        s = s.replace(".", "")
    try:
        val = float(s)
        num_norm = str(int(val)) if val.is_integer() else f"{val:.2f}".rstrip("0").rstrip(".")
    except ValueError:
        num_norm = s.lstrip("0") or "0"
    u = unit_str.strip().lower()
    if u == "phần trăm":
        u = "%"
    elif u == "ngày làm việc":
        u = "ngày"
    elif u == "triệu đồng":
        u = "triệu"
    elif u == "tỷ đồng":
        u = "tỷ"
    return f"{num_norm} {u}"


def _build_context_corpus(
    citations: List[Dict[str, Any]],
    calculations: Optional[Dict[str, Any]] = None,
) -> tuple[str, Set[str], Set[str]]:
    """Tạo tập corpus ngữ cảnh + tập Điều & Số hiệu hợp lệ từ citations + calculations."""
    parts: List[str] = []
    ctx_articles: Set[str] = set()
    ctx_so_hieu: Set[str] = set()

    for c in citations or []:
        for field in ("citation", "snippet", "parent_article_content", "document_name"):
            val = c.get(field)
            if val:
                parts.append(str(val))
        if c.get("dieu_so"):
            ctx_articles.add(_norm_article(str(c["dieu_so"])))
        if c.get("so_hieu"):
            ctx_so_hieu.add(_norm_so_hieu(str(c["so_hieu"])))

    if calculations:
        for field in ("title", "legal_basis", "summary"):
            if calculations.get(field):
                parts.append(str(calculations[field]))
        for step in calculations.get("breakdown") or []:
            parts.append(f"{step.get('label', '')} {step.get('value', '')}")

    corpus = "\n".join(parts)
    for m in RE_CITED_ARTICLE.finditer(corpus):
        ctx_articles.add(_norm_article(m.group(1)))
    for m in RE_CITED_SO_HIEU.finditer(corpus):
        ctx_so_hieu.add(_norm_so_hieu(m.group(1)))

    return corpus, ctx_articles, ctx_so_hieu


def _extract_body_without_followups(answer: str) -> str:
    """Chỉ kiểm chứng phần trả lời pháp lý chính (bỏ mục 'Có thể bạn cũng quan tâm' & 'Cần làm rõ thêm')."""
    if not answer:
        return ""
    cut = re.split(r"###\s*(?:Có thể bạn cũng quan tâm|Cần làm rõ thêm)", answer, maxsplit=1, flags=re.IGNORECASE)[0]
    return cut


def verify_citations(
    answer: str,
    citations: List[Dict[str, Any]],
    calculations: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Đối chiếu mọi Điều luật, Số hiệu và mốc số liệu trong câu trả lời với ngữ cảnh truy hồi."""
    t0 = time.perf_counter()
    body = _extract_body_without_followups(answer or "")
    corpus, ctx_articles, ctx_so_hieu = _build_context_corpus(citations, calculations)
    corpus_low = corpus.lower()

    # 1. Kiểm chứng các Điều luật được trích dẫn trong câu trả lời
    mentioned_articles: List[str] = []
    seen_art: Set[str] = set()
    for m in RE_CITED_ARTICLE.finditer(body):
        raw_num = m.group(1)
        norm = _norm_article(raw_num)
        if norm not in seen_art:
            seen_art.add(norm)
            mentioned_articles.append(f"Điều {norm}")

    verified_articles: List[str] = []
    unverified_articles: List[str] = []
    for label in mentioned_articles:
        norm = _norm_article(label.replace("Điều ", ""))
        if norm in ctx_articles:
            verified_articles.append(label)
        else:
            unverified_articles.append(label)

    # 2. Kiểm chứng số hiệu văn bản được nhắc trong câu trả lời
    verified_so_hieu: List[str] = []
    unverified_so_hieu: List[str] = []
    seen_sh: Set[str] = set()
    for m in RE_CITED_SO_HIEU.finditer(body):
        sh = _norm_so_hieu(m.group(1))
        if sh in seen_sh:
            continue
        seen_sh.add(sh)
        if sh in ctx_so_hieu or sh.lower() in corpus_low:
            verified_so_hieu.append(sh)
        else:
            unverified_so_hieu.append(sh)

    # 3. Kiểm chứng mốc số liệu quan trọng (%, ngày, tháng, năm, tuổi, triệu, tỷ...)
    ctx_numbers: Set[str] = set()
    for m in RE_LEGAL_NUMBER.finditer(corpus):
        ctx_numbers.add(_norm_number_token(m.group(1), m.group(2)))
    # Bổ sung dạng '18.000.000 đồng' -> '18 triệu' để khớp với cách LLM tóm tắt
    for m_vnd in re.finditer(r"\b(\d{1,3}(?:\.\d{3}){2,})\s*đồng\b", corpus, re.IGNORECASE):
        try:
            v = int(m_vnd.group(1).replace(".", ""))
            if v >= 1_000_000 and v % 1_000_000 == 0:
                ctx_numbers.add(f"{v // 1_000_000} triệu")
            elif v >= 1_000_000:
                ctx_numbers.add(f"{v / 1_000_000:.1f} triệu")
        except ValueError:
            pass

    verified_numbers: List[str] = []
    unverified_numbers: List[str] = []
    seen_num: Set[str] = set()
    for m in RE_LEGAL_NUMBER.finditer(body):
        tok = _norm_number_token(m.group(1), m.group(2))
        if tok in seen_num:
            continue
        seen_num.add(tok)
        # Bỏ qua năm ban hành văn bản (vd: 2019, 2024, 2025)
        if tok.endswith(" năm") and len(tok.split()[0]) == 4:
            continue
        if tok in ctx_numbers or tok.split()[0] in corpus_low:
            verified_numbers.append(tok)
        else:
            unverified_numbers.append(tok)

    # 4. Tính điểm Grounding & trạng thái tổng hợp
    total_claims = len(verified_articles) + len(unverified_articles) + len(verified_so_hieu) + len(unverified_so_hieu)
    verified_claims = len(verified_articles) + len(verified_so_hieu)

    warnings: List[str] = []
    if unverified_articles:
        warnings.append(
            f"Phát hiện điều luật được nhắc ngoài đoạn trích dẫn hiện có: {', '.join(unverified_articles)}."
        )
    if unverified_so_hieu:
        warnings.append(
            f"Số hiệu văn bản chưa có trong ngữ cảnh truy hồi: {', '.join(unverified_so_hieu)}."
        )

    if not citations and not calculations:
        status = "unverified"
        label = "Chưa có căn cứ đối chiếu"
        grounding_score = 0.0
    elif total_claims == 0:
        # Không nhắc số Điều cụ thể nhưng có nguồn trích dẫn hợp lệ
        status = "partial"
        label = "Có nguồn trích dẫn (chưa nêu rõ số Điều)"
        grounding_score = 0.75
    else:
        grounding_score = round(verified_claims / total_claims, 4)
        if not unverified_articles and not unverified_so_hieu and grounding_score >= 0.99:
            status = "verified"
            label = "Đã đối chiếu trích dẫn"
        elif grounding_score >= 0.5:
            status = "partial"
            label = "Đối chiếu một phần"
        else:
            status = "unverified"
            label = "Cần kiểm tra lại trích dẫn"

    return {
        "status": status,
        "label": label,
        "grounding_score": grounding_score,
        "verified_articles": verified_articles,
        "unverified_articles": unverified_articles,
        "verified_so_hieu": verified_so_hieu,
        "unverified_so_hieu": unverified_so_hieu,
        "verified_numbers": verified_numbers[:8],
        "unverified_numbers": unverified_numbers[:5],
        "warnings": warnings,
        "verify_ms": round((time.perf_counter() - t0) * 1000.0, 2),
    }
