"""
Script di chuyển toàn bộ dữ liệu từ SQLite (data/app.db) sang PostgreSQL.

Cách chạy:
    cd backend
    python scripts/migrate_sqlite_to_postgres.py --truncate
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from sqlalchemy import Boolean, DateTime, JSON, create_engine, text
from sqlalchemy.dialects.postgresql import JSONB

# Đảm bảo import được package `app`
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import settings
from app.core.database import Base
import app.models.db_models  # noqa: F401  (đăng ký toàn bộ ORM models)

# Thứ tự di chuyển tôn trọng khóa ngoại (Foreign Key)
TABLE_ORDER: List[str] = [
    "app_settings",
    "users",
    "refresh_tokens",
    "chat_sessions",
    "chat_messages",
    "documents",
    "catalog_items",
    "legal_nodes",
    "chunks",
    "labels",
    "crawl_jobs",
    "export_history",
    "document_relations",
]


def _parse_datetime(val: Any) -> Any:
    if val is None or isinstance(val, datetime):
        return val
    s = str(val).strip()
    if not s:
        return None
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return val


def _parse_json(val: Any) -> Any:
    if val is None or isinstance(val, (dict, list)):
        return val
    s = str(val).strip()
    if not s:
        return None
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        return val


def _convert_row(table, row_dict: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for col in table.columns:
        if col.name not in row_dict:
            continue
        val = row_dict[col.name]
        if val is None:
            out[col.name] = None
            continue
        if isinstance(col.type, (JSON, JSONB)):
            out[col.name] = _parse_json(val)
        elif isinstance(col.type, Boolean):
            out[col.name] = bool(val)
        elif isinstance(col.type, DateTime):
            out[col.name] = _parse_datetime(val)
        else:
            out[col.name] = val
    return out


def _topological_sort_legal_nodes(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Đảm bảo parent_id luôn được insert trước node con."""
    by_id = {r["id"]: r for r in rows}
    ordered: List[Dict[str, Any]] = []
    visited = set()

    def visit(node_id: int) -> None:
        if node_id in visited or node_id not in by_id:
            return
        row = by_id[node_id]
        pid = row.get("parent_id")
        if pid is not None and pid in by_id and pid != node_id:
            visit(pid)
        visited.add(node_id)
        ordered.append(row)

    for r in rows:
        visit(r["id"])
    return ordered


def migrate(sqlite_path: Path, pg_url: str, truncate: bool = False, batch_size: int = 1000) -> None:
    if not sqlite_path.exists():
        raise FileNotFoundError(f"Không tìm thấy file SQLite: {sqlite_path}")
    if not pg_url.startswith("postgresql"):
        raise ValueError(f"URL đích phải là PostgreSQL, nhận được: {pg_url}")

    print(f"[1/4] Đọc dữ liệu từ SQLite: {sqlite_path}")
    sq_conn = sqlite3.connect(str(sqlite_path))
    sq_conn.row_factory = sqlite3.Row

    print(f"[2/4] Kết nối PostgreSQL và khởi tạo schema...")
    pg_engine = create_engine(pg_url, pool_pre_ping=True)
    Base.metadata.create_all(bind=pg_engine)

    with pg_engine.begin() as pg_conn:
        if truncate:
            print("      --truncate bật: xóa sạch dữ liệu cũ trên PostgreSQL...")
            tables_csv = ", ".join(f'"{t}"' for t in reversed(TABLE_ORDER))
            pg_conn.execute(text(f"TRUNCATE TABLE {tables_csv} RESTART IDENTITY CASCADE"))

        print("[3/4] Di chuyển dữ liệu từng bảng...")
        sq_tables = {
            r[0]
            for r in sq_conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }

        summary: List[tuple[str, int, int]] = []
        for table_name in TABLE_ORDER:
            if table_name not in sq_tables:
                print(f"  - {table_name}: không có trong SQLite, bỏ qua.")
                continue

            table = Base.metadata.tables[table_name]
            raw_rows = [dict(r) for r in sq_conn.execute(f'SELECT * FROM "{table_name}"').fetchall()]
            sq_count = len(raw_rows)

            if table_name == "legal_nodes" and raw_rows:
                raw_rows = _topological_sort_legal_nodes(raw_rows)

            converted = [_convert_row(table, r) for r in raw_rows]
            if converted:
                for i in range(0, len(converted), batch_size):
                    batch = converted[i : i + batch_size]
                    pg_conn.execute(table.insert(), batch)

            # Đồng bộ lại sequence cho cột id tự tăng của PostgreSQL
            if "id" in table.c and table.c["id"].primary_key:
                pg_conn.execute(
                    text(
                        f"SELECT setval("
                        f"pg_get_serial_sequence('{table_name}', 'id'), "
                        f"COALESCE((SELECT MAX(id) FROM \"{table_name}\"), 1), "
                        f"(SELECT COUNT(*) > 0 FROM \"{table_name}\"))"
                    )
                )

            pg_count = int(pg_conn.execute(text(f'SELECT COUNT(*) FROM "{table_name}"')).scalar() or 0)
            summary.append((table_name, sq_count, pg_count))
            status = "OK" if sq_count == pg_count else "MISMATCH"
            print(f"  - {table_name:20s}: SQLite={sq_count:6d} -> Postgres={pg_count:6d} [{status}]")

    sq_conn.close()
    pg_engine.dispose()

    print("\n[4/4] Tổng kết di chuyển dữ liệu:")
    mismatches = [s for s in summary if s[1] != s[2]]
    total_rows = sum(s[2] for s in summary)
    print(f"  Tổng số bảng: {len(summary)} | Tổng số bản ghi trên PostgreSQL: {total_rows}")
    if mismatches:
        raise RuntimeError(f"Có bảng lệch số bản ghi: {mismatches}")
    print("  Hoàn tất 100% — dữ liệu khớp hoàn toàn!")


def main() -> None:
    parser = argparse.ArgumentParser(description="Chuyển toàn bộ dữ liệu từ SQLite sang PostgreSQL.")
    parser.add_argument(
        "--sqlite-path",
        type=Path,
        default=settings.db_path,
        help="Đường dẫn tới file SQLite nguồn (mặc định: data/app.db)",
    )
    parser.add_argument(
        "--pg-url",
        type=str,
        default="",
        help="Chuỗi kết nối PostgreSQL đích (mặc định lấy từ .env)",
    )
    parser.add_argument(
        "--truncate",
        action="store_true",
        help="Xóa sạch dữ liệu cũ trên PostgreSQL trước khi nạp (idempotent)",
    )
    args = parser.parse_args()

    pg_url = args.pg_url.strip() or settings.effective_database_url
    migrate(sqlite_path=args.sqlite_path, pg_url=pg_url, truncate=args.truncate)


if __name__ == "__main__":
    main()
