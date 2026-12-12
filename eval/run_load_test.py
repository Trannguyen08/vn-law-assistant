"""Load & Concurrency Test Harness for LegalVN (100 Concurrent Requests — Scenarios A & B).

Scenarios:
- Scenario A (`a` — Fast-Path & Read Concurrency, 100 simultaneous requests):
  - 40% GET  /api/public/updates?page=1&page_size=12
  - 30% POST /api/chat/ask (Calculator Fast-Path)
  - 30% POST /api/chat/ask (Exact Cache Hit — pre-warmed before spike)
- Scenario B (`b` — Mixed Realistic Traffic, 100 simultaneous requests):
  - 35% GET  /api/public/updates?page=1&page_size=12
  - 35% POST /api/chat/ask (Calculator Fast-Path + Cache Hit)
  - 30% POST /api/chat/ask (Live uncached RAG queries from performance_benchmark_100.yaml)

Measures:
- Wall-clock throughput (RPS), Success Rate, HTTP status breakdown (200/429/500/timeout)
- TTFB & Total E2E latency (mean, p50, p95, p99, max) overall and per traffic bucket.

Usage:
    python eval/run_load_test.py --scenario both --concurrency 100 --url http://127.0.0.1:8000
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Tuple

import httpx
import numpy as np
import yaml

ROOT_DIR = Path(__file__).resolve().parents[1]


def _load_cases_by_category() -> Dict[str, List[str]]:
    p = ROOT_DIR / "config" / "performance_benchmark_100.yaml"
    raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    grouped: Dict[str, List[str]] = defaultdict(list)
    for c in raw.get("cases") or []:
        grouped[str(c.get("category", ""))].append(str(c.get("question", "")))
    return grouped


async def _fire_get(
    client: httpx.AsyncClient,
    url: str,
    bucket: str,
    req_id: int,
    sem: asyncio.Semaphore,
) -> Dict[str, Any]:
    async with sem:
        t0 = time.perf_counter()
        try:
            resp = await client.get(url)
            total_ms = (time.perf_counter() - t0) * 1000.0
            return {
                "id": req_id,
                "bucket": bucket,
                "status": resp.status_code,
                "ok": resp.status_code == 200,
                "ttfb_ms": round(total_ms, 1),
                "total_ms": round(total_ms, 1),
                "error": None if resp.status_code == 200 else resp.text[:160],
            }
        except Exception as exc:
            total_ms = (time.perf_counter() - t0) * 1000.0
            return {
                "id": req_id,
                "bucket": bucket,
                "status": 0,
                "ok": False,
                "ttfb_ms": round(total_ms, 1),
                "total_ms": round(total_ms, 1),
                "error": f"{type(exc).__name__}: {str(exc)[:140]}",
            }


async def _fire_chat_sse(
    client: httpx.AsyncClient,
    url: str,
    question: str,
    bucket: str,
    req_id: int,
    sem: asyncio.Semaphore,
) -> Dict[str, Any]:
    async with sem:
        t0 = time.perf_counter()
        ttfb_ms = 0.0
        try:
            async with client.stream("POST", url, json={"question": question}) as resp:
                status = resp.status_code
                if status != 200:
                    body = (await resp.aread()).decode("utf-8", errors="ignore")[:160]
                    total_ms = (time.perf_counter() - t0) * 1000.0
                    return {
                        "id": req_id,
                        "bucket": bucket,
                        "status": status,
                        "ok": False,
                        "ttfb_ms": round(total_ms, 1),
                        "total_ms": round(total_ms, 1),
                        "error": body,
                    }
                chunks = 0
                async for line in resp.aiter_lines():
                    if line and ttfb_ms == 0.0:
                        ttfb_ms = (time.perf_counter() - t0) * 1000.0
                    if line:
                        chunks += 1
                total_ms = (time.perf_counter() - t0) * 1000.0
                if ttfb_ms == 0.0:
                    ttfb_ms = total_ms
                return {
                    "id": req_id,
                    "bucket": bucket,
                    "status": 200,
                    "ok": True,
                    "ttfb_ms": round(ttfb_ms, 1),
                    "total_ms": round(total_ms, 1),
                    "sse_lines": chunks,
                    "error": None,
                }
        except Exception as exc:
            total_ms = (time.perf_counter() - t0) * 1000.0
            return {
                "id": req_id,
                "bucket": bucket,
                "status": 0,
                "ok": False,
                "ttfb_ms": round(ttfb_ms or total_ms, 1),
                "total_ms": round(total_ms, 1),
                "error": f"{type(exc).__name__}: {str(exc)[:140]}",
            }


def _summarize(rows: List[Dict[str, Any]], wall_s: float) -> Dict[str, Any]:
    statuses = Counter(r["status"] for r in rows)
    ok_rows = [r for r in rows if r["ok"]]
    totals = np.asarray([r["total_ms"] for r in ok_rows], dtype=np.float64) if ok_rows else np.asarray([])
    ttfbs = np.asarray([r["ttfb_ms"] for r in ok_rows], dtype=np.float64) if ok_rows else np.asarray([])

    def _stats(arr: np.ndarray) -> Dict[str, float]:
        if arr.size == 0:
            return {"mean_ms": 0.0, "p50_ms": 0.0, "p95_ms": 0.0, "p99_ms": 0.0, "max_ms": 0.0}
        return {
            "mean_ms": round(float(np.mean(arr)), 1),
            "p50_ms": round(float(np.percentile(arr, 50)), 1),
            "p95_ms": round(float(np.percentile(arr, 95)), 1),
            "p99_ms": round(float(np.percentile(arr, 99)), 1),
            "max_ms": round(float(np.max(arr)), 1),
        }

    by_bucket: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by_bucket[r["bucket"]].append(r)

    bucket_summary = {}
    for b, items in by_bucket.items():
        b_ok = [x for x in items if x["ok"]]
        b_tot = np.asarray([x["total_ms"] for x in b_ok], dtype=np.float64) if b_ok else np.asarray([])
        b_ttfb = np.asarray([x["ttfb_ms"] for x in b_ok], dtype=np.float64) if b_ok else np.asarray([])
        bucket_summary[b] = {
            "total": len(items),
            "ok": len(b_ok),
            "errors": len(items) - len(b_ok),
            "ttfb": _stats(b_ttfb),
            "e2e": _stats(b_tot),
        }

    sample_errors = [r["error"] for r in rows if not r["ok"] and r.get("error")][:5]
    return {
        "total_requests": len(rows),
        "success_count": len(ok_rows),
        "error_count": len(rows) - len(ok_rows),
        "success_rate_pct": round(100.0 * len(ok_rows) / max(1, len(rows)), 2),
        "wall_time_s": round(wall_s, 2),
        "throughput_rps": round(len(rows) / max(0.001, wall_s), 2),
        "status_codes": {str(k): v for k, v in statuses.items()},
        "ttfb_overall": _stats(ttfbs),
        "e2e_overall": _stats(totals),
        "by_bucket": bucket_summary,
        "sample_errors": sample_errors,
    }


async def run_scenario(
    scenario: str,
    base_url: str,
    concurrency: int,
    total_requests: int,
    timeout_s: float = 90.0,
) -> Dict[str, Any]:
    cases = _load_cases_by_category()
    calc_qs = cases.get("calculator_fast_path") or [
        "Lương gross 30 triệu/tháng, có 1 người phụ thuộc, tính thuế TNCN?",
        "Tính trợ cấp thôi việc làm việc 5 năm, lương bình quân 12 triệu/tháng",
    ]
    factual_qs = cases.get("single_turn_factual") or [
        "Thời gian thử việc tối đa theo Bộ luật Lao động 2019 là bao lâu?",
    ]
    cached_seed_qs = calc_qs[:5]

    updates_url = f"{base_url.rstrip('/')}/api/public/updates?page=1&page_size=12"
    chat_url = f"{base_url.rstrip('/')}/api/chat/ask"

    limits = httpx.Limits(max_connections=concurrency + 20, max_keepalive_connections=concurrency + 20)
    timeout = httpx.Timeout(timeout_s, connect=15.0)
    sem = asyncio.Semaphore(concurrency)

    async with httpx.AsyncClient(limits=limits, timeout=timeout) as client:
        # Warmup: wait for backend health + pre-populate cache for cache_hit bucket
        print(f"[{scenario.upper()}] Warming up backend & cache ({len(cached_seed_qs)} seed queries)...", flush=True)
        for _ in range(25):
            try:
                hr = await client.get(f"{base_url.rstrip('/')}/api/health")
                if hr.status_code == 200:
                    break
            except Exception:
                pass
            await asyncio.sleep(1.0)
        await client.get(updates_url)
        for q in cached_seed_qs:
            async with client.stream("POST", chat_url, json={"question": q}) as r:
                await r.aread()

        tasks: List[Tuple[str, Any]] = []
        if scenario == "a":
            n_updates = int(total_requests * 0.40)
            n_calc = int(total_requests * 0.30)
            n_cache = total_requests - n_updates - n_calc
            req_id = 1
            for _ in range(n_updates):
                tasks.append(("public_updates", _fire_get(client, updates_url, "public_updates", req_id, sem)))
                req_id += 1
            for i in range(n_calc):
                q = calc_qs[i % len(calc_qs)]
                tasks.append(("calculator_fast_path", _fire_chat_sse(client, chat_url, q, "calculator_fast_path", req_id, sem)))
                req_id += 1
            for i in range(n_cache):
                q = cached_seed_qs[i % len(cached_seed_qs)]
                tasks.append(("cache_hit", _fire_chat_sse(client, chat_url, q, "cache_hit", req_id, sem)))
                req_id += 1
        else:
            # Scenario B: Mixed realistic traffic (35% updates, 35% calc/cache, 30% live RAG)
            n_updates = int(total_requests * 0.35)
            n_fast = int(total_requests * 0.35)
            n_rag = total_requests - n_updates - n_fast
            req_id = 1
            for _ in range(n_updates):
                tasks.append(("public_updates", _fire_get(client, updates_url, "public_updates", req_id, sem)))
                req_id += 1
            for i in range(n_fast):
                if i % 2 == 0:
                    q = cached_seed_qs[i % len(cached_seed_qs)]
                    tasks.append(("cache_hit", _fire_chat_sse(client, chat_url, q, "cache_hit", req_id, sem)))
                else:
                    q = calc_qs[i % len(calc_qs)]
                    tasks.append(("calculator_fast_path", _fire_chat_sse(client, chat_url, q, "calculator_fast_path", req_id, sem)))
                req_id += 1
            for i in range(n_rag):
                # Add unique spacing/numbering or pick distinct factual queries so they hit real RAG
                q = factual_qs[i % len(factual_qs)]
                tasks.append(("live_rag", _fire_chat_sse(client, chat_url, q, "live_rag", req_id, sem)))
                req_id += 1

        print(
            f"[{scenario.upper()}] Firing {len(tasks)} requests with concurrency={concurrency}...",
            flush=True,
        )
        t_start = time.perf_counter()
        results = await asyncio.gather(*(coro for _, coro in tasks))
        wall_s = time.perf_counter() - t_start

    summary = _summarize(list(results), wall_s)
    print(f"[{scenario.upper()}] Done in {wall_s:.2f}s | RPS={summary['throughput_rps']} | OK={summary['success_count']}/{summary['total_requests']} | p50={summary['e2e_overall']['p50_ms']}ms | p95={summary['e2e_overall']['p95_ms']}ms", flush=True)
    return summary


async def async_main() -> None:
    parser = argparse.ArgumentParser(description="LegalVN 100-Concurrent Load Test (Scenarios A & B).")
    parser.add_argument("--scenario", choices=["a", "b", "both"], default="both")
    parser.add_argument("--url", type=str, default="http://127.0.0.1:8000")
    parser.add_argument("--concurrency", type=int, default=100)
    parser.add_argument("--total", type=int, default=100)
    parser.add_argument("--timeout", type=float, default=90.0)
    parser.add_argument("--out", type=Path, default=ROOT_DIR / "eval" / "results" / "load_test_100.json")
    args = parser.parse_args()

    report: Dict[str, Any] = {
        "benchmark": "LegalVN 100-Concurrent Load Test",
        "base_url": args.url,
        "concurrency": args.concurrency,
        "total_per_scenario": args.total,
        "scenarios": {},
    }

    if args.scenario in ("a", "both"):
        report["scenarios"]["scenario_a_fast_and_reads"] = await run_scenario(
            "a", args.url, args.concurrency, args.total, args.timeout
        )
    if args.scenario in ("b", "both"):
        report["scenarios"]["scenario_b_mixed_realistic"] = await run_scenario(
            "b", args.url, args.concurrency, args.total, args.timeout
        )

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n=== FULL LOAD TEST REPORT ===")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(async_main())
