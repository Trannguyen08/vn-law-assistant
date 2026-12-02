# Database Rules (SQLite / SQLAlchemy)

- Primary persistence is SQLite (`data/app.db`) managed via SQLAlchemy in `backend/app/core/database.py` and `backend/app/models/db_models.py`.
- Core entities: `CatalogItem`, `Document`, `LegalNode` (tree via `parent_id`), `Chunk`, `Label`, `CrawlJob`, `ExportHistory`.
- Keep document ingestion idempotent: use `url` / `so_hieu` / content `hash` to update or skip existing records instead of duplicating rows.
- Always close database sessions properly (`try/finally` or FastAPI `Depends(get_db)`), especially inside background worker threads.
- Never commit `data/app.db`, `data/app.db-shm`, or `data/app.db-wal` to Git.
