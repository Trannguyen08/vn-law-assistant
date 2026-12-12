"""Shared feature extraction for Cascade Learning-to-Rank (LTR) Reranker.

Used identically in both training (`backend/training/train_ltr_reranker.py`) and
production inference (`backend/app/retrieval/reranker.py`) to guarantee zero
training-serving skew.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Set

import numpy as np

RE_QUERY_DIEU = re.compile(r"\bđiều\s+(\d+[a-z]?)\b", re.IGNORECASE)
RE_QUERY_SO_HIEU = re.compile(r"\b(\d{1,4}/\d{4}(?:/[A-ZĐ0-9-]+)?)\b", re.IGNORECASE)
RE_TOKEN = re.compile(r"[0-9a-zà-ỹđ]+", re.IGNORECASE)

FEATURE_NAMES: List[str] = [
    "vector_score",
    "bm25_score",
    "rrf_score",
    "rank_inv",
    "vector_gap_from_top",
    "rrf_gap_from_top",
    "exact_dieu_match",
    "exact_so_hieu_match",
    "title_jaccard",
    "content_coverage",
    "is_effective",
    "content_len_norm",
]


def _tokenize(text: str) -> Set[str]:
    return {t for t in RE_TOKEN.findall((text or "").lower()) if len(t) >= 2}


def extract_ltr_features(query: str, candidates: List[Dict[str, Any]]) -> np.ndarray:
    """Extract a (N, 12) float32 feature matrix for N candidate chunks in < 1ms."""
    if not candidates:
        return np.zeros((0, len(FEATURE_NAMES)), dtype=np.float32)

    q_low = (query or "").lower()
    q_tokens = _tokenize(q_low)
    q_dieus = {m.group(1).lower().lstrip("0") or "0" for m in RE_QUERY_DIEU.finditer(q_low)}
    q_so_hieus = {m.group(1).lower() for m in RE_QUERY_SO_HIEU.finditer(q_low)}

    vec_scores = [float(c.get("vector_score") or 0.0) for c in candidates]
    bm25_scores = [float(c.get("bm25_score") or 0.0) for c in candidates]
    rrf_scores = [float(c.get("rrf_score") or c.get("score") or 0.0) for c in candidates]

    max_vec = max(vec_scores) if vec_scores else 0.0
    max_bm25 = max(bm25_scores) if bm25_scores else 1.0
    if max_bm25 <= 0.0:
        max_bm25 = 1.0
    max_rrf = max(rrf_scores) if rrf_scores else 0.0

    rows: List[List[float]] = []
    for idx, c in enumerate(candidates):
        v = vec_scores[idx]
        b = bm25_scores[idx] / max_bm25
        r = rrf_scores[idx]
        rank_inv = 1.0 / float(idx + 1)
        v_gap = v - max_vec
        r_gap = r - max_rrf

        cand_dieu = str(c.get("dieu") or c.get("dieu_so") or "").strip().lower().lstrip("0") or ""
        exact_dieu = 1.0 if (q_dieus and cand_dieu in q_dieus) else 0.0

        cand_sh = str(c.get("so_hieu") or "").strip().lower()
        exact_sh = 1.0 if (q_so_hieus and cand_sh and any(sh in cand_sh for sh in q_so_hieus)) else 0.0

        title_str = f"{c.get('document_name', '')} {c.get('structure_path') or c.get('citation', '')}"
        title_tokens = _tokenize(title_str)
        union_len = len(q_tokens | title_tokens) or 1
        title_jaccard = len(q_tokens & title_tokens) / float(union_len)

        content_str = str(c.get("content") or "")
        content_tokens = _tokenize(content_str[:600])
        content_cov = (len(q_tokens & content_tokens) / float(len(q_tokens))) if q_tokens else 0.0

        status = str(c.get("tinh_trang_hieu_luc") or "").lower()
        if "còn hiệu lực" in status:
            is_eff = 1.0
        elif "hết hiệu lực" in status:
            is_eff = 0.0
        else:
            is_eff = 0.5

        len_norm = min(len(content_str), 1500) / 1500.0

        rows.append(
            [
                v,
                b,
                r,
                rank_inv,
                v_gap,
                r_gap,
                exact_dieu,
                exact_sh,
                title_jaccard,
                content_cov,
                is_eff,
                len_norm,
            ]
        )

    return np.asarray(rows, dtype=np.float32)
