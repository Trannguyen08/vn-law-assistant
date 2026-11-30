# PLAN.md — Hệ thống Thu thập, Xử lý và Truy vấn Văn bản Pháp luật Việt Nam

## 1. Tổng quan Kiến trúc

Hệ thống được thiết kế theo mô hình monolithic đơn giản, dễ cài đặt và demo cục bộ hoặc bằng Docker Compose:

```
┌────────────────────────────────────────────────────────────────────┐
│                    Frontend (React + Vite + TS + Tailwind)         │
│  [Chat Box RAG]  |  [Admin UI: Dashboard, Catalog, Job, Data, Set] │
└───────────────────────────────┬────────────────────────────────────┘
                                │ REST API + SSE (log realtime)
┌───────────────────────────────▼────────────────────────────────────┐
│                    Backend (FastAPI + Python 3.11)                 │
│  ┌─────────────┐ ┌──────────────┐ ┌──────────────┐ ┌────────────┐ │
│  │ Job Manager │ │ Crawler Hub  │ │   Pipeline   │ │ RAG Engine │ │
│  │ ThreadPool  │ │ BaseSource   │ │ Clean→Parse  │ │ BM25+Vec   │ │
│  │ +APScheduler│ │ - vbpl.vn    │ │ →Quality     │ │ +Claude/   │ │
│  │             │ │ - chinhphu   │ │ →Rule/LLM    │ │ Extractive │ │
│  └──────┬──────┘ └──────┬───────┘ └──────┬───────┘ └─────┬──────┘ │
│         └───────────────┴────────────────┴───────────────┘        │
│                         │                                         │
│  ┌──────────────────────▼──────────────────────────────────────┐  │
│  │  SQLite (data/app.db) + Local Storage (data/raw, processed, │  │
│  │  exports, index) + Exporters (JSON/CSV/XLSX/DOCX/PDF)       │  │
│  └─────────────────────────────────────────────────────────────┘  │
└────────────────────────────────────────────────────────────────────┘
```

### Luồng xử lý dữ liệu (Data Pipeline)
1. **Seed & Resolve**: Đọc `config/seed_laws.yaml` (~100 bộ luật/luật) → đưa vào bảng `catalog_items` → adapter nguồn (`vbpl`, `chinhphu`) tự động tìm kiếm và resolve sang URL thực (nếu không tìm thấy đánh dấu `not_found`).
2. **Crawl**: Tuân thủ `robots.txt`, rate-limit (mặc định 1 req/s), retry với exponential backoff, lưu HTML thô vào `data/raw/`, tính SHA-256 hash để đảm bảo idempotent.
3. **Clean & Parse**: Loại bỏ thẻ thừa/script/quảng cáo, chuẩn hóa Unicode NFC, sửa lỗi ngắt dòng số Điều. Tách cây cấu trúc `Phần → Chương → Mục → Điều → Khoản → Điểm` bằng regex tiếng Việt.
4. **Quality Check**: Kiểm tra liên tục số Điều, nội dung rỗng, độ dài bất thường → sinh `quality_report` (điểm 0–100 + danh sách cảnh báo).
5. **Label**: Gán nhãn 2 tầng — Rule-based/từ điển (lĩnh vực, loại điều khoản, từ khóa, thực thể mức phạt/thời hạn/cơ quan) + Tùy chọn Claude API batch có cache. Hỗ trợ sửa nhãn thủ công trên UI.
6. **Export & Index**: Xuất ra `data/processed/*.json` và `data/exports/` (JSON, CSV, XLSX, DOCX, PDF). Chunk theo Điều/Khoản → đánh chỉ mục Hybrid (BM25 + Dense Vector nếu bật).
7. **RAG Chat**: Truy vấn Hybrid → lấy top-K chunk liên quan kèm metadata trích dẫn → sinh câu trả lời streaming qua Claude API (hoặc extractive fallback nếu chưa có `ANTHROPIC_API_KEY`).

---

