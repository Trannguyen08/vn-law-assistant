"""Fine-tune `intfloat/multilingual-e5-small` on Vietnamese legal triplets (NO LLM LoRA).

Uses MultipleNegativesRankingLoss (InfoNCE contrastive loss with in-batch negatives
+ same-document hard negatives) and evaluates Recall@5, MRR@10, and NDCG@10 before
and after training on a held-out document-grouped validation corpus.

Supports:
- Full GPU training (e.g., Google Colab T4): `--epochs 3 --batch-size 32`
- Fast CPU verification smoke-test: `--smoke-test`

Usage:
    python backend/training/train_embedding_e5.py --smoke-test
    python backend/training/train_embedding_e5.py --epochs 3 --batch-size 32 --lr 2e-5
"""

from __future__ import annotations

import argparse
import json
import math
import time
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

import numpy as np
import torch
import torch.nn.functional as F

ROOT_DIR = Path(__file__).resolve().parents[2]


def load_jsonl(path: Path) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def evaluate_retrieval(
    model: Any,
    val_rows: Sequence[Dict[str, Any]],
    *,
    query_prefix: str = "query: ",
    passage_prefix: str = "passage: ",
    batch_size: int = 32,
) -> Dict[str, float]:
    """Compute Recall@1, Recall@5, MRR@10, and NDCG@10 on validation queries against val corpus."""
    if not val_rows:
        return {"recall@1": 0.0, "recall@5": 0.0, "mrr@10": 0.0, "ndcg@10": 0.0, "num_queries": 0, "corpus_size": 0}

    # Build deduplicated passage corpus from all positives and hard negatives in val
    corpus_texts: List[str] = []
    passage_to_idx: Dict[str, int] = {}
    for row in val_rows:
        for key in ("positive", "hard_negative"):
            p = row.get(key, "")
            if p and p not in passage_to_idx:
                passage_to_idx[p] = len(corpus_texts)
                corpus_texts.append(p)

    queries = [f"{query_prefix}{r['query']}" for r in val_rows]
    prefixed_corpus = [f"{passage_prefix}{p}" for p in corpus_texts]
    target_indices = [passage_to_idx[r["positive"]] for r in val_rows]

    q_emb = model.encode(queries, batch_size=batch_size, normalize_embeddings=True, show_progress_bar=False)
    c_emb = model.encode(prefixed_corpus, batch_size=batch_size, normalize_embeddings=True, show_progress_bar=False)

    sim_matrix = np.matmul(np.asarray(q_emb, dtype=np.float32), np.asarray(c_emb, dtype=np.float32).T)

    r1 = 0
    r5 = 0
    mrr10 = 0.0
    ndcg10 = 0.0
    n = len(val_rows)

    for i, target_idx in enumerate(target_indices):
        ranked = np.argsort(-sim_matrix[i])[:10]
        pos_hits = np.where(ranked == target_idx)[0]
        if len(pos_hits) > 0:
            rank = int(pos_hits[0]) + 1
            if rank == 1:
                r1 += 1
            if rank <= 5:
                r5 += 1
            mrr10 += 1.0 / rank
            ndcg10 += 1.0 / math.log2(rank + 1)

    return {
        "recall@1": round(r1 / n, 4),
        "recall@5": round(r5 / n, 4),
        "mrr@10": round(mrr10 / n, 4),
        "ndcg@10": round(ndcg10 / n, 4),
        "num_queries": n,
        "corpus_size": len(corpus_texts),
    }


def _encode_batch_grad(model: Any, texts: List[str], device: torch.device) -> torch.Tensor:
    """Tokenize and run SentenceTransformer forward pass with gradients enabled."""
    if hasattr(model, "preprocess"):
        features = model.preprocess(texts)
    else:
        features = model.tokenize(texts)
    features = {k: (v.to(device) if isinstance(v, torch.Tensor) else v) for k, v in features.items()}
    out = model(features)
    return F.normalize(out["sentence_embedding"], p=2, dim=1)


