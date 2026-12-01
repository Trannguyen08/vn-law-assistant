"""Dịch vụ Legal Graph: quản lý danh mục văn bản dưới luật (Nghị định/Thông tư) và đồ thị quan hệ pháp lý."""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml
from sqlalchemy.orm import Session

from app.core.config import ROOT_DIR, settings
from app.models.db_models import CatalogItem, Document, DocumentRelation

logger = logging.getLogger(__name__)

VALID_RELATION_TYPES = ("guides", "amends", "replaces", "references")

OUTGOING_LABELS = {
    "guides": "Hướng dẫn thi hành",
    "amends": "Sửa đổi, bổ sung",
    "replaces": "Thay thế",
    "references": "Tham chiếu",
}

INCOMING_LABELS = {
    "guides": "Được hướng dẫn bởi",
    "amends": "Được sửa đổi, bổ sung bởi",
    "replaces": "Bị thay thế bởi",
    "references": "Được tham chiếu bởi",
}

# Regex chuẩn số hiệu văn bản pháp luật Việt Nam (Luật, Bộ luật, Nghị định, Thông tư, Nghị quyết...)
RE_SO_HIEU = re.compile(
    r"\b(\d{1,4}/\d{4}/(?:QH\d+|NĐ-CP|ND-CP|TT-[A-ZĐ0-9-]+|TTLT-[A-ZĐ0-9-]+|UBTVQH\d+|NQ-CP|NQ-QH\d+|QĐ-TTg))\b",
    re.IGNORECASE,
)

# Ngữ cảnh xác định loại quan hệ quanh số hiệu văn bản
RE_CTX_REPLACES = re.compile(
    r"(?:thay\s+thế|bãi\s+bỏ\s+toàn\s+bộ|hết\s+hiệu\s+lực\s+kể\s+từ)",
    re.IGNORECASE,
)
RE_CTX_AMENDS = re.compile(
    r"(?:sửa\s+đổi|bổ\s+sung|điều\s+chỉnh)",
    re.IGNORECASE,
)
RE_CTX_GUIDES = re.compile(
    r"(?:hướng\s+dẫn\s+thi\s+hành|quy\s+định\s+chi\s+tiết|thi\s+hành\s+một\s+số\s+điều|căn\s+cứ\s+luật|căn\s+cứ\s+bộ\s+luật)",
    re.IGNORECASE,
)


def normalize_so_hieu(so_hieu: Optional[str]) -> str:
    """Chuẩn hóa số hiệu văn bản để so khớp chính xác (vd: '45/2019/QH14')."""
    if not so_hieu:
        return ""
    s = re.sub(r"^\s*số\s*:?\s*", "", str(so_hieu).strip(), flags=re.IGNORECASE)
    s = re.sub(r"\s+", "", s).upper()
    s = s.replace("ND-CP", "NĐ-CP")
    return s


def _build_doc_index(db: Session) -> Dict[str, Document]:
    """Tạo bảng tra cứu nhanh normalized(so_hieu) -> Document (không kéo cột full-text lớn)."""
    from sqlalchemy.orm import defer

    docs = db.query(Document).options(defer(Document.raw_text), defer(Document.clean_text)).all()
    idx: Dict[str, Document] = {}
    for d in docs:
        key = normalize_so_hieu(d.so_hieu)
        if key and key not in idx:
            idx[key] = d
    return idx


def _upsert_relation(
    db: Session,
    *,
    source_so_hieu: str,
    target_so_hieu: str,
    relation_type: str,
    source_document_id: Optional[int] = None,
    source_ten: Optional[str] = None,
    target_document_id: Optional[int] = None,
    target_ten: Optional[str] = None,
    note: Optional[str] = None,
    source: str = "seed",
    confidence: float = 1.0,
) -> Tuple[DocumentRelation, bool]:
    """Thêm hoặc cập nhật quan hệ (idempotent theo bộ 3 source_so_hieu, target_so_hieu, relation_type)."""
    s_norm = normalize_so_hieu(source_so_hieu)
    t_norm = normalize_so_hieu(target_so_hieu)
    rel_type = relation_type if relation_type in VALID_RELATION_TYPES else "references"

    existing = (
        db.query(DocumentRelation)
        .filter(
            DocumentRelation.source_so_hieu == s_norm,
            DocumentRelation.target_so_hieu == t_norm,
            DocumentRelation.relation_type == rel_type,
        )
        .first()
    )
    if existing:
        if source_document_id and not existing.source_document_id:
            existing.source_document_id = source_document_id
        if target_document_id and not existing.target_document_id:
            existing.target_document_id = target_document_id
        if source_ten and not existing.source_ten:
            existing.source_ten = source_ten
        if target_ten and not existing.target_ten:
            existing.target_ten = target_ten
        if note and not existing.note:
            existing.note = note
        return existing, False

    rel = DocumentRelation(
        source_document_id=source_document_id,
        source_so_hieu=s_norm,
        source_ten=source_ten,
        target_document_id=target_document_id,
        target_so_hieu=t_norm,
        target_ten=target_ten,
        relation_type=rel_type,
        note=note,
        source=source,
        confidence=confidence,
    )
    db.add(rel)
    return rel, True


