"""Train supervised Vietnamese Legal Classifiers on real LegalVN DB data (CPU).

Trains two calibrated scikit-learn pipelines:
1. Clause Type Classifier (`loai_dieu_khoan`) at article (`dieu`) level.
2. Legal Domain Classifier (`linh_vuc`) at document/article level.

Uses GroupShuffleSplit by `document_id` (80/20) so test metrics reflect
generalization to UNSEEN legal documents without data leakage.

Outputs:
- Model bundle: `data/models/legal_clause_classifier.joblib`
- Eval report:  `eval/results/classifier_eval.json`

Usage:
    python backend/training/train_legal_classifier.py --max-articles 20000
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

import joblib
import numpy as np
from sklearn.calibration import CalibratedClassifierCV
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics import accuracy_score, classification_report, f1_score
from sklearn.model_selection import GroupShuffleSplit
from sklearn.pipeline import Pipeline
from sklearn.svm import LinearSVC

ROOT_DIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def build_classifier_pipeline(max_features: int = 35000) -> Pipeline:
    """Create a fast, calibrated TF-IDF (1-2 gram) + LinearSVC pipeline."""
    return Pipeline(
        [
            (
                "tfidf",
                TfidfVectorizer(
                    ngram_range=(1, 2),
                    sublinear_tf=True,
                    min_df=2,
                    max_features=max_features,
                    lowercase=True,
                ),
            ),
            (
                "clf",
                CalibratedClassifierCV(
                    LinearSVC(class_weight="balanced", random_state=42),
                    cv=3,
                    method="sigmoid",
                ),
            ),
        ]
    )


def train_and_evaluate_task(
    texts: Sequence[str],
    labels: Sequence[str],
    groups: Sequence[int],
    *,
    task_name: str,
    min_class_count: int = 15,
    max_features: int = 35000,
    test_size: float = 0.2,
    seed: int = 42,
) -> Tuple[Pipeline, Dict[str, Any]]:
    """Filter rare classes, split by document group, train, and compute full metrics."""
    counts = Counter(labels)
    valid_classes = {cls for cls, cnt in counts.items() if cnt >= min_class_count}

    filt_texts: List[str] = []
    filt_labels: List[str] = []
    filt_groups: List[int] = []
    for t, y, g in zip(texts, labels, groups):
        if y in valid_classes and t.strip():
            filt_texts.append(t)
            filt_labels.append(y)
            filt_groups.append(g)

    splitter = GroupShuffleSplit(n_splits=1, test_size=test_size, random_state=seed)
    train_idx, test_idx = next(splitter.split(filt_texts, filt_labels, filt_groups))

    X_train = [filt_texts[i] for i in train_idx]
    y_train = [filt_labels[i] for i in train_idx]
    X_test = [filt_texts[i] for i in test_idx]
    y_test = [filt_labels[i] for i in test_idx]

    train_docs = {filt_groups[i] for i in train_idx}
    test_docs = {filt_groups[i] for i in test_idx}

    t0 = time.perf_counter()
    pipe = build_classifier_pipeline(max_features=max_features)
    pipe.fit(X_train, y_train)
    train_seconds = round(time.perf_counter() - t0, 3)

    t1 = time.perf_counter()
    y_pred = pipe.predict(X_test)
    infer_total_ms = (time.perf_counter() - t1) * 1000.0
    avg_infer_ms = round(infer_total_ms / max(1, len(X_test)), 4)

    cls_report = classification_report(y_test, y_pred, output_dict=True, zero_division=0)
    per_class_f1 = {
        k: round(float(v["f1-score"]), 4)
        for k, v in cls_report.items()
        if isinstance(v, dict) and k not in ("macro avg", "weighted avg")
    }

    metrics = {
        "task": task_name,
        "total_samples": len(filt_texts),
        "train_samples": len(X_train),
        "test_samples": len(X_test),
        "train_unique_docs": len(train_docs),
        "test_unique_docs": len(test_docs),
        "doc_overlap_train_test": len(train_docs & test_docs),
        "num_classes": len(valid_classes),
        "accuracy": round(float(accuracy_score(y_test, y_pred)), 4),
        "macro_f1": round(float(f1_score(y_test, y_pred, average="macro", zero_division=0)), 4),
        "weighted_f1": round(float(f1_score(y_test, y_pred, average="weighted", zero_division=0)), 4),
        "train_seconds": train_seconds,
        "avg_inference_ms_per_sample": avg_infer_ms,
        "per_class_f1": per_class_f1,
    }
    return pipe, metrics


def load_clause_and_domain_data(
    max_articles: int = 20000,
) -> Tuple[
    Tuple[List[str], List[str], List[int]],
    Tuple[List[str], List[str], List[int]],
]:
    """Load real labeled articles (`loai_dieu_khoan`) and domain samples (`linh_vuc`) from DB."""
    from app.core.database import SessionLocal
    from app.models.db_models import Document, Label, LegalNode

    clause_texts: List[str] = []
    clause_labels: List[str] = []
    clause_groups: List[int] = []

    domain_texts: List[str] = []
    domain_labels: List[str] = []
    domain_groups: List[int] = []

    db = SessionLocal()
    try:
        # 1. Clause type classification data (LegalNode + Label where category='loai_dieu_khoan')
        rows = (
            db.query(
                LegalNode.id,
                LegalNode.document_id,
                LegalNode.tieu_de,
                LegalNode.noi_dung,
                Label.value,
            )
            .join(Label, Label.node_id == LegalNode.id)
            .filter(
                LegalNode.level == "dieu",
                Label.category == "loai_dieu_khoan",
            )
            .limit(max_articles)
            .all()
        )
        seen_nodes = set()
        for nid, doc_id, tieu_de, noi_dung, val in rows:
            if nid in seen_nodes:
                continue
            seen_nodes.add(nid)
            text = f"{tieu_de or ''} {(noi_dung or '')[:1200]}".strip()
            if len(text) >= 25 and val:
                clause_texts.append(text)
                clause_labels.append(str(val).strip())
                clause_groups.append(int(doc_id))

        # 2. Domain classification data (Document + concatenated opening articles)
        docs = (
            db.query(Document.id, Document.ten, Document.linh_vuc)
            .filter(Document.linh_vuc.isnot(None), Document.ten.isnot(None))
            .all()
        )
        doc_info = {d.id: (d.ten, d.linh_vuc.strip()) for d in docs if d.linh_vuc and d.linh_vuc.strip()}
        if doc_info:
            nodes = (
                db.query(LegalNode.document_id, LegalNode.tieu_de, LegalNode.noi_dung)
                .filter(LegalNode.document_id.in_(list(doc_info.keys())), LegalNode.level == "dieu")
                .limit(max_articles)
                .all()
            )
            for doc_id, tieu_de, noi_dung in nodes:
                doc_name, domain = doc_info[doc_id]
                text = f"{doc_name} {tieu_de or ''} {(noi_dung or '')[:800]}".strip()
                if len(text) >= 25:
                    domain_texts.append(text)
                    domain_labels.append(domain)
                    domain_groups.append(int(doc_id))
    finally:
        db.close()

    return (clause_texts, clause_labels, clause_groups), (domain_texts, domain_labels, domain_groups)


def main() -> None:
    parser = argparse.ArgumentParser(description="Train supervised Vietnamese Legal Classifiers on CPU.")
    parser.add_argument("--max-articles", type=int, default=20000)
    parser.add_argument("--model-out", type=Path, default=ROOT_DIR / "data" / "models" / "legal_clause_classifier.joblib")
    parser.add_argument("--report-out", type=Path, default=ROOT_DIR / "eval" / "results" / "classifier_eval.json")
    args = parser.parse_args()

    (c_texts, c_labels, c_groups), (d_texts, d_labels, d_groups) = load_clause_and_domain_data(
        max_articles=args.max_articles
    )

    clause_pipe, clause_metrics = train_and_evaluate_task(
        c_texts,
        c_labels,
        c_groups,
        task_name="loai_dieu_khoan",
        max_features=35000,
    )
    domain_pipe, domain_metrics = train_and_evaluate_task(
        d_texts,
        d_labels,
        d_groups,
        task_name="linh_vuc",
        max_features=30000,
    )

    bundle = {
        "version": "1.0",
        "clause_classifier": clause_pipe,
        "domain_classifier": domain_pipe,
        "metrics": {
            "loai_dieu_khoan": clause_metrics,
            "linh_vuc": domain_metrics,
        },
    }
    args.model_out.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(bundle, args.model_out, compress=3)

    report = {
        "model_path": str(args.model_out),
        "model_size_mb": round(args.model_out.stat().st_size / (1024 * 1024), 2),
        "clause_type_classifier": clause_metrics,
        "domain_classifier": domain_metrics,
    }
    args.report_out.parent.mkdir(parents=True, exist_ok=True)
    args.report_out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
