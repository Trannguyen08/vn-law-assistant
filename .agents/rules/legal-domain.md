# Vietnamese Legal Domain & Crawling Rules

## Ethical & Resilient Crawling

- Crawl only public Vietnamese legal documents from official sources (`vbpl.vn`, `congbao.chinhphu.vn`, `vanban.chinhphu.vn`, `quochoi.vn`). Respect `robots.txt` and site terms.
- Identify the crawler with a clear `User-Agent`, enforce configurable rate limits (default 1 req/s), timeouts, and exponential-backoff retries.
- Cache raw HTML under `data/raw/` so parsing/cleaning can re-run without re-fetching.
- Keep crawling idempotent using content hashes to detect document updates without creating duplicates.
- Implement new sources via `BaseSource` (`search`, `list_documents`, `fetch_document`, `parse`) and register them in `backend/app/crawlers/registry.py`.

## Cleaning, Parsing & Labeling

- Normalize all Vietnamese text to Unicode NFC; strip scripts, ads, navigation chrome, and zero-width characters.
- Parse Vietnamese legal hierarchy accurately: `Phần → Chương → Mục → Điều → Khoản → Điểm`.
- Always compute quality metrics/warnings (missing/non-contiguous articles, empty sections) and preserve source metadata.
- Label at document and article levels with `source` (`rule`, `llm`, `manual`) and `confidence`. LLM batch labeling must remain opt-in, cached, and cost-bounded.

## RAG & Citations (Anti-Hallucination)

- Chunk by legal structure (`Điều`, splitting long articles by `Khoản`) with full citation metadata.
- Every RAG answer **must** cite law name, document number (`so_hieu`), `Điều`/`Khoản`, and source URL.
- If no supporting legal text is retrieved, explicitly state that no legal basis was found — **never fabricate articles or legal rules**.
- Display the reference-only legal disclaimer in the chat UI.