def train_mnrl(
    model: Any,
    train_rows: Sequence[Dict[str, Any]],
    *,
    epochs: int = 2,
    batch_size: int = 16,
    lr: float = 2e-5,
    scale: float = 20.0,
    max_steps: int = 0,
    query_prefix: str = "query: ",
    passage_prefix: str = "passage: ",
) -> List[float]:
    """Train bi-encoder with MultipleNegativesRankingLoss using in-batch + hard negatives."""
    device = next(model.parameters()).device
    optimizer = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=0.01)
    model.train()

    step_losses: List[float] = []
    global_step = 0

    for epoch in range(epochs):
        perm = torch.randperm(len(train_rows)).tolist()
        for start in range(0, len(perm), batch_size):
            batch_idx = perm[start : start + batch_size]
            if len(batch_idx) < 2:
                continue
            batch = [train_rows[i] for i in batch_idx]

            q_texts = [f"{query_prefix}{r['query']}" for r in batch]
            p_texts = [f"{passage_prefix}{r['positive']}" for r in batch]
            n_texts = [f"{passage_prefix}{r['hard_negative']}" for r in batch]

            optimizer.zero_grad()
            q_emb = _encode_batch_grad(model, q_texts, device)
            p_emb = _encode_batch_grad(model, p_texts, device)
            n_emb = _encode_batch_grad(model, n_texts, device)

            # Candidate pool: [all positives in batch; all hard negatives in batch]
            candidates = torch.cat([p_emb, n_emb], dim=0)
            logits = torch.matmul(q_emb, candidates.T) * scale
            labels = torch.arange(len(batch), device=device)

            loss = F.cross_entropy(logits, labels)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()

            step_losses.append(round(float(loss.item()), 4))
            global_step += 1
            if max_steps > 0 and global_step >= max_steps:
                model.eval()
                return step_losses

    model.eval()
    return step_losses


def main() -> None:
    parser = argparse.ArgumentParser(description="Fine-tune E5-small embedding model for Vietnamese Law.")
    parser.add_argument("--base-model", type=str, default="intfloat/multilingual-e5-small")
    parser.add_argument("--train-file", type=Path, default=ROOT_DIR / "data" / "training" / "e5_train.jsonl")
    parser.add_argument("--val-file", type=Path, default=ROOT_DIR / "data" / "training" / "e5_val.jsonl")
    parser.add_argument("--output-dir", type=Path, default=ROOT_DIR / "data" / "models" / "e5-small-vn-legal")
    parser.add_argument("--report-file", type=Path, default=ROOT_DIR / "eval" / "results" / "embedding_finetune_eval.json")
    parser.add_argument("--epochs", type=int, default=2)
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--lr", type=float, default=2e-5)
    parser.add_argument("--smoke-test", action="store_true", help="Run a fast CPU smoke-test (4 steps on small subset)")
    args = parser.parse_args()

    from sentence_transformers import SentenceTransformer

    train_rows = load_jsonl(args.train_file)
    val_rows = load_jsonl(args.val_file)

    max_steps = 0
    if args.smoke_test:
        train_rows = train_rows[:32]
        val_rows = val_rows[:40]
        args.epochs = 1
        args.batch_size = 8
        max_steps = 3

    device = "cuda" if torch.cuda.is_available() else "cpu"
    t0 = time.perf_counter()
    try:
        model = SentenceTransformer(args.base_model, device=device, local_files_only=True)
    except Exception:
        model = SentenceTransformer(args.base_model, device=device)

    before_metrics = evaluate_retrieval(model, val_rows, batch_size=max(8, args.batch_size))
    losses = train_mnrl(
        model,
        train_rows,
        epochs=args.epochs,
        batch_size=args.batch_size,
        lr=args.lr,
        max_steps=max_steps,
    )
    after_metrics = evaluate_retrieval(model, val_rows, batch_size=max(8, args.batch_size))

    args.output_dir.mkdir(parents=True, exist_ok=True)
    model.save(str(args.output_dir))
    elapsed_s = round(time.perf_counter() - t0, 2)

    report = {
        "base_model": args.base_model,
        "output_dir": str(args.output_dir),
        "device": device,
        "smoke_test": args.smoke_test,
        "train_samples": len(train_rows),
        "val_samples": len(val_rows),
        "epochs": args.epochs,
        "batch_size": args.batch_size,
        "learning_rate": args.lr,
        "steps_completed": len(losses),
        "initial_loss": losses[0] if losses else None,
        "final_loss": losses[-1] if losses else None,
        "before_metrics": before_metrics,
        "after_metrics": after_metrics,
        "delta": {
            "recall@1": round(after_metrics["recall@1"] - before_metrics["recall@1"], 4),
            "recall@5": round(after_metrics["recall@5"] - before_metrics["recall@5"], 4),
            "mrr@10": round(after_metrics["mrr@10"] - before_metrics["mrr@10"], 4),
            "ndcg@10": round(after_metrics["ndcg@10"] - before_metrics["ndcg@10"], 4),
        },
        "elapsed_seconds": elapsed_s,
    }
    args.report_file.parent.mkdir(parents=True, exist_ok=True)
    args.report_file.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
