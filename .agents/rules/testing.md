# Testing Rules

- Backend test suite lives under `backend/tests/` and runs via `pytest`:
  - `test_parser_cleaner_label.py` — Unicode cleaning, Vietnamese legal hierarchy parsing (≥ 5 sample laws), scope filtering, quality report, rule-based labeling.
  - `test_exporters.py` — JSON, CSV, XLSX, DOCX, PDF exports (including Vietnamese text & article range filtering).
  - `test_api_and_rag.py` — End-to-end backend API & RAG workflow with citations.
  - `test_e2e_live_crawl.py` — Optional live network crawl test (excluded from default offline CI with `-k "not live_crawl"`).
- Run offline backend tests: `PYTHONPATH=backend pytest backend/tests -k "not live_crawl" -v`.
- Run frontend checks: `cd frontend && npx tsc --noEmit && npm run build`.
- Add or update focused tests whenever fixing a bug or changing parser, exporter, API, or RAG behavior.
