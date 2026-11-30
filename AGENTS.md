# VAI TRÒ
Bạn là senior engineer (data engineering + fullstack). Hãy xây dựng một dự án demo cho đồ án tốt nghiệp: **hệ thống thu thập, xử lý và truy vấn văn bản pháp luật Việt Nam**.

# MỤC TIÊU
1. Pipeline crawl khoảng **100 bộ luật/văn bản luật** của Việt Nam từ các nguồn chính thống, uy tín.
2. Lưu trữ có cấu trúc, **làm sạch** và **gán nhãn** dữ liệu.
3. **Trang quản trị (Admin UI)**: mọi thao tác crawl đều phải đi qua UI này, không cần chạy lệnh tay.
4. **Chat box** truy vấn nội dung luật (RAG), trả lời kèm trích dẫn Điều/Khoản.
5. **Trang kết quả/thư viện dữ liệu** để xem, lọc, tải về dữ liệu (JSON, CSV, Excel, Word, PDF).

# QUY TRÌNH LÀM VIỆC (BẮT BUỘC)
- Trước khi code: đọc yêu cầu, **viết kế hoạch ngắn** (kiến trúc, cấu trúc thư mục, danh sách milestone) vào `PLAN.md`, rồi mới bắt đầu.
- Làm theo từng milestone ở mục "LỘ TRÌNH". Cuối mỗi milestone: chạy thử, sửa lỗi, tóm tắt kết quả, rồi mới sang milestone sau.
- Nếu có chỗ mơ hồ thì chọn phương án hợp lý nhất, ghi giả định vào `PLAN.md`, **không dừng lại hỏi** trừ khi bị chặn hoàn toàn.
- Ưu tiên chạy được, đơn giản, dễ demo. Không over-engineer (không Kubernetes, không microservice).

# TECH STACK
- **Backend**: Python 3.11+, FastAPI, SQLAlchemy + **SQLite** (file `data/app.db`), Pydantic.
- **Crawler**: `httpx` + `BeautifulSoup4/lxml` làm chính; `Playwright` làm fallback cho trang render JS.
- **Job nền**: dùng `BackgroundTasks`/thread-pool hoặc `APScheduler` (không cần Redis/Celery). Job có trạng thái, tiến độ, log realtime (SSE hoặc polling).
- **Frontend**: React + Vite + TypeScript + TailwindCSS (hoặc shadcn/ui). Giao diện gọn, hiện đại, tiếng Việt.
- **Export**: `openpyxl`/`pandas` (xlsx, csv), `python-docx` (docx), `reportlab` hoặc `weasyprint` (pdf, hỗ trợ font tiếng Việt, ví dụ Noto Sans/DejaVu).
- **Retrieval/Chat**: 
  - Chunk theo cấu trúc luật (mỗi Điều là 1 chunk, nếu dài thì chia theo Khoản).
  - Embedding đa ngôn ngữ (`intfloat/multilingual-e5-small` hoặc `bge-m3`) + FAISS/Chroma; kết hợp BM25 (hybrid) nếu kịp.
  - Sinh câu trả lời bằng **Claude API** (đọc `ANTHROPIC_API_KEY` từ `.env`). Nếu không có key thì fallback: chỉ trả về các đoạn luật liên quan (extractive).
  - Câu trả lời **bắt buộc trích dẫn** nguồn: tên luật, số hiệu, Điều/Khoản, link gốc. Nếu không tìm thấy căn cứ thì nói rõ là không tìm thấy, **không bịa**.
- Đóng gói bằng `docker-compose` (backend + frontend) và có `Makefile`/script `run.sh`; đồng thời hướng dẫn chạy local không cần Docker.

