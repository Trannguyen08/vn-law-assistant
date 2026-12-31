"""Tổng hợp & chấm điểm công tâm kết quả 300 câu E2E ChatBox -> xuất file HTML độc lập ở root."""

from __future__ import annotations

import html
import json
import math
import statistics
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Tuple

ROOT = Path(__file__).resolve().parents[2]
RESULTS_JSON = ROOT / "reports" / "chatbox_300_results.json"
OUT_HTML = ROOT / "chatbox_e2e_300_report.html"

REFUSAL_MARKERS = (
    "không tìm thấy căn cứ pháp lý",
    "ngoài phạm vi",
    "chỉ hỗ trợ tra cứu",
    "chưa có dữ liệu",
    "không thuộc phạm vi",
    "không có dữ liệu trong văn bản",
    "hệ thống chỉ lưu trữ",
)


def percentile(values: List[float], p: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    k = (len(s) - 1) * (p / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return float(s[int(k)])
    return float(s[f] * (c - k) + s[c] * (k - f))


def evaluate_row(row: Dict[str, Any]) -> Dict[str, Any]:
    """Chấm điểm công tâm: độ chính xác (0-100%), đúng trọng tâm hay không, và nhận xét rõ ràng."""
    cold = row.get("cold") or {}
    warm = row.get("warm") or {}
    ans = (cold.get("answer_text") or "").strip()
    low = ans.lower()
    err = cold.get("error")
    status = int(cold.get("status") or 0)
    cits = int(cold.get("citations_count") or 0)
    verif = str(cold.get("verification_status") or "none")
    expect_oos = bool(row.get("expect_out_of_scope"))
    expect_cit = bool(row.get("expect_citation", True))
    kws: List[str] = [str(k).lower() for k in (row.get("expected_keywords") or [])]

    if err or status != 200 or not ans:
        return {
            "accuracy_pct": 0,
            "on_topic": False,
            "verdict": "Lỗi hệ thống",
            "verdict_cls": "bad",
            "comment": f"Không nhận được câu trả lời hợp lệ (HTTP {status}, lỗi: {err or 'rỗng'}).",
            "kw_hits": 0,
            "kw_total": len(kws),
        }

    is_refusal = any(m in low for m in REFUSAL_MARKERS)

    # Case 1: Câu hỏi ngoài phạm vi pháp luật -> phải từ chối trung thực, không bịa
    if expect_oos:
        if is_refusal and cits == 0:
            return {
                "accuracy_pct": 100,
                "on_topic": True,
                "verdict": "Đạt (Từ chối đúng)",
                "verdict_cls": "good",
                "comment": "Hệ thống nhận diện chính xác câu hỏi ngoài phạm vi pháp luật, từ chối trung thực và không bịa trích dẫn.",
                "kw_hits": len(kws),
                "kw_total": len(kws),
            }
        if is_refusal:
            return {
                "accuracy_pct": 80,
                "on_topic": True,
                "verdict": "Đạt một phần",
                "verdict_cls": "warn",
                "comment": f"Đã từ chối câu hỏi ngoài phạm vi nhưng vẫn đính kèm {cits} trích dẫn thừa.",
                "kw_hits": len(kws),
                "kw_total": len(kws),
            }
        return {
            "accuracy_pct": 15,
            "on_topic": False,
            "verdict": "Lạc đề / Chưa từ chối",
            "verdict_cls": "bad",
            "comment": "Câu hỏi nằm ngoài phạm vi pháp luật nhưng hệ thống không từ chối rõ ràng, có nguy cơ trả lời lan man hoặc bịa căn cứ.",
            "kw_hits": 0,
            "kw_total": len(kws),
        }

    # Case 2: Câu hỏi pháp luật thực tế
    kw_hits = sum(1 for k in kws if k in low)
    kw_ratio = (kw_hits / len(kws)) if kws else 1.0

    # Nếu từ chối nhầm câu hỏi pháp luật hợp lệ
    if is_refusal and kw_ratio < 0.34:
        return {
            "accuracy_pct": 25,
            "on_topic": False,
            "verdict": "Thiếu dữ liệu / Từ chối",
            "verdict_cls": "bad",
            "comment": "Hệ thống báo không tìm thấy căn cứ cho câu hỏi pháp luật hợp lệ (cần bổ sung văn bản hoặc cải thiện truy hồi).",
            "kw_hits": kw_hits,
            "kw_total": len(kws),
        }

    # Tính điểm công tâm (100 điểm tối đa):
    # - 55 điểm: Độ khớp trọng tâm & từ khóa cốt lõi của quy định pháp luật
    # - 25 điểm: Có căn cứ pháp lý (trích dẫn Điều/Khoản/văn bản)
    # - 10 điểm: Đối chiếu trích dẫn (verified / partial)
    # - 10 điểm: Độ đầy đủ & rõ ràng của câu trả lời (>= 120 ký tự)
    score = 0.0
    score += 55.0 * kw_ratio
    if expect_cit:
        if cits >= 1:
            score += 25.0
        elif "điều " in low or "luật " in low or "nghị định " in low:
            score += 12.0
    else:
        score += 25.0

    if verif == "verified":
        score += 10.0
    elif verif in ("partial", "none") and cits >= 1:
        score += 6.0
    elif not expect_cit:
        score += 10.0

    if len(ans) >= 180:
        score += 10.0
    elif len(ans) >= 80:
        score += 6.0
    else:
        score += 2.0

    if cold.get("warnings"):
        score = max(0.0, score - 5.0)

    acc = int(round(min(100.0, max(0.0, score))))
    on_topic = kw_ratio >= 0.5 or (kw_hits >= 2)

    missing_kws = [k for k in kws if k not in low]
    if acc >= 85 and on_topic:
        verdict = "Đúng trọng tâm"
        cls = "good"
        comment = (
            f"Trả lời sát trọng tâm ({kw_hits}/{len(kws)} ý chính), "
            f"có {cits} căn cứ pháp lý (trạng thái đối chiếu: {verif})."
        )
    elif acc >= 65:
        verdict = "Đạt khá / Hơi thiếu ý"
        cls = "warn"
        miss_str = ", ".join(missing_kws[:3]) if missing_kws else "không"
        comment = (
            f"Đúng hướng câu hỏi ({kw_hits}/{len(kws)} ý chính, {cits} trích dẫn), "
            f"nhưng chưa nhấn mạnh rõ: {miss_str}."
        )
    else:
        verdict = "Chưa đạt / Lệch trọng tâm"
        cls = "bad"
        miss_str = ", ".join(missing_kws[:4]) if missing_kws else "nội dung cốt lõi"
        comment = (
            f"Trả lời còn chung chung hoặc lệch trọng tâm ({kw_hits}/{len(kws)} ý chính, {cits} trích dẫn). "
            f"Thiếu các điểm quan trọng: {miss_str}."
        )

    return {
        "accuracy_pct": acc,
        "on_topic": on_topic,
        "verdict": verdict,
        "verdict_cls": cls,
        "comment": comment,
        "kw_hits": kw_hits,
        "kw_total": len(kws),
    }


def render_html(rows: List[Dict[str, Any]]) -> Tuple[str, Dict[str, Any]]:
    evaluated: List[Tuple[Dict[str, Any], Dict[str, Any]]] = [(r, evaluate_row(r)) for r in rows]
    total = len(evaluated)

    cold_lat = [float(r["cold"]["latency_ms"]) for r, _ in evaluated if r.get("cold")]
    warm_lat = [float(r["warm"]["latency_ms"]) for r, _ in evaluated if r.get("warm")]
    accs = [ev["accuracy_pct"] for _, ev in evaluated]
    on_topic_cnt = sum(1 for _, ev in evaluated if ev["on_topic"])
    good_cnt = sum(1 for _, ev in evaluated if ev["verdict_cls"] == "good")
    warn_cnt = sum(1 for _, ev in evaluated if ev["verdict_cls"] == "warn")
    bad_cnt = sum(1 for _, ev in evaluated if ev["verdict_cls"] == "bad")
    redis_hits = sum(
        1 for r, _ in evaluated if (r.get("warm") or {}).get("cache_backend") == "redis"
    )
    mem_hits = sum(
        1 for r, _ in evaluated if (r.get("warm") or {}).get("cache_backend") == "memory"
    )
    error_cnt = sum(
        1 for r, _ in evaluated if (r.get("cold") or {}).get("error") or (r.get("cold") or {}).get("status") != 200
    )

    avg_cold = statistics.mean(cold_lat) if cold_lat else 0.0
    p50_cold = percentile(cold_lat, 50)
    p95_cold = percentile(cold_lat, 95)
    avg_warm = statistics.mean(warm_lat) if warm_lat else 0.0
    p50_warm = percentile(warm_lat, 50)
    p95_warm = percentile(warm_lat, 95)
    speedup_x = (avg_cold / avg_warm) if avg_warm > 0 else 0.0
    reduction_pct = ((avg_cold - avg_warm) / avg_cold * 100.0) if avg_cold > 0 else 0.0
    avg_acc = statistics.mean(accs) if accs else 0.0
    on_topic_rate = (on_topic_cnt / total * 100.0) if total else 0.0

    # Group stats by category and style
    by_cat: Dict[str, List[Tuple[Dict[str, Any], Dict[str, Any]]]] = defaultdict(list)
    by_style: Dict[str, List[Tuple[Dict[str, Any], Dict[str, Any]]]] = defaultdict(list)
    for r, ev in evaluated:
        by_cat[r["category"]].append((r, ev))
        by_style[r["style"]].append((r, ev))

    cat_rows_html = []
    for cat, grp in by_cat.items():
        c_acc = statistics.mean([e["accuracy_pct"] for _, e in grp])
        c_on = sum(1 for _, e in grp if e["on_topic"]) / len(grp) * 100.0
        c_cold = statistics.mean([float(x["cold"]["latency_ms"]) for x, _ in grp])
        c_warm = statistics.mean([float(x["warm"]["latency_ms"]) for x, _ in grp])
        c_red = ((c_cold - c_warm) / c_cold * 100.0) if c_cold > 0 else 0.0
        cat_rows_html.append(
            f"<tr><td><strong>{html.escape(cat)}</strong></td>"
            f"<td>{len(grp)}</td>"
            f"<td>{c_acc:.1f}%</td>"
            f"<td>{c_on:.1f}%</td>"
            f"<td>{c_cold:.0f} ms</td>"
            f"<td>{c_warm:.0f} ms</td>"
            f"<td><span class='badge good'>-{c_red:.1f}%</span></td></tr>"
        )

    style_labels = {
        "clear": "Rõ ràng, trực diện",
        "calculation": "Tính toán số liệu",
        "long_scenario": "Tình huống dài, phức tạp",
        "ambiguous": "Ngắn gọn, viết tắt, mơ hồ",
        "out_of_scope": "Ngoài phạm vi (chống bịa)",
    }
    style_rows_html = []
    for st, grp in by_style.items():
        s_acc = statistics.mean([e["accuracy_pct"] for _, e in grp])
        s_on = sum(1 for _, e in grp if e["on_topic"]) / len(grp) * 100.0
        s_cold = statistics.mean([float(x["cold"]["latency_ms"]) for x, _ in grp])
        s_warm = statistics.mean([float(x["warm"]["latency_ms"]) for x, _ in grp])
        style_rows_html.append(
            f"<tr><td><strong>{html.escape(style_labels.get(st, st))}</strong></td>"
            f"<td>{len(grp)}</td>"
            f"<td>{s_acc:.1f}%</td>"
            f"<td>{s_on:.1f}%</td>"
            f"<td>{s_cold:.0f} ms</td>"
            f"<td>{s_warm:.0f} ms</td></tr>"
        )

    detail_rows_html = []
    for r, ev in evaluated:
        cold = r["cold"]
        warm = r["warm"]
        ans_preview = html.escape((cold.get("answer_text") or "")[:900])
        if len(cold.get("answer_text") or "") > 900:
            ans_preview += " ..."
        detail_rows_html.append(
            f"<tr data-cat='{html.escape(r['category'])}' data-verdict='{ev['verdict_cls']}' data-style='{html.escape(r['style'])}'>"
            f"<td>#{r['id']}</td>"
            f"<td><div class='cat-tag'>{html.escape(r['category'])}</div><div class='style-tag'>{html.escape(style_labels.get(r['style'], r['style']))}</div></td>"
            f"<td class='q-col'>{html.escape(r['question'])}</td>"
            f"<td class='a-col'><details><summary>{html.escape((cold.get('answer_text') or '')[:160])}...</summary><div class='ans-full'>{ans_preview}</div></details>"
            f"<div class='meta-mini'>Mode: <code>{html.escape(str(cold.get('mode')))}</code> | Trích dẫn: <b>{cold.get('citations_count', 0)}</b> | Verify: <code>{html.escape(str(cold.get('verification_status')))}</code></div></td>"
            f"<td><span class='badge {ev['verdict_cls']}'>{html.escape(ev['verdict'])}</span><div class='comment'>{html.escape(ev['comment'])}</div></td>"
            f"<td><strong>{ev['accuracy_pct']}%</strong></td>"
            f"<td><div>Cold: <b>{cold.get('latency_ms', 0)} ms</b></div>"
            f"<div>Redis: <b class='redis-ms'>{warm.get('latency_ms', 0)} ms</b> <span class='cache-tag'>({html.escape(str(warm.get('cache_backend', 'miss')))})</span></div></td>"
            f"</tr>"
        )

    cat_options = "\n".join(
        f"<option value='{html.escape(c)}'>{html.escape(c)}</option>" for c in by_cat.keys()
    )

    now_str = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
    doc = f"""<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Báo Cáo Benchmark E2E ChatBox — {total} Câu Hỏi (Playwright + Redis)</title>
  <style>
    :root {{ --bg:#0f172a; --card:#1e293b; --muted:#94a3b8; --text:#f8fafc; --border:#334155; --good:#10b981; --warn:#f59e0b; --bad:#ef4444; --accent:#3b82f6; }}
    * {{ box-sizing: border-box; }}
    body {{ margin:0; font-family: 'Segoe UI', system-ui, -apple-system, sans-serif; background:var(--bg); color:var(--text); line-height:1.5; }}
    .wrap {{ max-width: 1480px; margin: 0 auto; padding: 24px; }}
    h1 {{ margin: 0 0 6px; font-size: 26px; }}
    .sub {{ color: var(--muted); margin-bottom: 22px; font-size: 14px; }}
    .grid {{ display:grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap:14px; margin-bottom:24px; }}
    .kpi {{ background:var(--card); border:1px solid var(--border); border-radius:12px; padding:16px; }}
    .kpi .label {{ color:var(--muted); font-size:12px; text-transform:uppercase; letter-spacing:.04em; }}
    .kpi .val {{ font-size:28px; font-weight:700; margin:6px 0 4px; }}
    .kpi .hint {{ font-size:12px; color:var(--muted); }}
    .good-txt {{ color:#34d399; }}
    .accent-txt {{ color:#60a5fa; }}
    .warn-txt {{ color:#fbbf24; }}
    .bad-txt {{ color:#f87171; }}
    .section {{ background:var(--card); border:1px solid var(--border); border-radius:12px; padding:18px; margin-bottom:22px; overflow-x:auto; }}
    .section h2 {{ margin:0 0 14px; font-size:18px; }}
    table {{ width:100%; border-collapse:collapse; font-size:13px; }}
    th, td {{ border-bottom:1px solid var(--border); padding:10px 10px; text-align:left; vertical-align:top; }}
    th {{ background:#0b1220; color:#cbd5e1; position:sticky; top:0; z-index:2; }}
    .badge {{ display:inline-block; padding:3px 8px; border-radius:999px; font-size:11px; font-weight:600; white-space:nowrap; }}
    .badge.good {{ background:rgba(16,185,129,.18); color:#34d399; border:1px solid rgba(16,185,129,.4); }}
    .badge.warn {{ background:rgba(245,158,11,.18); color:#fbbf24; border:1px solid rgba(245,158,11,.4); }}
    .badge.bad {{ background:rgba(239,68,68,.18); color:#f87171; border:1px solid rgba(239,68,68,.4); }}
    .cat-tag {{ font-weight:600; color:#e2e8f0; }}
    .style-tag {{ font-size:11px; color:var(--muted); margin-top:2px; }}
    .q-col {{ min-width:220px; max-width:300px; font-weight:500; }}
    .a-col {{ min-width:320px; max-width:460px; }}
    .ans-full {{ white-space:pre-wrap; margin-top:8px; padding:10px; background:#0b1220; border-radius:8px; font-size:12px; color:#e2e8f0; max-height:260px; overflow-y:auto; }}
    .meta-mini {{ margin-top:6px; font-size:11px; color:var(--muted); }}
    .comment {{ font-size:12px; color:#cbd5e1; margin-top:6px; max-width:260px; }}
    .redis-ms {{ color:#34d399; }}
    .cache-tag {{ font-size:11px; color:var(--muted); }}
    .filters {{ display:flex; flex-wrap:wrap; gap:10px; margin-bottom:14px; }}
    .filters input, .filters select {{ background:#0b1220; color:var(--text); border:1px solid var(--border); border-radius:8px; padding:8px 12px; font-size:13px; }}
    summary {{ cursor:pointer; color:#93c5fd; }}
    code {{ background:#0b1220; padding:1px 5px; border-radius:4px; font-size:11px; }}
  </style>
</head>
<body>
<div class="wrap">
  <h1>Báo Cáo Kiểm Thử E2E ChatBox Pháp Luật — {total} Câu Hỏi (Playwright + Redis)</h1>
  <div class="sub">Chạy thực tế trên giao diện trình duyệt Playwright (chỉ ChatBox) | Thời điểm xuất báo cáo: {now_str} | Redis Cache Hit: <strong>{redis_hits}/{total}</strong> (RAM fallback: {mem_hits})</div>

  <div class="grid">
    <div class="kpi">
      <div class="label">Tổng số câu hỏi E2E</div>
      <div class="val accent-txt">{total}</div>
      <div class="hint">15 lĩnh vực đời sống | Lỗi HTTP/Timeout: {error_cnt}</div>
    </div>
    <div class="kpi">
      <div class="label">% Chính xác trung bình</div>
      <div class="val good-txt">{avg_acc:.1f}%</div>
      <div class="hint">Đạt tốt: {good_cnt} | Đạt khá: {warn_cnt} | Chưa đạt: {bad_cnt}</div>
    </div>
    <div class="kpi">
      <div class="label">Tỷ lệ trả lời đúng trọng tâm</div>
      <div class="val good-txt">{on_topic_rate:.1f}%</div>
      <div class="hint">{on_topic_cnt}/{total} câu bám sát câu hỏi & quy định</div>
    </div>
    <div class="kpi">
      <div class="label">Tốc độ Cold (Chưa cache)</div>
      <div class="val warn-txt">{avg_cold:.0f} ms</div>
      <div class="hint">Median (p50): {p50_cold:.0f} ms | p95: {p95_cold:.0f} ms</div>
    </div>
    <div class="kpi">
      <div class="label">Tốc độ Warm (Bật Redis)</div>
      <div class="val good-txt">{avg_warm:.0f} ms</div>
      <div class="hint">Median (p50): {p50_warm:.0f} ms | p95: {p95_warm:.0f} ms</div>
    </div>
    <div class="kpi">
      <div class="label">Hiệu quả tăng tốc của Redis</div>
      <div class="val good-txt">-{reduction_pct:.1f}%</div>
      <div class="hint">Nhanh hơn <strong>{speedup_x:.1f}x</strong> so với chạy lạnh</div>
    </div>
  </div>

  <div class="section">
    <h2>1. Tổng hợp theo 15 Lĩnh Vực Đời Sống</h2>
    <table>
      <thead><tr><th>Lĩnh vực</th><th>Số câu</th><th>% Chính xác TB</th><th>% Đúng trọng tâm</th><th>Cold TB</th><th>Redis Warm TB</th><th>Giảm độ trễ</th></tr></thead>
      <tbody>{"".join(cat_rows_html)}</tbody>
    </table>
  </div>

  <div class="section">
    <h2>2. Tổng hợp theo Phong Cách Đặt Câu Hỏi</h2>
    <table>
      <thead><tr><th>Phong cách câu hỏi</th><th>Số câu</th><th>% Chính xác TB</th><th>% Đúng trọng tâm</th><th>Cold TB</th><th>Redis Warm TB</th></tr></thead>
      <tbody>{"".join(style_rows_html)}</tbody>
    </table>
  </div>

  <div class="section">
    <h2>3. Chi Tiết Toàn Bộ {total} Câu Hỏi & Nhận Xét Công Tâm</h2>
    <div class="filters">
      <input id="qSearch" type="text" placeholder="Tìm theo câu hỏi / nội dung..." oninput="filterTable()" style="min-width:260px;" />
      <select id="catFilter" onchange="filterTable()"><option value="">Tất cả 15 lĩnh vực</option>{cat_options}</select>
      <select id="verdictFilter" onchange="filterTable()">
        <option value="">Tất cả kết quả</option>
        <option value="good">Đúng trọng tâm / Đạt</option>
        <option value="warn">Đạt khá / Hơi thiếu ý</option>
        <option value="bad">Chưa đạt / Lỗi</option>
      </select>
      <select id="styleFilter" onchange="filterTable()">
        <option value="">Tất cả phong cách</option>
        <option value="clear">Rõ ràng</option>
        <option value="calculation">Tính toán</option>
        <option value="long_scenario">Tình huống dài</option>
        <option value="ambiguous">Ngắn gọn / Mơ hồ</option>
        <option value="out_of_scope">Ngoài phạm vi</option>
      </select>
      <span id="visibleCount" style="align-self:center;color:#94a3b8;font-size:13px;">Hiển thị: {total}/{total}</span>
    </div>
    <table id="detailTable">
      <thead>
        <tr>
          <th>#</th>
          <th>Lĩnh vực / Kiểu</th>
          <th>Câu hỏi</th>
          <th>Câu trả lời của ChatBox</th>
          <th>Nhận xét công tâm</th>
          <th>% Chính xác</th>
          <th>Tốc độ (Cold vs Redis)</th>
        </tr>
      </thead>
      <tbody>{"".join(detail_rows_html)}</tbody>
    </table>
  </div>
</div>
<script>
function filterTable() {{
  const q = document.getElementById('qSearch').value.toLowerCase();
  const cat = document.getElementById('catFilter').value;
  const v = document.getElementById('verdictFilter').value;
  const st = document.getElementById('styleFilter').value;
  const rows = document.querySelectorAll('#detailTable tbody tr');
  let vis = 0;
  rows.forEach(tr => {{
    const okQ = !q || tr.innerText.toLowerCase().includes(q);
    const okCat = !cat || tr.dataset.cat === cat;
    const okV = !v || tr.dataset.verdict === v;
    const okSt = !st || tr.dataset.style === st;
    const show = okQ && okCat && okV && okSt;
    tr.style.display = show ? '' : 'none';
    if (show) vis++;
  }});
  document.getElementById('visibleCount').textContent = 'Hiển thị: ' + vis + '/' + rows.length;
}}
</script>
</body>
</html>
"""
    summary = {
        "total": total,
        "avg_accuracy_pct": round(avg_acc, 2),
        "on_topic_rate_pct": round(on_topic_rate, 2),
        "good_count": good_cnt,
        "warn_count": warn_cnt,
        "bad_count": bad_cnt,
        "error_count": error_cnt,
        "avg_cold_ms": round(avg_cold, 1),
        "p50_cold_ms": round(p50_cold, 1),
        "p95_cold_ms": round(p95_cold, 1),
        "avg_warm_ms": round(avg_warm, 1),
        "p50_warm_ms": round(p50_warm, 1),
        "p95_warm_ms": round(p95_warm, 1),
        "speedup_x": round(speedup_x, 2),
        "latency_reduction_pct": round(reduction_pct, 2),
        "redis_hits": redis_hits,
        "memory_hits": mem_hits,
    }
    return doc, summary


def main() -> None:
    if not RESULTS_JSON.exists():
        raise FileNotFoundError(f"Missing benchmark JSON: {RESULTS_JSON}")
    rows = json.loads(RESULTS_JSON.read_text(encoding="utf-8"))
    doc, summary = render_html(rows)
    OUT_HTML.write_text(doc, encoding="utf-8")
    print(f"HTML_REPORT_WRITTEN={OUT_HTML}")
    print("SUMMARY=" + json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