## 2. Cấu trúc Thư mục

```
c:\doan_demo\
├─ backend/
│  ├─ app/
│  │  ├─ api/                # FastAPI routers: catalog, jobs, documents, exports, chat, dashboard, settings
│  │  ├─ core/               # config, database, auth, logging
│  │  ├─ crawlers/
│  │  │  ├─ base.py          # BaseSource, RawDocument, SearchResult, RateLimiter, RobotsChecker
│  │  │  ├─ registry.py      # Source registry
│  │  │  └─ sources/
│  │  │     ├─ vbpl.py       # Adapter vbpl.vn
│  │  │     └─ chinhphu.py   # Adapter vanban.chinhphu.vn
│  │  ├─ pipeline/
│  │  │  ├─ clean.py         # HTML stripping, Unicode NFC, text normalization
│  │  │  ├─ parse.py         # Vietnamese legal structure regex parser + scope filter
│  │  │  ├─ quality.py       # Quality scoring & warnings
│  │  │  ├─ label.py         # Rule-based + optional Claude LLM labeler
│  │  │  └─ index.py         # Chunking, BM25 + optional Dense/FAISS index
│  │  ├─ exporters/          # json, csv, xlsx, docx, pdf (Unicode Vietnamese)
│  │  ├─ models/             # SQLAlchemy ORM models & Pydantic schemas
│  │  ├─ services/           # job_runner, crawler_service, rag_service, seed_service
│  │  └─ main.py
│  ├─ tests/                 # pytest unit & integration tests (parser, cleaner, exporter, api)
│  ├─ requirements.txt
│  └─ Dockerfile
├─ frontend/
│  ├─ src/
│  │  ├─ api/                # Axios/fetch client + types
│  │  ├─ components/         # Layout, Sidebar, TreeViewer, Badge, Modal
│  │  └─ pages/              # ChatPage, DashboardPage, CatalogPage, CreateJobPage, JobsPage, DataPage, SettingsPage
│  ├─ package.json
│  └─ Dockerfile
├─ config/
│  └─ seed_laws.yaml         # ~100 bộ luật/luật Việt Nam
├─ data/
│  ├─ raw/                   # HTML thô đã cache
│  ├─ processed/             # JSON cấu trúc chuẩn
│  ├─ exports/               # File xuất JSON/CSV/XLSX/DOCX/PDF
│  ├─ index/                 # Chỉ mục tìm kiếm (BM25 / FAISS)
│  └─ app.db                 # SQLite database
├─ docker-compose.yml
├─ Makefile
├─ .env.example
├─ PLAN.md
└─ README.md
```

---

## 3. Các Giả định Thiết kế (Assumptions)

1. **Thư mục gốc dự án**: Đặt trực tiếp tại `c:\doan_demo` (chứa `backend/`, `frontend/`, `config/`, `data/`).
2. **Xác thực Admin UI**: Dùng token đơn giản `ADMIN_TOKEN` trong `.env` (mặc định `admin123`), truyền qua header `X-Admin-Token` (hoặc query `?token=` cho download/SSE). Trang Chat công khai không cần đăng nhập.
3. **Font tiếng Việt cho PDF**: Sử dụng `reportlab` với font TrueType Unicode tự động dò trên hệ thống (`DejaVuSans.ttf`, `NotoSans-Regular.ttf`, hoặc `arial.ttf` / `tahoma.ttf` trên Windows; cài `fonts-dejavu-core` trong Docker) để đảm bảo không vỡ dấu tiếng Việt.
4. **Embedding & Vector Search**: Mặc định hỗ trợ BM25 (nhanh, nhẹ, không cần GPU/tải model nặng) kết hợp tùy chọn dense embedding (`intfloat/multilingual-e5-small` + FAISS) có thể bật/tắt trong Cài đặt hoặc `.env` (`ENABLE_DENSE_EMBEDDING=false` mặc định khi khởi động nhanh, bật `true` để dùng E5 + FAISS).
5. **Demo Offline & Độ bền crawl**: Khi crawl mạng thực tế (`vbpl.vn`, `vanban.chinhphu.vn`), hệ thống luôn tuân thủ `robots.txt` và rate limit. Đồng thời cung cấp sẵn dữ liệu mẫu (offline seed fixtures) và nút nạp dữ liệu mẫu để đảm bảo demo mượt mà ngay cả khi mạng bị chặn hoặc nguồn nhà nước bảo trì.
6. **Phạm vi lọc Điều/Khoản**: Mức chi tiết crawl (`full`, `first_n`, `range`, `chapters`, `metadata_only`) áp dụng ở bước parse & lưu/xuất, trong khi HTML thô vẫn được cache đầy đủ để có thể mở rộng phạm vi sau mà không cần tải lại.

