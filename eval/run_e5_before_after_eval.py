"""Evaluate live fine-tuned `e5-small-vn-legal` FAISS index (200,207 vectors) vs Base E5 baseline.

Measures:
1. Pure Vector Search (`e5-small-vn-legal` on 200,207 vectors) across all 60 queries in `eval/dataset_draft.jsonl`.
2. Rebuilds `bm25_inverted.pkl` cleanly for the 200,207 chunks (one-time ~25s) and evaluates
   Full Hybrid + Cascade LTR on the exact same 20 queries from `before_after_benchmark.json`.

Usage:
    python eval/run_e5_before_after_eval.py
"""

from __future__ import annotations

import copy
import json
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
from app.retrieval.vector_store import FaissVectorStore


def _hit_rank(items: List[Dict[str, Any]], rel_arts: List[str], rel_ids: List[int]) -> int:
    art_set = set(str(x) for x in (rel_arts or []))
    id_set = set(int(x) for x in (rel_ids or []))
    for rank, it in enumerate(items, start=1):
        cid = it.get("chunk_id")
        if cid is not None and int(cid) in id_set:
            return rank
        did = it.get("document_id")
        dieu = str(it.get("dieu") or it.get("dieu_so") or "").strip()
        if did is not None and dieu and f"{did}:{dieu}" in art_set:
            return rank
    return 0


def main() -> None:
    rows = [
        json.loads(line)
        for line in (ROOT_DIR / "eval" / "dataset_draft.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]

    # 1. Pure Vector Search on all 60 queries with live e5-small-vn-legal FAISS index
    t_load = time.perf_counter()
    vs = FaissVectorStore()
    ok = vs.load_from_disk()
    assert ok, "FAISS index failed to load from disk!"
    vs.encode_query("warmup")
    print(f"[1/2] Loaded {vs.model_name} ({vs._index.ntotal:,} vectors) in {time.perf_counter()-t_load:.1f}s", flush=True)

    t0 = time.perf_counter()
    v_h1 = v_h5 = 0
    v_mrr = 0.0
    v_latencies: List[float] = []
    for r in rows:
        ts = time.perf_counter()
        qv = vs.encode_query(r["question"])
        _, idx = vs._index.search(qv, 10)
        v_latencies.append((time.perf_counter() - ts) * 1000.0)
        hits = [vs.items[int(i)] for i in idx[0] if 0 <= int(i) < len(vs.items)]
        rank = _hit_rank(hits, r.get("relevant_articles") or [], r.get("relevant_ids") or [])
        if rank == 1:
            v_h1 += 1
        if 1 <= rank <= 5:
            v_h5 += 1
        if rank > 0:
            v_mrr += 1.0 / rank

    n_all = len(rows)
    vector_60 = {
        "model": vs.model_name,
        "total_vectors": int(vs._index.ntotal),
        "num_queries": n_all,
        "recall@1": round(v_h1 / n_all, 4),
        "recall@5": round(v_h5 / n_all, 4),
        "mrr@10": round(v_mrr / n_all, 4),
        "mean_ms": round(float(np.mean(v_latencies)), 2),
        "p50_ms": round(float(np.percentile(v_latencies, 50)), 2),
        "p95_ms": round(float(np.percentile(v_latencies, 95)), 2),
    }
    print(f"[1/2] Vector-only (60 queries): {json.dumps(vector_60, ensure_ascii=False)}", flush=True)

    # 2. Full Hybrid + Cascade LTR on the exact same 20 queries as before_after_benchmark.json
    print("[2/2] Building/loading BM25 + running Full Hybrid + Cascade LTR on 20 queries...", flush=True)
    cfg = copy.deepcopy(RetrievalConfig.load())
    cfg.query_understanding["enabled"] = False
    cfg.reranker["backend"] = "torch"
    cfg.reranker["enable_ltr_cascade"] = True

    pipe = SemanticRetrievalPipeline(config=cfg)
    # Reuse already-loaded vector store so we don't reload 380MB JSON twice!
    pipe.hybrid.vector_store = vs

    db = SessionLocal()
    try:
        pipe.retrieve(db, question=rows[0]["question"], top_k=5)
        rr = pipe._get_reranker()
        if rr is not None:
            rr.cascade_hits = 0
            rr.cascade_total = 0

        sub_rows = rows[:20]
        h5 = 0
        mrr = 0.0
        total_ms: List[float] = []
        rerank_ms: List[float] = []
        search_ms: List[float] = []
        for r in sub_rows:
            ts = time.perf_counter()
            out = pipe.retrieve(db, question=r["question"], top_k=5)
            total_ms.append((time.perf_counter() - ts) * 1000.0)
            tm = out.get("timings_ms") or {}
            rerank_ms.append(float(tm.get("rerank_ms", 0.0)))
            search_ms.append(float(tm.get("search_ms", 0.0)))
            rank = _hit_rank(out.get("hits") or [], r.get("relevant_articles") or [], r.get("relevant_ids") or [])
            if 1 <= rank <= 5:
                h5 += 1
                mrr += 1.0 / rank
    finally:
        db.close()

    n20 = len(sub_rows)
    skip_rate = round(rr.cascade_hits / float(max(1, rr.cascade_total)), 4) if rr else 0.0
    after_20 = {
        "model": vs.model_name,
        "enable_ltr_cascade": True,
        "cascade_skip_rate": skip_rate,
        "num_queries": n20,
        "recall@5": round(h5 / n20, 4),
        "mrr": round(mrr / n20, 4),
        "total_mean_ms": round(float(np.mean(total_ms)), 2),
        "total_p50_ms": round(float(np.percentile(total_ms, 50)), 2),
        "rerank_mean_ms": round(float(np.mean(rerank_ms)), 2),
        "search_mean_ms": round(float(np.mean(search_ms)), 2),
    }

    # Load previous base-E5 20-query baseline from before_after_benchmark.json
    prev_path = ROOT_DIR / "eval" / "results" / "before_after_benchmark.json"
    prev_data = json.loads(prev_path.read_text(encoding="utf-8")) if prev_path.exists() else {}
    before_base_e5_ce = prev_data.get("before_cross_encoder_only", {})
    before_base_e5_ltr = prev_data.get("after_cascade_ltr", {})

    report = {
        "benchmark": "Live Local Comparison: Base E5-small vs Fine-tuned e5-small-vn-legal (200,207 FAISS vectors)",
        "vector_only_60_queries_e5_vn_legal": vector_60,
        "pipeline_20_queries_before_base_e5_cross_encoder": before_base_e5_ce,
        "pipeline_20_queries_before_base_e5_cascade_ltr": before_base_e5_ltr,
        "pipeline_20_queries_after_finetuned_e5_cascade_ltr": after_20,
        "deltas_vs_base_e5_cross_encoder": {
            "recall@5_delta": round(after_20["recall@5"] - float(before_base_e5_ce.get("recall@5", 0.0)), 4),
            "mrr_delta": round(after_20["mrr"] - float(before_base_e5_ce.get("mrr", 0.0)), 4),
            "total_speedup_x": round(
                float(before_base_e5_ce.get("total_mean_ms", 0.0)) / max(0.01, after_20["total_mean_ms"]), 2
            ),
            "total_latency_reduction_pct": round(
                (1.0 - after_20["total_mean_ms"] / max(0.01, float(before_base_e5_ce.get("total_mean_ms", 1.0))))
                * 100.0,
                1,
            ),
        },
    }
    out_path = ROOT_DIR / "eval" / "results" / "e5_live_comparison.json"
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()