# NGUỒN DỮ LIỆU
Ưu tiên nguồn chính thống/nhà nước:
1. **Cơ sở dữ liệu quốc gia về văn bản pháp luật – vbpl.vn** (Bộ Tư pháp): nguồn chính.
2. **Cổng TTĐT Chính phủ / Công báo – congbao.chinhphu.vn, vanban.chinhphu.vn**.
3. **quochoi.vn** (văn bản do Quốc hội ban hành).
4. (Tùy chọn, chỉ để đối chiếu metadata) **thuvienphapluat.vn** – kiểm tra kỹ `robots.txt` và điều khoản sử dụng; nếu không cho phép thì **không crawl**.

Thiết kế dạng **plugin source adapter** (`BaseSource` với các hàm `search()`, `list_documents()`, `fetch_document()`, `parse()`), để thêm nguồn mới dễ dàng.

Danh sách seed ~100 văn bản: tạo file `config/seed_laws.yaml` gồm các bộ luật/luật quan trọng (Hiến pháp 2013, Bộ luật Dân sự 2015, Bộ luật Hình sự 2015 sđ 2017, Bộ luật Lao động 2019, Luật Doanh nghiệp 2020, Luật Đầu tư 2020, Luật Đất đai 2024, Luật Nhà ở 2023, Luật Hôn nhân và Gia đình 2014, Luật Giao thông đường bộ 2008, Luật Trật tự an toàn giao thông đường bộ 2024, Luật Bảo vệ dữ liệu cá nhân, Luật An ninh mạng 2018, Luật Giáo dục, Luật Bảo hiểm xã hội, Luật Thuế TNCN, Luật Cạnh tranh, Luật Sở hữu trí tuệ, … bổ sung cho đủ ~100). Mỗi mục có: tên, số hiệu (nếu biết), năm, lĩnh vực, từ khóa tìm kiếm. Hệ thống phải tự **resolve** từng mục sang URL thực trên nguồn; mục nào không resolve được thì đánh dấu `not_found` và hiển thị trên UI để xử lý tay.

# CRAWL ĐÚNG ĐẠO ĐỨC & BỀN VỮNG
- Tôn trọng `robots.txt`, đặt User-Agent rõ ràng, **rate limit** (mặc định 1 request/giây, cấu hình được), retry với exponential backoff, timeout.
- **Cache HTML thô** vào `data/raw/` (để parse lại mà không cần crawl lại), **idempotent** (chạy lại không trùng, có hash nội dung để phát hiện văn bản đã thay đổi).
- Ghi log đầy đủ, xử lý lỗi từng văn bản độc lập (1 văn bản lỗi không làm sập job).

# MÔ HÌNH DỮ LIỆU
Lưu trong SQLite, đồng thời xuất file JSON chuẩn vào `data/processed/`.

**Document** (văn bản): id, so_hieu, ten, loai_van_ban (Hiến pháp/Bộ luật/Luật/Nghị định/Thông tư...), co_quan_ban_hanh, ngay_ban_hanh, ngay_hieu_luc, tinh_trang_hieu_luc (còn hiệu lực/hết hiệu lực/chưa có hiệu lực), linh_vuc, nguon, url, hash, raw_path, crawled_at.

**Node cấu trúc** (cây): Phần → Chương → Mục → Điều → Khoản → Điểm. Mỗi node: id, document_id, parent_id, level, so_thu_tu, tieu_de, noi_dung, thu_tu.

**Chunk**: dùng cho retrieval, gắn với node Điều/Khoản, kèm metadata để trích dẫn.

**CrawlJob**: id, loai_job, tham_so (JSON), trang_thai (pending/running/done/failed/cancelled), tien_do (%), so_van_ban_ok/loi, log, created_at, finished_at.

**Label**: gán nhãn (xem bên dưới).

# LÀM SẠCH DỮ LIỆU
- Bỏ HTML thừa, script, menu, quảng cáo; chuẩn hóa Unicode (NFC), khoảng trắng, xuống dòng, dấu câu, ký tự lạ/zero-width.
- Sửa lỗi cấu trúc phổ biến: số Điều bị ngắt dòng, đánh số trùng, bullet lẫn lộn.
- Parser cấu trúc luật bằng **regex tiếng Việt** (`Chương [IVXLC]+`, `Mục \d+`, `Điều \d+\.`, `^\d+\.` cho khoản, `^[a-zđ]\)` cho điểm), có unit test với ít nhất 5 văn bản mẫu.
- Loại trùng văn bản; kiểm tra chất lượng: số Điều liên tục, nội dung không rỗng, sinh **báo cáo chất lượng** (`quality_report.json`/hiển thị trên UI) cho từng văn bản (điểm chất lượng, cảnh báo).

