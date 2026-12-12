"""
Xuất toàn bộ chunks từ PostgreSQL ra gói gọn nhẹ để encode FAISS trên Google Colab T4 GPU (~2 phút).

Đầu ra (trong `data/exports/`):
  1. `colab_passages.jsonl.gz` (~35-45 MB) — upload file này lên Google Colab T4 để encode.
  2. `faiss_chunks_meta.json` — bản metadata khớp thứ tự 1-1 với `faiss_chunks.index` từ Colab.

Sau khi tải `faiss_chunks.index` từ Colab về, copy cả 2 file:
  - `faiss_chunks.index`       -> `data/index/faiss_chunks.index`
  - `faiss_chunks_meta.json`   -> `data/index/faiss_chunks_meta.json`
rồi khởi động lại backend là Semantic + Hybrid RAG hoạt động 100% trên toàn bộ 166k+ chunks!
"""

from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path

from sqlalchemy.orm import defer

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import settings
from app.core.database import SessionLocal
from app.models.db_models import Chunk, Document
from app.retrieval.config import get_retrieval_config
from app.retrieval.vector_store import FaissVectorStore


def main() -> None:
    rcfg = get_retrieval_config()
    vs = FaissVectorStore(rcfg)
    model_name = vs.model_name
    max_chars = int(rcfg.embedding.get("max_passage_chars", 900))
    prefix = str(rcfg.embedding.get("passage_prefix", "passage: ")) if "e5" in model_name.lower() else ""
    dim = 384 if "small" in model_name.lower() else (768 if "base" in model_name.lower() else 1024)

    out_dir = settings.exports_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    passages_path = out_dir / "colab_passages.jsonl.gz"
    meta_path = out_dir / "faiss_chunks_meta.json"

    db = SessionLocal()
    items = []
    count = 0
    try:
        rows = (
            db.query(Chunk, Document)
            .join(Document, Chunk.document_id == Document.id)
            .options(defer(Document.raw_text), defer(Document.clean_text))
            .order_by(Chunk.id.asc())
            .yield_per(2000)
        )
        with gzip.open(passages_path, "wt", encoding="utf-8") as gz:
            # Dòng header cấu hình để Colab đọc tự động model_name & normalize
            gz.write(
                json.dumps(
                    {
                        "_config": True,
                        "model_name": model_name,
                        "normalize": bool(rcfg.embedding.get("normalize", True)),
                        "expected_dim": dim,
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
            for chunk, doc in rows:
                item, embed_text = vs._build_item_and_embed_text(chunk, doc)
                formatted = f"{prefix}{(embed_text or '')[:max_chars]}"
                gz.write(json.dumps({"t": formatted}, ensure_ascii=False) + "\n")
                items.append(item)
                count += 1
    finally:
        db.close()

    meta_path.write_text(
        json.dumps(
            {
                "model_name": model_name,
                "dim": dim,
                "items": items,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    print(f"EXPORTED {count} CHUNKS SUCCESSFULLY!")
    print(f"  1. Upload len Colab T4 : {passages_path} ({passages_path.stat().st_size / 1024 / 1024:.1f} MB)")
    print(f"  2. Metadata san sang   : {meta_path} ({meta_path.stat().st_size / 1024 / 1024:.1f} MB)")
    print(f"  Model                  : {model_name} (dim={dim})")


if __name__ == "__main__":
    main()
