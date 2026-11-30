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

from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.models.db_models import Chunk, LegalNode
from app.retrieval.config import RetrievalConfig, get_retrieval_config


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

    def find_related_documents(self, db: Session, document_ids: List[int]) -> List[Dict[str, Any]]:
        """
        Hook tìm văn bản sửa đổi / nghị định / thông tư hướng dẫn liên quan.
        Lưu ý: Schema bảng `documents` hiện tại chưa có bảng quan hệ `document_relations`
        (amended_by / guided_by), nên hàm trả về danh sách rỗng thay vì tự suy diễn/bịa đặt.
        """
        return []

    def process(
        self,
        db: Session,
        hits: List[Dict[str, Any]],
    ) -> Tuple[List[Dict[str, Any]], List[str]]:
        """Áp dụng quy tắc hiệu lực, mở rộng ngữ cảnh Điều cha và tổng hợp cảnh báo pháp lý."""
        if not hits:
            return [], []

        lcfg = self.config.legal_rules
        prefer_effective = bool(lcfg.get("prefer_effective_documents", True))
        effective_boost = float(lcfg.get("effective_boost", 1.15))
        expired_penalty = float(lcfg.get("expired_penalty", 0.85))
        expand_parent = bool(lcfg.get("expand_parent_article", True))

        processed: List[Dict[str, Any]] = []
        warnings: List[str] = []
        seen_warnings = set()

        for item in hits:
            entry = dict(item)
            status = entry.get("tinh_trang_hieu_luc") or "Còn hiệu lực"
            base_score = float(entry.get("score", 0.0))

            # 1. Xử lý hiệu lực & cảnh báo
            if is_fully_expired(status):
                if prefer_effective:
                    entry["score"] = round(base_score * expired_penalty, 4)
                entry["effective_warning"] = (
                    f"Cảnh báo: '{entry.get('document_name')}' hiện có tình trạng '{status}'. "
                    "Vui lòng kiểm tra văn bản thay thế mới hơn."
                )
                if entry["effective_warning"] not in seen_warnings:
                    seen_warnings.add(entry["effective_warning"])
                    warnings.append(entry["effective_warning"])
            elif is_partially_expired(status):
                entry["effective_warning"] = (
                    f"Lưu ý hiệu lực: '{entry.get('document_name')}' có tình trạng '{status}'. "
                    "Một số điều khoản có thể đã được sửa đổi, bổ sung."
                )
                if entry["effective_warning"] not in seen_warnings:
                    seen_warnings.add(entry["effective_warning"])
                    warnings.append(entry["effective_warning"])
            else:
                if prefer_effective and base_score > 0:
                    entry["score"] = round(base_score * effective_boost, 4)
                entry["effective_warning"] = None

            # 2. Mở rộng ngữ cảnh Điều cha cho Khoản/Điểm
            if expand_parent:
                parent_text = self._fetch_parent_article_text(db, entry)
                if parent_text:
                    entry["parent_article_content"] = parent_text

            processed.append(entry)

        if prefer_effective:
            # Ưu tiên văn bản chưa hết hiệu lực toàn bộ lên trước khi sắp xếp lại
            processed.sort(
                key=lambda x: (1 if is_fully_expired(x.get("tinh_trang_hieu_luc")) else 0, -float(x.get("score", 0.0)))
            )

        return processed, warnings