def sync_sublaws_seed(db: Session, path: Optional[Path] = None) -> Dict[str, int]:
    """Nạp danh mục Nghị định/Thông tư từ config/seed_sublaws.yaml vào CatalogItem và DocumentRelation."""
    seed_path = path or (settings.config_path / "seed_sublaws.yaml")
    if not seed_path.exists():
        seed_path = ROOT_DIR / "config" / "seed_sublaws.yaml"
    if not seed_path.exists():
        logger.warning("Không tìm thấy file seed_sublaws.yaml tại %s", seed_path)
        return {"catalog_added": 0, "relations_added": 0, "total_sublaws": 0}

    raw = yaml.safe_load(seed_path.read_text(encoding="utf-8")) or {}
    items = raw.get("sublaws") or []
    doc_idx = _build_doc_index(db)

    catalog_added = 0
    relations_added = 0

    for item in items:
        so_hieu = normalize_so_hieu(item.get("so_hieu"))
        ten = str(item.get("ten") or "").strip()
        if not ten or not so_hieu:
            continue

        # 1. Nạp vào CatalogItem (idempotent)
        existing_cat = (
            db.query(CatalogItem)
            .filter((CatalogItem.so_hieu == so_hieu) | (CatalogItem.ten == ten))
            .first()
        )
        src_doc = doc_idx.get(so_hieu)
        if not existing_cat:
            cat = CatalogItem(
                ten=ten,
                so_hieu=so_hieu,
                nam=item.get("nam"),
                loai_van_ban=item.get("loai_van_ban") or "Nghị định",
                linh_vuc=item.get("linh_vuc"),
                tu_khoa=item.get("tu_khoa") or f"{so_hieu} {ten}",
                nguon=item.get("nguon") or "vbpl",
                trang_thai="da_crawl" if src_doc else "chua_crawl",
                document_id=src_doc.id if src_doc else None,
            )
            db.add(cat)
            catalog_added += 1

        # 2. Nạp quan hệ Legal Graph
        for rel in item.get("relations") or []:
            t_sh = normalize_so_hieu(rel.get("target_so_hieu"))
            if not t_sh or t_sh == so_hieu:
                continue
            tgt_doc = doc_idx.get(t_sh)
            _, created = _upsert_relation(
                db,
                source_so_hieu=so_hieu,
                target_so_hieu=t_sh,
                relation_type=str(rel.get("relation_type") or "guides"),
                source_document_id=src_doc.id if src_doc else None,
                source_ten=src_doc.ten if src_doc else ten,
                target_document_id=tgt_doc.id if tgt_doc else None,
                target_ten=tgt_doc.ten if tgt_doc else rel.get("target_ten"),
                note=rel.get("note"),
                source="seed",
                confidence=1.0,
            )
            if created:
                relations_added += 1

    db.commit()
    return {
        "catalog_added": catalog_added,
        "relations_added": relations_added,
        "total_sublaws": len(items),
    }


