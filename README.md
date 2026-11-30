# LegalVN — Hệ thống Thu thập, Xử lý và Truy vấn Văn bản Pháp luật Việt Nam

Dự án demo đồ án tốt nghiệp xây dựng hệ thống hoàn chỉnh cho dữ liệu pháp luật Việt Nam:
- **Thu thập (Crawler plugin)**: hỗ trợ `vbpl.vn` (Bộ Tư pháp) và `vanban.chinhphu.vn` (Cổng TTĐT Chính phủ), tôn trọng `robots.txt`, rate-limit, retry exponential backoff, cache HTML thô (`data/raw/`), idempotent theo SHA-256.
- **Danh mục hạt giống (~100 văn bản)**: `config/seed_laws.yaml` gồm 100 bộ luật/luật quan trọng của Việt Nam, tự động resolve URL và đánh dấu `not_found` nếu cần xử lý tay.
- **Pipeline xử lý**: Làm sạch Unicode NFC → Tách cây cấu trúc `Phần → Chương → Mục → Điều → Khoản → Điểm` → Báo cáo chất lượng (`quality_score` + cảnh báo) → Gán nhãn tự động (Rule-based + tùy chọn Claude LLM batch có cache) + sửa nhãn thủ công trên UI.
- **Trang Quản trị (Admin UI)**: Dashboard thống kê, Danh mục luật, Tạo Job crawl (chọn phạm vi, mức chi tiết `Toàn bộ` / `N Điều đầu` / `Điều X–Y` / `Theo Chương` / `Chỉ metadata`, lên lịch cron), Giám sát Job realtime (SSE, tạm dừng/hủy/chạy lại phần lỗi), Thư viện dữ liệu & Export.
- **Xuất dữ liệu 5 định dạng**: `JSON`, `CSV` (UTF-8 BOM), `Excel (.xlsx)`, `Word (.docx)`, `PDF` (hỗ trợ font tiếng Việt đầy đủ) và `JSONL` huấn luyện.
- **Chat Box RAG**: Truy vấn Hybrid (BM25 + tùy chọn Dense Embedding), trả lời streaming kèm **trích dẫn Điều/Khoản + link gốc** (Claude API hoặc Extractive fallback khi không có API key); tự từ chối lịch sự nếu câu hỏi ngoài phạm vi dữ liệu.

---

## 1. Cài đặt & Chạy Local (không cần Docker)

### Yêu cầu
- Python 3.11+
- Node.js 20+

### Bước 1: Cấu hình biến môi trường
```bash
cp .env.example .env
# (Tùy chọn) Mở .env điền ANTHROPIC_API_KEY nếu muốn dùng Claude sinh câu trả lời RAG & gán nhãn LLM.
# Nếu để trống, hệ thống vẫn chạy đầy đủ ở chế độ Extractive RAG & Rule-based Labeling.
# ADMIN_TOKEN mặc định: admin123
```

### Bước 2: Chạy Backend
```powershell
# Windows PowerShell
cd backend
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\uvicorn app.main:app --reload --port 8000
```
*(Trên Linux/macOS dùng `source .venv/bin/activate` rồi chạy `uvicorn app.main:app --reload --port 8000`)*

Backend chạy tại: `http://localhost:8000` (Swagger docs: `http://localhost:8000/docs`).

### Bước 3: Chạy Frontend
```bash
cd frontend
npm install
npm run dev
```
Frontend chạy tại: `http://localhost:5173`.
- Trang Chat người dùng: `http://localhost:5173/`
- Trang Quản trị (Admin UI): `http://localhost:5173/admin`

---

## 2. Chạy bằng Docker Compose

```bash
cp .env.example .env
docker-compose up --build -d
```
- Giao diện web (Chat + Admin): `http://localhost:3000`
- Backend API: `http://localhost:8000`

---

## 3. Chạy Kiểm thử (Unit & Integration Tests)

```powershell
.\backend\.venv\Scripts\python.exe -m pytest backend\tests -v
```
Bộ test kiểm tra:
- `test_parser_cleaner_label.py`: Làm sạch, Parser cấu trúc trên 5 văn bản luật mẫu, lọc phạm vi (`first_n`, `range`, `chapters`, `metadata_only`), báo cáo chất lượng, gán nhãn rule-based.
- `test_exporters.py`: Xuất đủ 5 định dạng (`JSON`, `CSV`, `XLSX`, `DOCX`, `PDF` tiếng Việt) + `JSONL` + lọc khoảng Điều.
- `test_api_and_rag.py`: Luồng API đầy đủ (Auth, Catalog 100 luật, CRUD nhãn thủ công, Export & Download, Dashboard, và 10 câu hỏi mẫu RAG + từ chối câu hỏi ngoài phạm vi).

---

## 4. Kịch bản Demo 5 phút (Bảo vệ đồ án)

1. **Phút 1 — Tổng quan & Nạp dữ liệu mẫu (`http://localhost:5173/admin`)**:
   - Mở Dashboard, giới thiệu các chỉ số tổng quan, trạng thái nguồn (`vbpl.vn`, `vanban.chinhphu.vn`).
   - Bấm **"Nạp 7 bộ luật mẫu offline"** (hoặc vào Danh mục luật để crawl trực tiếp 1 văn bản từ `vbpl.vn`).
   - Hệ thống tự chuyển sang trang **Giám sát Job**, hiển thị thanh tiến độ và log realtime (SSE).
2. **Phút 2 — Danh mục ~100 luật & Tạo Job linh hoạt (`/admin/catalog` → `/admin/create-job`)**:
   - Xem 100 bộ luật/luật trong Danh mục, lọc theo lĩnh vực, chọn 1–2 luật bằng checkbox → bấm **Crawl**.
   - Trình diễn tính năng chọn **Mức chi tiết** (ví dụ: *"50 Điều đầu"* hoặc *"Điều 10–30"*), chọn pipeline làm sạch + gán nhãn + xuất tự động nhiều định dạng.
3. **Phút 3 — Duyệt cây cấu trúc, Báo cáo chất lượng & Sửa nhãn thủ công (`/admin/data`)**:
   - Chọn *Bộ luật Lao động 2019*: xem cây `Chương → Điều → Khoản`, chuyển tab **Gốc vs Đã làm sạch**, xem **Báo cáo chất lượng**.
   - Chuyển tab **Nhãn**: xem nhãn `rule` kèm độ tin cậy, thêm thử 1 nhãn `manual` mới.
4. **Phút 4 — Xuất đủ 5 định dạng (`/admin/data` → tab Lịch sử Export)**:
   - Bấm **"Xuất đủ 5 định dạng"** (hoặc từng nút `JSON`, `CSV`, `XLSX`, `DOCX`, `PDF`), tải về mở thử file Excel & PDF kiểm tra font tiếng Việt chuẩn.
5. **Phút 5 — Chat Box RAG có trích dẫn (`http://localhost:5173/`)**:
   - Chọn 1–2 câu hỏi gợi ý (vd: *"Thời gian thử việc tối đa theo Bộ luật Lao động 2019 là bao lâu?"* hoặc *"Giấy phép lái xe có bao nhiêu điểm theo Luật 2024?"*).
   - Xem câu trả lời streaming kèm thẻ **Nguồn trích dẫn** → click mở modal xem nguyên văn Điều luật & link gốc.
   - Hỏi 1 câu ngoài phạm vi (vd: *"Cách nấu phở bò?"*) để chứng minh hệ thống từ chối trung thực, không bịa đặt.
