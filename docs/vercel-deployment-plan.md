# Kế hoạch Deploy LegalVN lên Vercel (DB riêng + Backend & Frontend chung 1 nền tảng)

## 1. Kiến trúc triển khai trên Vercel
Theo yêu cầu **DB riêng, Frontend + Backend triển khai chung trên 1 project Vercel**:

```
                     ┌───────────────────────────────────────────┐
                     │          Vercel Project (legalvn)         │
  HTTPS User ───────▶│  Edge Router (vercel.json)                │
                     │   ├─ /*          ──▶ Static SPA (Vite)    │
                     │   └─ /api/*      ──▶ Python ASGI Serverless│
                     │                      (/api/index.py)      │
                     └──────────────────────────┬────────────────┘
                                                │ SSL PostgreSQL (DATABASE_URL)
                                                ▼
                     ┌───────────────────────────────────────────┐
                     │   Managed PostgreSQL (Neon / Supabase)    │
                     │   - Bảng documents, legal_nodes, chunks,  │
                     │     chat_sessions, users, labels          │
                     └───────────────────────────────────────────┘
```

### Xử lý ràng buộc kỹ thuật Vercel Serverless
Vercel Python Serverless Functions giới hạn **250 MB (unzipped)** và filesystem chỉ ghi được ở `/tmp`:
1. **Tách Dependency Bundle ([requirements.txt](file:///c:/vn-law-assistant/requirements.txt) & [.vercelignore](file:///c:/vn-law-assistant/.vercelignore)):**
   - Loại bỏ `torch`, `sentence-transformers`, `faiss-cpu`, `rapidocr-onnxruntime`, `pymupdf` (~2.5 GB) và thư mục `data/` khỏi bundle Vercel.
   - Giữ lại toàn bộ FastAPI, SQLAlchemy, PostgreSQL driver (`psycopg2-binary`), BM25 (`rank-bm25`), Legal Calculators, Citation Verifier, Exporters (`openpyxl`, `python-docx`, `reportlab`), Google OAuth & Gemini API (~110 MB unzipped, dưới ngưỡng 250 MB).
2. **Serverless Runtime Guard (`VERCEL=1`):**
   - `data_path` tự chuyển sang `/tmp/legalvn_data` (vì `/var/task` trên Vercel là read-only).
   - Bỏ qua background daemon threads (`worker_scheduler`, `retrieval-warmup`, `prewarm_ocr_engine_async`) trong `lifespan()` để tránh treo cold start.
   - Chế độ truy hồi tự động dùng `legacy` (PostgreSQL + BM25 + Legal Calculators + Citation Verifier + Gemini API) khi `VERCEL=1` hoặc `RETRIEVAL_MODE=legacy`.

---

## 2. Database riêng (Neon / Supabase PostgreSQL) & Di trú dữ liệu
1. Tạo 1 database PostgreSQL miễn phí trên **Neon.tech** hoặc **Supabase.com** và lấy chuỗi kết nối SSL (`postgresql://user:pass@host/dbname?sslmode=require`).
2. Nạp dữ liệu từ Docker PostgreSQL local sang Cloud DB (tuỳ chọn nếu muốn mang toàn bộ ~1.860 văn bản hiện có lên production):
   ```bash
   # Export từ container PostgreSQL local
   docker exec legalvn-postgres pg_dump -U legalvn -Fc legalvn > legalvn_backup.dump

   # Restore lên Neon / Supabase
   pg_restore --no-owner --no-acl -d "<NEON_OR_SUPABASE_DATABASE_URL>" legalvn_backup.dump
   ```

---

## 3. Biến môi trường bắt buộc trên Vercel Dashboard
Vào **Vercel Project → Settings → Environment Variables** và cấu hình:

| Biến môi trường | Giá trị khuyến nghị | Bắt buộc |
|---|---|---|
| `DATABASE_URL` | `postgresql://...?sslmode=require` (Neon / Supabase) | Có (nếu chưa cấu hình, app tự chạy fallback SQLite tạm ở `/tmp` để preview vẫn sống) |
| `APP_ENV` | `production` | Có (ở Preview để `development` hoặc cấu hình đủ secret) |
| `ADMIN_TOKEN` | Chuỗi ngẫu nhiên `>= 16` ký tự | Có khi `APP_ENV=production` |
| `JWT_SECRET_KEY` | Chuỗi ngẫu nhiên `>= 24` ký tự | Có khi `APP_ENV=production` |
| `GEMINI_API_KEY` | API key Gemini | Có (để dùng Chat RAG AI) |
| `ALLOWED_ORIGINS` | `https://<your-vercel-domain>.vercel.app` | Có khi `APP_ENV=production` |
| `FRONTEND_URL` | `https://<your-vercel-domain>.vercel.app` | Có |
| `RETRIEVAL_MODE` | `legacy` | Khuyến nghị trên Vercel |

---

## 4. Kiểm tra sau deploy & Rollback
- **Health check:** `GET https://<vercel-domain>/api/health` → kiểm tra `"status": "ok"` và `"db_connected": true`.
- **Smoke test:**
  - Mở trang chủ `/`: kiểm tra giao diện React tải sạch, không lỗi console.
  - Gọi câu hỏi Calculator (`Lương gross 30 triệu/tháng, có 1 người phụ thuộc, tính thuế TNCN?`) và trang `/updates`.
- **Rollback:** Trên Vercel Dashboard hoặc CLI chạy `vercel rollback <previous-deployment-url>` để quay lại bản ổn định ngay lập tức (< 5 giây).
