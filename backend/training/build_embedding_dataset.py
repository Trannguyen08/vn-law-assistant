"""Build leak-free training/validation triplet datasets for E5 embedding fine-tuning.

Creates (query, positive_passage, hard_negative_passage) triplets from:
1. Real Vietnamese legal articles stored in LegalVN's database (`documents` + `legal_nodes`).
2. Colloquial legal QA pairs in `eval/dataset_draft.jsonl`.

Leakage prevention:
- Strictly filters out any question overlapping with `config/golden_eval_100.yaml`.
- Splits train/val by `document_id` group so unseen documents are evaluated cleanly.

Usage:
    python backend/training/build_embedding_dataset.py --max-triplets 6000
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

import yaml

ROOT_DIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


QUERY_TEMPLATES = [
    "Quy định về {title} theo {doc_name} là gì?",
    "{title} trong {doc_name} được quy định như thế nào?",
    "Pháp luật Việt Nam quy định gì về {title} ({domain})?",
]


def normalize_query(text: str) -> str:
    """Normalize text for deduplication and leakage checks."""
    cleaned = re.sub(r"\s+", " ", (text or "").strip().lower())
    cleaned = re.sub(r"[^\w\sà-ỹđ]", "", cleaned)
    return cleaned.strip()


def load_golden_holdout_queries(golden_path: Path) -> Set[str]:
    """Load normalized queries from golden_eval_100.yaml so they never leak into train."""
    if not golden_path.exists():
        return set()
    data = yaml.safe_load(golden_path.read_text(encoding="utf-8")) or {}
    questions = data.get("questions") or []
    return {normalize_query(q.get("question", "")) for q in questions if q.get("question")}


def format_passage(doc_name: str, article_no: str, title: str, content: str, max_chars: int = 900) -> str:
    """Format passage consistent with runtime VectorStore/Chunker representation."""
    header = f"{doc_name} > Điều {article_no}"
    if title:
        header = f"{header}. {title}"
    body = re.sub(r"\s+", " ", (content or "").strip())
    return f"{header}: {body}"[:max_chars].strip()


def _is_informative_title(title: str) -> bool:
    t = (title or "").strip()
    if len(t) < 8 or len(t) > 180:
        return False
    low = t.lower()
    # Skip overly generic structural titles that don't form meaningful queries
    generic_prefixes = ("phạm vi điều chỉnh", "đối tượng áp dụng", "hiệu lực thi hành", "tổ chức thực hiện")
    return not any(low.startswith(g) for g in generic_prefixes)


def build_triplets_from_articles(
    articles_by_doc: Dict[int, List[Dict[str, Any]]],
    *,
    max_per_doc: int = 12,
    max_total: int = 6000,
    seed: int = 42,
    holdout_queries: Optional[Set[str]] = None,
) -> List[Dict[str, Any]]:
    """Build (query, positive, hard_negative) triplets with same-document hard negatives."""
    rng = random.Random(seed)
    holdout = holdout_queries or set()
    seen_queries: Set[str] = set()
    triplets: List[Dict[str, Any]] = []

    doc_ids = sorted(articles_by_doc.keys())
    rng.shuffle(doc_ids)

    for doc_id in doc_ids:
        arts = articles_by_doc[doc_id]
        if len(arts) < 2:
            continue

        candidates = [a for a in arts if _is_informative_title(a.get("tieu_de", "")) and len(a.get("noi_dung", "")) >= 60]
        if not candidates:
            continue
        rng.shuffle(candidates)

        created_for_doc = 0
        for idx, art in enumerate(candidates):
            if created_for_doc >= max_per_doc or len(triplets) >= max_total:
                break

            doc_name = art["doc_name"]
            domain = art.get("domain") or "Pháp luật Việt Nam"
            title = art["tieu_de"].strip().rstrip(".:;")
            template = QUERY_TEMPLATES[(doc_id + idx) % len(QUERY_TEMPLATES)]
            query = template.format(title=title, doc_name=doc_name, domain=domain)
            norm_q = normalize_query(query)
            if not norm_q or norm_q in holdout or norm_q in seen_queries:
                continue

            # Hard negative: a different article from the SAME document (high lexical/topic overlap!)
            siblings = [a for a in arts if a["node_id"] != art["node_id"] and len(a.get("noi_dung", "")) >= 60]
            if not siblings:
                continue
            hard_neg = rng.choice(siblings)

            pos_text = format_passage(doc_name, art["so_thu_tu"], title, art["noi_dung"])
            neg_text = format_passage(
                doc_name,
                hard_neg["so_thu_tu"],
                hard_neg.get("tieu_de", ""),
                hard_neg["noi_dung"],
            )
            if pos_text == neg_text:
                continue

            seen_queries.add(norm_q)
            triplets.append(
                {
                    "id": hashlib.md5(f"{doc_id}:{art['node_id']}:{query}".encode("utf-8")).hexdigest()[:12],
                    "document_id": doc_id,
                    "doc_name": doc_name,
                    "domain": domain,
                    "article_no": art["so_thu_tu"],
                    "query": query,
                    "positive": pos_text,
                    "hard_negative": neg_text,
                    "source": "db_article_title",
                }
            )
            created_for_doc += 1

        if len(triplets) >= max_total:
            break

    return triplets


def split_by_document_group(
    triplets: Sequence[Dict[str, Any]],
    *,
    val_ratio: float = 0.15,
    seed: int = 42,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Group-aware train/val split by `document_id` so val measures generalization to unseen laws."""
    by_doc: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
    for row in triplets:
        by_doc[int(row["document_id"])].append(row)

    doc_ids = sorted(by_doc.keys())
    rng = random.Random(seed)
    rng.shuffle(doc_ids)

    n_val_docs = max(1, int(round(len(doc_ids) * val_ratio))) if len(doc_ids) > 1 else 0
    val_doc_set = set(doc_ids[:n_val_docs])

    train_rows: List[Dict[str, Any]] = []
    val_rows: List[Dict[str, Any]] = []
    for doc_id, rows in by_doc.items():
        if doc_id in val_doc_set:
            val_rows.extend(rows)
        else:
            train_rows.extend(rows)

    return train_rows, val_rows


