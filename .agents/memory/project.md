# Project Memory

## Identity

- **Name:** `vn-law-assistant` (LegalVN)
- **Type:** Graduation project — Vietnamese legal document crawling, processing, labeling, export, and RAG Q&A system.
- **Status:** Core features implemented end-to-end (crawler, parser/cleaner/labeler, SQLite storage, 5-format exporter, Admin UI, RAG Chatbox, unit/API test suite, and GitHub Actions CI).

## Confirmed Stack

- **Backend:** Python 3.11+, FastAPI, Uvicorn, SQLAlchemy + SQLite (`data/app.db`), Pydantic.
- **Crawler:** `httpx` + `BeautifulSoup4`/`lxml` (plugin adapter pattern for `vbpl.vn` and `chinhphu.vn`).
- **Background Jobs:** In-process `JobManager` (thread pool + `APScheduler`) — intentionally no Redis/Celery.
- **Export:** `openpyxl`/`pandas` (XLSX, CSV), `python-docx` (DOCX), `reportlab` (PDF with Vietnamese font support), JSON.
- **Retrieval / Chat (RAG):** Law-structure chunking (Điều/Khoản), BM25 + optional dense embedding (`intfloat/multilingual-e5-small`), optional Claude API (`ANTHROPIC_API_KEY`) with extractive fallback.
- **Frontend:** React + Vite + TypeScript + TailwindCSS (Vietnamese UI).
- **Packaging & CI:** Docker Compose (`backend` + `frontend`), `Makefile`, `run.sh`, GitHub Actions CI (`.github/workflows/ci.yml`). CD/deployment is deferred until the deployment phase.

## Core Capabilities

1. **Seed Catalog & Crawling:** ~100 Vietnamese laws in `config/seed_laws.yaml`, automatic URL resolution, polite rate-limited crawling, raw HTML caching (`data/raw/`), official PDF support.
2. **Data Pipeline:** Unicode NFC cleaning, Vietnamese legal hierarchy regex parser (`Phần → Chương → Mục → Điều → Khoản → Điểm`), quality scoring/warnings, rule-based + optional Claude LLM labeling with manual UI editing.
3. **Admin UI (`/admin/*`):** Dashboard, Domains Progress, Catalog, Create Job (scope: all/selected/domain/year/article range), Job Monitoring (progress, logs, cancel/retry), Data Browser & 5-format Export, Settings.
4. **RAG Chatbox (`/`):** Domain/law filtering, mandatory citations (law name, number, Điều/Khoản, source link), refusal when no legal basis is found, legal disclaimer.

## Local Development

- Copy `.env.example` to `.env` (never commit `.env`).
- Backend: create `backend/.venv` (Python 3.11), `pip install -r backend/requirements.txt`, run `uvicorn app.main:app --reload` from `backend/`.
- Frontend: `cd frontend && npm ci && npm run dev`.
- Tests: `PYTHONPATH=backend pytest backend/tests -k "not live_crawl" -v` and `cd frontend && npx tsc --noEmit && npm run build`.
