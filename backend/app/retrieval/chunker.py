"""Chunker theo cấu trúc văn bản pháp luật Việt Nam (Điều / Khoản / Điểm) + metadata đầy đủ.

Nguyên tắc:
- Không cắt cứng theo số ký tự cố định.
- Chia theo Điều; nếu Điều vượt ngưỡng thì tách theo Khoản; nếu Khoản vượt ngưỡng thì tách theo Điểm.
- Luôn giữ liên kết `parent_chunk_id` và `parent_node_id` trỏ về Điều cha.
- Tạo `embed_text` có tiền tố ngữ cảnh (vd: "Bộ luật Lao động 2019 > Chương III > Điều 36 > Khoản 1: ..."),
  trong khi giữ nguyên `content` gốc để hiển thị cho người dùng.
- Idempotent: chạy nhiều lần không tạo trùng chunk.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.models.db_models import Chunk, Document, LegalNode
from app.retrieval.config import RetrievalConfig, get_retrieval_config


def _format_node_label(node: LegalNode) -> str:
    prefix_map = {
        "phan": "Phần",
        "chuong": "Chương",
        "muc": "Mục",
        "dieu": "Điều",
        "khoan": "Khoản",
        "diem": "Điểm",
    }
    prefix = prefix_map.get(node.level, node.level.capitalize())
    so = (node.so_thu_tu or "").strip()
    if node.level in ("phan", "chuong", "muc") and node.tieu_de:
        return f"{prefix} {so} ({node.tieu_de.strip()})" if so else f"{prefix} ({node.tieu_de.strip()})"
    return f"{prefix} {so}".strip()


def build_structure_path(node: LegalNode, node_by_id: Dict[int, LegalNode]) -> str:
    """Xây dựng đường dẫn cấu trúc từ gốc đến node hiện tại (vd: Chương III > Mục 1 > Điều 36 > Khoản 1)."""
    parts: List[str] = []
    cur: Optional[LegalNode] = node
    visited = set()
    while cur is not None and cur.id not in visited:
        visited.add(cur.id)
        parts.append(_format_node_label(cur))
        cur = node_by_id.get(cur.parent_id) if cur.parent_id else None
    parts.reverse()
    return " > ".join(parts)


def build_contextual_embed_text(doc_name: str, structure_path: str, content: str) -> str:
    """Thêm tiền tố ngữ cảnh vào nội dung dùng để tạo embedding (không làm thay đổi nội dung gốc)."""
    prefix = f"{doc_name} > {structure_path}" if structure_path else doc_name
    return f"{prefix}: {content.strip()}"


def build_structured_chunks_for_document(
    db: Session,
    doc: Document,
    config: Optional[RetrievalConfig] = None,
) -> int:
    """
    Tái tạo toàn bộ chunks có cấu trúc và metadata đầy đủ cho 1 văn bản (idempotent).
    Không thay đổi schema bảng `chunks` — toàn bộ metadata bổ sung lưu trong cột `meta` (JSON).
    """
    cfg = config or get_retrieval_config()
    max_article_chars = int(cfg.chunking.get("max_article_chars", 1800))
    max_clause_chars = int(cfg.chunking.get("max_clause_chars", 1400))
    keep_parent_article = bool(cfg.chunking.get("keep_parent_article_chunk", True))

    # Idempotent: xóa toàn bộ chunk cũ của văn bản trước khi tạo mới
    db.query(Chunk).filter(Chunk.document_id == doc.id).delete()
    db.flush()

    nodes = (
        db.query(LegalNode)
        .filter(LegalNode.document_id == doc.id)
        .order_by(LegalNode.thu_tu)
        .all()
    )
    node_by_id: Dict[int, LegalNode] = {n.id: n for n in nodes}
    children_by_parent: Dict[int, List[LegalNode]] = {}
    for n in nodes:
        if n.parent_id is not None:
            children_by_parent.setdefault(n.parent_id, []).append(n)

    def _base_meta(
        *,
        structure_path: str,
        level: str,
        dieu: Optional[str] = None,
        khoan: Optional[str] = None,
        diem: Optional[str] = None,
        parent_node_id: Optional[int] = None,
        parent_chunk_id: Optional[int] = None,
        embed_text: str = "",
    ) -> Dict[str, Any]:
        return {
            "document_id": doc.id,
            "document_name": doc.ten,
            "so_hieu": doc.so_hieu,
            "loai_van_ban": doc.loai_van_ban,
            "linh_vuc": doc.linh_vuc,
            "tinh_trang_hieu_luc": doc.tinh_trang_hieu_luc or "Còn hiệu lực",
            "ngay_hieu_luc": doc.ngay_hieu_luc,
            "nam": doc.nam,
            "url": doc.url,
            "level": level,
            "structure_path": structure_path,
            "dieu": dieu,
            "khoan": khoan,
            "diem": diem,
            "parent_node_id": parent_node_id,
            "parent_chunk_id": parent_chunk_id,
            "embed_text": embed_text,
        }

    dieu_nodes = [n for n in nodes if n.level == "dieu"]
    created = 0

    for dieu in dieu_nodes:
        header = f"Điều {dieu.so_thu_tu}. {dieu.tieu_de or ''}".strip()
        intro_text = (dieu.noi_dung or "").strip()
        dieu_path = build_structure_path(dieu, node_by_id)
        khoans = [c for c in children_by_parent.get(dieu.id, []) if c.level == "khoan"]

        # Ghép đầy đủ nội dung các Khoản/Điểm con nếu `dieu.noi_dung` chỉ chứa phần dẫn nhập ngắn
        khoan_blocks: List[str] = []
        for k in khoans:
            sub_points = [p for p in children_by_parent.get(k.id, []) if p.level == "diem"]
            kb = f"{k.so_thu_tu}. {(k.noi_dung or '').strip()}".strip()
            if sub_points:
                kb = kb + "\n" + "\n".join(f"  {p.so_thu_tu}) {(p.noi_dung or '').strip()}" for p in sub_points)
            khoan_blocks.append(kb)
        children_full_text = "\n".join(khoan_blocks).strip()

        if children_full_text and len(intro_text) < int(len(children_full_text) * 0.7):
            full_body = "\n".join(part for part in (header, intro_text, children_full_text) if part).strip()
        else:
            full_body = "\n".join(part for part in (header, intro_text) if part).strip()

        needs_clause_split = len(full_body) > max_article_chars and bool(khoans)

        parent_chunk_id: Optional[int] = None
        if not needs_clause_split or keep_parent_article:
            citation = f"Điều {dieu.so_thu_tu} — {doc.ten}"
            # Nếu Điều đã tách nhỏ theo Khoản/Điểm, chunk cha chỉ giữ tối đa 2500 ký tự đầu để tránh phình index
            parent_content = full_body[:2500] if needs_clause_split else full_body
            embed_text = build_contextual_embed_text(doc.ten, dieu_path, parent_content)
            parent_chunk = Chunk(
                document_id=doc.id,
                node_id=dieu.id,
                citation=citation,
                content=parent_content,
                meta=_base_meta(
                    structure_path=dieu_path,
                    level="dieu",
                    dieu=dieu.so_thu_tu,
                    parent_node_id=dieu.parent_id,
                    parent_chunk_id=None,
                    embed_text=embed_text,
                ),
            )
            db.add(parent_chunk)
            db.flush()  # Lấy id để gán parent_chunk_id cho các Khoản/Điểm con
            parent_chunk_id = parent_chunk.id
            created += 1

        if needs_clause_split:
            for k in khoans:
                sub_points = [p for p in children_by_parent.get(k.id, []) if p.level == "diem"]
                k_body = f"{header}\nKhoản {k.so_thu_tu}. {k.noi_dung or ''}".strip()
                if sub_points:
                    k_body = k_body + "\n" + "\n".join(
                        f"  {p.so_thu_tu}) {p.noi_dung}" for p in sub_points
                    )
                k_path = build_structure_path(k, node_by_id)

                if len(k_body) > max_clause_chars and sub_points:
                    # Tách tiếp theo Điểm, vẫn liên kết về Điều cha
                    for p in sub_points:
                        p_path = build_structure_path(p, node_by_id)
                        p_content = (
                            f"{header}\nKhoản {k.so_thu_tu}. {k.noi_dung or ''}\n"
                            f"Điểm {p.so_thu_tu}) {p.noi_dung or ''}"
                        ).strip()
                        p_citation = f"Điều {dieu.so_thu_tu}, Khoản {k.so_thu_tu}, Điểm {p.so_thu_tu} — {doc.ten}"
                        p_embed = build_contextual_embed_text(doc.ten, p_path, p_content)
                        db.add(
                            Chunk(
                                document_id=doc.id,
                                node_id=p.id,
                                citation=p_citation,
                                content=p_content,
                                meta=_base_meta(
                                    structure_path=p_path,
                                    level="diem",
                                    dieu=dieu.so_thu_tu,
                                    khoan=k.so_thu_tu,
                                    diem=p.so_thu_tu,
                                    parent_node_id=dieu.id,
                                    parent_chunk_id=parent_chunk_id,
                                    embed_text=p_embed,
                                ),
                            )
                        )
                        created += 1
                else:
                    k_citation = f"Điều {dieu.so_thu_tu}, Khoản {k.so_thu_tu} — {doc.ten}"
                    k_embed = build_contextual_embed_text(doc.ten, k_path, k_body)
                    db.add(
                        Chunk(
                            document_id=doc.id,
                            node_id=k.id,
                            citation=k_citation,
                            content=k_body,
                            meta=_base_meta(
                                structure_path=k_path,
                                level="khoan",
                                dieu=dieu.so_thu_tu,
                                khoan=k.so_thu_tu,
                                parent_node_id=dieu.id,
                                parent_chunk_id=parent_chunk_id,
                                embed_text=k_embed,
                            ),
                        )
                    )
                    created += 1

    # Fallback duy nhất khi văn bản hoàn toàn không có node Điều (giữ nguyên toàn văn theo đoạn văn tự nhiên)
    if created == 0 and doc.clean_text:
        paragraphs = [p.strip() for p in doc.clean_text.split("\n\n") if p.strip()]
        if not paragraphs:
            paragraphs = [doc.clean_text.strip()]
        buf: List[str] = []
        buf_len = 0
        part_idx = 0
        for para in paragraphs:
            if buf and buf_len + len(para) > max_article_chars:
                part_idx += 1
                content = "\n\n".join(buf)
                path_str = f"Phần văn bản {part_idx}"
                db.add(
                    Chunk(
                        document_id=doc.id,
                        node_id=None,
                        citation=f"Đoạn {part_idx} — {doc.ten}",
                        content=content,
                        meta=_base_meta(
                            structure_path=path_str,
                            level="doan",
                            embed_text=build_contextual_embed_text(doc.ten, path_str, content),
                        ),
                    )
                )
                created += 1
                buf = [para]
                buf_len = len(para)
            else:
                buf.append(para)
                buf_len += len(para) + 2
        if buf:
            part_idx += 1
            content = "\n\n".join(buf)
            path_str = f"Phần văn bản {part_idx}"
            db.add(
                Chunk(
                    document_id=doc.id,
                    node_id=None,
                    citation=f"Đoạn {part_idx} — {doc.ten}",
                    content=content,
                    meta=_base_meta(
                        structure_path=path_str,
                        level="doan",
                        embed_text=build_contextual_embed_text(doc.ten, path_str, content),
                    ),
                )
            )
            created += 1

    db.commit()
    return created


def rechunk_all_documents(db: Session, config: Optional[RetrievalConfig] = None) -> Dict[str, Any]:
    """Chạy chunking cấu trúc lại toàn bộ văn bản trong DB (idempotent)."""
    cfg = config or get_retrieval_config()
    docs = db.query(Document).order_by(Document.id.asc()).all()
    total_chunks = 0
    for doc in docs:
        total_chunks += build_structured_chunks_for_document(db, doc, config=cfg)
    return {
        "total_documents": len(docs),
        "total_chunks": total_chunks,
    }
