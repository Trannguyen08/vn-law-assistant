"""Dịch vụ so sánh văn bản pháp luật Cũ vs Mới / Dự thảo kiểu GitHub Diff (theo từng Điều)."""

from __future__ import annotations

import difflib
import re
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.models.db_models import Document, DocumentRelation, LegalNode

RE_LEGAL_NUMBERS = re.compile(
    r"\b\d+(?:[\.,]\d+)*\s*(?:đồng|triệu|tỷ|nghìn|ngày|tháng|năm|tuổi|%|lần|điểm|giờ)\b",
    re.IGNORECASE,
)


def _load_articles_map(db: Session, doc_id: int) -> Tuple[List[str], Dict[str, Dict[str, str]]]:
    """Tải danh sách Điều (gồm cả nội dung các Khoản con) theo đúng thứ tự trong văn bản."""
    nodes = (
        db.query(LegalNode)
        .filter(LegalNode.document_id == doc_id, LegalNode.level.in_(["dieu", "khoan", "diem"]))
        .order_by(LegalNode.thu_tu.asc())
        .all()
    )
    children_by_parent: Dict[int, List[str]] = {}
    for n in nodes:
        if n.level in ("khoan", "diem") and n.parent_id:
            prefix = f"{n.so_thu_tu}. " if n.level == "khoan" else f"{n.so_thu_tu}) "
            body = (n.noi_dung or "").strip()
            if body:
                children_by_parent.setdefault(n.parent_id, []).append(f"{prefix}{body}")

    order: List[str] = []
    articles: Dict[str, Dict[str, str]] = {}
    for n in nodes:
        if n.level != "dieu" or not n.so_thu_tu:
            continue
        key = str(n.so_thu_tu).strip()
        if key in articles:
            continue
        heading = f"Điều {key}. {(n.tieu_de or '').strip()}".strip().rstrip(".")
        intro = (n.noi_dung or "").strip()
        kids = children_by_parent.get(n.id, [])
        full_body = "\n".join([p for p in [intro, *kids] if p]).strip()
        order.append(key)
        articles[key] = {"so_thu_tu": key, "heading": heading, "body": full_body}
    return order, articles


def _word_diff_segments(old_text: str, new_text: str) -> Tuple[List[Dict[str, str]], List[Dict[str, str]]]:
    """Tạo mảng token diff cấp từ cho 2 cột trái (cũ) & phải (mới) kiểu GitHub Diff."""
    old_tokens = re.findall(r"\S+\s*", old_text or "")
    new_tokens = re.findall(r"\S+\s*", new_text or "")
    matcher = difflib.SequenceMatcher(None, old_tokens, new_tokens, autojunk=False)
    left_segs: List[Dict[str, str]] = []
    right_segs: List[Dict[str, str]] = []

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            txt_l = "".join(old_tokens[i1:i2])
            txt_r = "".join(new_tokens[j1:j2])
            if txt_l:
                left_segs.append({"type": "equal", "text": txt_l})
            if txt_r:
                right_segs.append({"type": "equal", "text": txt_r})
        elif tag == "delete":
            txt_l = "".join(old_tokens[i1:i2])
            if txt_l:
                left_segs.append({"type": "delete", "text": txt_l})
        elif tag == "insert":
            txt_r = "".join(new_tokens[j1:j2])
            if txt_r:
                right_segs.append({"type": "insert", "text": txt_r})
        elif tag == "replace":
            txt_l = "".join(old_tokens[i1:i2])
            txt_r = "".join(new_tokens[j1:j2])
            if txt_l:
                left_segs.append({"type": "delete", "text": txt_l})
            if txt_r:
                right_segs.append({"type": "insert", "text": txt_r})
    return left_segs, right_segs


def _extract_numeric_changes(old_text: str, new_text: str) -> List[Dict[str, str]]:
    """Phát hiện nhanh các con số pháp lý (mức phạt, thời hạn, tỷ lệ %) thay đổi giữa 2 bản."""
    old_nums = list(dict.fromkeys(m.group(0).strip() for m in RE_LEGAL_NUMBERS.finditer(old_text or "")))
    new_nums = list(dict.fromkeys(m.group(0).strip() for m in RE_LEGAL_NUMBERS.finditer(new_text or "")))
    removed = [x for x in old_nums if x not in new_nums][:4]
    added = [x for x in new_nums if x not in old_nums][:4]
    changes: List[Dict[str, str]] = []
    for idx in range(max(len(removed), len(added))):
        changes.append(
            {
                "old": removed[idx] if idx < len(removed) else "—",
                "new": added[idx] if idx < len(added) else "—",
            }
        )
    return changes


