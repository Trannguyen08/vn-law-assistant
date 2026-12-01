"""Service điều phối toàn bộ pipeline xử lý một văn bản: Fetch -> Clean -> Parse -> Scope -> Quality -> Label -> DB & JSON -> Chunks."""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.core.config import settings
from app.crawlers.registry import get_source
from app.models.db_models import CatalogItem, Document, Label, LegalNode
from app.pipeline.clean import clean_legal_text
from app.pipeline.label import label_articles_with_llm, label_document_rule_based
from app.pipeline.parse import filter_nodes_by_scope, parse_legal_structure
from app.pipeline.quality import evaluate_document_quality
from app.retrieval.chunker import build_structured_chunks_for_document

logger = logging.getLogger(__name__)


def resolve_catalog_item(
    db: Session,
    item: CatalogItem,
    source_name: Optional[str] = None,
    rps: float = 1.0,
) -> Optional[str]:
    """Tự động tìm kiếm và resolve CatalogItem sang URL thực trên nguồn."""
    if item.url and item.url.startswith("http"):
        return item.url

    src = get_source(source_name or item.nguon or "vbpl", rps=rps)
    queries = []
    if item.so_hieu:
        queries.append(item.so_hieu)
    if item.tu_khoa and item.tu_khoa not in queries:
        queries.append(item.tu_khoa)
    if item.ten and item.ten not in queries:
        queries.append(item.ten)

    for q in queries:
        results = src.search(q, limit=5)
        if results:
            best = results[0]
            # Ưu tiên kết quả khớp chính xác số hiệu nếu có
            if item.so_hieu:
                from app.services.legal_graph_service import normalize_so_hieu

                target_sh = normalize_so_hieu(item.so_hieu)
                for r in results:
                    if r.so_hieu and normalize_so_hieu(r.so_hieu) == target_sh:
                        best = r
                        break
            item.url = best.url
            item.nguon = src.name
            item.error_message = None
            db.commit()
            return best.url

    item.trang_thai = "not_found"
    item.error_message = f"Không tìm thấy URL phù hợp trên nguồn {src.name}"
    db.commit()
    return None


