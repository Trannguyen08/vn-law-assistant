# Architecture Memory

## Repository Layout

```text
vn-law-assistant/
├── .agents/                  # Agent memory, rules, skills, workflows
├── .github/workflows/
│   └── ci.yml                # GitHub Actions CI (backend pytest + frontend build)
├── backend/
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── app/
│   │   ├── api/              # FastAPI routers: catalog, chat, dashboard, documents, exports, jobs
│   │   ├── core/             # config, database (SQLite), auth (X-Admin-Token), logging
│   │   ├── crawlers/         # BaseSource plugin interface + sources/ (vbpl.py, chinhphu.py)
│   │   ├── exporters/        # JSON, CSV, Excel, Word, PDF exporter (Vietnamese fonts)
│   │   ├── models/           # SQLAlchemy ORM models & Pydantic schemas
│   │   ├── pipeline/         # clean, parse, label, quality, index (BM25 + optional dense)
│   │   ├── services/         # seed_service, pipeline_service, job_runner, rag_service, official_pdf_service, demo_data
│   │   └── main.py           # FastAPI app composition & lifespan
│   └── tests/                # Unit, exporter, API/RAG workflow, and live-crawl tests
├── config/
│   └── seed_laws.yaml        # ~100 seeded Vietnamese laws
├── data/                     # Runtime local data (gitignored): app.db, raw/, processed/, exports/, index/
├── frontend/
│   ├── Dockerfile
│   ├── nginx.conf
│   └── src/
│       ├── api/client.ts     # REST API client
│       ├── components/       # AdminLayout, LegalDocumentViewerModal
│       ├── pages/            # ChatPage + 7 Admin pages
│       └── App.tsx           # React Router routes
├── docker-compose.yml
├── Makefile
├── run.sh
├── .env.example
├── README.md
└── PLAN.md
```

## Runtime Topology

- **Backend (FastAPI on port 8000):** Serves `/api/*` endpoints, initializes SQLite (`data/app.db`) and seed catalog on startup via `lifespan`, and runs `JobManager` (`APScheduler` + worker threads) in-process.
- **Frontend (Vite dev on port 5173 / Nginx in Docker):** Single-page React app serving Chatbox at `/` and Admin portal at `/admin/*`.
- **Storage:** SQLite (`data/app.db`) for structured entities (`Document`, `LegalNode`, `Chunk`, `CrawlJob`, `Label`, `CatalogItem`, `ExportHistory`), plus local filesystem directories under `data/` (`raw/`, `processed/`, `exports/`, `index/`).

## Dependency Boundaries

- `frontend/` communicates with `backend/` strictly over HTTP JSON/file-download APIs.
- `backend/app/pipeline/` (clean, parse, label, quality) stays decoupled from FastAPI HTTP routing.
- `backend/app/crawlers/` isolates site-specific scraping behind `BaseSource` and `registry.py`.
- `backend/app/api/` handles HTTP validation, auth (`X-Admin-Token` for admin mutations), and delegates business logic to `services/`.