def load_articles_from_db(max_docs: int = 600) -> Dict[int, List[Dict[str, Any]]]:
    """Query legal_nodes (level='dieu') joined with documents from SQLite/PostgreSQL."""
    from app.core.database import SessionLocal
    from app.models.db_models import Document, LegalNode

    articles_by_doc: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
    db = SessionLocal()
    try:
        docs = (
            db.query(Document.id, Document.ten, Document.linh_vuc)
            .filter(Document.ten.isnot(None))
            .order_by(Document.id.asc())
            .limit(max_docs)
            .all()
        )
        doc_map = {d.id: (d.ten, d.linh_vuc or "Pháp luật Việt Nam") for d in docs}
        if not doc_map:
            return articles_by_doc

        nodes = (
            db.query(
                LegalNode.id,
                LegalNode.document_id,
                LegalNode.so_thu_tu,
                LegalNode.tieu_de,
                LegalNode.noi_dung,
            )
            .filter(LegalNode.document_id.in_(list(doc_map.keys())), LegalNode.level == "dieu")
            .all()
        )
        for n in nodes:
            doc_name, domain = doc_map[n.document_id]
            articles_by_doc[n.document_id].append(
                {
                    "node_id": n.id,
                    "document_id": n.document_id,
                    "doc_name": doc_name,
                    "domain": domain,
                    "so_thu_tu": str(n.so_thu_tu or ""),
                    "tieu_de": str(n.tieu_de or ""),
                    "noi_dung": str(n.noi_dung or ""),
                }
            )
    finally:
        db.close()

    return articles_by_doc


