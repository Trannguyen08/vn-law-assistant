"""Nạp cấu hình retrieval từ config/retrieval.yaml (không hard-code tham số)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Optional

import yaml

from app.core.config import ROOT_DIR, settings

DEFAULT_CONFIG_PATH = ROOT_DIR / "config" / "retrieval.yaml"


@dataclass
class RetrievalConfig:
    """Toàn bộ tham số cấu hình cho pipeline truy hồi ngữ nghĩa."""

    mode: str = "semantic"
    chunking: Dict[str, Any] = field(default_factory=dict)
    embedding: Dict[str, Any] = field(default_factory=dict)
    vector_store: Dict[str, Any] = field(default_factory=dict)
    hybrid: Dict[str, Any] = field(default_factory=dict)
    reranker: Dict[str, Any] = field(default_factory=dict)
    query_understanding: Dict[str, Any] = field(default_factory=dict)
    legal_rules: Dict[str, Any] = field(default_factory=dict)
    llm: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def load(cls, path: Optional[Path] = None) -> "RetrievalConfig":
        cfg_path = path or (settings.config_path / "retrieval.yaml")
        if not cfg_path.exists():
            cfg_path = DEFAULT_CONFIG_PATH
        raw: Dict[str, Any] = {}
        if cfg_path.exists():
            raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}

        return cls(
            mode=str(raw.get("mode", "semantic")),
            chunking=dict(raw.get("chunking") or {}),
            embedding=dict(raw.get("embedding") or {}),
            vector_store=dict(raw.get("vector_store") or {}),
            hybrid=dict(raw.get("hybrid") or {}),
            reranker=dict(raw.get("reranker") or {}),
            query_understanding=dict(raw.get("query_understanding") or {}),
            legal_rules=dict(raw.get("legal_rules") or {}),
            llm=dict(raw.get("llm") or {}),
        )

    def resolve_device(self, requested: str = "auto") -> str:
        if requested and requested != "auto":
            return requested
        try:
            import torch

            if torch.cuda.is_available():
                return "cuda"
        except Exception:
            pass
        return "cpu"

    @property
    def faiss_index_path(self) -> Path:
        fname = self.vector_store.get("index_filename", "faiss_chunks.index")
        return settings.index_dir / fname

    @property
    def faiss_meta_path(self) -> Path:
        fname = self.vector_store.get("meta_filename", "faiss_chunks_meta.json")
        return settings.index_dir / fname


def get_retrieval_config(path: Optional[Path] = None) -> RetrievalConfig:
    """Đọc cấu hình retrieval từ YAML."""
    return RetrievalConfig.load(path)
