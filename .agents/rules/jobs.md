# Background Jobs Rules

- Run crawl/pipeline jobs in-process via `JobManager` (`backend/app/services/job_runner.py`, thread pool + `APScheduler`) — do not introduce Redis or Celery.
- Every job must persist status (`pending`, `running`, `done`, `failed`, `cancelled`), progress percentage, ok/error counts, and structured logs in `CrawlJob`.
- Isolate errors per document: one failed URL or parse error must be logged and skipped without crashing the entire job.
- Support job cancellation and retrying failed items from the Admin UI.
- Support crawl scopes accurately: full document, first N articles, article range (e.g. Điều 10–30), selected chapters/articles, or metadata-only.