def extract_relations_from_document(
    db: Session,
    doc: Document,
    doc_idx: Optional[Dict[str, Document]] = None,
) -> int:
    """Tự động trích xuất các quan hệ pháp lý từ phần căn cứ & nội dung văn bản đã crawl."""
    src_sh = normalize_so_hieu(doc.so_hieu)
    if not src_sh:
        return 0
    text = (doc.clean_text or doc.raw_text or "").strip()
    if not text:
        return 0
    # Bỏ qua dữ liệu nhiễu cũ từ sidebar HTML (chưa có toàn văn Điều/Khoản)
    if (doc.total_articles or 0) == 0 and (
        "TÌM KIẾM VĂN BẢN" in text or "Cổng Thông tin điện tử Chính phủ" in text
    ):
        return 0

    src_year_m = re.search(r"/((?:19|20)\d{2})/", src_sh)
    src_year = int(src_year_m.group(1)) if src_year_m else None

    idx = doc_idx if doc_idx is not None else _build_doc_index(db)
    added = 0
    seen_pairs = set()

    # Quét phần đầu văn bản (căn cứ ban hành) + điều khoản thi hành (thay thế / sửa đổi)
    scan_text = text[:6000]
    if len(text) > 10000:
        scan_text = scan_text + "\n" + text[-4000:]

    for m in RE_SO_HIEU.finditer(scan_text):
        tgt_sh = normalize_so_hieu(m.group(1))
        if not tgt_sh or tgt_sh == src_sh:
            continue
        # Văn bản năm cũ không thể sửa đổi / thay thế / hướng dẫn văn bản ban hành ở năm tương lai
        tgt_year_m = re.search(r"/((?:19|20)\d{2})/", tgt_sh)
        if src_year and tgt_year_m and int(tgt_year_m.group(1)) > src_year:
            continue

        start = max(0, m.start() - 120)
        end = min(len(scan_text), m.end() + 80)
        window = scan_text[start:end]

        if RE_CTX_REPLACES.search(window):
            rel_type, conf = "replaces", 0.85
        elif RE_CTX_AMENDS.search(window):
            rel_type, conf = "amends", 0.85
        elif RE_CTX_GUIDES.search(window):
            rel_type, conf = "guides", 0.80
        else:
            rel_type, conf = "references", 0.70

        key = (src_sh, tgt_sh, rel_type)
        if key in seen_pairs:
            continue
        seen_pairs.add(key)

        tgt_doc = idx.get(tgt_sh)
        snippet = re.sub(r"\s+", " ", window).strip()[:240]
        _, created = _upsert_relation(
            db,
            source_so_hieu=src_sh,
            target_so_hieu=tgt_sh,
            relation_type=rel_type,
            source_document_id=doc.id,
            source_ten=doc.ten,
            target_document_id=tgt_doc.id if tgt_doc else None,
            target_ten=tgt_doc.ten if tgt_doc else None,
            note=snippet,
            source="auto_extract",
            confidence=conf,
        )
        if created:
            added += 1

    return added


def link_unresolved_relations(db: Session) -> int:
    """Tự động khớp các quan hệ chưa có source_document_id / target_document_id với Document mới crawl."""
    doc_idx = _build_doc_index(db)
    rels = db.query(DocumentRelation).all()
    linked = 0
    for rel in rels:
        changed = False
        if not rel.source_document_id:
            s_doc = doc_idx.get(normalize_so_hieu(rel.source_so_hieu))
            if s_doc:
                rel.source_document_id = s_doc.id
                rel.source_ten = s_doc.ten
                changed = True
        if not rel.target_document_id:
            t_doc = doc_idx.get(normalize_so_hieu(rel.target_so_hieu))
            if t_doc:
                rel.target_document_id = t_doc.id
                rel.target_ten = t_doc.ten
                changed = True
        if changed:
            linked += 1
    if linked:
        db.commit()
    return linked


def rebuild_legal_graph(db: Session) -> Dict[str, Any]:
    """Đồng bộ seed dưới luật, trích xuất quan hệ từ toàn bộ văn bản trong DB và liên kết ID."""
    seed_stats = sync_sublaws_seed(db)
    doc_idx = _build_doc_index(db)
    docs = db.query(Document).all()

    extracted = 0
    for doc in docs:
        extracted += extract_relations_from_document(db, doc, doc_idx=doc_idx)
    db.commit()

    linked = link_unresolved_relations(db)
    total = db.query(DocumentRelation).count()
    return {
        "catalog_sublaws_added": seed_stats["catalog_added"],
        "seed_relations_added": seed_stats["relations_added"],
        "auto_extracted_added": extracted,
        "newly_linked": linked,
        "total_relations": total,
        "total_documents_scanned": len(docs),
    }


