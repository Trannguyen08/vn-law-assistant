# LegalVN — Hệ thống AI Tra cứu, Phân tích & Quản trị Văn bản Pháp luật Việt Nam

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-18%20%2B%20TypeScript-61DAFB?logo=react&logoColor=black)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16%20%2F%20Neon-4169E1?logo=postgresql&logoColor=white)
![FAISS](https://img.shields.io/badge/Search-FAISS%20%2B%20BM25%20%2B%20LTR-FF6F00)
![Tests](https://img.shields.io/badge/Pytest-68%20Passed-2EA44F?logo=pytest&logoColor=white)
![Deploy](https://img.shields.io/badge/Live-Vercel%20Fullstack-000000?logo=vercel&logoColor=white)

**LegalVN** là hệ thống **Data Engineering + Legal RAG Fullstack** hoàn chỉnh cho dữ liệu pháp luật Việt Nam: tự động thu thập văn bản từ các cổng chính thống (`vbpl.vn`, `vanban.chinhphu.vn`, `congbao.chinhphu.vn`, `quochoi.vn`), phân tách cây cấu trúc `Phần → Chương → Mục → Điều → Khoản → Điểm`, gán nhãn tự động (Rule + ML), lập chỉ mục Hybrid Semantic Search với model embedding tự fine-tune `e5-small-vn-legal`, và cung cấp cổng tra cứu AI có trích dẫn chính xác từng Điều/Khoản cùng bộ công cụ pháp lý thực tế.

- **Live Demo (Vercel + Neon PostgreSQL):** https://vn-law-assistant.vercel.app
- **Tài liệu kiến trúc chi tiết:** [Kiến trúc AI/ML Training](docs/ai-training-architecture.md) · [Pipeline Retrieval](docs/retrieval-pipeline.md) · [Kế hoạch Deploy Vercel](docs/vercel-deployment-plan.md)

---

## 1. Số liệu nổi bật & Kết quả kiểm chứng

| Hạng mục | Kết quả chính |
|---|---|
| **Quy mô dữ liệu** | **1.866 văn bản** pháp luật chính thống; **200.207 vector chunks** (Local FAISS) / **45.686 chunks** cho **240 bộ luật cốt lõi** trên Neon PostgreSQL |
| **Fine-tuned Embedding (`e5-small-vn-legal`)** | Train với `MultipleNegativesRankingLoss` (0% trùng văn bản giữa train/val): `Recall@1`: **66.99% → 95.15%**, `Recall@5`: **91.82% → 99.72%**, `MRR@10`: **0.7754 → 0.9713** ([chi tiết](eval/results/embedding_finetune_eval.json)) |
| **End-to-End Retrieval (200k vectors)** | Kết hợp `e5-small-vn-legal` + Cascade LTR Reranker so với Base E5 + Cross-Encoder: `Recall@5` **40.0% → 75.0%** (`+35%`), tốc độ trung bình nhanh hơn **3.47x** (`2.928 ms → 843 ms`) ([chi tiết](eval/results/e5_live_comparison.json)) |
| **Phân loại & Điều phối nhẹ** | Legal Clause Classifier (**81.60% Accuracy**, 9 lớp điều khoản) · Local Query Router (**97.83% Accuracy**, 3 lớp ý định) |
| **Kiểm thử tự động (CI/CD)** | **68/68 Pytest pass** + Frontend TypeScript/Vite build xanh 100% qua GitHub Actions |

---

## 2. Kiến trúc & Workflow toàn bộ hệ thống

### A. Pipeline Data Engineering & Lập chỉ mục
```mermaid
flowchart TD
    S["Nguồn chính thống: vbpl.vn, chinhphu.vn, congbao, quochoi.vn"] --> C["Plugin Crawler (httpx + BeautifulSoup + Playwright fallback)"]
    C -->|"Rate limit, Retry, SHA-256"| R["Raw HTML/PDF Cache (data/raw/)"]
    R --> CL["Cleaner (Unicode NFC, bỏ menu/quảng cáo, sửa ngắt dòng)"]
    CL --> P["Vietnamese Regex Tree Parser (Phần → Chương → Mục → Điều → Khoản → Điểm)"]
    P --> Q["Quality Audit Report (quality_score & cảnh báo thiếu Điều)"]
    P --> L["Hybrid Labeling (Rule-based + ML Classifier 81.6% + Claude Batch + Sửa tay)"]
    P --> DB[("PostgreSQL / SQLite")]
    DB --> CH["Structural Chunking (Theo Điều / Khoản)"]
    CH -->|"Offline / Local"| V["Fine-tuned e5-small-vn-legal + FAISS + BM25 Index"]
    CH -->|"Serverless Cloud"| SQL["Neon PostgreSQL Ranked SQL + Legal Synonyms"]
```

### B. Luồng xử lý Truy vấn RAG & Trích dẫn
```mermaid
flowchart TD
    U["Người dùng nhập câu hỏi / Follow-up"] --> G["PII Redaction & Prompt-Injection Guard"]
    G --> RT["Local Query Router (97.83% Accuracy)"]
    RT -->|"Ngoài phạm vi"| OOS["Từ chối trung thực, không bịa"]
    RT -->|"Câu hỏi nối tiếp"| RW["Anaphora Rewrite (< 1 ms)"]
    RT -->|"Tra cứu luật"| RET["Hybrid Retrieval (FAISS + BM25 + Cascade LTR / Serverless SQL)"]
    RW --> RET
    RT -->|"Tính toán pháp lý"| CALC["Fast-Path Calculators (TNCN, BHXH, Thừa kế)"]
    RET --> LLM["Gemini / Claude Streaming (hoặc Extractive Fallback)"]
    CALC --> LLM
    LLM --> VER["Citation Verifier (Kiểm chứng Điều/Khoản & Con số)"]
    VER --> UI["Trả lời kèm Trích dẫn + Modal Highlight văn bản (PDF / CSDL)"]
```

> **Chế độ triển khai linh hoạt:**
> - **Local / Docker (Full ML Mode):** Chạy đầy đủ FAISS (`200.207` vectors), `e5-small-vn-legal`, Cascade LTR Reranker, PyMuPDF + RapidOCR highlight ảnh PDF dấu đỏ.
> - **Vercel Serverless + Neon (Lightweight Mode):** Đóng gói gọn `< 250 MB` (loại bỏ `torch`/`faiss`/`pymupdf`), sử dụng SQL Ranked Retrieval kết hợp mở rộng đồng nghĩa [`config/legal_synonyms.yaml`](config/legal_synonyms.yaml) và tự động fallback sang **Bản điện tử CSDL phân trang** khi xem văn bản.

---

## 3. Tính năng chính

### Cổng Người dùng (Client Portal)
- **Hỏi đáp AI RAG có trích dẫn:** Trả lời streaming theo ngữ cảnh luật Việt Nam, kèm thẻ căn cứ pháp lý (bấm vào mở đúng Điều đang trích dẫn và tự cuộn tới vị trí highlight), gợi ý câu hỏi liên quan và phát hiện tình huống mơ hồ để thu hẹp trường hợp.
- **Xem văn bản & Highlight thông minh (`Ctrl+F`):** Tự động mở bản PDF chính gốc (local với PyMuPDF/OCR) hoặc **Bản điện tử CSDL** có quốc hiệu/tiêu ngữ, highlight từ khóa và nhảy trang tức thì.
- **Bản tin pháp luật mới (`/updates`):** Theo dõi các văn bản mới ban hành, sắp có hiệu lực, dự thảo lấy ý kiến; xem tóm tắt và đồ thị quan hệ sửa đổi/thay thế văn bản.
- **So sánh văn bản luật (`/diff`):** Tự động ghép cặp văn bản cũ — văn bản thay thế hoặc tải file lên để đối chiếu thay đổi theo từng Điều.
- **Quét rủi ro hợp đồng (`/contract`):** Tải lên file `.docx`/`.pdf`/text để AI đối chiếu điều khoản bất lợi hoặc thiếu sót so với Bộ luật Lao động / Bộ luật Dân sự.
- **Bộ công cụ tính toán pháp lý (`/calculators`):** Tính Thuế TNCN, BHXH 1 lần (hỗ trợ nhiều giai đoạn đóng + giới hạn rút theo quy định mới), Chia thừa kế theo pháp luật, Mức bồi thường sa thải/chấm dứt HĐLĐ trái luật.
- **Tạo đơn & Biểu mẫu `.docx`:** Sinh nhanh đơn từ hành chính/dân sự chuẩn thể thức từ thông tin người dùng hoặc ngữ cảnh chat.
- **Tài khoản Google OAuth & Lịch sử:** Đăng nhập bằng Google, lưu phiên hội thoại trên PostgreSQL/SQLite.

### Trang Quản trị (`/admin`)
- **Dashboard:** Thống kê tổng văn bản, số Điều, số nhãn, biểu đồ phân bổ theo lĩnh vực/loại/năm, trạng thái từng nguồn crawl.
- **Danh mục 100+ văn bản (`/admin/catalog`):** Seed list từ [`config/seed_laws.yaml`](config/seed_laws.yaml), tìm kiếm/lọc, chọn nhiều để crawl hoặc thêm mới theo URL/từ khóa.
- **Tạo & Giám sát Job (`/admin/create-job`, `/admin/jobs`):** Tùy chọn nguồn, phạm vi (`N Điều đầu`, `Điều X–Y`, `Theo Chương`, `Metadata`), pipeline làm sạch/gán nhãn/index, xuất đa định dạng và lên lịch `cron`; theo dõi log & tiến độ realtime qua **SSE**.
- **Duyệt cây & Xuất 5 định dạng (`/admin/data`):** Xem cây cấu trúc văn bản, so sánh Gốc vs Đã làm sạch, xem Quality Report, sửa nhãn thủ công (`manual`), xuất **`JSON`**, **`CSV`**, **`Excel (.xlsx)`**, **`Word (.docx)`**, **`PDF`** (hỗ trợ font tiếng Việt) và **`JSONL`** phục vụ huấn luyện.

---

## 4. Tech Stack

| Nhóm | Công nghệ sử dụng |
|---|---|
| **Backend & API** | Python 3.11+, FastAPI, Uvicorn, SQLAlchemy 2.0, Pydantic v2, APScheduler, PyJWT, SSE Streaming |
| **AI / ML & Retrieval** | PyTorch, `sentence-transformers` (`e5-small-vn-legal`), `faiss-cpu`, `rank-bm25`, `scikit-learn` (TF-IDF Classifier, Logistic Query Router, HistGBR LTR Reranker), Google Gemini API / Anthropic Claude API |
| **Data & Crawler** | `httpx`, `BeautifulSoup4`, `lxml`, `Playwright` (fallback JS), `PyYAML`, `PyMuPDF`, `rapidocr-onnxruntime` |
| **Database** | PostgreSQL 16 (Docker & Neon Serverless Cloud), SQLite WAL (dev/test nhanh không cần Docker) |
| **Frontend** | React 18, TypeScript, Vite 5, TailwindCSS, Lucide Icons, Recharts |
| **Document Export** | `openpyxl` (`.xlsx`), `csv` UTF-8 BOM (`.csv`), `python-docx` (`.docx`), `reportlab` (`.pdf`), `JSON` / `JSONL` |
| **DevOps, Deploy & Test** | Docker & Docker Compose, Nginx, GitHub Actions CI, Vercel Fullstack (`vercel.json`), `pytest` + `pytest-asyncio` |

---

## 5. Cấu trúc thư mục

```text
vn-law-assistant/
├─ api/                        # Entrypoint FastAPI ASGI cho Vercel Serverless (api/index.py)
├─ backend/
│  ├─ app/
│  │  ├─ api/                  # REST & SSE endpoints (chat, admin, auth, updates, calculators, diff, contract...)
│  │  ├─ core/                 # Settings (.env), DB session/pool, JWT/Admin auth, logging
│  │  ├─ crawlers/             # Plugin BaseSource + adapters (vbpl, chinhphu, congbao, quochoi)
│  │  ├─ pipeline/             # Cleaner, Regex Parser, Rule+ML Labeler, Hybrid Index & Serverless SQL
│  │  ├─ retrieval/            # Query Router, Anaphora Rewrite, Hybrid RRF, Cascade LTR Reranker, Citation Verifier, Calculators
│  │  ├─ exporters/            # Xuất 5 định dạng (JSON, CSV, XLSX, DOCX, PDF) + JSONL
│  │  ├─ models/               # SQLAlchemy ORM models & Pydantic schemas
│  │  ├─ services/             # RAG Service, Job Runner, Official PDF Service, Diff/Contract/Template services
│  │  └─ workers/              # Scheduled lightweight update crawler
│  ├─ scripts/                 # Migrate SQLite <-> PostgreSQL/Neon, reindex, coverage audit, Colab notebooks
│  ├─ tests/                   # 68+ unit, API, security, exporter & retrieval tests
│  └─ training/                # Scripts train Embedding (E5), Clause Classifier, Query Router, LTR Reranker
├─ config/                     # seed_laws.yaml, seed_sublaws.yaml, retrieval.yaml, legal_synonyms.yaml, benchmark suites
├─ docs/                       # Tài liệu kiến trúc AI/ML, retrieval pipeline & hướng dẫn deploy Vercel
├─ eval/                       # Evaluation & Load test scripts + kết quả JSON (eval/results/)
├─ frontend/                   # React + Vite + TypeScript + TailwindCSS
├─ docker-compose.yml          # PostgreSQL 16 + Backend + Frontend (Nginx)
├─ vercel.json                 # Cấu hình build Frontend + route API tới Python Serverless
└─ requirements.txt            # Slim dependencies cho Vercel (< 250 MB)
```

---

## 6. Hướng dẫn Clone & Chạy dự án trên máy (Local)

### Yêu cầu môi trường
- **Git**
- **Python 3.11+** (khuyến nghị 3.11 hoặc 3.12)
- **Node.js 20+** & **npm**
- **Docker Desktop** *(tùy chọn — nếu muốn chạy PostgreSQL container hoặc chạy toàn bộ stack bằng 1 lệnh)*

---

### Bước 1: Clone repository & tạo file `.env`

```bash
git clone https://github.com/Trannguyen08/vn-law-assistant.git
cd vn-law-assistant
cp .env.example .env
```
*(Trên Windows PowerShell có thể dùng `Copy-Item .env.example .env`)*

Mở `.env` để điều chỉnh nhanh theo nhu cầu:
- **Nếu chạy nhanh không cần Docker / PostgreSQL:** đổi `DB_ENGINE=sqlite` (dữ liệu lưu tại `data/app.db`).
- **Nếu dùng LLM sinh câu trả lời mượt hơn:** điền `GEMINI_API_KEY=...` (hoặc `ANTHROPIC_API_KEY=...`). Nếu bỏ trống, hệ thống vẫn chạy bình thường ở chế độ **Extractive Fallback**.
- **Tùy chọn khác:** `ADMIN_TOKEN` (mặc định `admin123` khi chạy development), `ENABLE_DENSE_EMBEDDING=true` (nếu đã cài `backend/requirements.txt` và tải/tạo FAISS index), `AUTH_GOOGLE_CLIENT_ID` / `AUTH_GOOGLE_CLIENT_SECRET` (nếu bật đăng nhập Google).

---

### Bước 2A: Chạy trực tiếp trên máy (Không cần Docker toàn phần)

#### 1. Khởi chạy Backend (FastAPI)

**Windows (PowerShell):**
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:PYTHONPATH = "."
.\.venv\Scripts\uvicorn.exe app.main:app --reload --port 8000
```

**Linux / macOS:**
```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
PYTHONPATH=. uvicorn app.main:app --reload --port 8000
```

> Lưu ý: Nếu máy cấu hình nhẹ chỉ muốn test API cơ bản mà chưa cần model PyTorch/FAISS, bạn có thể cài file nhẹ ở thư mục gốc `pip install -r requirements.txt` (cộng thêm `uvicorn[standard]`).

#### 2. Khởi chạy Frontend (React + Vite) — mở terminal mới tại thư mục gốc

```bash
cd frontend
npm install
npm run dev
```

#### 3. Truy cập ứng dụng
- **Trang người dùng (Chat RAG, Tin mới, So sánh, Quét HĐ, Tính toán):** http://localhost:5173
- **Trang Quản trị (Admin UI):** http://localhost:5173/admin
- **Swagger API Docs:** http://localhost:8000/docs

---

### Bước 2B: Chạy trọn bộ bằng Docker Compose (PostgreSQL + Backend + Frontend)

```bash
cp .env.example .env
docker-compose up --build -d
```
- **Giao diện web (Nginx):** http://localhost:3000
- **Trang Quản trị:** http://localhost:3000/admin
- **Backend API:** http://localhost:8000
- Dừng hệ thống: `docker-compose down`

---

### Bước 3: Nạp dữ liệu mẫu & xây chỉ mục tìm kiếm (nếu `data/app.db` trống)
1. Mở http://localhost:5173/admin → đăng nhập với `ADMIN_TOKEN` trong `.env` (mặc định `admin123`).
2. Trên **Dashboard**, bấm **"Nạp bộ luật mẫu offline"** hoặc vào **Danh mục luật (`/admin/catalog`)** chọn văn bản và bấm **Crawl** để thu thập trực tiếp từ `vbpl.vn` / `vanban.chinhphu.vn`.
3. Chạy build chỉ mục (nếu cần đồng bộ lại index cho tập dữ liệu vừa nạp):
```powershell
$env:PYTHONPATH = "backend"
.\backend\.venv\Scripts\python.exe backend/scripts/reindex.py
```

---

## 7. Kiểm thử tự động (QA / SDET Suites) & Benchmark

### 1. Backend Unit & API Tests (`pytest` + Coverage + HTML + Allure)
```powershell
$env:PYTHONPATH = "backend"
$env:APP_ENV = "test"
$env:DB_ENGINE = "sqlite"
.\backend\.venv\Scripts\python.exe -m pytest backend/tests -k "not live_crawl" `
  --cov=app --cov-report=term-missing --cov-report=html:reports/htmlcov `
  --html=reports/pytest-report.html --self-contained-html `
  --alluredir=reports/allure-results -v
```

### 2. UI E2E Automation (`Playwright TypeScript + Page Object Model`)
```powershell
cd frontend
npm run test:e2e          # Chạy toàn bộ E2E specs (Calculators BVA, Chat RAG, Admin Auth)
npm run test:e2e:report   # Mở Playwright HTML Report + Trace viewer
npm run build             # Kiểm tra TypeScript & Vite production build
```

### 3. API Automation (`Postman + Newman CLI`)
```bash
npx --yes newman run tests/postman/LegalVN.postman_collection.json \
  -e tests/postman/LegalVN.local.postman_environment.json \
  --reporters "cli,junit" --reporter-junit-export reports/newman-junit.xml
```

### 4. Performance & SLA Thresholds (`k6`)
```bash
k6 run -e SCENARIO=smoke -e BASE_URL=http://127.0.0.1:8000 tests/performance/k6_load_test.js
k6 run -e SCENARIO=load  -e BASE_URL=http://127.0.0.1:8000 tests/performance/k6_load_test.js
```

### 5. Benchmark AI/ML (tái lập số liệu ở Mục 1)
```powershell
$env:PYTHONPATH = "backend"
.\backend\.venv\Scripts\python.exe eval/run_generation_eval.py
.\backend\.venv\Scripts\python.exe eval/run_performance_benchmark.py
```

---

> [!NOTE]
> **Miễn trừ trách nhiệm:** Thông tin và câu trả lời do LegalVN cung cấp chỉ mang tính chất tham khảo và hỗ trợ tra cứu học thuật/kỹ thuật, không thay thế ý kiến tư vấn pháp lý chính thức của luật sư hoặc cơ quan có thẩm quyền.