def save_processed_document(
    db: Session,
    *,
    url: str,
    source_name: str,
    metadata: Dict[str, Any],
    raw_text: str,
    content_hash: str,
    raw_path: Optional[str] = None,
    detail_mode: str = "full",
    first_n: Optional[int] = None,
    article_start: Optional[int] = None,
    article_end: Optional[int] = None,
    selected_chapters: Optional[List[str]] = None,
    do_clean: bool = True,
    do_label_rule: bool = True,
    do_label_llm: bool = False,
    do_index: bool = True,
    overwrite: bool = False,
) -> Document:
    """Chạy pipeline làm sạch, tách cấu trúc, đánh giá chất lượng, gán nhãn và lưu SQLite + JSON."""
    existing = db.query(Document).filter(Document.url == url).first()
    if existing and not overwrite and existing.content_hash == content_hash and detail_mode == "full":
        return existing

    raw_text = (raw_text or "").replace("\x00", "")
    clean_text = clean_legal_text(raw_text) if do_clean else raw_text
    clean_text = (clean_text or "").replace("\x00", "")
    all_nodes = parse_legal_structure(clean_text)
    scoped_nodes, scope_desc = filter_nodes_by_scope(
        all_nodes,
        detail_mode=detail_mode,
        first_n=first_n,
        article_start=article_start,
        article_end=article_end,
        selected_chapters=selected_chapters,
    )

    quality = evaluate_document_quality(metadata, clean_text, scoped_nodes)

    labels_data: List[Dict[str, Any]] = []
    if do_label_rule:
        labels_data.extend(label_document_rule_based(metadata, clean_text, scoped_nodes))
    if do_label_llm:
        labels_data.extend(label_articles_with_llm(metadata.get("ten") or "", scoped_nodes))

    # Cập nhật lĩnh vực từ nhãn suy luận nếu metadata chưa có
    linh_vuc = metadata.get("linh_vuc")
    if not linh_vuc:
        for lb in labels_data:
            if lb["category"] == "linh_vuc" and lb["node_temp_id"] is None:
                linh_vuc = lb["value"]
                break

    if existing:
        doc = existing
        db.query(LegalNode).filter(LegalNode.document_id == doc.id).delete()
        db.query(Label).filter(Label.document_id == doc.id).delete()
    else:
        doc = Document(url=url, nguon=source_name)
        db.add(doc)

    doc.so_hieu = metadata.get("so_hieu")
    doc.ten = metadata.get("ten") or "Văn bản pháp luật"
    doc.loai_van_ban = metadata.get("loai_van_ban") or "Luật"
    doc.co_quan_ban_hanh = metadata.get("co_quan_ban_hanh") or "Quốc hội"
    doc.ngay_ban_hanh = metadata.get("ngay_ban_hanh")
    doc.ngay_hieu_luc = metadata.get("ngay_hieu_luc")
    doc.nam = metadata.get("nam")
    doc.tinh_trang_hieu_luc = metadata.get("tinh_trang_hieu_luc") or "Còn hiệu lực"
    doc.linh_vuc = linh_vuc or "Khác"
    doc.nguon = source_name
    doc.content_hash = content_hash
    doc.raw_path = raw_path
    doc.raw_text = raw_text
    doc.clean_text = clean_text
    doc.quality_score = quality["score"]
    doc.quality_report = quality
    doc.total_articles = sum(1 for n in scoped_nodes if n.level == "dieu")
    doc.scope_info = scope_desc
    doc.crawled_at = datetime.now(timezone.utc)
    db.flush()

    # Lưu cây LegalNode (mapping temp_id -> DB id)
    temp_to_db_id: Dict[int, int] = {}
    for n in scoped_nodes:
        parent_db_id = temp_to_db_id.get(n.parent_temp_id) if n.parent_temp_id else None
        db_node = LegalNode(
            document_id=doc.id,
            parent_id=parent_db_id,
            level=n.level,
            so_thu_tu=n.so_thu_tu,
            article_number=n.article_number,
            tieu_de=n.tieu_de,
            noi_dung=n.noi_dung,
            thu_tu=n.thu_tu,
        )
        db.add(db_node)
        db.flush()
        temp_to_db_id[n.temp_id] = db_node.id

    # Lưu Label
    for lb in labels_data:
        node_db_id = temp_to_db_id.get(lb["node_temp_id"]) if lb.get("node_temp_id") else None
        db.add(
            Label(
                document_id=doc.id,
                node_id=node_db_id,
                category=lb["category"],
                value=lb["value"],
                source=lb.get("source", "rule"),
                confidence=lb.get("confidence", 1.0),
            )
        )

    # Lưu file JSON chuẩn vào data/processed/
    processed_file = settings.processed_dir / f"doc_{doc.id}.json"
    processed_payload = {
        "id": doc.id,
        "so_hieu": doc.so_hieu,
        "ten": doc.ten,
        "loai_van_ban": doc.loai_van_ban,
        "co_quan_ban_hanh": doc.co_quan_ban_hanh,
        "ngay_ban_hanh": doc.ngay_ban_hanh,
        "ngay_hieu_luc": doc.ngay_hieu_luc,
        "nam": doc.nam,
        "tinh_trang_hieu_luc": doc.tinh_trang_hieu_luc,
        "linh_vuc": doc.linh_vuc,
        "nguon": doc.nguon,
        "url": doc.url,
        "scope_info": doc.scope_info,
        "quality_report": quality,
        "nodes": [n.to_dict() for n in scoped_nodes],
        "labels": labels_data,
    }
    processed_file.write_text(
        json.dumps(processed_payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    doc.processed_path = str(processed_file)

    db.commit()
    db.refresh(doc)

    if do_index:
        build_structured_chunks_for_document(db, doc)

    # Tự động trích xuất Legal Graph cho văn bản vừa xử lý (chỉ extract, link toàn cục chạy ở cuối Job/Rebuild)
    try:
        from app.services.legal_graph_service import extract_relations_from_document

        extract_relations_from_document(db, doc)
        db.commit()
    except Exception:
        db.rollback()

    return doc


def crawl_and_process_catalog_item(
    db: Session,
    item: CatalogItem,
    *,
    source_name: str = "vbpl",
    detail_mode: str = "full",
    first_n: Optional[int] = None,
    article_start: Optional[int] = None,
    article_end: Optional[int] = None,
    selected_chapters: Optional[List[str]] = None,
    do_clean: bool = True,
    do_label_rule: bool = True,
    do_label_llm: bool = False,
    do_index: bool = True,
    overwrite: bool = False,
    rps: float = 1.0,
) -> Document:
    """Resolve (nếu cần), tải HTML từ nguồn và chạy full pipeline cho 1 CatalogItem."""
    url = item.url
    if not url:
        url = resolve_catalog_item(db, item, source_name=source_name, rps=rps)
    if not url:
        raise ValueError(f"Không tìm thấy URL cho '{item.ten}' trên nguồn {source_name}")

    # Chọn nguồn phù hợp: nếu người dùng chỉ định chinhphu nhưng URL catalog là vbpl.vn cũ -> ưu tiên kéo thẳng Công báo API
    effective_source = source_name
    if "chinhphu.vn" in url:
        effective_source = "chinhphu"
    elif "vbpl.vn" in url and source_name != "chinhphu":
        effective_source = "vbpl"

    raw_doc = None
    parsed = None
    if effective_source == "chinhphu" and "vbpl.vn" in url and (item.so_hieu or item.ten):
        from app.crawlers.sources.chinhphu import ChinhPhuSource
        import hashlib

        cb_src = ChinhPhuSource(rps=rps)
        cb_text = cb_src._fetch_text_from_congbao_api(item.so_hieu) if item.so_hieu else ""
        if len((cb_text or "").strip()) >= 150:
            h = hashlib.sha256(cb_text.encode("utf-8")).hexdigest()
            raw_doc = type("FallbackRaw", (), {"content_hash": h, "raw_path": None})()
            parsed = {
                "metadata": {
                    "so_hieu": item.so_hieu,
                    "ten": item.ten,
                    "loai_van_ban": item.loai_van_ban or "Luật",
                    "co_quan_ban_hanh": "Quốc hội" if item.loai_van_ban in ("Luật", "Bộ luật", "Hiến pháp") else "Chính phủ",
                    "nam": item.nam,
                    "tinh_trang_hieu_luc": "Còn hiệu lực",
                },
                "raw_text": cb_text,
            }

    if parsed is None:
        src = get_source(effective_source, rps=rps)
        try:
            raw_doc = src.fetch_document(url, use_cache=not overwrite)
            parsed = src.parse(raw_doc)
        except Exception as primary_exc:
            # Nếu vbpl.vn bị chặn WAF 403 (hoặc lỗi mạng) -> tự động fallback sang API Công báo Chính phủ (100% có dấu)
            if effective_source == "vbpl" and (item.so_hieu or item.ten):
                from app.crawlers.sources.chinhphu import ChinhPhuSource
                import hashlib

                cb_src = ChinhPhuSource(rps=rps)
                cb_text = cb_src._fetch_text_from_congbao_api(item.so_hieu) if item.so_hieu else ""
                if len((cb_text or "").strip()) >= 150:
                    effective_source = "chinhphu"
                    h = hashlib.sha256(cb_text.encode("utf-8")).hexdigest()
                    raw_doc = type("FallbackRaw", (), {"content_hash": h, "raw_path": None})()
                    parsed = {
                        "metadata": {
                            "so_hieu": item.so_hieu,
                            "ten": item.ten,
                            "loai_van_ban": item.loai_van_ban or "Luật",
                            "co_quan_ban_hanh": "Quốc hội" if item.loai_van_ban in ("Luật", "Bộ luật", "Hiến pháp") else "Chính phủ",
                            "nam": item.nam,
                            "tinh_trang_hieu_luc": "Còn hiệu lực",
                        },
                        "raw_text": cb_text,
                    }
                else:
                    raise primary_exc
            else:
                raise primary_exc

    meta = dict(parsed.get("metadata") or {})
    # Bổ sung metadata từ catalog nếu nguồn thiếu
    meta["ten"] = meta.get("ten") or item.ten
    meta["so_hieu"] = meta.get("so_hieu") or item.so_hieu
    meta["nam"] = meta.get("nam") or item.nam
    meta["loai_van_ban"] = meta.get("loai_van_ban") or item.loai_van_ban or "Luật"
    meta["linh_vuc"] = item.linh_vuc or meta.get("linh_vuc")

    doc = save_processed_document(
        db,
        url=url,
        source_name=effective_source,
        metadata=meta,
        raw_text=parsed.get("raw_text") or "",
        content_hash=raw_doc.content_hash,
        raw_path=raw_doc.raw_path,
        detail_mode=detail_mode,
        first_n=first_n,
        article_start=article_start,
        article_end=article_end,
        selected_chapters=selected_chapters,
        do_clean=do_clean,
        do_label_rule=do_label_rule,
        do_label_llm=do_label_llm,
        do_index=do_index,
        overwrite=overwrite,
    )

    item.trang_thai = "da_crawl"
    item.document_id = doc.id
    item.error_message = None
    db.commit()
    return doc


def serialize_document_for_export(db: Session, doc: Document) -> Dict[str, Any]:
    """Chuyển đổi Document SQLAlchemy thành dict đầy đủ cho Exporter."""
    nodes = (
        db.query(LegalNode)
        .filter(LegalNode.document_id == doc.id)
        .order_by(LegalNode.thu_tu)
        .all()
    )
    labels = db.query(Label).filter(Label.document_id == doc.id).all()
    return {
        "id": doc.id,
        "so_hieu": doc.so_hieu,
        "ten": doc.ten,
        "loai_van_ban": doc.loai_van_ban,
        "co_quan_ban_hanh": doc.co_quan_ban_hanh,
        "ngay_ban_hanh": doc.ngay_ban_hanh,
        "ngay_hieu_luc": doc.ngay_hieu_luc,
        "nam": doc.nam,
        "tinh_trang_hieu_luc": doc.tinh_trang_hieu_luc,
        "linh_vuc": doc.linh_vuc,
        "nguon": doc.nguon,
        "url": doc.url,
        "quality_score": doc.quality_score,
        "total_articles": doc.total_articles,
        "scope_info": doc.scope_info,
        "clean_text": doc.clean_text,
        "nodes": [
            {
                "id": n.id,
                "parent_id": n.parent_id,
                "level": n.level,
                "so_thu_tu": n.so_thu_tu,
                "article_number": n.article_number,
                "tieu_de": n.tieu_de,
                "noi_dung": n.noi_dung,
            }
            for n in nodes
        ],
        "labels": [
            {
                "id": lb.id,
                "node_id": lb.node_id,
                "category": lb.category,
                "value": lb.value,
                "source": lb.source,
                "confidence": lb.confidence,
            }
            for lb in labels
        ],
    }


def ingest_demo_documents(db: Session, overwrite: bool = False) -> List[Document]:
    """Nạp bộ văn bản mẫu offline chất lượng cao để demo không cần mạng."""
    from app.services.demo_data import DEMO_DOCUMENTS

    docs: List[Document] = []
    for item in DEMO_DOCUMENTS:
        raw_text = item["text"]
        content_hash = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()
        doc = save_processed_document(
            db,
            url=item["url"],
            source_name=item["nguon"],
            metadata=item,
            raw_text=raw_text,
            content_hash=content_hash,
            do_clean=True,
            do_label_rule=True,
            do_label_llm=False,
            do_index=True,
            overwrite=overwrite,
        )
        # Đồng bộ trạng thái trên catalog nếu có
        cat = db.query(CatalogItem).filter(CatalogItem.ten == item["ten"]).first()
        if cat:
            cat.url = item["url"]
            cat.trang_thai = "da_crawl"
            cat.document_id = doc.id
            cat.error_message = None
            db.commit()
        docs.append(doc)
    return docs
