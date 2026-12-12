"""Fast Free-Tier-safe migration from local PostgreSQL to Cloud PostgreSQL (Neon/Supabase) using bulk execute_values.

Usage:
    python backend/scripts/migrate_to_cloud_postgres.py --dst-url "$CLOUD_DATABASE_URL"
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Set

import psycopg2
from psycopg2.extras import Json, execute_values
from sqlalchemy import create_engine
from sqlalchemy.orm import defer, sessionmaker

ROOT_DIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import settings
from app.core.database import Base
from app.models.db_models import (  # noqa: F401
    CatalogItem,
    Chunk,
    Document,
    DocumentRelation,
    LegalNode,
)

PRIORITY_PATTERNS = (
    "45/2019/QH14",
    "91/2015/QH13",
    "100/2015/QH13",
    "52/2014/QH13",
    "31/2024/QH15",
    "41/2024/QH15",
    "59/2020/QH14",
    "61/2020/QH14",
    "27/2023/QH15",
    "29/2023/QH15",
    "168/2024",
    "100/2019",
    "145/2020",
    "109/2025",
    "111/2013",
    "04/2007/QH12",
    "24/2018/QH14",
    "13/2023/NĐ-CP",
    "50/2005/QH11",
    "36/2024/QH15",
    "92/2015/QH13",
)


def _sa_pg_url(url: str) -> str:
    u = url.strip()
    if u.startswith("postgres://"):
        return u.replace("postgres://", "postgresql+psycopg2://", 1)
    if u.startswith("postgresql://"):
        return u.replace("postgresql://", "postgresql+psycopg2://", 1)
    return u


def _raw_pg_url(url: str) -> str:
    return url.strip().replace("postgresql+psycopg2://", "postgresql://", 1)


def _pick_priority_doc_ids(src_db: Any, max_docs: int = 240) -> List[int]:
    docs = (
        src_db.query(Document.id, Document.so_hieu, Document.ten, Document.loai_van_ban, Document.ngay_ban_hanh)
        .order_by(Document.id.asc())
        .all()
    )
    chosen: List[int] = []
    seen: Set[int] = set()

    # Tier 1 (ALWAYS first): Core statutes/decrees matching PRIORITY_PATTERNS, Hiến pháp, Dự thảo
    for d in docs:
        sh = (d.so_hieu or "").upper()
        ten = (d.ten or "").lower()
        loai = (d.loai_van_ban or "").lower()
        if any(pat.upper() in sh for pat in PRIORITY_PATTERNS) or loai in ("hiến pháp", "dự thảo") or "hiến pháp" in ten:
            if d.id not in seen:
                seen.add(d.id)
                chosen.append(d.id)

    # Tier 2: Remaining Bộ luật / Luật sorted newest first
    remaining = [d for d in docs if d.id not in seen]
    tier2 = [d for d in remaining if (d.loai_van_ban or "").lower() in ("bộ luật", "luật") or "luật " in (d.ten or "").lower()]
    tier2.sort(key=lambda x: ((x.ngay_ban_hanh or ""), x.id), reverse=True)
    for d in tier2:
        if len(chosen) >= max_docs:
            break
        seen.add(d.id)
        chosen.append(d.id)

    # Tier 3: Remaining newest documents (Nghị định / Thông tư) up to max_docs
    tier3 = [d for d in docs if d.id not in seen]
    tier3.sort(key=lambda x: ((x.ngay_ban_hanh or ""), x.id), reverse=True)
    for d in tier3:
        if len(chosen) >= max_docs:
            break
        seen.add(d.id)
        chosen.append(d.id)

    return chosen[:max_docs]


def migrate(src_url: str, dst_url: str, *, max_docs: int = 260, max_chunk_bytes: int = 110 * 1024 * 1024) -> Dict[str, Any]:
    src_engine = create_engine(_sa_pg_url(src_url), pool_pre_ping=True)
    dst_engine = create_engine(_sa_pg_url(dst_url), pool_pre_ping=True)
    Base.metadata.create_all(bind=dst_engine)

    SrcSession = sessionmaker(bind=src_engine)
    src_db = SrcSession()

    conn = psycopg2.connect(_raw_pg_url(dst_url))
    cur = conn.cursor()
    try:
        cur.execute("TRUNCATE TABLE chunks, legal_nodes, labels, document_relations, documents, catalog_items RESTART IDENTITY CASCADE;")
        conn.commit()

        # 1. Documents (all metadata + clipped clean_text, no raw_text bloat)
        all_docs = src_db.query(Document).options(defer(Document.raw_text)).order_by(Document.id.asc()).all()
        doc_tuples = [
            (
                d.id, d.so_hieu, d.ten, d.loai_van_ban, d.co_quan_ban_hanh, d.ngay_ban_hanh, d.ngay_hieu_luc,
                d.nam, d.tinh_trang_hieu_luc, d.linh_vuc, d.nguon, d.url, d.content_hash, None, d.processed_path,
                None, (d.clean_text[:12000] if d.clean_text else None), d.quality_score,
                Json(d.quality_report) if d.quality_report is not None else None,
                d.total_articles, d.scope_info, d.crawled_at, d.updated_at,
            )
            for d in all_docs
        ]
        execute_values(
            cur,
            """INSERT INTO documents (
                id, so_hieu, ten, loai_van_ban, co_quan_ban_hanh, ngay_ban_hanh, ngay_hieu_luc,
                nam, tinh_trang_hieu_luc, linh_vuc, nguon, url, content_hash, raw_path, processed_path,
                raw_text, clean_text, quality_score, quality_report, total_articles, scope_info, crawled_at, updated_at
            ) VALUES %s""",
            doc_tuples,
            page_size=400,
        )
        conn.commit()

        # 2. CatalogItems
        cat_rows = src_db.query(CatalogItem).order_by(CatalogItem.id.asc()).all()
        cat_tuples = [
            (
                c.id, c.ten, c.so_hieu, c.nam, c.loai_van_ban, c.linh_vuc, c.tu_khoa,
                c.nguon, c.url, c.trang_thai, c.error_message, c.document_id, c.created_at, c.updated_at,
            )
            for c in cat_rows
        ]
        execute_values(
            cur,
            """INSERT INTO catalog_items (
                id, ten, so_hieu, nam, loai_van_ban, linh_vuc, tu_khoa,
                nguon, url, trang_thai, error_message, document_id, created_at, updated_at
            ) VALUES %s""",
            cat_tuples,
            page_size=500,
        )
        conn.commit()

        # 3. DocumentRelations
        rel_rows = src_db.query(DocumentRelation).order_by(DocumentRelation.id.asc()).all()
        rel_tuples = [
            (
                r.id, r.source_document_id, r.source_so_hieu, r.source_ten,
                r.target_document_id, r.target_so_hieu, r.target_ten,
                r.relation_type, r.note, r.source, r.confidence, r.created_at,
            )
            for r in rel_rows
        ]
        if rel_tuples:
            execute_values(
                cur,
                """INSERT INTO document_relations (
                    id, source_document_id, source_so_hieu, source_ten,
                    target_document_id, target_so_hieu, target_ten,
                    relation_type, note, source, confidence, created_at
                ) VALUES %s""",
                rel_tuples,
                page_size=500,
            )
            conn.commit()

        # 4. Priority LegalNodes & Chunks (batched via execute_values -> <15s total!)
        priority_ids = _pick_priority_doc_ids(src_db, max_docs=max_docs)
        node_tuples: List[tuple] = []
        chunk_tuples: List[tuple] = []
        chunk_bytes = 0
        docs_with_full_text = 0

        for did in priority_ids:
            if chunk_bytes >= max_chunk_bytes:
                break
            nodes = src_db.query(LegalNode).filter(LegalNode.document_id == did).order_by(LegalNode.id.asc()).all()
            chunks = src_db.query(Chunk).filter(Chunk.document_id == did).order_by(Chunk.id.asc()).all()
            for n in nodes:
                node_tuples.append(
                    (n.id, n.document_id, n.parent_id, n.level, n.so_thu_tu, n.article_number, n.tieu_de, n.noi_dung, n.thu_tu)
                )
            for c in chunks:
                chunk_tuples.append(
                    (c.id, c.document_id, c.node_id, c.citation, c.content, Json(c.meta) if c.meta is not None else None, c.created_at)
                )
                chunk_bytes += len((c.content or "").encode("utf-8"))
            docs_with_full_text += 1

        if node_tuples:
            execute_values(
                cur,
                """INSERT INTO legal_nodes (
                    id, document_id, parent_id, level, so_thu_tu, article_number, tieu_de, noi_dung, thu_tu
                ) VALUES %s""",
                node_tuples,
                page_size=1000,
            )
            conn.commit()

        if chunk_tuples:
            execute_values(
                cur,
                """INSERT INTO chunks (
                    id, document_id, node_id, citation, content, meta, created_at
                ) VALUES %s""",
                chunk_tuples,
                page_size=1000,
            )
            conn.commit()

        # 5. Reset sequences
        for tbl in ("catalog_items", "documents", "document_relations", "legal_nodes", "chunks"):
            cur.execute(f"SELECT setval(pg_get_serial_sequence('{tbl}', 'id'), COALESCE((SELECT MAX(id) FROM {tbl}), 1), true);")
        conn.commit()

        cur.execute("SELECT pg_size_pretty(pg_database_size(current_database()));")
        db_size = cur.fetchone()[0]
        return {
            "documents": len(doc_tuples),
            "catalog_items": len(cat_tuples),
            "document_relations": len(rel_tuples),
            "priority_docs_with_nodes_and_chunks": docs_with_full_text,
            "legal_nodes": len(node_tuples),
            "chunks": len(chunk_tuples),
            "chunk_payload_mb": round(chunk_bytes / (1024 * 1024), 2),
            "cloud_db_total_size": db_size,
        }
    finally:
        cur.close()
        conn.close()
        src_db.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Migrate LegalVN DB to Cloud Postgres (Free-Tier safe).")
    parser.add_argument("--src-url", type=str, default=settings.effective_database_url)
    parser.add_argument("--dst-url", type=str, default=os.getenv("CLOUD_DATABASE_URL", ""))
    parser.add_argument("--max-docs", type=int, default=260)
    args = parser.parse_args()

    if not args.dst_url:
        raise SystemExit("ERROR: Provide --dst-url or CLOUD_DATABASE_URL env var.")

    stats = migrate(args.src_url, args.dst_url, max_docs=args.max_docs)
    print(json.dumps(stats, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
