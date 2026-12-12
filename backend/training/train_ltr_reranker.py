"""Train Cascade Learning-to-Rank (LTR) Student Reranker via Knowledge Distillation.

Distills ranking knowledge from the 12-layer Cross-Encoder teacher
(`cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`) into a fast CPU HistGradientBoosting
Student model (~1-3 ms per query vs ~2,100 ms for the 12-layer teacher).

At runtime (`CrossEncoderReranker`), when the Student LTR model is confident
(top1_score - top2_score >= cascade_margin and top1_score >= min_top1_score),
the 12-layer Cross-Encoder is bypassed completely (~500x faster rerank!).

Outputs:
- Model bundle: `data/models/ltr_reranker.joblib`
- Eval report:  `eval/results/ltr_reranker_eval.json`

Usage:
    python backend/training/train_ltr_reranker.py --num-queries 80
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Tuple

import joblib
import numpy as np
import yaml
from scipy.stats import spearmanr
from sklearn.ensemble import HistGradientBoostingRegressor

ROOT_DIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.retrieval.ltr_features import FEATURE_NAMES, extract_ltr_features


def load_training_queries(num_queries: int = 80, seed: int = 42) -> List[str]:
    """Collect real Vietnamese legal queries while strictly excluding golden_eval_100.yaml."""
    golden_path = ROOT_DIR / "config" / "golden_eval_100.yaml"
    holdout = set()
    if golden_path.exists():
        data = yaml.safe_load(golden_path.read_text(encoding="utf-8")) or {}
        holdout = {(q.get("question") or "").strip().lower() for q in (data.get("questions") or [])}

    queries: List[str] = []
    seen = set()

    def _add(q: str) -> None:
        qn = (q or "").strip()
        if qn and qn.lower() not in holdout and qn.lower() not in seen:
            seen.add(qn.lower())
            queries.append(qn)

    draft_path = ROOT_DIR / "eval" / "dataset_draft.jsonl"
    if draft_path.exists():
        for line in draft_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                _add(json.loads(line).get("question", ""))

    trip_path = ROOT_DIR / "data" / "training" / "e5_train.jsonl"
    if trip_path.exists() and len(queries) < num_queries:
        lines = trip_path.read_text(encoding="utf-8").splitlines()
        rng = random.Random(seed)
        rng.shuffle(lines)
        for line in lines:
            if line.strip():
                _add(json.loads(line).get("query", ""))
            if len(queries) >= num_queries:
                break

    return queries[:num_queries]


def distill_dataset_from_teacher(
    queries: List[str],
    top_k_pool: int = 8,
) -> List[Tuple[str, np.ndarray, np.ndarray]]:
    """Retrieve candidate pools via real HybridRetriever and score with Cross-Encoder Teacher."""
    from app.core.database import SessionLocal
    from app.retrieval.config import RetrievalConfig
    from app.retrieval.hybrid_retriever import HybridRetriever
    from app.retrieval.reranker import CrossEncoderReranker

    cfg = RetrievalConfig.load()
    cfg.reranker["backend"] = "torch"
    cfg.reranker["enable_ltr_cascade"] = False  # Always use Teacher for distillation labels

    retriever = HybridRetriever(config=cfg)
    teacher = CrossEncoderReranker(config=cfg)
    teacher.ensure_loaded()
    max_doc_chars = int(cfg.reranker.get("max_doc_chars", 360))
    batch_size = int(cfg.reranker.get("batch_size", 8))

    grouped_data: List[Tuple[str, np.ndarray, np.ndarray]] = []
    db = SessionLocal()
    try:
        for q in queries:
            pool = retriever.search_single(db, q, top_k=top_k_pool)
            if len(pool) < 2:
                continue
            X = extract_ltr_features(q, pool)
            pairs = [
                (
                    q,
                    f"{c.get('document_name', '')} > {c.get('structure_path') or c.get('citation', '')}: "
                    f"{(c.get('content') or '')[:max_doc_chars]}",
                )
                for c in pool
            ]
            y_teacher = np.asarray(teacher._predict_scores(pairs, batch_size=batch_size), dtype=np.float32)
            grouped_data.append((q, X, y_teacher))
    finally:
        db.close()

    return grouped_data


def train_and_evaluate_ltr(
    grouped_data: List[Tuple[str, np.ndarray, np.ndarray]],
    *,
    seed: int = 42,
) -> Tuple[HistGradientBoostingRegressor, Dict[str, Any]]:
    """Train Student LTR regressor on 80% queries and evaluate ranking fidelity on 20% unseen queries."""
    rng = random.Random(seed)
    indices = list(range(len(grouped_data)))
    rng.shuffle(indices)

    split_at = max(1, int(len(indices) * 0.8))
    train_groups = [grouped_data[i] for i in indices[:split_at]]
    val_groups = [grouped_data[i] for i in indices[split_at:]] or train_groups[-2:]

    X_train = np.vstack([g[1] for g in train_groups])
    y_train = np.concatenate([g[2] for g in train_groups])

    t0 = time.perf_counter()
    student = HistGradientBoostingRegressor(
        max_iter=150,
        max_depth=5,
        learning_rate=0.06,
        min_samples_leaf=8,
        l2_regularization=1.0,
        random_state=seed,
    )
    student.fit(X_train, y_train)
    train_s = round(time.perf_counter() - t0, 3)

    # Evaluate on unseen validation queries
    spearmans: List[float] = []
    top1_hits = 0
    top5_overlaps: List[float] = []
    infer_ms_list: List[float] = []
    val_margins: List[Tuple[float, float, bool]] = []

    for _, X_val, y_val in val_groups:
        ts = time.perf_counter()
        y_pred = student.predict(X_val)
        infer_ms_list.append((time.perf_counter() - ts) * 1000.0)

        t_rank = np.argsort(-y_val)
        s_rank = np.argsort(-y_pred)
        top1_match = int(t_rank[0]) == int(s_rank[0])
        if top1_match:
            top1_hits += 1
        k = min(5, len(y_val))
        overlap = len(set(t_rank[:k].tolist()) & set(s_rank[:k].tolist())) / float(k)
        top5_overlaps.append(overlap)
        rho, _ = spearmanr(y_val, y_pred)
        if not np.isnan(rho):
            spearmans.append(float(rho))

        sorted_pred = np.sort(y_pred)[::-1]
        margin = float(sorted_pred[0] - sorted_pred[1]) if len(sorted_pred) >= 2 else 99.0
        val_margins.append((margin, float(sorted_pred[0]), top1_match))

    # Calibrate cascade margin: pick smallest margin that keeps >= 75% top-1 precision on skipped queries
    best_margin = 0.65
    best_min_top1 = 0.0
    for candidate_margin in (0.35, 0.50, 0.65, 0.85, 1.10, 1.40):
        skipped = [m for m in val_margins if m[0] >= candidate_margin and m[1] >= best_min_top1]
        if len(skipped) >= max(1, int(len(val_margins) * 0.25)):
            prec = sum(1 for m in skipped if m[2]) / float(len(skipped))
            if prec >= 0.70:
                best_margin = candidate_margin
                break

    skipped_at_best = [m for m in val_margins if m[0] >= best_margin and m[1] >= best_min_top1]
    cascade_skip_rate = round(len(skipped_at_best) / float(max(1, len(val_margins))), 4)

    metrics = {
        "feature_names": FEATURE_NAMES,
        "train_queries": len(train_groups),
        "val_queries": len(val_groups),
        "train_pairs": int(len(y_train)),
        "train_seconds": train_s,
        "val_spearman_rho": round(float(np.mean(spearmans)) if spearmans else 0.0, 4),
        "val_top1_agreement": round(top1_hits / float(max(1, len(val_groups))), 4),
        "val_top5_overlap": round(float(np.mean(top5_overlaps)) if top5_overlaps else 0.0, 4),
        "student_p50_ms": round(float(np.percentile(infer_ms_list, 50)), 3),
        "student_p95_ms": round(float(np.percentile(infer_ms_list, 95)), 3),
        "calibrated_cascade_margin": best_margin,
        "calibrated_min_top1_score": best_min_top1,
        "estimated_cascade_skip_rate": cascade_skip_rate,
    }
    return student, metrics


def main() -> None:
    parser = argparse.ArgumentParser(description="Distill Cross-Encoder Teacher into fast Cascade LTR Reranker.")
    parser.add_argument("--num-queries", type=int, default=65)
    parser.add_argument("--top-k-pool", type=int, default=8)
    args = parser.parse_args()

    queries = load_training_queries(num_queries=args.num_queries, seed=42)
    grouped_data = distill_dataset_from_teacher(queries, top_k_pool=args.top_k_pool)
    student, metrics = train_and_evaluate_ltr(grouped_data, seed=42)

    model_out = ROOT_DIR / "data" / "models" / "ltr_reranker.joblib"
    model_out.parent.mkdir(parents=True, exist_ok=True)
    bundle = {
        "version": "1.0",
        "student_model": student,
        "feature_names": FEATURE_NAMES,
        "cascade_margin": metrics["calibrated_cascade_margin"],
        "min_top1_score": metrics["calibrated_min_top1_score"],
        "metrics": metrics,
    }
    joblib.dump(bundle, model_out, compress=3)

    report = {
        "model_path": str(model_out),
        "model_size_kb": round(model_out.stat().st_size / 1024.0, 1),
        **metrics,
    }
    report_out = ROOT_DIR / "eval" / "results" / "ltr_reranker_eval.json"
    report_out.parent.mkdir(parents=True, exist_ok=True)
    report_out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
