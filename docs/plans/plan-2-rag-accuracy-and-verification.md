# Plan 2: Nâng độ chính xác RAG, Multi-hop Tool-use & Kiểm chứng Trích dẫn

## 1. Mục tiêu
Giảm thiểu tối đa rủi ro trả lời sai, thiếu căn cứ hoặc tính nhầm con số khi người dân đặt câu hỏi tình huống pháp lý phức tạp:
1. **Citation Verification / Grounding Check (Hậu kiểm chống ảo giác):** Kiểm tra tự động câu trả lời LLM đối chiếu với các Điều/Khoản đã truy hồi (kiểm tra số Điều/Khoản có tồn tại trong context, kiểm tra mốc số liệu quan trọng: ngày, tháng, %, mức tiền). Gắn nhãn độ tin cậy (`verified` / `partial` / `unverified`) và cảnh báo nếu phát hiện trích dẫn ngoài nguồn.
2. **Legal Calculator Tools (Tool-use tính toán pháp lý chính xác):** Thay vì để LLM tự cộng trừ dễ sai, cung cấp các hàm Python chuẩn hóa:
   - Tính trợ cấp thôi việc / trợ cấp mất việc làm (BLLĐ 2019).
   - Tính thuế Thu nhập cá nhân theo biểu lũy tiến từng phần & giảm trừ gia cảnh.
   - Tính lãi suất vay tối đa (Điều 468 BLDS 2015) và án phí dân sự sơ thẩm.
3. **Clarifying Questions (Hỏi lại thông minh khi thiếu dữ kiện):** Khi câu hỏi thiếu điều kiện quyết định (vd: loại hợp đồng lao động, thời gian đóng BHXH, khu vực đất), hệ thống trả lời khung quy định chung + đề xuất 2–3 câu hỏi làm rõ có thể bấm chọn nhanh trên UI.
4. **Multi-hop Retrieval nâng cao:** Tối ưu tách truy vấn phức hợp liên ngành (vd: Lao động + BHXH) và kết hợp quan hệ Legal Graph từ Plan 1 để kéo thêm Nghị định hướng dẫn vào tập ứng viên rerank.
5. **Golden Evaluation Benchmark mở rộng:** Bộ đánh giá chuẩn hóa ≥ 100 câu hỏi đời thực (có ground-truth văn bản + Điều/Khoản + mức độ khó) chạy tự động bằng script để đo Hit@5, MRR, Citation Precision và Grounding Rate sau mỗi lần chỉnh sửa.

## 2. Phạm vi thay đổi theo module
- **Backend:**
  - `backend/app/retrieval/citation_verifier.py`: module kiểm chứng trích dẫn & đối chiếu mốc số liệu sau khi LLM sinh câu trả lời.
  - `backend/app/retrieval/legal_calculators.py`: bộ công cụ tính toán pháp lý thuần Python (có unit test từng công thức) + router nhận diện intent tính toán.
  - `backend/app/retrieval/clarifier.py`: phát hiện thiếu dữ kiện và sinh gợi ý câu hỏi làm rõ (`clarifying_questions`).
  - `backend/app/services/rag_service.py`: tích hợp calculator context + citation verification vào luồng SSE (`meta` event trả thêm `verification`, `calculations`, `clarifying_questions`).
  - `backend/scripts/eval_golden_rag.py` + `config/golden_eval_100.yaml`: benchmark 100 câu hỏi đời thực.
- **Frontend:**
  - `frontend/src/pages/ChatPage.tsx`: hiển thị huy hiệu **Đã đối chiếu trích dẫn**, thẻ kết quả tính toán chi tiết (nếu có), và các chip bấm nhanh cho câu hỏi làm rõ.

## 3. Tiêu chí nghiệm thu
- [ ] Citation Verifier phát hiện 100% trường hợp trích dẫn số Điều không tồn tại trong context trên bộ test mẫu.
- [ ] 4 công cụ tính toán pháp lý có unit test bao phủ trường hợp biên (`pytest` pass).
- [ ] Golden Eval đạt Recall@5 ≥ 85% và Citation Grounding ≥ 95%.
- [ ] Thời gian phản hồi tổng (TTFT) không tăng quá 200ms so với hiện tại.
