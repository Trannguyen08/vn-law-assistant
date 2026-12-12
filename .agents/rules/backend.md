# Backend Rules (Python / FastAPI)

- Target Python 3.11+ with type hints and concise docstrings on public functions/classes.
- Keep module responsibilities clear:
  - `app/api/` — HTTP routing, request/response validation, auth dependencies.
  - `app/services/` — orchestration (seed loading, pipeline execution, background jobs, RAG, PDF handling).
  - `app/pipeline/` — pure data processing (`clean`, `parse`, `label`, `quality`, `index`).
  - `app/crawlers/` — source adapters behind `BaseSource`.
  - `app/exporters/` — JSON, CSV, XLSX, DOCX, PDF generation with Vietnamese font support.
  - `app/models/` — SQLAlchemy ORM models and Pydantic schemas.
  - `app/core/` — configuration (`Settings`), SQLite session setup, admin auth, logging.
- Read all runtime configuration from environment variables via `app/core/config.py`; never hardcode secrets or paths.
- Keep the stack simple and runnable locally (no Redis, Celery, Kafka, or microservices).
