"""End-to-End Before vs After Speed & Quality Benchmark on LegalVN.

Compares on the exact same real queries from `eval/dataset_draft.jsonl`:
- BEFORE: Always-on 12-layer PyTorch Cross-Encoder (`enable_ltr_cascade=False`)
- AFTER:  Cascade LTR Student Reranker (`enable_ltr_cascade=True`) + Local Query Router

Outputs exact Recall@5, MRR, Rerank p50/p95/mean ms, Total Retrieval p50/p95/mean ms,
Cascade Skip Rate, and Speedup factor to `eval/results/before_after_benchmark.json`.

Usage:
    python eval/run_before_after_benchmark.py --limit 20
"""

from __future__ import annotations

import argparse
import copy
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

import numpy as np

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import SessionLocal
from app.retrieval.config import RetrievalConfig
from app.retrieval.pipeline import SemanticRetrievalPipeline
from app.retrieval.query_understanding import QueryUnderstander


def load_eval_queries(path: Path, limit: int) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
        if len(rows) >= limit:
            break
    return rows


def _hit_rank(hits: List[Dict[str, Any]], relevant_articles: List[str], relevant_ids: List[int]) -> int:
    rel_arts = set(str(x) for x in (relevant_articles or []))
    rel_ids = set(int(x) for x in (relevant_ids or []))
    for idx, c in enumerate(hits, start=1):
        cid = c.get("chunk_id")
        if cid is not None and int(cid) in rel_ids:
            return idx
        doc_id = c.get("document_id")
        dieu = str(c.get("dieu") or c.get("dieu_so") or "").strip()
        if doc_id is not None and dieu and f"{doc_id}:{dieu}" in rel_arts:
            return idx
    return 0


def run_mode(db: Any, queries: List[Dict[str, Any]], *, enable_cascade: bool) -> Dict[str, Any]:
    base_cfg = RetrievalConfig.load()
    cfg = copy.deepcopy(base_cfg)
    cfg.reranker["backend"] = "torch"
    cfg.reranker["enable_ltr_cascade"] = enable_cascade
    cfg.query_understanding["enabled"] = False

    pipe = SemanticRetrievalPipeline(config=cfg)
    # Warmup 1 query so model loading is excluded from steady-state latency
    pipe.retrieve(db, question=queries[0]["question"], top_k=5)
    reranker_obj = pipe._get_reranker()
    if reranker_obj is not None:
        reranker_obj.cascade_hits = 0
        reranker_obj.cascade_total = 0

    total_times: List[float] = []
    rerank_times: List[float] = []
    search_times: List[float] = []
    hits_at_5 = 0
    mrr_sum = 0.0

    for item in queries:
        t0 = time.perf_counter()
        out = pipe.retrieve(db, question=item["question"], top_k=5)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        total_times.append(elapsed_ms)

        timings = out.get("timings_ms") or {}
        rerank_times.append(float(timings.get("rerank_ms", 0.0)))
        search_times.append(float(timings.get("search_ms", 0.0)))

        rank = _hit_rank(
            out.get("hits") or [],
            item.get("relevant_articles") or [],
            item.get("relevant_ids") or [],
        )
        if 1 <= rank <= 5:
            hits_at_5 += 1
            mrr_sum += 1.0 / rank

    n = max(1, len(queries))
    skip_rate = 0.0
    if reranker_obj is not None and reranker_obj.cascade_total > 0:
        skip_rate = round(reranker_obj.cascade_hits / float(reranker_obj.cascade_total), 4)

    return {
        "mode": "after_cascade_ltr" if enable_cascade else "before_cross_encoder_only",
        "enable_ltr_cascade": enable_cascade,
        "cascade_skip_rate": skip_rate,
        "num_queries": len(queries),
        "recall@5": round(hits_at_5 / n, 4),
        "mrr": round(mrr_sum / n, 4),
        "total_mean_ms": round(float(np.mean(total_times)), 2),
        "total_p50_ms": round(float(np.percentile(total_times, 50)), 2),
        "total_p95_ms": round(float(np.percentile(total_times, 95)), 2),
        "rerank_mean_ms": round(float(np.mean(rerank_times)), 2),
        "rerank_p50_ms": round(float(np.percentile(rerank_times, 50)), 2),
        "rerank_p95_ms": round(float(np.percentile(rerank_times, 95)), 2),
        "search_mean_ms": round(float(np.mean(search_times)), 2),
    }