# GÁN NHÃN DỮ LIỆU
Nhãn cấp văn bản và cấp Điều:
- **Lĩnh vực** (dân sự, hình sự, lao động, đất đai, doanh nghiệp, thuế, giao thông, hôn nhân gia đình, an ninh mạng, ...).
- **Loại văn bản**, **tình trạng hiệu lực**.
- **Loại điều khoản** (định nghĩa, quyền, nghĩa vụ, cấm, chế tài/xử phạt, thủ tục, điều khoản thi hành...).
- **Từ khóa/chủ đề** chính, **thực thể** (cơ quan, mức phạt, thời hạn nếu trích xuất được).

Cách làm: bước 1 rule-based/từ điển (nhanh, miễn phí); bước 2 **tùy chọn** dùng Claude API gán nhãn hàng loạt theo batch (có cờ bật/tắt, có cache, giới hạn chi phí). Mỗi nhãn lưu `source` (rule/llm/manual) và `confidence`. Trên UI cho phép **sửa nhãn thủ công**. Cho phép xuất tập dữ liệu đã gán nhãn (JSONL/CSV) phục vụ huấn luyện.

# TRANG QUẢN TRỊ (ADMIN UI) – TRỌNG TÂM
Mọi nghiệp vụ crawl phải thực hiện ở đây. Layout sidebar gồm các trang:

1. **Dashboard**: tổng số văn bản, số Điều, số nhãn, job gần nhất, biểu đồ theo lĩnh vực/loại/năm, trạng thái các nguồn.
2. **Danh mục luật (Catalog)**: bảng ~100 văn bản từ seed + kết quả tìm kiếm nguồn; cột: tên, số hiệu, lĩnh vực, năm, trạng thái (chưa crawl/đã crawl/lỗi/not_found). Có tìm kiếm, lọc, **chọn nhiều (checkbox)**; nút **Thêm văn bản mới** bằng URL hoặc từ khóa.
3. **Tạo Job crawl** (form/wizard):
   - Chọn **nguồn**.
   - Chọn **phạm vi**: (a) các văn bản đã chọn trong catalog, (b) toàn bộ ~100 văn bản, (c) theo lĩnh vực/năm/loại văn bản.
   - Chọn **mức chi tiết**: toàn bộ nội dung; hoặc chỉ N Điều đầu; hoặc khoảng Điều (vd. Điều 1–50); hoặc chỉ Chương/Điều được chọn; hoặc chỉ metadata.
   - Tùy chọn pipeline: làm sạch ✓, gán nhãn rule ✓, gán nhãn LLM ☐, tạo embedding/index ✓.
   - Tùy chọn **định dạng đầu ra**: JSON, CSV, Excel, Word, PDF (chọn nhiều).
   - Tùy chọn: ghi đè/bỏ qua văn bản đã crawl, tốc độ crawl.
   - Nút **Chạy ngay** / **Lên lịch** (cron đơn giản).
4. **Giám sát Job**: danh sách job, thanh tiến độ, log realtime, nút **Tạm dừng/Hủy/Chạy lại phần lỗi**, chi tiết lỗi từng văn bản.
5. **Dữ liệu & Kết quả**: duyệt văn bản dạng cây (Chương/Điều/Khoản), xem nội dung gốc vs đã làm sạch, xem/sửa nhãn, xem báo cáo chất lượng; nút **Tải xuống** theo từng định dạng (từng văn bản hoặc gộp nhiều văn bản); file export lưu ở `data/exports/` và có lịch sử export.
6. **Cài đặt**: API key (lưu `.env`/ẩn), rate limit, nguồn bật/tắt, model embedding, bật/tắt LLM.

