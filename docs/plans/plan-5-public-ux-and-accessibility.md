# Plan 5: Trải nghiệm Người dân Phổ thông (UX, OCR Hợp đồng & Giọng nói)

## 1. Mục tiêu
Biến công cụ tra cứu luật vốn mang tính chuyên môn thành trợ lý dễ dùng cho mọi tầng lớp người dân (kể cả người không rành luật hoặc lớn tuổi):
1. **Cấu trúc câu trả lời 3 tầng "dễ hiểu cho người thường":**
   - **Tầng 1 — Tóm tắt ngắn gọn (2–3 dòng):** Trả lời thẳng "Được hay không / Phạt bao nhiêu / Cần làm gì".
   - **Tầng 2 — Căn cứ pháp lý chi tiết:** Trích dẫn Điều/Khoản + highlight + link văn bản gốc.
   - **Tầng 3 — Các bước nên làm tiếp theo:** Checklist hành động thực tế (hồ sơ cần chuẩn bị, cơ quan nộp đơn, thời hiệu khiếu nại).
2. **Tải ảnh / PDF tài liệu để phân tích (OCR + Đối chiếu luật):**
   - Người dùng tải lên ảnh chụp hoặc file PDF (hợp đồng lao động, hợp đồng thuê nhà, biên bản xử phạt) ngay trong khung chat.
   - Hệ thống trích xuất văn bản (PDF text layer + OCR fallback), che PII tự động (từ Plan 4), sau đó dùng RAG đối chiếu các điều khoản đáng chú ý hoặc bất lợi so với luật hiện hành.
3. **Nhập câu hỏi bằng giọng nói (Speech-to-Text tiếng Việt):**
   - Tích hợp Web Speech API (`vi-VN`) trực tiếp trên trình duyệt (không tốn phí server, hoạt động mượt trên Chrome/Edge) với nút micro bấm-để-nói ngay trong ô nhập liệu.
4. **Chế độ hiển thị thân thiện & Thư viện tình huống đời sống:**
   - Nhóm câu hỏi gợi ý theo chủ đề đời sống (Đi làm & Lương thưởng, Thuê/Mua nhà đất, Giao thông, Hôn nhân gia đình, Kinh doanh nhỏ).
   - Tùy chọn phóng to cỡ chữ (A / A+) cho người lớn tuổi và nút sao chép/chia sẻ tóm tắt sạch đẹp.

## 2. Phạm vi thay đổi theo module
- **Backend:**
  - `backend/app/services/document_upload_service.py`: trích xuất văn bản từ PDF (`pypdf`/`pdfplumber`) và ảnh (hỗ trợ OCR fallback nếu cài `tesseract`/Vision API), kiểm tra kích thước & định dạng file an toàn (`≤ 5MB`, chỉ nhận `pdf/png/jpg/webp`).
  - `backend/app/api/chat.py`: endpoint `POST /api/chat/analyze-file` trả về nội dung đã trích xuất + phân tích đối chiếu điều luật liên quan.
  - `backend/app/services/rag_service.py`: cập nhật system prompt chuẩn hóa đầu ra 3 tầng (*Tóm tắt ngắn gọn → Căn cứ pháp lý → Gợi ý hành động*).
- **Frontend:**
  - `frontend/src/components/VoiceInputButton.tsx`: nút micro dùng Web Speech API (`vi-VN`) có trạng thái đang ghi âm & xử lý trình duyệt không hỗ trợ.
  - `frontend/src/components/FileAnalyzeButton.tsx`: nút đính kèm ảnh/PDF hợp đồng ngay thanh chat.
  - `frontend/src/pages/ChatPage.tsx`: cập nhật màn hình chào theo nhóm tình huống đời sống, nút chỉnh cỡ chữ A/A+, hiển thị rõ 3 tầng câu trả lời.

## 3. Tiêu chí nghiệm thu
- [ ] Upload PDF hợp đồng mẫu ≤ 5MB trích xuất được văn bản và trả về phân tích kèm trích dẫn Điều/Khoản phù hợp; file quá dung lượng hoặc sai định dạng bị chặn với HTTP `400/413`.
- [ ] Nút giọng nói hoạt động ổn định trên Chrome (`vi-VN`), fallback ẩn/thông báo nhẹ nếu trình duyệt không hỗ trợ.
- [ ] Câu trả lời RAG nhất quán theo cấu trúc 3 tầng dễ đọc; test E2E trên trình duyệt xác nhận hiển thị gọn gàng trên cả desktop và mobile.
