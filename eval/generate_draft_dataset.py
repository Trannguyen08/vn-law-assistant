"""Sinh bộ dữ liệu đánh giá nháp (JSONL) bằng Gemini API từ các Điều luật trong SQLite.

Các câu hỏi được viết theo văn nói đời thường của người Việt, đánh dấu rõ `is_draft: true`
để người dùng duyệt lại bằng tay trước khi coi là benchmark chính thức.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

import httpx
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parents[1]
load_dotenv(ROOT_DIR / ".env")

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite").strip() or "gemini-3.1-flash-lite"
DB_PATH = ROOT_DIR / "data" / "app.db"
OUT_PATH = ROOT_DIR / "eval" / "dataset_draft.jsonl"


def _extract_dieu_key(doc_id: int, citation: str, meta: Dict[str, Any]) -> str:
    dieu = meta.get("dieu")
    if not dieu:
        m = re.search(r"Điều\s+(\d+[a-z]?)", citation or "", re.IGNORECASE)
        dieu = m.group(1) if m else "unknown"
    return f"{doc_id}:{str(dieu).strip().lower()}"


def _select_diverse_chunks(conn: sqlite3.Connection, target_count: int = 60) -> List[Dict[str, Any]]:
    """Chọn ~60 điều luật giàu nội dung, phân bổ đều trên tất cả lĩnh vực trong DB."""
    cur = conn.cursor()
    rows = cur.execute(
        """
        SELECT c.id, c.document_id, c.citation, c.content, c.meta,
               d.ten, d.so_hieu, d.linh_vuc, d.tinh_trang_hieu_luc
        FROM chunks c
        JOIN documents d ON c.document_id = d.id
        WHERE length(c.content) >= 120
        ORDER BY d.id, c.id
        """
    ).fetchall()

    by_doc: Dict[int, List[Dict[str, Any]]] = {}
    for r in rows:
        meta = json.loads(r[4]) if r[4] else {}
        article_key = _extract_dieu_key(r[1], r[2], meta)
        by_doc.setdefault(r[1], []).append(
            {
                "chunk_id": r[0],
                "document_id": r[1],
                "citation": r[2],
                "content": r[3],
                "meta": meta,
                "article_key": article_key,
                "doc_name": r[5],
                "so_hieu": r[6],
                "domain": r[7] or "Khác",
                "tinh_trang_hieu_luc": r[8] or "Còn hiệu lực",
            }
        )

    # Tránh trùng article_key (1 điều bị tách nhiều khoản -> lấy đại diện khoản đầu nhưng gom hết chunk_ids cùng điều)
    chunks_by_article: Dict[str, List[int]] = {}
    unique_articles_by_doc: Dict[int, List[Dict[str, Any]]] = {}
    for doc_id, items in by_doc.items():
        seen_art = set()
        for it in items:
            ak = it["article_key"]
            chunks_by_article.setdefault(ak, []).append(it["chunk_id"])
            if ak not in seen_art and not ak.endswith(":unknown"):
                seen_art.add(ak)
                unique_articles_by_doc.setdefault(doc_id, []).append(it)

    # Phân bổ đều giữa các văn bản (ưu tiên văn bản đời sống phổ biến: lao động, dân sự, doanh nghiệp, hôn nhân, giao thông, an ninh mạng, đất đai, nhà ở, BĐS, du lịch, SHTT...)
    # Bỏ qua doc_id 11 nếu không có điều nào
    selected: List[Dict[str, Any]] = []
    # Phân bổ round-robin qua từng văn bản, lấy đều các điều có nội dung thực tế
    doc_ids = sorted(unique_articles_by_doc.keys())
    # Bước nhảy để lấy đa dạng các chương/điều trong văn bản dài
    cursors: Dict[int, int] = {d: 0 for d in doc_ids}
    strides: Dict[int, int] = {
        d: max(1, len(unique_articles_by_doc[d]) // 6) for d in doc_ids
    }

    while len(selected) < target_count:
        added_round = False
        for d in doc_ids:
            if len(selected) >= target_count:
                break
            pool = unique_articles_by_doc[d]
            idx = cursors[d]
            if idx < len(pool):
                item = pool[idx]
                item["all_chunk_ids"] = chunks_by_article[item["article_key"]]
                selected.append(item)
                cursors[d] += strides[d] if len(pool) > 12 else 1
                added_round = True
        if not added_round:
            break

    return selected


def _generate_colloquial_questions_batch(items: List[Dict[str, Any]]) -> List[str]:
    """Gọi Gemini API sinh câu hỏi văn nói đời thường cho một batch điều luật."""
    if not GEMINI_API_KEY:
        raise RuntimeError("GEMINI_API_KEY chưa được cấu hình trong .env")

    prompt_items = []
    for i, it in enumerate(items, start=1):
        excerpt = it["content"][:700].replace("\n", " ")
        prompt_items.append(
            f"[{i}] Văn bản: {it['doc_name']} | {it['citation']}\nNội dung: {excerpt}"
        )

    prompt = (
        "Bạn là người dân Việt Nam bình thường đang hỏi trợ lý luật về tình huống đời sống hàng ngày.\n"
        "Với MỖI điều luật bên dưới, hãy viết ĐÚNG 1 câu hỏi tự nhiên theo văn nói đời thường (như người thật hỏi trên chat).\n"
        "YÊU CẦU BẮT BUỘC:\n"
        "- KHÔNG dùng văn phong công văn cứng nhắc, KHÔNG nhắc tên luật hay số Điều trong câu hỏi (trừ khi thật tự nhiên).\n"
        "- Dùng từ ngữ đời thường thay cho thuật ngữ pháp lý (vd: 'sếp đuổi việc' thay cho 'đơn phương chấm dứt hợp đồng lao động', "
        "'mua đất chưa có sổ đỏ' thay cho 'chuyển nhượng quyền sử dụng đất không có giấy chứng nhận', 'chồng đòi ly dị lúc vợ đang bầu'...).\n"
        "- Mỗi câu hỏi phải có thể trả lời trực tiếp bằng điều luật tương ứng.\n"
        "- Trả về ĐÚNG JSON dạng mảng string: [\"câu hỏi 1\", \"câu hỏi 2\", ...] với đúng số phần tử bằng số điều luật.\n\n"
        + "\n\n".join(prompt_items)
    )

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent?key={GEMINI_API_KEY}"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.7,
            "responseMimeType": "application/json",
        },
    }
    resp = httpx.post(url, json=payload, timeout=45)
    resp.raise_for_status()
    text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
    parsed = json.loads(text)
    if not isinstance(parsed, list) or len(parsed) != len(items):
        raise ValueError(f"Expected {len(items)} questions, got {type(parsed)} len={len(parsed) if isinstance(parsed, list) else 'N/A'}")
    return [str(q).strip() for q in parsed]


def main() -> None:
    if not DB_PATH.exists():
        print(f"Không tìm thấy DB tại {DB_PATH}", file=sys.stderr)
        sys.exit(1)

    conn = sqlite3.connect(str(DB_PATH))
    selected = _select_diverse_chunks(conn, target_count=60)
    conn.close()
    print(f"Đã chọn {len(selected)} điều luật đa lĩnh vực từ DB.")

    records: List[Dict[str, Any]] = []
    batch_size = 10
    for start in range(0, len(selected), batch_size):
        batch = selected[start : start + batch_size]
        print(f"Đang sinh câu hỏi nháp cho batch {start + 1}-{start + len(batch)} bằng {GEMINI_MODEL}...")
        questions = _generate_colloquial_questions_batch(batch)
        for item, q in zip(batch, questions):
            records.append(
                {
                    "id": f"eval_{len(records) + 1:03d}",
                    "question": q,
                    "relevant_ids": item["all_chunk_ids"],
                    "relevant_articles": [item["article_key"]],
                    "domain": item["domain"],
                    "source_citation": item["citation"],
                    "is_draft": True,
                    "review_note": "DRAFT sinh tự động bằng LLM — cần duyệt lại bằng tay",
                }
            )
        time.sleep(0.5)

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with OUT_PATH.open("w", encoding="utf-8") as f:
        for rec in records:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    print(f"Đã lưu {len(records)} câu hỏi nháp vào {OUT_PATH}")


if __name__ == "__main__":
    main()
