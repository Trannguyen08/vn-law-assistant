"""Dedicated Performance & Latency Benchmark Runner for LegalVN (100 Test Cases).

Runs `config/performance_benchmark_100.yaml` against either:
- Live API (`--mode api`, default `http://127.0.0.1:8000/api/chat`) — measures full end-to-end
  response latency including Calculator Fast-Path, Cache Hit, Local Query Router,
  FAISS/BM25, Cascade LTR Reranker, and Gemini LLM Generation.
- Local Retrieval-only (`--mode retrieval`) — measures pure local retrieval+rerank latency
  without external LLM API calls or quota limits.

Usage:
    python eval/run_performance_benchmark.py --mode api --limit 25
    python eval/run_performance_benchmark.py --mode api --category calculator_fast_path
    python eval/run_performance_benchmark.py --mode retrieval --limit 100
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
import numpy as np
import yaml

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

DEFAULT_HISTORY = [
    {"role": "user", "content": "Con dưới 36 tháng tuổi sau ly hôn giao cho ai nuôi?"},
    {
        "role": "assistant",
        "content": "Theo Điều 81 Luật Hôn nhân và Gia đình 2014, con dưới 36 tháng tuổi được giao cho mẹ trực tiếp nuôi, trừ trường hợp người mẹ không đủ điều kiện.",
    },
]


def load_benchmark_cases(
    yaml_path: Path,
    *,
    category: Optional[str] = None,
    limit: int = 100,
) -> List[Dict[str, Any]]:
    raw = yaml.safe_load(yaml_path.read_text(encoding="utf-8")) or {}
    cases = list(raw.get("cases") or [])
    if category:
        cases = [c for c in cases if c.get("category") == category]
    return cases[:limit]


def _summarize_group(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    lat = [float(r["latency_ms"]) for r in rows if r.get("ok")]
    errs = sum(1 for r in rows if not r.get("ok"))
    cited = sum(1 for r in rows if r.get("ok") and int(r.get("num_citations", 0)) > 0)
    if not lat:
        return {"count": len(rows), "errors": errs, "mean_ms": 0.0, "p50_ms": 0.0, "p95_ms": 0.0}
    arr = np.asarray(lat, dtype=np.float64)
    return {
        "count": len(rows),
        "ok": len(lat),
        "errors": errs,
        "mean_ms": round(float(np.mean(arr)), 1),
        "p50_ms": round(float(np.percentile(arr, 50)), 1),
        "p95_ms": round(float(np.percentile(arr, 95)), 1),
        "min_ms": round(float(np.min(arr)), 1),
        "max_ms": round(float(np.max(arr)), 1),
        "citation_rate": round(cited / float(len(lat)), 3),
    }


def run_api_benchmark(cases: List[Dict[str, Any]], base_url: str, timeout: float = 45.0) -> List[Dict[str, Any]]:
    endpoint = f"{base_url.rstrip('/')}/api/chat/ask"
    results: List[Dict[str, Any]] = []
    with httpx.Client(timeout=timeout) as client:
        for idx, c in enumerate(cases, start=1):
            payload: Dict[str, Any] = {"question": c["question"]}
            if c.get("with_history"):
                payload["history"] = DEFAULT_HISTORY

            # Warm up once before timing if marked as cache_hit_repeat with warmup_first
            if c.get("warmup_first"):
                try:
                    with client.stream("POST", endpoint, json=payload) as r:
                        r.read()
                except Exception:
                    pass

            t0 = time.perf_counter()
            try:
                with client.stream("POST", endpoint, json=payload) as resp:
                    status = resp.status_code
                    body_text = resp.read().decode("utf-8", errors="ignore")
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                if status == 200:
                    results.append(
                        {
                            "id": c["id"],
                            "category": c["category"],
                            "question": c["question"],
                            "ok": True,
                            "status_code": 200,
                            "latency_ms": round(elapsed_ms, 1),
                            "bytes": len(body_text),
                        }
                    )
                else:
                    results.append(
                        {
                            "id": c["id"],
                            "category": c["category"],
                            "question": c["question"],
                            "ok": False,
                            "status_code": status,
                            "latency_ms": round(elapsed_ms, 1),
                            "error": body_text[:200],
                        }
                    )
            except Exception as exc:
                results.append(
                    {
                        "id": c["id"],
                        "category": c["category"],
                        "question": c["question"],
                        "ok": False,
                        "status_code": 0,
                        "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
                        "error": str(exc)[:200],
                    }
                )
            print(
                f"[{idx}/{len(cases)}] {c['id']} ({c['category']}) -> "
                f"{results[-1]['latency_ms']:.0f}ms | ok={results[-1]['ok']}",
                flush=True,
            )
    return results


def run_retrieval_benchmark(cases: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    from app.core.database import SessionLocal
    from app.retrieval.legal_calculators import detect_and_calculate
    from app.retrieval.pipeline import SemanticRetrievalPipeline
    from app.retrieval.query_understanding import predict_query_route

    pipe = SemanticRetrievalPipeline()
    db = SessionLocal()
    results: List[Dict[str, Any]] = []
    try:
        # Warmup once
        pipe.retrieve(db, question=cases[0]["question"], top_k=5)
        for idx, c in enumerate(cases, start=1):
            t0 = time.perf_counter()
            if c["category"] == "calculator_fast_path":
                calc = detect_and_calculate(c["question"])
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                results.append(
                    {
                        "id": c["id"],
                        "category": c["category"],
                        "question": c["question"],
                        "ok": calc is not None,
                        "latency_ms": round(elapsed_ms, 2),
                        "mode": "calculator_fast_path",
                        "num_citations": 1 if calc else 0,
                    }
                )
                continue

            route = predict_query_route(c["question"])
            if route["route"] == "out_of_scope" and route["confidence"] >= 0.85:
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                results.append(
                    {
                        "id": c["id"],
                        "category": c["category"],
                        "question": c["question"],
                        "ok": True,
                        "latency_ms": round(elapsed_ms, 2),
                        "mode": "local_router_oos_fast_abstain",
                        "num_citations": 0,
                    }
                )
                continue

            out = pipe.retrieve(
                db,
                question=c["question"],
                history=DEFAULT_HISTORY if c.get("with_history") else None,
                top_k=5,
            )
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            results.append(
                {
                    "id": c["id"],
                    "category": c["category"],
                    "question": c["question"],
                    "ok": True,
                    "latency_ms": round(elapsed_ms, 1),
                    "timings_ms": out.get("timings_ms"),
                    "num_citations": len(out.get("hits") or []),
                }
            )
    finally:
        db.close()
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Run LegalVN 100-case Performance Benchmark Suite.")
    parser.add_argument("--mode", choices=["api", "retrieval"], default="api")
    parser.add_argument("--url", type=str, default="http://127.0.0.1:8000")
    parser.add_argument("--category", type=str, default=None)
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--out", type=Path, default=ROOT_DIR / "eval" / "results" / "performance_benchmark.json")
    args = parser.parse_args()

    yaml_path = ROOT_DIR / "config" / "performance_benchmark_100.yaml"
    cases = load_benchmark_cases(yaml_path, category=args.category, limit=args.limit)

    if args.mode == "api":
        rows = run_api_benchmark(cases, base_url=args.url)
    else:
        rows = run_retrieval_benchmark(cases)

    by_cat: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by_cat[r["category"]].append(r)

    cat_summary = {cat: _summarize_group(items) for cat, items in by_cat.items()}
    ranked_cats = sorted(cat_summary.items(), key=lambda kv: kv[1].get("p50_ms", 0.0))

    report = {
        "benchmark": "LegalVN Performance Benchmark Suite (100 cases)",
        "mode": args.mode,
        "total_cases_run": len(rows),
        "overall": _summarize_group(rows),
        "fastest_category": ranked_cats[0][0] if ranked_cats else None,
        "slowest_category": ranked_cats[-1][0] if ranked_cats else None,
        "by_category": cat_summary,
        "per_case": rows,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n=== SUMMARY BY CATEGORY ===")
    print(json.dumps(report["by_category"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
