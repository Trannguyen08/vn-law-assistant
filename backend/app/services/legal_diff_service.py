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
    """Gợi ý sẵn các cặp văn bản THAY THẾ / SỬA ĐỔI TRỰC TIẾP có thật trong DB để so sánh 1-click."""
    pairs: List[Dict[str, Any]] = []
    seen: set[Tuple[int, int]] = set()

    # 1. Cặp tiêu biểu nổi bật người dân hay quan tâm
    curated_so_hieu = [
        ("100/2019/NĐ-CP", "168/2024/NĐ-CP", "Xử phạt giao thông (NĐ 100/2019 → NĐ 168/2024)"),
        ("45/2013/QH13", "31/2024/QH15", "Luật Đất đai (2013 → 2024)"),
        ("65/2014/QH13", "27/2023/QH15", "Luật Nhà ở (2014 → 2023)"),
        ("58/2014/QH13", "41/2024/QH15", "Luật Bảo hiểm xã hội (2014 → 2024)"),
        ("23/2008/QH12", "36/2024/QH15", "Luật Giao thông đường bộ (2008 → 2024)"),
    ]
    for old_sh, new_sh, label in curated_so_hieu:
        d_old = db.query(Document).filter(Document.so_hieu == old_sh, Document.total_articles > 0).first()
        d_new = db.query(Document).filter(Document.so_hieu == new_sh, Document.total_articles > 0).first()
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

    # 2. Lấy các cặp từ Đồ thị Pháp lý (thay_the, sua_doi, da_thong_qua_thanh)
    rels = (
        db.query(DocumentRelation)
        .filter(
            DocumentRelation.source_document_id.isnot(None),
            DocumentRelation.target_document_id.isnot(None),
            DocumentRelation.relation_type.in_(["thay_the", "sua_doi", "da_thong_qua_thanh"]),
        )
        .limit(40)
        .all()
    )
    for rel in rels:
        if len(pairs) >= limit:
            break
        d_src = db.query(Document).filter(Document.id == rel.source_document_id, Document.total_articles > 0).first()
        d_tgt = db.query(Document).filter(Document.id == rel.target_document_id, Document.total_articles > 0).first()
        if not d_src or not d_tgt or d_src.id == d_tgt.id:
            continue
        d_old, d_new = (d_src, d_tgt) if rel.relation_type == "da_thong_qua_thanh" else (d_tgt, d_src)
        if (d_old.id, d_new.id) in seen:
            continue
        seen.add((d_old.id, d_new.id))
        pairs.append(
            {
                "label": f"{d_old.so_hieu or d_old.ten[:30]} → {d_new.so_hieu or d_new.ten[:30]}",
                "relation": rel.relation_type,
                "old_doc": {"id": d_old.id, "so_hieu": d_old.so_hieu, "ten": d_old.ten, "loai_van_ban": d_old.loai_van_ban},
                "new_doc": {"id": d_new.id, "so_hieu": d_new.so_hieu, "ten": d_new.ten, "loai_van_ban": d_new.loai_van_ban},
            }
        )

    # 3. Tự động phát hiện trực tiếp các văn bản có tiêu đề "sửa đổi, bổ sung ... số X" / "thay thế ... số X" có cả 2 bản trong DB!
    if len(pairs) < limit:
        all_by_sh = {
            (d.so_hieu or "").strip().upper(): d
            for d in db.query(Document).filter(Document.total_articles > 0, Document.so_hieu.isnot(None)).all()
            if d.so_hieu
        }
        amend_docs = (
            db.query(Document)
            .filter(
                Document.total_articles > 0,
                (Document.ten.ilike("%sửa đổi, bổ sung%")) | (Document.ten.ilike("%thay thế%")),
            )
            .order_by(Document.id.desc())
            .limit(120)
            .all()
        )
        for d_new in amend_docs:
            if len(pairs) >= limit:
                break
            refs = re.findall(r"\b(\d+/\d{4}/[A-ZĐ0-9\-]+)\b", d_new.ten or "", flags=re.IGNORECASE)
            new_sh_up = (d_new.so_hieu or "").strip().upper()
            for r_sh in refs:
                r_up = r_sh.strip().upper()
                if r_up == new_sh_up:
                    continue
                d_old = all_by_sh.get(r_up)
                if d_old and d_old.id != d_new.id and (d_old.id, d_new.id) not in seen:
                    seen.add((d_old.id, d_new.id))
                    pairs.append(
                        {
                            "label": f"{d_old.so_hieu} → {d_new.so_hieu}",
                            "relation": "sua_doi",
                            "old_doc": {"id": d_old.id, "so_hieu": d_old.so_hieu, "ten": d_old.ten, "loai_van_ban": d_old.loai_van_ban},
                            "new_doc": {"id": d_new.id, "so_hieu": d_new.so_hieu, "ten": d_new.ten, "loai_van_ban": d_new.loai_van_ban},
                        }
                    )
                    break
    return pairs[:limit]