def list_suggested_diff_pairs(db: Session, limit: int = 12) -> List[Dict[str, Any]]:
    """Gợi ý sẵn các cặp văn bản Cũ vs Mới / Dự thảo tiêu biểu có sẵn trong DB để so sánh 1-click."""
    pairs: List[Dict[str, Any]] = []
    seen: set[Tuple[int, int]] = set()

    # 1. Cặp tiêu biểu nổi bật người dân hay quan tâm
    curated_so_hieu = [
        ("100/2019/NĐ-CP", "168/2024/NĐ-CP", "Xử phạt giao thông đường bộ (NĐ 100/2019 → NĐ 168/2024)"),
        ("45/2013/QH13", "31/2024/QH15", "Luật Đất đai (2013 → 2024)"),
        ("65/2014/QH13", "27/2023/QH15", "Luật Nhà ở (2014 → 2023)"),
        ("58/2014/QH13", "41/2024/QH15", "Luật Bảo hiểm xã hội (2014 → 2024)"),
        ("23/2008/QH12", "36/2024/QH15", "Luật Giao thông / Trật tự ATGT đường bộ (2008 → 2024)"),
    ]
    for old_sh, new_sh, label in curated_so_hieu:
        d_old = db.query(Document).filter(Document.so_hieu == old_sh).first()
        d_new = db.query(Document).filter(Document.so_hieu == new_sh).first()
        if d_old and d_new and (d_old.id, d_new.id) not in seen:
            seen.add((d_old.id, d_new.id))
            pairs.append(
                {
                    "label": label,
                    "relation": "thay_the",
                    "old_doc": {"id": d_old.id, "so_hieu": d_old.so_hieu, "ten": d_old.ten, "loai_van_ban": d_old.loai_van_ban},
                    "new_doc": {"id": d_new.id, "so_hieu": d_new.so_hieu, "ten": d_new.ten, "loai_van_ban": d_new.loai_van_ban},
                }
            )

    # 2. Lấy thêm từ Đồ thị Pháp lý (document_relations: thay_the, sua_doi, da_thong_qua_thanh)
    rels = (
        db.query(DocumentRelation)
        .filter(
            DocumentRelation.source_document_id.isnot(None),
            DocumentRelation.target_document_id.isnot(None),
            DocumentRelation.relation_type.in_(["thay_the", "sua_doi", "da_thong_qua_thanh"]),
        )
        .limit(30)
        .all()
    )
    for rel in rels:
        if len(pairs) >= limit:
            break
        d_src = db.query(Document).filter(Document.id == rel.source_document_id).first()
        d_tgt = db.query(Document).filter(Document.id == rel.target_document_id).first()
        if not d_src or not d_tgt or d_src.id == d_tgt.id:
            continue
        if (d_src.total_articles or 0) < 1 or (d_tgt.total_articles or 0) < 1:
            continue
        # source thường là văn bản mới thay thế/sửa đổi target (cũ), trừ da_thong_qua_thanh (draft -> official)
        if rel.relation_type == "da_thong_qua_thanh":
            d_old, d_new = d_src, d_tgt
        else:
            d_old, d_new = d_tgt, d_src
        if (d_old.id, d_new.id) in seen:
            continue
        seen.add((d_old.id, d_new.id))
        pairs.append(
            {
                "label": f"{d_old.so_hieu or d_old.ten[:35]} → {d_new.so_hieu or d_new.ten[:35]}",
                "relation": rel.relation_type,
                "old_doc": {"id": d_old.id, "so_hieu": d_old.so_hieu, "ten": d_old.ten, "loai_van_ban": d_old.loai_van_ban},
                "new_doc": {"id": d_new.id, "so_hieu": d_new.so_hieu, "ten": d_new.ten, "loai_van_ban": d_new.loai_van_ban},
            }
        )
    return pairs[:limit]