def load_draft_eval_triplets(
    draft_path: Path,
    articles_by_doc: Dict[int, List[Dict[str, Any]]],
    holdout_queries: Set[str],
    seed: int = 42,
) -> List[Dict[str, Any]]:
    """Convert colloquial QA pairs from eval/dataset_draft.jsonl into triplets."""
    if not draft_path.exists():
        return []

    rng = random.Random(seed)
    # Build lookup by (document_id, article_no)
    art_lookup: Dict[Tuple[int, str], Dict[str, Any]] = {}
    for doc_id, arts in articles_by_doc.items():
        for a in arts:
            art_lookup[(doc_id, a["so_thu_tu"].strip())] = a

    rows: List[Dict[str, Any]] = []
    for line in draft_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        q = (item.get("question") or "").strip()
        norm_q = normalize_query(q)
        if not norm_q or norm_q in holdout_queries:
            continue

        rel_articles = item.get("relevant_articles") or []
        matched_art = None
        for ref in rel_articles:
            if ":" in str(ref):
                did_s, art_no = str(ref).split(":", 1)
                if did_s.isdigit():
                    matched_art = art_lookup.get((int(did_s), art_no.strip()))
                    if matched_art:
                        break
        if not matched_art:
            continue

        doc_id = matched_art["document_id"]
        siblings = [a for a in articles_by_doc.get(doc_id, []) if a["node_id"] != matched_art["node_id"]]
        if not siblings:
            continue
        hard_neg = rng.choice(siblings)
        rows.append(
            {
                "id": item.get("id", f"draft_{len(rows)}"),
                "document_id": doc_id,
                "doc_name": matched_art["doc_name"],
                "domain": item.get("domain") or matched_art["domain"],
                "article_no": matched_art["so_thu_tu"],
                "query": q,
                "positive": format_passage(
                    matched_art["doc_name"],
                    matched_art["so_thu_tu"],
                    matched_art["tieu_de"],
                    matched_art["noi_dung"],
                ),
                "hard_negative": format_passage(
                    hard_neg["doc_name"],
                    hard_neg["so_thu_tu"],
                    hard_neg["tieu_de"],
                    hard_neg["noi_dung"],
                ),
                "source": "eval_dataset_draft",
            }
        )
    return rows


def write_jsonl(path: Path, rows: Iterable[Dict[str, Any]]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with path.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            count += 1
    return count


def main() -> None:
    parser = argparse.ArgumentParser(description="Build E5 embedding fine-tuning dataset from LegalVN DB.")
    parser.add_argument("--output-dir", type=Path, default=ROOT_DIR / "data" / "training")
    parser.add_argument("--max-docs", type=int, default=600)
    parser.add_argument("--max-per-doc", type=int, default=12)
    parser.add_argument("--max-triplets", type=int, default=5000)
    parser.add_argument("--val-ratio", type=float, default=0.15)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    holdout_queries = load_golden_holdout_queries(ROOT_DIR / "config" / "golden_eval_100.yaml")
    articles_by_doc = load_articles_from_db(max_docs=args.max_docs)
    db_triplets = build_triplets_from_articles(
        articles_by_doc,
        max_per_doc=args.max_per_doc,
        max_total=args.max_triplets,
        seed=args.seed,
        holdout_queries=holdout_queries,
    )
    draft_triplets = load_draft_eval_triplets(
        ROOT_DIR / "eval" / "dataset_draft.jsonl",
        articles_by_doc,
        holdout_queries=holdout_queries,
        seed=args.seed,
    )

    all_triplets = draft_triplets + db_triplets
    train_rows, val_rows = split_by_document_group(all_triplets, val_ratio=args.val_ratio, seed=args.seed)

    train_path = args.output_dir / "e5_train.jsonl"
    val_path = args.output_dir / "e5_val.jsonl"
    n_train = write_jsonl(train_path, train_rows)
    n_val = write_jsonl(val_path, val_rows)

    stats = {
        "documents_scanned": len(articles_by_doc),
        "golden_holdout_excluded": len(holdout_queries),
        "draft_colloquial_triplets": len(draft_triplets),
        "db_article_triplets": len(db_triplets),
        "train_triplets": n_train,
        "val_triplets": n_val,
        "train_unique_docs": len({r["document_id"] for r in train_rows}),
        "val_unique_docs": len({r["document_id"] for r in val_rows}),
        "doc_overlap_train_val": len(
            {r["document_id"] for r in train_rows} & {r["document_id"] for r in val_rows}
        ),
    }
    stats_path = args.output_dir / "dataset_stats.json"
    stats_path.write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(stats, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