_DIFF_STOP_WORDS = {
    "luật", "bộ", "nghị", "định", "thông", "tư", "quyết", "về", "quy", "chi", "tiết",
    "hướng", "dẫn", "thi", "hành", "một", "số", "điều", "của", "và", "các", "sửa", "đổi",
    "bổ", "sung", "ban", "số", "năm", "việt", "nam", "dự", "thảo", "chính", "phủ",
}


def _title_keywords(text: str) -> set[str]:
    clean = re.sub(r"[^\w\sàáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵđ]", " ", (text or "").lower())
    return {w for w in clean.split() if len(w) >= 2 and w not in _DIFF_STOP_WORDS and not w.isdigit()}


def _doc_year(doc: Document) -> int:
    m = re.search(r"/((?:19|20)\d{2})/", doc.so_hieu or "")
    if m:
        return int(m.group(1))
    m2 = re.search(r"\b((?:19|20)\d{2})\b", doc.ten or "")
    return int(m2.group(1)) if m2 else 0


def list_compatible_new_docs(db: Session, old_doc_id: int, limit: int = 10) -> List[Dict[str, Any]]:
    """CHỈ trả về các văn bản MỚI thực sự THAY THẾ hoặc SỬA ĐỔI trực tiếp văn bản CŨ đã chọn (để tự động fill chính xác)."""
    d_old = db.query(Document).filter(Document.id == old_doc_id).first()
    if not d_old:
        return []

    candidates: List[Tuple[int, int, Dict[str, Any]]] = []
    seen_ids: set[int] = {d_old.id}

    # 1. Liên kết trực tiếp thay_the / sua_doi / da_thong_qua_thanh trong Đồ thị Pháp lý
    rels = (
        db.query(DocumentRelation)
        .filter(
            DocumentRelation.relation_type.in_(["thay_the", "sua_doi", "da_thong_qua_thanh"]),
            (DocumentRelation.target_document_id == d_old.id) | (DocumentRelation.source_document_id == d_old.id),
        )
        .all()
    )
    for rel in rels:
        # Chỉ lấy văn bản MỚI hơn (source thay thế/sửa đổi target; hoặc target là luật chính thức của draft)
        other_id = rel.source_document_id if rel.target_document_id == d_old.id else rel.target_document_id
        if not other_id or other_id in seen_ids:
            continue
        other = db.query(Document).filter(Document.id == other_id, Document.total_articles > 0).first()
        if not other:
            continue
        if _doc_year(other) < _doc_year(d_old) and rel.relation_type != "da_thong_qua_thanh":
            continue
        seen_ids.add(other.id)
        rel_lbl = {
            "thay_the": "Thay thế trực tiếp",
            "sua_doi": "Sửa đổi, bổ sung trực tiếp",
            "da_thong_qua_thanh": "Đã thông qua thành luật chính thức",
        }.get(rel.relation_type or "", "Thay thế / Sửa đổi")
        candidates.append(
            (
                100 if rel.relation_type == "thay_the" else 90,
                _doc_year(other),
                {
                    "id": other.id,
                    "so_hieu": other.so_hieu,
                    "ten": other.ten,
                    "loai_van_ban": other.loai_van_ban,
                    "linh_vuc": other.linh_vuc,
                    "total_articles": other.total_articles,
                    "match_reason": rel_lbl,
                },
            )
        )

    # 2. Quét trực tiếp trong DB các văn bản có tiêu đề nhắc đích danh số hiệu của d_old với từ khóa "sửa đổi" / "thay thế"
    if d_old.so_hieu:
        sh_clean = d_old.so_hieu.strip()
        mentioning = (
            db.query(Document)
            .filter(
                Document.id != d_old.id,
                Document.total_articles > 0,
                Document.ten.ilike(f"%{sh_clean}%"),
            )
            .all()
        )
        for other in mentioning:
            if other.id in seen_ids:
                continue
            low_t = (other.ten or "").lower()
            if any(k in low_t for k in ("sửa đổi", "bổ sung", "thay thế")):
                seen_ids.add(other.id)
                reason = "Thay thế trực tiếp" if "thay thế" in low_t else "Sửa đổi, bổ sung trực tiếp"
                candidates.append(
                    (
                        95 if "thay thế" in low_t else 85,
                        _doc_year(other),
                        {
                            "id": other.id,
                            "so_hieu": other.so_hieu,
                            "ten": other.ten,
                            "loai_van_ban": other.loai_van_ban,
                            "linh_vuc": other.linh_vuc,
                            "total_articles": other.total_articles,
                            "match_reason": reason,
                        },
                    )
                )

    candidates.sort(key=lambda x: (-x[0], -x[1]))
    return [c[2] for c in candidates[:limit]]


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
                    # Loại bỏ tiền tố 'Điều X.' lặp lại trong tiêu đề
                    clean_title = re.sub(r"^Điều\s+\d+[a-z]?[\.\:\s\-]*", "", a_new["heading"], flags=re.IGNORECASE).strip()
                    title_part = f" ({clean_title[:55]})" if clean_title else ""
                    if nc["old"] != "—" and nc["new"] != "—":
                        highlights_summary.append(
                            f"Điều {key}{title_part}: điều chỉnh mốc định lượng từ {nc['old']} thành {nc['new']}."
                        )
                    elif nc["old"] == "—" and nc["new"] != "—":
                        highlights_summary.append(
                            f"Điều {key}{title_part}: bổ sung quy định mới với mốc {nc['new']}."
                        )
                    else:
                        highlights_summary.append(
                            f"Điều {key}{title_part}: lược bỏ mốc {nc['old']} so với văn bản cũ."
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

    # Cảnh báo rõ nếu người dùng chọn 2 văn bản khác hẳn chủ đề
    topic_overlap = len(_title_keywords(d_old.ten or "") & _title_keywords(d_new.ten or ""))
    same_domain = bool(d_old.linh_vuc and d_new.linh_vuc and d_old.linh_vuc == d_new.linh_vuc)
    if topic_overlap == 0 and not same_domain:
        highlights_summary.insert(
            0,
            "⚠️ Lưu ý: Hai văn bản đang chọn thuộc hai lĩnh vực/chủ đề khác nhau — nên chọn cặp văn bản cùng chủ đề để đối chiếu chính xác ý nghĩa sửa đổi.",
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


def _parse_freeform_articles(text: str) -> Tuple[List[str], Dict[str, Dict[str, str]]]:
    """Tách văn bản/hợp đồng do người dùng tải lên thành các Điều (hoặc đoạn) để so sánh diff 2 cột."""
    from app.pipeline.clean import clean_legal_text
    from app.pipeline.parse import parse_legal_structure

    cleaned = clean_legal_text(text or "")
    nodes = parse_legal_structure(cleaned)
    order: List[str] = []
    articles: Dict[str, Dict[str, str]] = {}

    # Gom theo Điều nếu văn bản có cấu trúc Điều luật
    cur_dieu: Optional[str] = None
    for n in nodes:
        if n.level == "dieu" and n.so_thu_tu:
            key = str(n.so_thu_tu).strip()
            cur_dieu = key
            if key not in articles:
                order.append(key)
                td = (n.tieu_de or "").strip()
                nd = (n.noi_dung or "").strip()
                heading = f"Điều {key}. {td}".strip().rstrip(".")
                body = f"{td}\n{nd}".strip() if (td and nd) else (nd or td)
                articles[key] = {"so_thu_tu": key, "heading": heading, "body": body}
        elif cur_dieu and n.level in ("khoan", "diem") and (n.noi_dung or "").strip():
            prefix = f"{n.so_thu_tu}. " if n.level == "khoan" else f"{n.so_thu_tu}) "
            prev = articles[cur_dieu]["body"]
            articles[cur_dieu]["body"] = f"{prev}\n{prefix}{n.noi_dung.strip()}".strip()

    if order:
        return order, articles

    # Fallback: văn bản tự do / hợp đồng không đánh số 'Điều X' -> tách theo đoạn
    paras = [p.strip() for p in re.split(r"\n{2,}|\n", cleaned) if p.strip() and len(p.strip()) >= 8]
    for idx, p in enumerate(paras[:120], start=1):
        key = str(idx)
        order.append(key)
        articles[key] = {"so_thu_tu": key, "heading": f"Đoạn {idx}", "body": p}
    return order, articles


def compute_custom_text_diff(
    old_text: str,
    new_text: str,
    *,
    old_title: str = "Tài liệu Cũ",
    new_title: str = "Tài liệu Mới",
    only_changed: bool = False,
    max_articles: int = 120,
) -> Dict[str, Any]:
    """So sánh 2 văn bản / file PDF / DOCX do người dùng tự tải lên hoặc dán trực tiếp."""
    old_order, old_map = _parse_freeform_articles(old_text)
    new_order, new_map = _parse_freeform_articles(new_text)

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
            old_b, new_b = a_old["body"], a_new["body"]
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
                    highlights_summary.append(f"{a_new['heading'][:60]}: thay đổi {nc['old']} → {nc['new']}.")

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
            f"So sánh tổng cộng {len(all_keys)} mục: {counts['modified']} mục sửa đổi, "
            f"{counts['added']} mục thêm mới, {counts['removed']} mục bị xóa."
        )

    return {
        "old_doc": {"id": 0, "so_hieu": old_title, "ten": old_title, "total_articles": len(old_order)},
        "new_doc": {"id": 0, "so_hieu": new_title, "ten": new_title, "total_articles": len(new_order)},
        "summary": {"total_articles_compared": len(all_keys), **counts, "highlights": highlights_summary},
        "items": items,
    }
