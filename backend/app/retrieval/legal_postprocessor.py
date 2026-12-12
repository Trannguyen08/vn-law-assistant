"""Xử lý đặc thù pháp lý sau khi truy hồi & rerank (Giai đoạn 6).

Bao gồm:
1. Hiệu lực văn bản: ưu tiên văn bản 'Còn hiệu lực', phạt nhẹ văn bản đã 'Hết hiệu lực' toàn bộ,
   và gắn cảnh báo rõ ràng nếu trích dẫn đến từ văn bản hết hiệu lực / hết hiệu lực một phần.
2. Mở rộng ngữ cảnh Điều cha: khi một Khoản/Điểm được chọn, tự động đính kèm nội dung Điều cha
   vào `parent_article_content` cho LLM đọc (giữ nguyên `content` gốc hiển thị).
3. Quan hệ văn bản (Nghị định/Thông tư hướng dẫn, văn bản sửa đổi): cung cấp hook truy vấn khi
   DB được bổ sung bảng quan hệ `document_relations` (không tự bịa quan hệ khi dữ liệu chưa có).
"""

from __future__ import annotations

from datetime import date, datetime
import re
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.models.db_models import Chunk, Document, LegalNode
from app.retrieval.config import RetrievalConfig, get_retrieval_config
from app.services.legal_graph_service import get_related_documents_for_ids


def _parse_vn_date(raw: Optional[str]) -> Optional[date]:
    """Chuyển đổi chuỗi ngày (YYYY-MM-DD hoặc DD/MM/YYYY) sang datetime.date."""
    if not raw:
        return None
    s = str(raw).strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(s[:10], fmt).date()
        except ValueError:
            continue
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", s)
    if m:
        try:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            return None
    return None


def is_fully_expired(status: Optional[str]) -> bool:
    low = (status or "").strip().lower()
    return low == "hết hiệu lực" or low.startswith("hết hiệu lực toàn bộ")


def is_partially_expired(status: Optional[str]) -> bool:
    low = (status or "").strip().lower()
    return "hết hiệu lực một phần" in low