(Demo nhẹ: không cần đăng nhập phức tạp, chỉ cần một lớp **basic auth/token admin** cấu hình trong `.env` cho trang quản trị.)

# CHAT BOX TRUY VẤN (trang người dùng)
- Giao diện chat đơn giản, hiển thị streaming câu trả lời.
- Bộ lọc tùy chọn theo luật/lĩnh vực.
- Mỗi câu trả lời hiển thị **nguồn trích dẫn** (click mở đoạn luật gốc + link văn bản).
- Có câu hỏi gợi ý mẫu và cảnh báo: "Thông tin chỉ mang tính tham khảo, không thay thế tư vấn pháp lý."
- Nếu chưa crawl/index dữ liệu thì hiển thị thông báo và link sang trang quản trị.

# CẤU TRÚC THƯ MỤC ĐỀ XUẤT
```
legal-vn/
├─ backend/app/{api,core,crawlers/{sources},pipeline/{clean,parse,label,index},services,models,exporters}
├─ backend/tests/
├─ frontend/src/{pages,components,api}
├─ config/seed_laws.yaml
├─ data/{raw,processed,exports,index}
├─ docker-compose.yml, .env.example, Makefile, README.md, PLAN.md
```

# LỘ TRÌNH (MILESTONE)
1. **Khung dự án**: cấu trúc, DB models, FastAPI chạy được, frontend skeleton, README ban đầu.
2. **Crawler vbpl.vn** cho 3–5 văn bản mẫu → lưu raw, tạo parser cấu trúc luật, có test.
3. **Làm sạch + báo cáo chất lượng + gán nhãn rule-based**.
4. **Job system** (tạo/chạy/theo dõi/hủy) + API đầy đủ cho các trang quản trị.
5. **Admin UI**: catalog, tạo job, giám sát job, xem dữ liệu.
6. **Exporter** JSON/CSV/Excel/Word/PDF (kiểm tra hiển thị tiếng Việt đúng).
7. **Mở rộng lên ~100 văn bản** (resolve seed, thêm nguồn thứ 2, xử lý lỗi hàng loạt) + gán nhãn LLM (tùy chọn).
8. **Index + Chat box RAG** có trích dẫn.
9. **Hoàn thiện**: Dashboard, cài đặt, docker-compose, README (hướng dẫn cài, chạy, kịch bản demo 5 phút), dữ liệu mẫu để demo offline.

# TIÊU CHÍ NGHIỆM THU
- [ ] Từ UI admin, chọn 1 luật → crawl → thấy tiến độ → xem cây Chương/Điều → tải về đủ 5 định dạng.
- [ ] Từ UI admin, chọn "50 Điều đầu" hoặc "Điều 10–30" → chỉ crawl/xuất đúng phạm vi đó.
- [ ] Chạy job "toàn bộ" thu được ≥ ~100 văn bản (hoặc nêu rõ số lượng và lý do thiếu), có báo cáo chất lượng.
- [ ] Dữ liệu có nhãn lĩnh vực + loại điều khoản, sửa nhãn được trên UI.
- [ ] Chat trả lời đúng ít nhất 10 câu hỏi mẫu, luôn kèm trích dẫn Điều/Khoản; câu hỏi ngoài phạm vi thì từ chối nhẹ nhàng.
- [ ] Chạy được bằng `docker-compose up` hoặc `make dev`; README đủ để người khác chạy lại.
- [ ] Có test cho parser và exporter; `pytest` pass.

# LƯU Ý
- Không hardcode API key; dùng `.env`.
- Code có type hint, docstring ngắn, log rõ ràng; giao diện và thông báo bằng tiếng Việt.
- Chỉ crawl nội dung văn bản pháp luật công khai, tôn trọng điều khoản sử dụng từng website; ghi rõ nguồn trong dữ liệu xuất ra.

Hãy bắt đầu bằng việc viết `PLAN.md`, sau đó thực hiện Milestone 1.