def compute_legal_diff(
    db: Session,
    old_doc_id: int,
    new_doc_id: int,
    *,
    only_changed: bool = False,
    max_articles: int = 120,
) -> Dict[str, Any]:
    """So sánh chi tiết 2 văn bản pháp luật theo từng Điều và trả về cấu trúc diff 2 cột."""
    d_old = db.query(Document).filter(Document.id == old_doc_id).first()
    d_new = db.query(Document).filter(Document.id == new_doc_id).first()
    if not d_old or not d_new:
        raise ValueError("Không tìm thấy văn bản cần so sánh trong cơ sở dữ liệu.")

    old_order, old_map = _load_articles_map(db, d_old.id)
    new_order, new_map = _load_articles_map(db, d_new.id)

    # Hợp nhất danh sách số Điều theo thứ tự số học
    def _sort_key(art_no: str) -> Tuple[int, str]:
        m = re.match(r"(\d+)", art_no)
        return (int(m.group(1)) if m else 999999, art_no)

    all_keys = sorted(set(old_order) | set(new_order), key=_sort_key)

    items: List[Dict[str, Any]] = []
    counts = {"added": 0, "removed": 0, "modified": 0, "unchanged": 0}
    highlights_summary: List[str] = []

    for key in all_keys:
        a_old = old_map.get(key)
        a_new = new_map.get(key)

        if a_old and not a_new:
            status = "removed"
            counts["removed"] += 1
            left_segs = [{"type": "delete", "text": a_old["body"]}]
            right_segs = []
            num_changes = _extract_numeric_changes(a_old["body"], "")
            similarity = 0.0
        elif a_new and not a_old:
            status = "added"
            counts["added"] += 1
            left_segs = []
            right_segs = [{"type": "insert", "text": a_new["body"]}]
            num_changes = _extract_numeric_changes("", a_new["body"])
            similarity = 0.0
        else:
            old_b = a_old["body"]
            new_b = a_new["body"]
            norm_o = re.sub(r"\s+", " ", old_b).strip()
            norm_n = re.sub(r"\s+", " ", new_b).strip()
            if norm_o == norm_n:
                status = "unchanged"
                counts["unchanged"] += 1
                left_segs = [{"type": "equal", "text": old_b}]
                right_segs = [{"type": "equal", "text": new_b}]
                num_changes = []
                similarity = 1.0
            else:
                status = "modified"
                counts["modified"] += 1
                left_segs, right_segs = _word_diff_segments(old_b[:2400], new_b[:2400])
                num_changes = _extract_numeric_changes(old_b, new_b)
                similarity = round(difflib.SequenceMatcher(None, norm_o[:1200], norm_n[:1200]).ratio(), 3)
                if num_changes and len(highlights_summary) < 5:
                    nc = num_changes[0]
                    highlights_summary.append(
                        f"Điều {key} ({a_new['heading'][:60]}): thay đổi định lượng {nc['old']} → {nc['new']}."
                    )

        if only_changed and status == "unchanged":
            continue
        if len(items) < max_articles:
            items.append(
                {
                    "article_no": key,
                    "status": status,
                    "similarity": similarity,
                    "old_heading": a_old["heading"] if a_old else None,
                    "new_heading": a_new["heading"] if a_new else None,
                    "left_segments": left_segs,
                    "right_segments": right_segs,
                    "numeric_changes": num_changes,
                }
            )

    if not highlights_summary:
        highlights_summary.append(
            f"So sánh tổng cộng {len(all_keys)} Điều: {counts['modified']} Điều sửa đổi, "
            f"{counts['added']} Điều bổ sung mới, {counts['removed']} Điều bãi bỏ/chuyển vị trí."
        )

    return {
        "old_doc": {
            "id": d_old.id,
            "so_hieu": d_old.so_hieu,
            "ten": d_old.ten,
            "loai_van_ban": d_old.loai_van_ban,
            "ngay_hieu_luc": d_old.ngay_hieu_luc,
            "tinh_trang_hieu_luc": d_old.tinh_trang_hieu_luc,
            "total_articles": len(old_order),
        },
        "new_doc": {
            "id": d_new.id,
            "so_hieu": d_new.so_hieu,
            "ten": d_new.ten,
            "loai_van_ban": d_new.loai_van_ban,
            "ngay_hieu_luc": d_new.ngay_hieu_luc,
            "tinh_trang_hieu_luc": d_new.tinh_trang_hieu_luc,
            "total_articles": len(new_order),
        },
        "summary": {
            "total_articles_compared": len(all_keys),
            **counts,
            "highlights": highlights_summary,
        },
        "items": items,
    }