def get_related_documents_for_ids(
    db: Session,
    document_ids: List[int],
    limit: int = 8,
) -> List[Dict[str, Any]]:
    """
    Trả về các văn bản liên quan 1-hop (hướng dẫn, sửa đổi, thay thế, tham chiếu)
    cho tập `document_ids` — bao gồm cả chiều đi (outgoing) và chiều đến (incoming).
    """
    if not document_ids:
        return []

    docs = db.query(Document).filter(Document.id.in_(document_ids)).all()
    id_set = {d.id for d in docs}
    so_hieu_set = {normalize_so_hieu(d.so_hieu) for d in docs if d.so_hieu}

    rels = (
        db.query(DocumentRelation)
        .filter(
            (DocumentRelation.source_document_id.in_(id_set))
            | (DocumentRelation.target_document_id.in_(id_set))
            | (DocumentRelation.source_so_hieu.in_(so_hieu_set) if so_hieu_set else False)
            | (DocumentRelation.target_so_hieu.in_(so_hieu_set) if so_hieu_set else False)
        )
        .all()
    )

    priority_order = {"replaces": 0, "amends": 1, "guides": 2, "references": 3}
    results: List[Dict[str, Any]] = []
    seen = set()

    for rel in rels:
        is_source = (rel.source_document_id in id_set) or (
            normalize_so_hieu(rel.source_so_hieu) in so_hieu_set
        )
        is_target = (rel.target_document_id in id_set) or (
            normalize_so_hieu(rel.target_so_hieu) in so_hieu_set
        )

        if is_target and not is_source:
            # Chiều đến: văn bản đang tra cứu (target) được hướng dẫn/sửa đổi/thay thế bởi source
            other_id = rel.source_document_id
            other_sh = rel.source_so_hieu
            other_ten = rel.source_ten or rel.source_so_hieu
            direction = "incoming"
            label = INCOMING_LABELS.get(rel.relation_type, rel.relation_type)
            anchor_sh = rel.target_so_hieu
        elif is_source and not is_target:
            # Chiều đi: văn bản đang tra cứu (source) hướng dẫn/sửa đổi/thay thế target
            other_id = rel.target_document_id
            other_sh = rel.target_so_hieu
            other_ten = rel.target_ten or rel.target_so_hieu
            direction = "outgoing"
            label = OUTGOING_LABELS.get(rel.relation_type, rel.relation_type)
            anchor_sh = rel.source_so_hieu
        else:
            continue

        dedup_key = (other_sh, rel.relation_type, direction)
        if dedup_key in seen:
            continue
        seen.add(dedup_key)

        results.append({
            "relation_id": rel.id,
            "document_id": other_id,
            "so_hieu": other_sh,
            "ten": other_ten,
            "relation_type": rel.relation_type,
            "direction": direction,
            "relation_label": label,
            "anchor_so_hieu": anchor_sh,
            "note": rel.note,
            "is_in_database": other_id is not None,
            "source": rel.source,
            "confidence": rel.confidence,
        })

    results.sort(key=lambda x: (priority_order.get(x["relation_type"], 9), 0 if x["is_in_database"] else 1))
    return results[:limit]


def get_legal_graph_stats(db: Session) -> Dict[str, Any]:
    """Thống kê tổng quan kho văn bản dưới luật và Legal Graph cho Admin (aggregation trực tiếp trong SQL)."""
    from sqlalchemy import func

    type_rows = (
        db.query(DocumentRelation.relation_type, func.count(DocumentRelation.id))
        .group_by(DocumentRelation.relation_type)
        .all()
    )
    by_type: Dict[str, int] = {t: 0 for t in VALID_RELATION_TYPES}
    total_rels = 0
    for rtype, cnt in type_rows:
        by_type[rtype] = int(cnt)
        total_rels += int(cnt)

    linked_both = (
        db.query(func.count(DocumentRelation.id))
        .filter(
            DocumentRelation.source_document_id.isnot(None),
            DocumentRelation.target_document_id.isnot(None),
        )
        .scalar()
        or 0
    )

    sublaw_catalog = (
        db.query(func.count(CatalogItem.id))
        .filter(CatalogItem.loai_van_ban.in_(["Nghị định", "Thông tư", "Nghị quyết"]))
        .scalar()
        or 0
    )
    sublaw_crawled = (
        db.query(func.count(Document.id))
        .filter(Document.loai_van_ban.in_(["Nghị định", "Thông tư", "Nghị quyết"]))
        .scalar()
        or 0
    )
    return {
        "total_relations": total_rels,
        "by_type": by_type,
        "linked_both_in_db": int(linked_both),
        "sublaws_in_catalog": int(sublaw_catalog),
        "sublaws_crawled": int(sublaw_crawled),
    }