class LegalPostProcessor:
    """Hậu xử lý đặc thù pháp lý cho danh sách chunk đã truy hồi."""

    def __init__(self, config: Optional[RetrievalConfig] = None):
        self.config = config or get_retrieval_config()

    def _fetch_parent_article_text(self, db: Session, hit: Dict[str, Any]) -> Optional[str]:
        """Kéo nội dung Điều cha khi chunk được chọn ở cấp Khoản hoặc Điểm."""
        level = (hit.get("level") or "").lower()
        if level not in ("khoan", "diem"):
            return None

        max_chars = int(self.config.legal_rules.get("max_parent_chars", 2500))
        parent_chunk_id = hit.get("parent_chunk_id")
        if parent_chunk_id:
            p_chunk = db.query(Chunk).filter(Chunk.id == int(parent_chunk_id)).first()
            if p_chunk and p_chunk.content:
                return p_chunk.content[:max_chars]

        parent_node_id = hit.get("parent_node_id")
        if parent_node_id:
            p_node = db.query(LegalNode).filter(LegalNode.id == int(parent_node_id)).first()
            if p_node:
                header = f"Điều {p_node.so_thu_tu}. {p_node.tieu_de or ''}".strip()
                text = f"{header}\n{p_node.noi_dung or ''}".strip()
                return text[:max_chars]
        return None

    def find_related_documents(
        self,
        db: Session,
        document_ids: List[int],
        limit: int = 8,
    ) -> List[Dict[str, Any]]:
        """Truy vấn các văn bản sửa đổi / thay thế / nghị định / thông tư hướng dẫn liên quan từ Legal Graph."""
        return get_related_documents_for_ids(db, document_ids, limit=limit)

    def process_with_relations(
        self,
        db: Session,
        hits: List[Dict[str, Any]],
        *,
        as_of_date: Optional[str] = None,
    ) -> Tuple[List[Dict[str, Any]], List[str], List[Dict[str, Any]]]:
        """Áp dụng quy tắc hiệu lực (có hỗ trợ point-in-time), mở rộng Điều cha và nạp Legal Graph."""
        if not hits:
            return [], [], []

        lcfg = self.config.legal_rules
        prefer_effective = bool(lcfg.get("prefer_effective_documents", True))
        effective_boost = float(lcfg.get("effective_boost", 1.15))
        expired_penalty = float(lcfg.get("expired_penalty", 0.85))
        expand_parent = bool(lcfg.get("expand_parent_article", True))
        target_date = _parse_vn_date(as_of_date)

        # Nạp ngày hiệu lực của các văn bản nếu có yêu cầu truy vấn theo mốc thời gian
        doc_ids = list({int(h["document_id"]) for h in hits if h.get("document_id") is not None})
        doc_effective_map: Dict[int, Optional[date]] = {}
        if target_date and doc_ids:
            for d in db.query(Document).filter(Document.id.in_(doc_ids)).all():
                doc_effective_map[d.id] = _parse_vn_date(d.ngay_hieu_luc)

        related_documents = self.find_related_documents(db, doc_ids) if doc_ids else []
        incoming_replacements = {
            r["anchor_so_hieu"]: r
            for r in related_documents
            if r["direction"] == "incoming" and r["relation_type"] in ("replaces", "amends")
        }

        processed: List[Dict[str, Any]] = []
        warnings: List[str] = []
        seen_warnings = set()

        for item in hits:
            entry = dict(item)
            status = entry.get("tinh_trang_hieu_luc") or "Còn hiệu lực"
            base_score = float(entry.get("score", 0.0))

            # 1. Xử lý hiệu lực & cảnh báo (hỗ trợ cả điểm âm từ Cross-Encoder logit và điểm dương từ RRF)
            if is_fully_expired(status):
                if prefer_effective:
                    entry["score"] = round(base_score - abs(base_score) * (1.0 - expired_penalty) - 0.5, 4)
                entry["effective_warning"] = (
                    f"Cảnh báo: '{entry.get('document_name')}' hiện có tình trạng '{status}'. "
                    "Vui lòng kiểm tra văn bản thay thế mới hơn."
                )
            elif is_partially_expired(status):
                entry["effective_warning"] = (
                    f"Lưu ý hiệu lực: '{entry.get('document_name')}' có tình trạng '{status}'. "
                    "Một số điều khoản có thể đã được sửa đổi, bổ sung."
                )
            else:
                if prefer_effective and base_score > 0:
                    entry["score"] = round(base_score * effective_boost, 4)
                entry["effective_warning"] = None

            # 1a. Phạt nhẹ các mảnh chunk quá ngắn (< 70 ký tự) bị cắt vụn khi không có nội dung đầy đủ
            raw_content_len = len((entry.get("content") or "").strip())
            if raw_content_len < 70:
                entry["score"] = round(float(entry["score"]) - 1.5, 4)

            # 1a2. Ưu tiên nhẹ văn bản mới hơn khi độ liên quan ngang nhau (cùng topic -> ưu tiên năm ban hành gần nhất)
            if not is_fully_expired(status) and not target_date:
                doc_year = entry.get("nam")
                if not doc_year and entry.get("so_hieu"):
                    ym = re.search(r"/((?:19|20)\d{2})/", str(entry["so_hieu"]))
                    if ym:
                        doc_year = int(ym.group(1))
                if doc_year and 2010 <= int(doc_year) <= 2030:
                    recency_bonus = (int(doc_year) - 2013) * 0.025
                    entry["score"] = round(float(entry["score"]) + recency_bonus, 4)

            # 1b. Kiểm tra mốc thời gian (point-in-time)
            if target_date and entry.get("document_id") in doc_effective_map:
                eff_dt = doc_effective_map[int(entry["document_id"])]
                if eff_dt and eff_dt > target_date:
                    pit_warn = (
                        f"Lưu ý mốc thời gian ({target_date.isoformat()}): '{entry.get('document_name')}' "
                        f"có hiệu lực từ ngày {eff_dt.isoformat()} (chưa có hiệu lực tại mốc tra cứu)."
                    )
                    entry["effective_warning"] = (
                        f"{entry['effective_warning']} {pit_warn}".strip()
                        if entry.get("effective_warning")
                        else pit_warn
                    )
                    if prefer_effective:
                        cur_sc = float(entry["score"])
                        entry["score"] = round(cur_sc - abs(cur_sc) * 0.15 - 0.3, 4)

            # 1c. Cảnh báo tự động từ Legal Graph (văn bản bị thay thế / sửa đổi)
            so_hieu_key = (entry.get("so_hieu") or "").strip().upper().replace("ND-CP", "NĐ-CP")
            if so_hieu_key and so_hieu_key in incoming_replacements:
                rel = incoming_replacements[so_hieu_key]
                action_txt = "đã bị thay thế bởi" if rel["relation_type"] == "replaces" else "có văn bản sửa đổi, bổ sung:"
                rel_warn = (
                    f"Liên kết pháp lý: '{entry.get('document_name')}' {action_txt} "
                    f"'{rel['ten']}' ({rel['so_hieu']})."
                )
                entry["effective_warning"] = (
                    f"{entry['effective_warning']} {rel_warn}".strip()
                    if entry.get("effective_warning")
                    else rel_warn
                )

            if entry.get("effective_warning") and entry["effective_warning"] not in seen_warnings:
                seen_warnings.add(entry["effective_warning"])
                warnings.append(entry["effective_warning"])

            # 2. Mở rộng ngữ cảnh Điều cha cho Khoản/Điểm
            if expand_parent:
                parent_text = self._fetch_parent_article_text(db, entry)
                if parent_text:
                    entry["parent_article_content"] = parent_text

            processed.append(entry)

        if prefer_effective:
            processed.sort(
                key=lambda x: (1 if is_fully_expired(x.get("tinh_trang_hieu_luc")) else 0, -float(x.get("score", 0.0)))
            )

        return processed, warnings, related_documents

    def process(
        self,
        db: Session,
        hits: List[Dict[str, Any]],
        *,
        as_of_date: Optional[str] = None,
    ) -> Tuple[List[Dict[str, Any]], List[str]]:
        """Giữ tương thích ngược cho các caller chỉ cần (hits, warnings)."""
        processed, warnings, _related = self.process_with_relations(db, hits, as_of_date=as_of_date)
        return processed, warnings
