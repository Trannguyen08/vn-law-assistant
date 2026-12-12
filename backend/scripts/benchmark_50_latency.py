"""Benchmark độ trễ chi tiết từng bước trên đủ 50 test case (BEFORE vs AFTER tối ưu).

Chạy:
  python scripts/benchmark_50_latency.py --phase before
  python scripts/benchmark_50_latency.py --phase after
  python scripts/benchmark_50_latency.py --compare
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

import httpx

ROOT_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT_DIR / "backend"))

from tests.e2e_browser_50 import TEST_CASES  # noqa: E402

BASE_URL = "http://127.0.0.1:8000"
EXPORT_DIR = ROOT_DIR / "data" / "exports"
EXPORT_DIR.mkdir(parents=True, exist_ok=True)


def classify_length(q: str) -> str:
    words = len(q.strip().split())
    if words <= 18 and " và " not in q.lower():
        return "short"
    return "medium_long"


def run_benchmark(phase: str) -> Path:
    out_path = EXPORT_DIR / f"bench_50_{phase}.json"

    # Warm-up 1 câu thật để FAISS/BM25/CrossEncoder nằm sẵn trong RAM
    print(f"[{phase.upper()}] Warm-up backend tại {BASE_URL}...")
    with httpx.Client(timeout=120.0) as client:
        with client.stream(
            "POST",
            f"{BASE_URL}/api/chat/ask",
            json={"question": "Thời gian thử việc tối đa bao lâu?", "top_k": 5},
        ) as resp:
            for _ in resp.iter_lines():
                pass

    results: List[Dict[str, Any]] = []
    for idx, tc in enumerate(TEST_CASES, start=1):
        cid = tc["id"]
        q = tc["q"]
        q_class = classify_length(q)

        t0 = time.perf_counter()
        t_meta = t_first_tok = t_last_tok = t_done = None
        meta_payload: Dict[str, Any] = {}
        chunks_count = 0
        full_text = ""
        http_status = 0

        try:
            with httpx.Client(timeout=120.0) as client:
                with client.stream(
                    "POST",
                    f"{BASE_URL}/api/chat/ask",
                    json={"question": q, "top_k": 5},
                ) as resp:
                    http_status = resp.status_code
                    for line in resp.iter_lines():
                        if not line or not line.startswith("data:"):
                            continue
                        now = (time.perf_counter() - t0) * 1000.0
                        raw = line[5:].strip()
                        try:
                            obj = json.loads(raw)
                        except Exception:
                            continue
                        etype = obj.get("type")
                        if etype == "meta" and t_meta is None:
                            t_meta = now
                            meta_payload = obj
                        elif etype == "token":
                            if t_first_tok is None:
                                t_first_tok = now
                            t_last_tok = now
                            chunks_count += 1
                            full_text += obj.get("text", "")
                        elif etype == "done":
                            t_done = now
        except Exception as exc:
            print(f"  [{idx:02d}/50] {cid} ERROR: {exc}")

        timings = meta_payload.get("timings_ms") or {}
        rw = float(timings.get("rewrite_ms", 0.0))
        sr = float(timings.get("search_ms", 0.0))
        rr = float(timings.get("rerank_ms", 0.0))
        pp = float(timings.get("postprocess_ms", 0.0))
        ret_server = float(timings.get("total_retrieval_ms", rw + sr + rr + pp))

        t_meta_v = float(t_meta or 0.0)
        t_first_v = float(t_first_tok or t_meta_v)
        t_last_v = float(t_last_tok or t_first_v)
        t_done_v = float(t_done or t_last_v)

        guard_ms = round(max(0.0, t_meta_v - ret_server), 2)
        ttft_ms = round(max(0.0, t_first_v - t_meta_v), 2)
        stream_ms = round(max(0.0, t_last_v - t_first_v), 2)
        verify_ms = round(max(0.0, t_done_v - t_last_v), 2)
        cites = meta_payload.get("citations") or []

        row = {
            "id": cid,
            "domain": tc["domain"],
            "style": tc["style"],
            "q_class": q_class,
            "q_words": len(q.split()),
            "http_status": http_status,
            "mode": meta_payload.get("mode"),
            "citations_count": len(cites),
            "answer_len": len(full_text),
            "chunks_count": chunks_count,
            "guard_ms": guard_ms,
            "rewrite_ms": round(rw, 2),
            "search_ms": round(sr, 2),
            "rerank_ms": round(rr, 2),
            "postprocess_ms": round(pp, 2),
            "retrieval_total_ms": round(t_meta_v, 2),
            "llm_ttft_ms": ttft_ms,
            "llm_stream_ms": stream_ms,
            "llm_total_ms": round(ttft_ms + stream_ms, 2),
            "verify_ms": verify_ms,
            "total_ms": round(t_done_v, 2),
        }
        results.append(row)
        print(
            f"  [{idx:02d}/50] {cid} ({q_class:11s}) | "
            f"Guard={guard_ms:5.0f}ms Ret={t_meta_v:6.0f}ms LLM={row['llm_total_ms']:6.0f}ms "
            f"TOTAL={t_done_v:6.0f}ms | cites={len(cites)} len={len(full_text)}"
        )
        time.sleep(0.25)

    out_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[{phase.upper()}] Đã lưu kết quả 50 test case vào {out_path}")
    return out_path


def _stats(vals: List[float]) -> Dict[str, float]:
    if not vals:
        return {"mean": 0.0, "p50": 0.0, "p95": 0.0}
    s = sorted(vals)
    p95_idx = min(len(s) - 1, int(round(0.95 * (len(s) - 1))))
    return {
        "mean": round(statistics.mean(s), 1),
        "p50": round(statistics.median(s), 1),
        "p95": round(s[p95_idx], 1),
    }


def _pct_delta(before: float, after: float) -> str:
    if before <= 0:
        return "0.0%"
    diff = ((after - before) / before) * 100.0
    sign = "+" if diff > 0 else ""
    return f"{sign}{diff:.1f}%"


def generate_comparison_report() -> Path:
    before_p = EXPORT_DIR / "bench_50_before.json"
    after_p = EXPORT_DIR / "bench_50_after.json"
    before = json.loads(before_p.read_text(encoding="utf-8"))
    after = json.loads(after_p.read_text(encoding="utf-8"))

    by_id_b = {r["id"]: r for r in before}
    by_id_a = {r["id"]: r for r in after}

    def summarize_group(rows_b: List[Dict[str, Any]], rows_a: List[Dict[str, Any]], key: str) -> Dict[str, Any]:
        sb = _stats([r[key] for r in rows_b])
        sa = _stats([r[key] for r in rows_a])
        return {
            "b": sb,
            "a": sa,
            "mean_pct": _pct_delta(sb["mean"], sa["mean"]),
            "p50_pct": _pct_delta(sb["p50"], sa["p50"]),
            "p95_pct": _pct_delta(sb["p95"], sa["p95"]),
        }

    short_b = [r for r in before if r["q_class"] == "short"]
    short_a = [r for r in after if r["q_class"] == "short"]
    long_b = [r for r in before if r["q_class"] == "medium_long"]
    long_a = [r for r in after if r["q_class"] == "medium_long"]

    lines: List[str] = [
        "# Báo cáo Benchmark Tối ưu Độ trễ — 50 Test Case (Trước vs Sau)",
        "",
        "## 1. Tổng hợp toàn bộ 50 Test Case",
        "",
        "| Giai đoạn | Trước (TB / P50 / P95) | Sau (TB / P50 / P95) | Cải thiện (TB / P50) |",
        "|---|---:|---:|---:|",
    ]
    for label, key in [
        ("Guard + DB check", "guard_ms"),
        ("Hybrid Search + Rerank (Retrieval)", "retrieval_total_ms"),
        ("LLM TTFT (token đầu tiên)", "llm_ttft_ms"),
        ("LLM Tổng (TTFT + Stream)", "llm_total_ms"),
        ("**TỔNG END-TO-END (t_done)**", "total_ms"),
    ]:
        s = summarize_group(before, after, key)
        lines.append(
            f"| {label} | {s['b']['mean']:.0f} / {s['b']['p50']:.0f} / {s['b']['p95']:.0f} ms "
            f"| {s['a']['mean']:.0f} / {s['a']['p50']:.0f} / {s['a']['p95']:.0f} ms "
            f"| **{s['mean_pct']}** / {s['p50_pct']} |"
        )

    lines += [
        "",
        f"## 2. Phân tách theo độ dài câu hỏi (Ngắn: {len(short_b)} câu vs Trung bình/Dài: {len(long_b)} câu)",
        "",
        "| Nhóm câu hỏi | Chỉ số | Trước (TB / P50) | Sau (TB / P50) | Thay đổi |",
        "|---|---|---:|---:|---:|",
    ]
    for grp_label, rb, ra in [
        (f"Câu ngắn ({len(short_b)} câu — lite model)", short_b, short_a),
        (f"Câu TB/Dài ({len(long_b)} câu — giữ nguyên model)", long_b, long_a),
    ]:
        for m_label, key in [("Retrieval", "retrieval_total_ms"), ("LLM Tổng", "llm_total_ms"), ("**Tổng End-to-End**", "total_ms")]:
            s = summarize_group(rb, ra, key)
            lines.append(
                f"| {grp_label} | {m_label} | {s['b']['mean']:.0f} / {s['b']['p50']:.0f} ms "
                f"| {s['a']['mean']:.0f} / {s['a']['p50']:.0f} ms | **{s['mean_pct']}** |"
            )

    avg_cites_b = statistics.mean(r["citations_count"] for r in before)
    avg_cites_a = statistics.mean(r["citations_count"] for r in after)
    avg_len_b = statistics.mean(r["answer_len"] for r in before)
    avg_len_a = statistics.mean(r["answer_len"] for r in after)
    lines += [
        "",
        "## 3. Kiểm chứng chất lượng (Không cắt context)",
        f"- Số trích dẫn trung bình / câu: **{avg_cites_b:.2f}** (trước) → **{avg_cites_a:.2f}** (sau)",
        f"- Độ dài câu trả lời trung bình: **{avg_len_b:.0f} ký tự** (trước) → **{avg_len_a:.0f} ký tự** (sau)",
        "",
        "## 4. Chi tiết từng test case (TC01 – TC50)",
        "",
        "| ID | Nhóm | Lĩnh vực | Guard (B→A) | Retrieval (B→A) | LLM (B→A) | Tổng (B→A) | Giảm % |",
        "|---|---|---|---:|---:|---:|---:|---:|",
    ]
    for tc in TEST_CASES:
        cid = tc["id"]
        rb = by_id_b[cid]
        ra = by_id_a[cid]
        pct = _pct_delta(rb["total_ms"], ra["total_ms"])
        lines.append(
            f"| {cid} | {rb['q_class']} | {rb['domain']} "
            f"| {rb['guard_ms']:.0f}→{ra['guard_ms']:.0f} "
            f"| {rb['retrieval_total_ms']:.0f}→{ra['retrieval_total_ms']:.0f} "
            f"| {rb['llm_total_ms']:.0f}→{ra['llm_total_ms']:.0f} "
            f"| {rb['total_ms']:.0f}→{ra['total_ms']:.0f} | **{pct}** |"
        )

    rep_path = EXPORT_DIR / "latency_benchmark_50_report.md"
    rep_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"Đã xuất báo cáo so sánh đầy đủ tại {rep_path}")
    return rep_path


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", choices=["before", "after"])
    parser.add_argument("--compare", action="store_true")
    args = parser.parse_args()
    if args.phase:
        run_benchmark(args.phase)
    if args.compare:
        generate_comparison_report()