def _infer_domain_from_title(title: str) -> str:
    """Suy đoán lĩnh vực pháp luật từ tiêu đề văn bản (hỗ trợ cả tiếng Việt có dấu và không dấu từ slug)."""
    low = (title or "").lower()
    if any(k in low for k in ("giao thông", "giao thong", "đường bộ", "duong bo", "lái xe", "lai xe", "hàng không", "hang khong", "hàng hải", "hang hai", "đường sắt", "duong sat")):
        return "Giao thông"
    if any(k in low for k in ("lao động", "lao dong", "lương tối thiểu", "luong toi thieu", "bảo hiểm xã hội", "bao hiem xa hoi", "việc làm", "viec lam", "công đoàn", "cong doan", "an toàn vệ sinh", "an toan ve sinh")):
        return "Lao động & BHXH"
    if any(k in low for k in ("đất đai", "dat dai", "quyền sử dụng đất", "quyen su dung dat", "giá đất", "gia dat", "bồi thường", "boi thuong", "tái định cư", "tai dinh cu")):
        return "Đất đai"
    if any(k in low for k in ("nhà ở", "nha o", "bất động sản", "bat dong san", "xây dựng", "xay dung", "quy hoạch đô thị", "quy hoach do thi", "kiến trúc", "kien truc")):
        return "Nhà ở & Xây dựng"
    if any(k in low for k in ("thuế", "thue", "hóa đơn", "hoa don", "tài chính", "tai chinh", "ngân hàng", "ngan hang", "ngân sách", "ngan sach", "kế toán", "ke toan", "kiểm toán", "kiem toan", "chứng khoán", "chung khoan", "hải quan", "hai quan")):
        return "Thuế & Tài chính"
    if any(k in low for k in ("doanh nghiệp", "doanh nghiep", "đầu tư", "dau tu", "thương mại", "thuong mai", "đấu thầu", "dau thau", "cạnh tranh", "canh tranh", "hợp tác xã", "hop tac xa", "kinh doanh", "kinh doanh")):
        return "Doanh nghiệp & Đầu tư"
    if any(k in low for k in ("an ninh mạng", "an ninh mang", "dữ liệu cá nhân", "du lieu ca nhan", "công nghệ thông tin", "cong nghe thong tin", "viễn thông", "vien thong", "chuyển đổi số", "chuyen doi so", "giao dịch điện tử", "giao dich dien tu")):
        return "An ninh mạng & CNTT"
    if any(k in low for k in ("hôn nhân", "hon nhan", "hộ tịch", "ho tich", "gia đình", "gia dinh", "trẻ em", "tre em", "bình đẳng giới", "binh dang gioi")):
        return "Hôn nhân & Gia đình"
    if any(k in low for k in ("giáo dục", "giao duc", "đào tạo", "dao tao", "đại học", "dai hoc", "nhà giáo", "nha giao", "học phí", "hoc phi")):
        return "Giáo dục"
    if any(k in low for k in ("y tế", "y te", "khám bệnh", "kham benh", "chữa bệnh", "chua benh", "dược", "duoc", "bảo hiểm y tế", "bao hiem y te", "an toàn thực phẩm", "an toan thuc pham", "dịch bệnh", "dich benh")):
        return "Y tế"
    if any(k in low for k in ("môi trường", "moi truong", "tài nguyên", "tai nguyen", "khoáng sản", "khoang san", "lâm nghiệp", "lam nghiep", "thủy sản", "thuy san", "nông nghiệp", "nong nghiep", "biến đổi khí hậu", "bien doi khi hau")):
        return "Môi trường & Tài nguyên"
    if any(k in low for k in ("hình sự", "hinh su", "tố tụng", "to tung", "thi hành án", "thi hanh an", "phòng chống ma túy", "phong chong ma tuy", "tham nhũng", "tham nhung")):
        return "Hình sự & Tố tụng"
    if any(k in low for k in ("dân sự", "dan su", "sở hữu trí tuệ", "so huu tri tue", "công chứng", "cong chung", "trọng tài", "trong tai", "hòa giải", "hoa giai")):
        return "Dân sự"
    if any(k in low for k in ("quốc phòng", "quoc phong", "an ninh quốc gia", "an ninh quoc gia", "nghĩa vụ quân sự", "nghia vu quan su", "công an", "cong an", "biên giới", "bien gioi", "phòng cháy", "phong chay")):
        return "Quốc phòng & An ninh"
    if any(k in low for k in ("căn cước", "can cuoc", "cư trú", "cu tru", "hành chính", "hanh chinh", "cán bộ", "can bo", "công chức", "cong chuc", "viên chức", "vien chuc", "xử phạt", "xu phat", "khiếu nại", "khieu nai", "tố cáo", "to cao")):
        return "Hành chính & Cư trú"
    return "Tổng hợp"


