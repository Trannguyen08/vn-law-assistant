"""Script re-index idempotent: tái tạo chunks cấu trúc + rebuild BM25 & FAISS vector index.

Cách chạy:
  PYTHONPATH=backend ./backend/.venv/Scripts/python.exe backend/scripts/reindex.py
  PYTHONPATH=backend ./backend/.venv/Scripts/python.exe backend/scripts/reindex.py --chunks-only
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import SessionLocal, init_db  # noqa: E402
from app.pipeline.index import search_index as legacy_search_index  # noqa: E402
from app.retrieval.chunker import rechunk_all_documents  # noqa: E402
from app.retrieval.config import get_retrieval_config  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Re-chunk và re-index toàn bộ văn bản pháp luật (idempotent).")
    parser.add_argument("--chunks-only", action="store_true", help="Chỉ chạy lại chunking + BM25, chưa build FAISS.")
    args = parser.parse_args()

    init_db()
    cfg = get_retrieval_config()
    db = SessionLocal()
    try:
        t0 = time.perf_counter()
        chunk_stats = rechunk_all_documents(db, config=cfg)
        t_chunk = (time.perf_counter() - t0) * 1000.0
        print(
            f"[1/2] Re-chunk hoàn tất (idempotent): "
            f"{chunk_stats['total_documents']} văn bản -> {chunk_stats['total_chunks']} chunks "
            f"({t_chunk:.1f} ms)"
        )

        # Đồng bộ lại snapshot BM25 legacy để chế độ legacy vẫn hoạt động bình thường
        legacy_stats = legacy_search_index.rebuild(db)
        print(f"[Legacy BM25] Synced {legacy_stats['total_chunks']} chunks.")

        if args.chunks_only:
            return

        # Build FAISS vector index + BM25 mới (nếu đã cài faiss & sentence-transformers)
        try:
            from app.retrieval.vector_store import FaissVectorStore

            t1 = time.perf_counter()
            store = FaissVectorStore(cfg)
            vec_stats = store.rebuild_from_db(db)
            t_vec = (time.perf_counter() - t1) * 1000.0
            print(
                f"[2/2] FAISS index hoàn tất: {vec_stats['total_vectors']} vectors "
                f"(dim={vec_stats['dim']}, model={vec_stats['model']}, device={vec_stats['device']}) "
                f"trong {t_vec / 1000.0:.2f}s -> {vec_stats['index_path']}"
            )
        except ImportError as exc:
            print(f"[2/2] Bỏ qua FAISS vector build (chưa có module/thư viện): {exc}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
