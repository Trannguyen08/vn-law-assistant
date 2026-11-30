# Architecture Decision Log

Record durable project decisions in reverse chronological order.

## 2026-11-30 — GitHub Actions CI-First Workflow (CD Deferred)

- **Status:** Accepted and implemented.
- **Context:** The repository needs automated quality checks on `main`, `dev`, and `feature/**` branches before deployment infrastructure is chosen.
- **Decision:** Add `.github/workflows/ci.yml` running backend `pytest` (excluding live network crawl tests) on Python 3.11 and frontend `tsc --noEmit` + `vite build` on Node 22. Defer CD/deployment workflows until deployment targets are finalized.
- **Consequences:** Every push and pull request is automatically verified without requiring cloud credentials or deployment runners.

## 2026-11-30 — Pragmatic Single-Process Stack (SQLite + In-Process JobManager)

- **Status:** Accepted and implemented.
- **Context:** This is a graduation project demo prioritizing ease of local setup, demo reliability, and maintainability over distributed infrastructure.
- **Decision:** Use SQLite (`data/app.db`) with SQLAlchemy and an in-process `JobManager` (`APScheduler` + background threads) instead of PostgreSQL, Redis, Celery, or Kubernetes.
- **Consequences:** Anyone can run the full stack locally with Python + Node or `docker-compose up` with zero external broker setup.

## 2026-11-30 — Citation-Grounded RAG with Extractive Fallback

- **Status:** Accepted and implemented.
- **Context:** Legal Q&A cannot hallucinate articles or rely exclusively on paid API keys during offline demos.
- **Decision:** Chunk legal texts by Vietnamese structure (`Điều`/`Khoản`), retrieve via BM25 (+ optional dense embeddings), and synthesize answers via Claude API when `ANTHROPIC_API_KEY` is configured, falling back to extractive cited passages otherwise. Always cite law name, number, Điều/Khoản, and source URL, and explicitly state when no legal basis is found.
- **Consequences:** Reliable offline/keyless demos with verifiable legal citations.