def _strip_accents_simple(text: str) -> str:
    import unicodedata

    t = (text or "").replace("đ", "d").replace("Đ", "D")
    nfkd = unicodedata.normalize("NFKD", t)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch)).lower()


_TOPIC_BOILERPLATE_RE = re.compile(
    r"\b("
    r"nghi dinh|thong tu lien tich|thong tu|nghi quyet|bo luat|luat|hien phap|"
    r"quy dinh chi tiet thi hanh mot so dieu cua|quy dinh chi tiet va huong dan thi hanh|"
    r"quy dinh chi tiet mot so dieu cua|quy dinh chi tiet|huong dan thi hanh|"
    r"sua doi bo sung mot so dieu cua|sua doi bo sung|ve viec|ban hanh|"
    r"cua chinh phu|cua thu tuong|cua quoc hoi|cua bo truong|cua bo|"
    r"so|nam|ve|va|cua|cac|mot|dieu|khoan|chuong|thi|hanh|quy|dinh"
    r")\b"
)


def _extract_topic_key(title: str) -> str:
    """Rút trích khóa chủ đề chuẩn hóa để nhận diện nhiều phiên bản cũ/mới của cùng một chủ đề."""
    s = _strip_accents_simple(title)
    # Bỏ số hiệu kiểu 168/2024/nd-cp hoặc 168 2024 nd cp
    s = re.sub(r"\b\d{1,4}[/-]\d{4}[/-][a-z0-9-]+\b", " ", s)
    s = re.sub(r"\b\d{1,4}\s+\d{4}\s+(?:nd\s+cp|qh\d+|tt\s+[a-z0-9]+|ttlt\s+[a-z0-9]+|nq\s+[a-z0-9]+|qd\s+ttg)\b", " ", s)
    # Bỏ năm 19xx / 20xx
    s = re.sub(r"\b(?:19|20)\d{2}\b", " ", s)
    s = re.sub(r"[^a-z0-9\s]+", " ", s)
    s = _TOPIC_BOILERPLATE_RE.sub(" ", s)
    tokens = [tok for tok in s.split() if len(tok) >= 2 and not tok.isdigit()]
    if len(tokens) < 2:
        return ""
    return " ".join(tokens[:10])


def _extract_year_from_candidate(snippet: Optional[str], so_hieu: Optional[str], title: str, url: str) -> Optional[int]:
    if snippet and str(snippet).strip().isdigit():
        y = int(str(snippet).strip())
        if 1990 <= y <= 2030:
            return y
    if so_hieu:
        m_y = re.search(r"/((?:19|20)\d{2})/", so_hieu)
        if m_y:
            return int(m_y.group(1))
    for text_src in (title, url):
        m_y = re.search(r"(?:nam[\s-]|/|-)((?:19|20)\d{2})(?:\b|-|$)", _strip_accents_simple(text_src))
        if m_y:
            y = int(m_y.group(1))
            if 1990 <= y <= 2030:
                return y
    return None


def _so_hieu_sort_num(so_hieu: Optional[str]) -> int:
    if not so_hieu:
        return 0
    m = re.match(r"^(\d+)", so_hieu)
    return int(m.group(1)) if m else 0


