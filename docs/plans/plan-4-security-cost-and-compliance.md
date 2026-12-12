# Plan 4: Bảo mật, Kiểm soát Chi phí API & Tuân thủ Nghị định 13/2023/NĐ-CP

## 1. Mục tiêu
Đảm bảo hệ thống đủ an toàn để mở public cho nhiều người dùng mà không bị lạm dụng đốt API, không rò rỉ dữ liệu cá nhân và có cơ chế giám sát chất lượng liên tục:
1. **Rate Limiting & Quota theo User/IP:** Giới hạn số lượt hỏi/phút và số lượt/ngày cho khách vãng lai (theo IP) và người dùng đã đăng nhập Google (theo `user_id`), trả HTTP `429 Too Many Requests` kèm thông báo tiếng Việt thân thiện và header `Retry-After`.
2. **PII Redaction (Ẩn danh dữ liệu cá nhân theo Nghị định 13/2023/NĐ-CP):** Tự động phát hiện và che thông tin nhạy cảm trước khi gửi sang LLM bên thứ 3 (Gemini/Claude): số CCCD/CMND (9–12 số), SĐT Việt Nam, email, số tài khoản ngân hàng, biển số xe — đồng thời thông báo nhẹ cho người dùng biết dữ liệu cá nhân đã được bảo vệ.
3. **Prompt Injection Guard:** Lớp lọc nhẹ phát hiện các mẫu tấn công vượt rào (bỏ qua chỉ thị, ép lộ system prompt/API key, yêu cầu đóng vai ngoài phạm vi pháp luật).
4. **Feedback người dùng (👍 / 👎) & Admin Observability Dashboard:**
   - Cho phép người dùng đánh giá từng câu trả lời (`helpful` / `not_helpful`) kèm lý do (sai điều luật, văn bản hết hiệu lực, khó hiểu...).
   - Trang Admin hiển thị thống kê lượt hỏi, độ trễ trung bình/p95, tỉ lệ `out-of-scope`, danh sách câu trả lời bị báo sai để cải thiện dữ liệu.
5. **Quyền riêng tư dữ liệu (NĐ 13/2023):** Nút **"Xóa toàn bộ lịch sử trò chuyện"** cho người dùng đã đăng nhập.

## 2. Phạm vi thay đổi theo module
- **Database (`backend/app/models/db_models.py`):**
  - Bảng `ChatFeedback`: `id`, `message_id`, `session_id`, `user_id`, `rating` (`up` | `down`), `reason`, `comment`, `created_at`.
  - Bảng `QueryAuditLog`: `id`, `user_id`, `ip_hash`, `domain`, `latency_ms`, `citations_count`, `is_out_of_scope`, `pii_redacted`, `created_at` (không lưu PII thô).
- **Backend Security & Middleware:**
  - `backend/app/core/rate_limiter.py`: sliding-window rate limiter in-memory (có giao diện sẵn để sau này đổi sang Redis ở Plan 3).
  - `backend/app/core/pii_redactor.py`: regex + validator che CCCD, SĐT, email, STK ngân hàng, trả về `(redacted_text, detected_types)`.
  - `backend/app/core/prompt_guard.py`: bộ lọc prompt injection có test case rõ ràng.
- **API:**
  - `POST /api/chat/feedback`: gửi đánh giá 👍/👎.
  - `DELETE /api/chat/sessions` (auth): xóa toàn bộ lịch sử của user hiện tại.
  - `GET /api/admin/observability`: trả metrics latency, out-of-scope rate, feedback summary và danh sách câu bị báo lỗi.
- **Frontend:**
  - Nút 👍/👎 + modal báo sai nhẹ trên từng câu trả lời trong `ChatPage.tsx`.
  - Bảng giám sát chất lượng RAG & Feedback trong trang `DashboardPage.tsx`.

## 3. Tiêu chí nghiệm thu
- [ ] Gửi vượt ngưỡng rate limit trả `429` đúng cấu hình, không gọi sang LLM API.
- [ ] PII Redactor che 100% CCCD, SĐT, email trong bộ test và không làm hỏng số hiệu văn bản luật (`45/2019/QH14`, `168/2024/NĐ-CP`).
- [ ] Người dùng bấm 👍/👎 lưu vào DB và hiển thị realtime trên Admin Dashboard.
- [ ] `pytest` pass đầy đủ cho rate limiter, PII redactor, prompt guard và feedback API.
