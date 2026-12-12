# Plan 1: Mở rộng Dữ liệu Pháp luật, Legal Graph & Tự động Đồng bộ Hiệu lực

## 1. Mục tiêu
Giải quyết khoảng trống lớn nhất giữa demo đồ án và ứng dụng cho người dân Việt Nam:
1. **Mở rộng kho văn bản sang văn bản dưới luật trọng điểm (Nghị định, Thông tư)** — nơi chứa các quy định thiết thực nhất mà người dân hay hỏi (mức phạt giao thông, hướng dẫn BLLĐ, thuế TNCN, BHXH, đất đai, nhà ở, cư trú, bảo vệ dữ liệu cá nhân...).
2. **Xây dựng Legal Graph (`document_relations`)**: bảng quan hệ pháp lý chuẩn hóa giữa các văn bản (`guides` / `guided_by`, `amends` / `amended_by`, `replaces` / `replaced_by`, `references`) kèm bộ trích xuất quan hệ tự động từ nội dung văn bản (regex số hiệu văn bản + ngữ cảnh căn cứ/hướng dẫn/sửa đổi/thay thế) và danh mục quan hệ hạt giống (`config/seed_sublaws.yaml`).
3. **Tích hợp Legal Graph vào RAG (`LegalPostProcessor` & `rag_service`)**:
   - Kích hoạt hook `find_related_documents()` vốn đang bỏ trống trong `backend/app/retrieval/legal_postprocessor.py`.
   - Khi người dân hỏi một Điều luật, tự động đính kèm các văn bản hướng dẫn/sửa đổi/thay thế liên quan (`related_documents`) vào cả prompt LLM lẫn response trả về UI (và cảnh báo nếu văn bản đã bị thay thế/sửa đổi).
   - Hỗ trợ **truy vấn theo mốc thời gian (point-in-time `as_of_date`)** để ưu tiên văn bản đang có hiệu lực tại ngày cần tra cứu.
4. **Auto-sync hiệu lực & văn bản mới định kỳ**: bổ sung job `sync_relations` / `auto_sync` trên Admin API + UI để quản trị viên xem đồ thị liên kết văn bản, chạy trích xuất quan hệ và bật đồng bộ định kỳ mà không cần chạy lệnh tay.

## 2. Phạm vi thay đổi theo module
- **Config:**
  - `config/seed_sublaws.yaml`: danh sách Nghị định & Thông tư hướng dẫn thiết yếu kèm quan hệ `relations` tới các Luật gốc (vd: Nghị định 168/2024/NĐ-CP hướng dẫn Luật TTATGTĐB 2024, Nghị định 145/2020/NĐ-CP hướng dẫn BLLĐ 2019, Nghị định 13/2023/NĐ-CP về Bảo vệ dữ liệu cá nhân, Nghị định 102/2024/NĐ-CP hướng dẫn Luật Đất đai 2024, Nghị định 95/2024/NĐ-CP hướng dẫn Luật Nhà ở 2023, Nghị định 12/2022/NĐ-CP xử phạt hành chính lao động, Thông tư 111/2013/TT-BTC hướng dẫn thuế TNCN, v.v.).
- **Database (`backend/app/models/db_models.py`):**
  - Thêm bảng `DocumentRelation` (`document_relations`): `id`, `source_document_id`, `target_document_id` (nullable nếu văn bản đích chưa crawl), `target_so_hieu`, `target_ten`, `relation_type` (`guides` | `amends` | `replaces` | `references`), `note`, `source` (`seed` | `auto_extract` | `manual`), `confidence`, `created_at`.
  - Hỗ trợ `ensure_schema()` tự tạo bảng mới trên SQLite hiện có mà không làm mất dữ liệu cũ.
- **Pipeline & Services:**
  - `backend/app/services/legal_graph_service.py`:
    - Trích xuất quan hệ tự động từ văn bản (`extract_relations_from_document`): nhận diện cụm *"Căn cứ Luật..."*, *"hướng dẫn thi hành..."*, *"sửa đổi, bổ sung..."*, *"thay thế..."* + regex số hiệu chuẩn Việt Nam (`\d+/\d{4}/(?:QH\d+|NĐ-CP|TT-[A-ZĐ]+|UBTVQH\d+)`).
    - Khớp tự động `target_so_hieu` sang `target_document_id` trong DB (`link_unresolved_relations`).
    - Nạp seed văn bản dưới luật + quan hệ từ `config/seed_sublaws.yaml` vào `CatalogItem` & `DocumentRelation` (`sync_sublaws_seed`).
    - Truy vấn láng giềng 1-hop (`get_related_documents_for_ids`) trả về cả chiều đi và chiều đến (vd: Luật BLLĐ 2019 ← được hướng dẫn bởi Nghị định 145/2020/NĐ-CP).
  - `backend/app/services/sync_scheduler.py`: scheduler nhẹ (APScheduler / background thread) chạy định kỳ kiểm tra cập nhật & re-link Legal Graph, cấu hình bật/tắt trong Admin.
- **Retrieval & RAG:**
  - `backend/app/retrieval/legal_postprocessor.py`:
    - Hoàn thiện `find_related_documents(db, document_ids)` đọc từ `document_relations`.
    - Bổ sung lọc/boost theo `as_of_date` (point-in-time hiệu lực).
    - Tự động gắn cảnh báo `replaced_by` / `amended_by` nếu trích dẫn thuộc văn bản đã có văn bản thay thế/sửa đổi trong đồ thị.
  - `backend/app/retrieval/pipeline.py` & `backend/app/services/rag_service.py`:
    - Truyền `as_of_date` tùy chọn và đính kèm `related_documents` vào metadata SSE + ngữ cảnh LLM.
- **API & Frontend:**
  - `backend/app/api/admin.py` & `backend/app/api/documents.py`:
    - `GET /api/documents/{doc_id}/relations`: xem các văn bản liên quan (hướng dẫn, sửa đổi, thay thế, tham chiếu).
    - `POST /api/admin/legal-graph/rebuild`: chạy lại trích xuất quan hệ tự động trên toàn kho văn bản.
    - `POST /api/admin/catalog/import-sublaws`: nạp danh mục Nghị định/Thông tư hạt giống vào Catalog (idempotent).
    - `GET/POST /api/admin/legal-graph/relations` & `DELETE /api/admin/legal-graph/relations/{id}`: xem/thêm/xóa quan hệ thủ công.
  - `frontend/src/pages/ChatPage.tsx` & `frontend/src/pages/DataPage.tsx`:
    - Hiển thị badge/block **"Văn bản hướng dẫn & sửa đổi liên quan"** trong kết quả tra cứu và trang chi tiết văn bản.

## 3. Tiêu chí nghiệm thu (Definition of Done)
- [ ] Bảng `document_relations` tự khởi tạo sạch trên SQLite cũ mà không lỗi migration.
- [ ] `config/seed_sublaws.yaml` có ≥ 20 Nghị định/Thông tư trọng điểm gắn trực tiếp với các Luật gốc.
- [ ] `legal_graph_service.py` trích xuất được quan hệ từ văn bản đã crawl, resolve `target_document_id` không trùng lặp (idempotent).
- [ ] `LegalPostProcessor.find_related_documents()` trả về danh sách văn bản liên quan thực từ DB và gắn cảnh báo `amended_by` / `replaced_by`.
- [ ] `pytest` toàn bộ test cũ + unit test mới cho `legal_graph_service` và `LegalPostProcessor` đều pass 100%.
- [ ] Frontend build `npm run build` sạch lỗi TypeScript.