def discover_sublaws_from_source(
    db: Session,
    *,
    source_name: str = "vbpl",
    doc_type: str = "Nghị định",
    limit: Optional[int] = None,
    year_from: Optional[int] = None,
    keyword: Optional[str] = None,
    refresh: bool = False,
    deduplicate_older: bool = True,
    progress_cb: Optional[Any] = None,
) -> Dict[str, Any]:
    """
    Quét cạn danh mục Nghị định / Thông tư / Luật / Nghị quyết từ nguồn chính thống
    (vbpl.vn hoặc vanban.chinhphu.vn), sau đó hậu xử lý:
      1. Trích xuất năm ban hành & gán nhãn lĩnh vực tự động.
      2. Khử trùng theo chủ đề (cùng topic -> giữ văn bản năm mới hơn, loại bỏ bản cũ hơn).
      3. Nạp vào CatalogItem (idempotent; nâng cấp bản cũ chưa crawl nếu tìm thấy bản mới hơn cùng chủ đề).
    """
    from app.crawlers.registry import get_source

    def _emit(pct: float, msg: str) -> None:
        if progress_cb:
            try:
                progress_cb(pct, msg)
            except Exception:
                pass

    src = get_source(source_name)
    if not hasattr(src, "discover_by_type"):
        raise ValueError(f"Nguồn '{source_name}' chưa hỗ trợ tự động khám phá theo loại văn bản.")

    _emit(15.0, f"Đang tải và quét cạn danh mục '{doc_type}' từ nguồn {source_name}...")
    found = src.discover_by_type(
        doc_type=doc_type,
        limit=limit,
        year_from=year_from,
        keyword=keyword,
        refresh=refresh,
    )
    if not found and source_name == "vbpl":
        _emit(
            25.0,
            "Nguồn vbpl.vn không trả dữ liệu (thường do WAF 403 Forbidden trên sitemap). "
            "Tự động chuyển sang nguồn dự phòng chính thống vanban.chinhphu.vn...",
        )
        fallback_src = get_source("chinhphu")
        if hasattr(fallback_src, "discover_by_type"):
            source_name = "chinhphu"
            found = fallback_src.discover_by_type(
                doc_type=doc_type,
                limit=limit,
                year_from=year_from,
                keyword=keyword,
                refresh=refresh,
            )
    _emit(45.0, f"Đã quét thô được {len(found)} URL/mục từ {source_name}. Đang trích xuất năm & gán nhãn lĩnh vực...")

    # Bước 1: Chuẩn hóa, gán năm & lĩnh vực & topic_key cho toàn bộ kết quả quét được
    enriched: List[Dict[str, Any]] = []
    seen_urls: set[str] = set()
    for sr in found:
        url = (sr.url or "").strip()
        ten = (sr.title or "").strip()
        if not ten or not url or url in seen_urls:
            continue
        seen_urls.add(url)
        so_hieu = normalize_so_hieu(sr.so_hieu) if sr.so_hieu else None
        nam = _extract_year_from_candidate(sr.snippet, so_hieu, ten, url)
        if year_from and nam and nam < year_from:
            continue
        linh_vuc = _infer_domain_from_title(ten)
        topic_key = _extract_topic_key(ten)
        enriched.append(
            {
                "ten": ten,
                "url": url,
                "so_hieu": so_hieu,
                "nam": nam,
                "linh_vuc": linh_vuc,
                "topic_key": topic_key,
            }
        )

    discovered_raw = len(enriched)

    # Bước 2: Khử trùng theo chủ đề — cùng chủ đề ưu tiên giữ bản năm mới hơn
    deduplicated_older = 0
    if deduplicate_older and enriched:
        # Sắp xếp mới nhất trước theo (năm giảm dần, số hiệu giảm dần)
        enriched.sort(
            key=lambda x: (x["nam"] or 0, _so_hieu_sort_num(x["so_hieu"])),
            reverse=True,
        )
        kept: List[Dict[str, Any]] = []
        seen_topics: Dict[str, Dict[str, Any]] = {}
        for item in enriched:
            tk = item["topic_key"]
            if tk and tk in seen_topics:
                # Đã có bản mới hơn (hoặc cùng năm số hiệu cao hơn) cho cùng chủ đề -> loại bản cũ hơn
                deduplicated_older += 1
                continue
            if tk:
                seen_topics[tk] = item
            kept.append(item)
        enriched = kept
        _emit(
            70.0,
            f"Đã khử trùng theo chủ đề: loại {deduplicated_older} bản cũ hơn, giữ lại {len(enriched)} văn bản mới nhất. Đang nạp vào Catalog...",
        )
    else:
        _emit(70.0, f"Đang nạp {len(enriched)} văn bản đã gán nhãn vào Catalog...")

    # Bước 3: Nạp vào CatalogItem (tránh trùng URL / số hiệu; nâng cấp bản cũ chưa crawl nếu cùng chủ đề)
    doc_idx = _build_doc_index(db)
    existing_same_type = (
        db.query(CatalogItem).filter(CatalogItem.loai_van_ban == doc_type).all()
    )
    existing_by_url = {c.url: c for c in existing_same_type if c.url}
    existing_by_sh = {normalize_so_hieu(c.so_hieu): c for c in existing_same_type if c.so_hieu}
    existing_by_topic: Dict[str, CatalogItem] = {}
    if deduplicate_older:
        for c in existing_same_type:
            tk = _extract_topic_key(c.ten)
            if tk:
                prev = existing_by_topic.get(tk)
                if not prev or (c.nam or 0) > (prev.nam or 0):
                    existing_by_topic[tk] = c

    added = 0
    upgraded_older = 0
    skipped = 0
    by_domain: Dict[str, int] = {}
    preview: List[Dict[str, Any]] = []

    for item in enriched:
        so_hieu = (item["so_hieu"] or "")[:115] or None
        url = (item["url"] or "")[:990]
        ten = item["ten"]
        nam = item["nam"]
        linh_vuc = (item["linh_vuc"] or "Tổng hợp")[:145]
        topic_key = item["topic_key"]

        by_domain[linh_vuc] = by_domain.get(linh_vuc, 0) + 1

        existing = existing_by_url.get(url)
        if not existing and so_hieu:
            existing = existing_by_sh.get(so_hieu)

        if existing:
            if not existing.url and url:
                existing.url = url
            if not existing.nam and nam:
                existing.nam = nam
            if (not existing.linh_vuc or existing.linh_vuc == "Tổng hợp") and linh_vuc != "Tổng hợp":
                existing.linh_vuc = linh_vuc
            skipped += 1
            continue

        # Nếu trong Catalog đã có bản CŨ HƠN cùng chủ đề và CHƯA CRAWL -> nâng cấp sang bản mới hơn
        if deduplicate_older and topic_key and topic_key in existing_by_topic:
            older_cat = existing_by_topic[topic_key]
            if (nam or 0) > (older_cat.nam or 0) and older_cat.document_id is None:
                older_cat.ten = ten
                older_cat.so_hieu = so_hieu
                older_cat.nam = nam
                older_cat.linh_vuc = linh_vuc
                older_cat.tu_khoa = f"{so_hieu or ''} {ten}".strip()
                older_cat.nguon = source_name
                older_cat.url = url
                older_cat.trang_thai = "chua_crawl"
                upgraded_older += 1
                existing_by_url[url] = older_cat
                if so_hieu:
                    existing_by_sh[so_hieu] = older_cat
                continue
            if (nam or 0) <= (older_cat.nam or 0):
                # Bản mới hơn đã có sẵn trong Catalog -> bỏ qua bản cũ hơn này
                deduplicated_older += 1
                continue

        matched_doc = doc_idx.get(so_hieu) if so_hieu else None
        cat = CatalogItem(
            ten=ten,
            so_hieu=so_hieu,
            nam=nam,
            loai_van_ban=doc_type,
            linh_vuc=linh_vuc,
            tu_khoa=f"{so_hieu or ''} {ten}".strip(),
            nguon=source_name,
            url=url,
            trang_thai="da_crawl" if matched_doc else "chua_crawl",
            document_id=matched_doc.id if matched_doc else None,
        )
        db.add(cat)
        existing_by_url[url] = cat
        if so_hieu:
            existing_by_sh[so_hieu] = cat
        if topic_key:
            existing_by_topic[topic_key] = cat
        added += 1
        if len(preview) < 15:
            preview.append(
                {
                    "ten": ten,
                    "so_hieu": so_hieu,
                    "nam": nam,
                    "linh_vuc": linh_vuc,
                    "loai_van_ban": doc_type,
                    "url": url,
                }
            )

    db.commit()
    return {
        "source": source_name,
        "doc_type": doc_type,
        "discovered_raw": discovered_raw,
        "deduplicated_older": deduplicated_older,
        "discovered": len(enriched),
        "added_to_catalog": added,
        "upgraded_older": upgraded_older,
        "skipped_existing": skipped,
        "by_domain": by_domain,
        "preview": preview,
    }
