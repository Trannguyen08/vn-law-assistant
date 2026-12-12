"""Script đánh giá truy hồi pháp luật: Recall@5, Recall@10, MRR và so sánh giữa các cấu hình.

Cách chạy:
  PYTHONPATH=backend ./backend/.venv/Scripts/python.exe eval/run_eval.py --mode baseline --out eval/results/baseline.json
  PYTHONPATH=backend ./backend/.venv/Scripts/python.exe eval/run_eval.py --compare
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import SessionLocal  # noqa: E402
from app.pipeline.index import search_index as legacy_search_index  # noqa: E402

DEFAULT_DATASET = ROOT_DIR / "eval" / "dataset_draft.jsonl"
RESULTS_DIR = ROOT_DIR / "eval" / "results"


def _extract_article_key(hit: Dict[str, Any]) -> str:
    doc_id = hit.get("document_id")
    dieu = hit.get("dieu") or (hit.get("meta") or {}).get("dieu")
    if not dieu:
        m = re.search(r"Điều\s+(\d+[a-z]?)", hit.get("citation") or "", re.IGNORECASE)
        dieu = m.group(1) if m else "unknown"
    return f"{doc_id}:{str(dieu).strip().lower()}"


def _is_hit_relevant(hit: Dict[str, Any], relevant_ids: Sequence[int], relevant_articles: Sequence[str]) -> bool:
    cid = hit.get("chunk_id")
    if cid is not None and cid in relevant_ids:
        return True
    if relevant_articles:
        ak = _extract_article_key(hit)
        if ak in relevant_articles:
            return True
    return False


def compute_metrics(
    retrieved_hits: List[Dict[str, Any]],
    relevant_ids: Sequence[int],
    relevant_articles: Sequence[str],
) -> Tuple[float, float, float, Optional[int]]:
    """Trả về (recall_at_5, recall_at_10, reciprocal_rank, first_hit_rank)."""
    first_rank: Optional[int] = None
    for rank, hit in enumerate(retrieved_hits[:10], start=1):
        if _is_hit_relevant(hit, relevant_ids, relevant_articles):
            first_rank = rank
            break

    r5 = 1.0 if (first_rank is not None and first_rank <= 5) else 0.0
    r10 = 1.0 if (first_rank is not None and first_rank <= 10) else 0.0
    rr = (1.0 / first_rank) if first_rank is not None else 0.0
    return r5, r10, rr, first_rank


def load_dataset(path: Path) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                items.append(json.loads(line))
    return items


def run_evaluation(
    mode: str,
    dataset_path: Path,
    out_path: Optional[Path] = None,
    limit: Optional[int] = None,
) -> Dict[str, Any]:
    dataset = load_dataset(dataset_path)
    if limit:
        dataset = dataset[:limit]

    db = SessionLocal()
    try:
        # Khởi tạo retriever theo mode
        if mode == "baseline":
            legacy_search_index.ensure_loaded(db)
            retriever_fn = lambda q: (
                legacy_search_index.search(db, query=q, top_k=10),
                {"search_ms": 0.0},
            )
        else:
            from app.retrieval.pipeline import SemanticRetrievalPipeline

            pipeline = SemanticRetrievalPipeline.from_mode(mode)
            pipeline.ensure_ready(db)

            def _sem_retrieve(q: str):
                res = pipeline.retrieve(db, question=q, top_k=10)
                return res["hits"], res["timings_ms"]

            retriever_fn = _sem_retrieve

        r5_list: List[float] = []
        r10_list: List[float] = []
        mrr_list: List[float] = []
        latencies_ms: List[float] = []
        stage_timings_sum: Dict[str, float] = {}
        per_question: List[Dict[str, Any]] = []
        by_domain: Dict[str, Dict[str, List[float]]] = {}

        for item in dataset:
            q = item["question"]
            rel_ids = item.get("relevant_ids") or []
            rel_arts = item.get("relevant_articles") or []
            domain = item.get("domain") or "Khác"

            t0 = time.perf_counter()
            hits, timings = retriever_fn(q)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            latencies_ms.append(elapsed_ms)

            for k, v in (timings or {}).items():
                stage_timings_sum[k] = stage_timings_sum.get(k, 0.0) + float(v)

            r5, r10, rr, first_rank = compute_metrics(hits, rel_ids, rel_arts)
            r5_list.append(r5)
            r10_list.append(r10)
            mrr_list.append(rr)

            dom_bucket = by_domain.setdefault(domain, {"r5": [], "r10": [], "mrr": []})
            dom_bucket["r5"].append(r5)
            dom_bucket["r10"].append(r10)
            dom_bucket["mrr"].append(rr)

            per_question.append(
                {
                    "id": item["id"],
                    "question": q,
                    "domain": domain,
                    "expected_citation": item.get("source_citation"),
                    "relevant_articles": rel_arts,
                    "first_hit_rank": first_rank,
                    "recall_at_5": r5,
                    "recall_at_10": r10,
                    "rr": round(rr, 4),
                    "latency_ms": round(elapsed_ms, 2),
                    "top3_citations": [h.get("citation") for h in hits[:3]],
                    "top3_scores": [h.get("score") for h in hits[:3]],
                }
            )

        n = max(len(dataset), 1)
        summary = {
            "mode": mode,
            "dataset": str(dataset_path.relative_to(ROOT_DIR)) if dataset_path.is_relative_to(ROOT_DIR) else str(dataset_path),
            "num_questions": len(dataset),
            "recall_at_5": round(sum(r5_list) / n, 4),
            "recall_at_10": round(sum(r10_list) / n, 4),
            "mrr": round(sum(mrr_list) / n, 4),
            "avg_latency_ms": round(sum(latencies_ms) / n, 2),
            "avg_stage_timings_ms": {
                k: round(v / n, 2) for k, v in stage_timings_sum.items()
            },
            "by_domain": {
                dom: {
                    "count": len(vals["r5"]),
                    "recall_at_5": round(sum(vals["r5"]) / len(vals["r5"]), 4),
                    "recall_at_10": round(sum(vals["r10"]) / len(vals["r10"]), 4),
                    "mrr": round(sum(vals["mrr"]) / len(vals["mrr"]), 4),
                }
                for dom, vals in sorted(by_domain.items())
            },
            "failed_count": sum(1 for pq in per_question if pq["recall_at_10"] == 0.0),
            "details": per_question,
        }

        if out_path:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

        return summary
    finally:
        db.close()


def print_comparison_table(results_dir: Path = RESULTS_DIR) -> None:
    order = ["baseline", "hybrid", "rerank", "full"]
    rows = []
    for name in order:
        p = results_dir / f"{name}.json"
        if p.exists():
            data = json.loads(p.read_text(encoding="utf-8"))
            rows.append(data)

    if not rows:
        print("Chưa có file kết quả nào trong eval/results/.")
        return

    print("\n| Cấu hình | Số câu | Recall@5 | Recall@10 | MRR | Độ trễ TB (ms) | Miss@10 |")
    print("| :--- | :---: | :---: | :---: | :---: | :---: | :---: |")
    for r in rows:
        print(
            f"| {r['mode']} | {r['num_questions']} | "
            f"{r['recall_at_5']:.4f} | {r['recall_at_10']:.4f} | {r['mrr']:.4f} | "
            f"{r['avg_latency_ms']:.1f} | {r['failed_count']} |"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Đánh giá hiệu năng truy hồi pháp luật (Recall@5, Recall@10, MRR)")
    parser.add_argument("--mode", default="baseline", choices=["baseline", "hybrid", "rerank", "full"])
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--compare", action="store_true", help="Chỉ in bảng so sánh các file trong eval/results/")
    args = parser.parse_args()

    if args.compare:
        print_comparison_table()
        return

    out = args.out or (RESULTS_DIR / f"{args.mode}.json")
    summary = run_evaluation(args.mode, args.dataset, out_path=out, limit=args.limit)
    print(
        f"[{summary['mode']}] N={summary['num_questions']} | "
        f"Recall@5={summary['recall_at_5']:.4f} | "
        f"Recall@10={summary['recall_at_10']:.4f} | "
        f"MRR={summary['mrr']:.4f} | "
        f"AvgLatency={summary['avg_latency_ms']:.1f}ms | "
        f"Saved -> {out}"
    )
    print_comparison_table()


if __name__ == "__main__":
    main()