def benchmark_multi_turn_router(queries: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Measure how many self-contained multi-turn queries bypass LLM Call #1 via Local Query Router."""
    qu = QueryUnderstander()
    dummy_history = [
        {"role": "user", "content": "Mức phạt vượt đèn đỏ xe máy?"},
        {"role": "assistant", "content": "Phạt từ 4 đến 6 triệu đồng theo Điều 7 NĐ 168/2024/NĐ-CP."},
    ]
    bypassed = 0
    latencies: List[float] = []
    for item in queries:
        t0 = time.perf_counter()
        res = qu.understand(item["question"], history=dummy_history)
        latencies.append((time.perf_counter() - t0) * 1000.0)
        if res.get("fallback_reason") == "fast_local_router_direct_search":
            bypassed += 1
    return {
        "num_queries": len(queries),
        "multi_turn_llm_bypass_rate": round(bypassed / float(max(1, len(queries))), 4),
        "router_p50_ms": round(float(np.percentile(latencies, 50)), 3),
        "router_p95_ms": round(float(np.percentile(latencies, 95)), 3),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Before vs After speed benchmark (Cascade LTR + Query Router).")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--single-mode", choices=["before", "after"], default=None)
    args = parser.parse_args()

    queries = load_eval_queries(ROOT_DIR / "eval" / "dataset_draft.jsonl", limit=args.limit)

    if args.single_mode:
        db = SessionLocal()
        try:
            res = run_mode(db, queries, enable_cascade=(args.single_mode == "after"))
        finally:
            db.close()
        print("RESULT_JSON=" + json.dumps(res, ensure_ascii=False))
        return

    def _run_isolated(mode: str) -> Dict[str, Any]:
        proc = subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), "--limit", str(args.limit), "--single-mode", mode],
            capture_output=True,
            text=True,
            check=True,
        )
        for line in reversed(proc.stdout.splitlines()):
            if line.startswith("RESULT_JSON="):
                return json.loads(line[len("RESULT_JSON=") :])
        raise RuntimeError(f"Missing RESULT_JSON for {mode}: {proc.stdout[-500:]}\n{proc.stderr[-500:]}")

    before = _run_isolated("before")
    after = _run_isolated("after")
    router_bench = benchmark_multi_turn_router(queries)

    report = {
        "benchmark": "End-to-End Speed Benchmark: Before (12-layer Cross-Encoder) vs After (Cascade LTR + Local Query Router)",
        "dataset": "eval/dataset_draft.jsonl",
        "before_cross_encoder_only": before,
        "after_cascade_ltr": after,
        "local_query_router_multiturn": router_bench,
        "comparison": {
            "recall@5_delta": round(after["recall@5"] - before["recall@5"], 4),
            "mrr_delta": round(after["mrr"] - before["mrr"], 4),
            "cascade_skip_rate": after["cascade_skip_rate"],
            "rerank_speedup_x": round(before["rerank_mean_ms"] / max(0.01, after["rerank_mean_ms"]), 2),
            "rerank_latency_reduction_pct": round(
                (1.0 - after["rerank_mean_ms"] / max(0.01, before["rerank_mean_ms"])) * 100.0, 1
            ),
            "total_speedup_x": round(before["total_mean_ms"] / max(0.01, after["total_mean_ms"]), 2),
            "total_latency_reduction_pct": round(
                (1.0 - after["total_mean_ms"] / max(0.01, before["total_mean_ms"])) * 100.0, 1
            ),
        },
    }

    out_path = ROOT_DIR / "eval" / "results" / "before_after_benchmark.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