---

## 4. Lộ trình Thực hiện (Milestones)

- **Milestone 1 — Khung dự án**: Tạo cấu trúc thư mục, cấu hình `.env.example`, SQLAlchemy models (Document, LegalNode, Chunk, Label, CatalogItem, CrawlJob, ExportHistory), FastAPI skeleton (`/health`), Frontend React+Vite+TS+Tailwind skeleton, `README.md` ban đầu.
- **Milestone 2 — Crawler vbpl.vn & Parser**: Xây dựng `BaseSource`, `RobotsChecker`, `RateLimiter`, `VbplSource` crawl thử 3–5 văn bản mẫu, cache raw HTML, xây dựng parser cấu trúc luật tiếng Việt và unit test với ≥5 văn bản mẫu.
- **Milestone 3 — Làm sạch, Chất lượng & Gán nhãn Rule-based**: Module `clean.py`, `quality.py` (điểm chất lượng + cảnh báo), `label.py` (rule-based cho lĩnh vực, loại điều khoản, từ khóa, thực thể), unit test.
- **Milestone 4 — Job System & Admin API**: `JobRunner` (ThreadPoolExecutor + APScheduler, hủy/chạy lại lỗi, log realtime qua SSE), API đầy đủ cho Catalog, Jobs, Documents, Nodes, Labels, Settings.
- **Milestone 5 — Admin UI**: Giao diện tiếng Việt hiện đại với Sidebar: Catalog (chọn nhiều, thêm mới), Tạo Job (wizard đủ tùy chọn phạm vi/pipeline/export/lịch), Giám sát Job (progress + SSE log), Dữ liệu & Kết quả (cây Chương/Điều, so sánh gốc/sạch, sửa nhãn, xem quality report).
- **Milestone 6 — Exporters (5 định dạng)**: JSON, CSV, Excel (`.xlsx`), Word (`.docx`), PDF (`.pdf` tiếng Việt chuẩn), hỗ trợ xuất từng văn bản hoặc gộp nhiều văn bản, lưu `data/exports/`, lịch sử export + unit test.
- **Milestone 7 — Mở rộng ~100 văn bản & Nguồn thứ 2 + LLM Label**: Hoàn thiện `config/seed_laws.yaml` (~100 luật), thêm adapter `vanban.chinhphu.vn`, chức năng resolve hàng loạt + xử lý lỗi độc lập, tích hợp tùy chọn Claude API batch labeling có cache.
- **Milestone 8 — RAG Index & Chat Box**: Chunking theo Điều/Khoản, Hybrid Index (BM25 + tùy chọn Dense/FAISS), Chat API streaming (Claude API + extractive fallback), trích dẫn bắt buộc, giao diện Chat người dùng kèm bộ lọc và câu hỏi gợi ý.
- **Milestone 9 — Hoàn thiện & Đóng gói**: Trang Dashboard (biểu đồ thống kê), trang Cài đặt, `docker-compose.yml`, `Makefile`, `run.sh`, dữ liệu mẫu demo offline, kiểm thử toàn diện (`pytest`, build frontend) và hoàn thiện `README.md` (kèm kịch bản demo 5 phút).
