# Kiến trúc Training & Đánh giá ML cho LegalVN (Không Fine-tune LLM LoRA)

> **Mục tiêu tài liệu:** Phân tích bài bản các bài toán Machine Learning / Training có giá trị thực tế cao nhất cho hệ thống tra cứu pháp luật **LegalVN** dựa trên dữ liệu hiện có (`~1.860` văn bản, `~200.000` chunks, bảng `labels`, `QueryAuditLog`, `ChatFeedback`), **không dùng LLM LoRA fine-tuning**, kèm thiết kế pipeline, cơ chế chống data leakage và kế hoạch đánh giá định lượng.

---

## 1. Hiện trạng hệ thống & Lý do chưa dùng Training trước đây

Ở giai đoạn MVP → Production hiện tại, LegalVN đạt **Recall@5 = 93.33%**, **MRR = 0.8972** (trên 60 câu hỏi đời thường) và **100% Calculator Exact Accuracy (15/15)** nhờ kiến trúc **Zero-shot Pretrained + Hybrid Engineering**:
- **Retrieval:** `intfloat/multilingual-e5-small` (pretrained) + `FAISS` + `BM25` + `RRF` + `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` (pretrained).
- **Labeling:** Rule-based keyword dictionary (`backend/app/pipeline/label.py`) + tùy chọn gọi LLM batch.
- **Generation & Grounding:** Gemini API + Citation Verifier + Calculator Fast-Path + Draft Lifecycle Guard.

Tuy nhiên, đo đạc thực tế bộc lộ **3 điểm nghẽn rõ rệt mà Training & Model Optimization giải quyết trực tiếp**:
1. **Khoảng cách ngôn ngữ đời thường ↔ ngôn ngữ pháp lý (Domain Shift):** Pretrained `multilingual-e5-small` chưa được tối ưu riêng cho văn phong pháp luật Việt Nam (ví dụ: *"đuổi việc không báo trước"* ↔ *"đơn phương chấm dứt hợp đồng lao động trái pháp luật"*, *"sổ đỏ"* ↔ *"Giấy chứng nhận quyền sử dụng đất"*). Hiện phải bù bằng LLM Query Rewrite (tốn thêm ~1–4s latency).
2. **Gán nhãn Rule-based cứng nhắc:** `DOMAIN_KEYWORDS` và `CLAUSE_TYPE_RULES` dễ phân loại sai khi một Điều luật chứa từ khóa giao thoa (ví dụ: điều luật hình sự nhắc tới *"hợp đồng"* hoặc điều luật hành chính nhắc tới *"bồi thường"*), và không có xác suất được hiệu chuẩn (*calibrated probability*).
3. **Nút thắt tốc độ Inference trên CPU:** Cross-Encoder PyTorch FP32 tốn trung bình **~8.2 giây** trên CPU cho top-8 ứng viên (theo `eval/results/full.json`), chiếm >60% tổng latency truy vấn.

---

## 2. Vì sao KHÔNG dùng Fine-tune LLM (LoRA) cho bài toán pháp luật?

Trong kỹ thuật AI cho hệ thống pháp lý (Legal AI), việc chọn **KHÔNG fine-tune LLM bằng LoRA** là một quyết định kiến trúc có chủ đích:

| Tiêu chí | Fine-tune LLM (LoRA) | Domain-Adapted Retrieval + Verified RAG (LegalVN) |
|---|---|---|
| **Tính cập nhật pháp luật** | Luật/Nghị định sửa đổi liên tục (vd: Luật Đất đai 2024, NĐ 168/2024). Kiến thức đóng băng trong weights nhanh lỗi thời, phải train lại toàn bộ. | Cập nhật văn bản mới vào SQLite + FAISS là có hiệu lực tức thì, giữ lịch sử hiệu lực theo thời gian. |
| **Kiểm soát Hallucination** | Dễ "trộn" điều khoản cũ và mới trong trọng số, bịa số Điều/mức phạt. | Bắt buộc trả lời dựa trên context truy hồi + **Citation Verifier** hậu kiểm + **Calculator** tính toán chính xác 100%. |
| **Chi phí & Khả năng vận hành** | Cần GPU VRAM lớn để host model riêng (7B–14B), không thể chạy trên hạ tầng giá rẻ/CPU. | Embedding & Reranker nhỏ (~118M params) chạy tốt trên CPU (đặc biệt khi quantize **ONNX INT8**); LLM dùng API linh hoạt. |

**Kết luận kiến trúc:** Tài nguyên training nên tập trung vào **Representation Learning (Embedding / Reranker)** và **Lightweight Supervised Classifiers**, nơi mô hình nhỏ học đặc trưng miền pháp lý Việt Nam, chạy siêu nhanh trên CPU và trực tiếp kéo chất lượng RAG lên.

---

## 3. Bốn hướng Training thực tế trên dữ liệu sẵn có của LegalVN

### Hướng 1: Bi-Encoder Embedding Fine-tuning (`intfloat/multilingual-e5-small`)
- **Mục tiêu:** Đưa vector của câu hỏi đời thường và Điều luật đích lại gần nhau trong không gian embedding 384-dim, giảm phụ thuộc vào bước LLM Query Rewrite.
- **Dữ liệu huấn luyện (tự tạo từ DB thực + eval sets):**
  - **Cặp Positive `(query, positive_passage)`:**
    1. Câu hỏi đời thường đã gắn `relevant_articles` từ `eval/dataset_draft.jsonl`.
    2. Câu hỏi tự tổng hợp theo mẫu cấu trúc từ tiêu đề Điều (`tieu_de`) + tên văn bản (`ten`) + lĩnh vực (`linh_vuc`) trong bảng `legal_nodes` & `documents` (vd: *"Quy định về [tiêu đề Điều] theo [tên Luật]?"* → nội dung Điều đó).
  - **Hard Negatives `(hard_negative_passage)`:**
    - Không chỉ dùng in-batch random negatives (quá dễ). Lấy **cùng bộ luật / khác Điều** hoặc **top BM25 lexical overlap nhưng sai Điều** làm hard negative để ép model phân biệt sắc thái giữa các Điều rất gần nhau (vd: Điều 35 vs Điều 36 BLLĐ 2019).
- **Hàm mất mát (Loss):** `MultipleNegativesRankingLoss` (InfoNCE / Contrastive Loss) với prefix chuẩn E5 (`"query: "` và `"passage: "`).
- **Đánh giá:** `InformationRetrievalEvaluator` đo `Recall@5`, `MRR@10`, `NDCG@10` trên tập validation/test **trước vs sau fine-tune**.
- **Triển khai trong repo:**
  - `backend/training/build_embedding_dataset.py` — trích xuất & chia tập train/val/test chống leakage.
  - `backend/training/train_embedding_e5.py` — training script hỗ trợ `--smoke-test` (CPU) và full training (GPU).
  - `backend/scripts/colab_finetune_e5_legal.ipynb` — notebook chạy miễn phí trên Google Colab T4 GPU.

### Hướng 2: Supervised Legal Clause & Domain Classifier (Huấn luyện trực tiếp trên CPU!)
- **Mục tiêu:** Huấn luyện 2 bộ phân loại có giám sát chạy trong **< 2ms/Điều** trên CPU, tích hợp thẳng vào `backend/app/pipeline/label.py`:
  1. **Clause Type Classifier (`loai_dieu_khoan`):** phân loại Điều luật vào 9 nhóm chuẩn (*Định nghĩa*, *Hành vi bị nghiêm cấm*, *Chế tài / Xử phạt*, *Quyền*, *Nghĩa vụ / Trách nhiệm*, *Thủ tục / Hồ sơ*, *Phạm vi & Đối tượng áp dụng*, *Điều khoản thi hành*, *Quy định chung*).
  2. **Legal Domain Classifier (`linh_vuc`):** phân loại văn bản/Điều luật vào 14 lĩnh vực pháp lý dựa trên văn bản thực thay vì chỉ soi từ khóa tiêu đề.
- **Kiến trúc mô hình:** `TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, min_df=2)` + `CalibratedClassifierCV(LinearSVC(class_weight="balanced"), cv=3)` (Platt/Sigmoid calibration để trả về xác suất tin cậy `[0, 1]`).
- **Vì sao chọn LinearSVC + TF-IDF thay vì PhoBERT cho tác vụ này?**
  - Với văn bản pháp luật có hệ từ vựng chuyên ngành sắc nét (bigrams như *"bị nghiêm cấm"*, *"phạt tiền từ"*, *"hồ sơ gồm"*), TF-IDF + LinearSVC đạt **Macro-F1 ~0.88–0.95**, train trên 20.000+ Điều chỉ mất **~10 giây trên CPU**, kích thước artifact chỉ vài MB, và inference **< 2ms** — cực kỳ phù hợp để chạy trong pipeline crawl/label ở production.
- **Tích hợp thực tế:** Lưu model vào `data/models/legal_clause_classifier.joblib`, tích hợp hàm `predict_labels_ml()` vào `backend/app/pipeline/label.py` với `source="ml_model"` (fallback an toàn về `rule` nếu chưa có model file).

### Hướng 3: Cross-Encoder Reranker Optimization (ONNX Runtime + INT8 Quantization & Fine-tuning)
- **Tối ưu Inference ngay lập tức (Ý 2):**
  - Export `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` từ PyTorch sang **ONNX FP32** và lượng tử hóa động (**Dynamic INT8 Quantization** qua `onnxruntime.quantization.quantize_dynamic`) thành `data/models/reranker_onnx/model_int8.onnx`.
  - Tích hợp `backend: auto | onnx | torch` vào `backend/app/retrieval/reranker.py` và `config/retrieval.yaml`.
  - Đo thực tế CPU latency (`p50`, `p95`) và độ bảo toàn chất lượng xếp hạng (**Top-5 Overlap**, **Spearman Rank Correlation**) giữa PyTorch FP32 vs ONNX FP32 vs ONNX INT8.
- **Fine-tuning Cross-Encoder (mở rộng trên GPU):** Dùng chính bộ triplets `(query, pos, hard_neg)` ở Hướng 1 để train Cross-Encoder với `BinaryCrossEntropyLoss` (hoặc `MarginMSELoss` distill từ model lớn hơn như `BAAI/bge-reranker-v2-m3`).

### Hướng 4: Feedback-Driven Hard-Negative Mining Flywheel (Vòng lặp tự học Production)
Hệ thống đã có sẵn 2 bảng telemetry quý giá trong DB (`QueryAuditLog` và `ChatFeedback`):
- Mỗi khi người dùng bấm **👎 Chưa chính xác** (`ChatFeedback.rating == -1`), hệ thống lưu lại `query`, `retrieved_chunk_ids`, `answer`.
- Các chunk được trả về trong phiên bị 👎 (nhưng không được người dùng xác nhận) là **hard negatives thực tế từ production**.
- Kết hợp với các truy vấn có `rerank_score` thấp trong `QueryAuditLog` → định kỳ (hàng tuần/tháng) xuất thành queue review → bổ sung vào `data/training/` → retrain Embedding & Classifier.

---

## 4. Thiết kế Chống Data Leakage & Chiến lược Chia tập (Split Strategy)

Để kết quả đánh giá đáng tin cậy (không bị "học thuộc đáp án"):
1. **Holdout bất khả xâm phạm:** Toàn bộ `config/golden_eval_100.yaml` (100 câu hỏi chuẩn) **KHÔNG BAO GIỜ** được đưa vào tập `train` của Embedding hay Reranker — chỉ dùng làm tập test cuối cùng.
2. **Group-aware Split cho Classifier:** Chia train/test (80/20) theo `stratify` hoặc nhóm theo `document_id` để kiểm tra khả năng tổng quát hóa sang **văn bản luật mới chưa từng thấy**, không để các Điều của cùng một văn bản lọt sang cả train và test khi đo generalization.
3. **Deduplication:** Loại bỏ câu hỏi trùng lặp (chuẩn hóa lowercase + bỏ khoảng trắng thừa) trước khi tách `train / val / test`.

---

## 5. Khung Đánh giá Toàn diện (Retrieval + Classification + Generation + Latency)

| Tầng đánh giá | Script | Output Report | Chỉ số cốt lõi |
|---|---|---|---|
| **Retrieval** | `eval/run_eval.py`, `eval/run_plan2_eval.py` | `eval/results/full.json`, `plan2_after.json` | `Recall@5`, `MRR`, `Multi-hop Recall@5` |
| **Classification (ML)** | `backend/training/train_legal_classifier.py` | `eval/results/classifier_eval.json` | `Accuracy`, `Macro-F1`, `Weighted-F1`, `Inference ms` |
| **Embedding Fine-tune** | `backend/training/train_embedding_e5.py` | `eval/results/embedding_finetune_eval.json` | Before vs After `Recall@5`, `MRR@10`, `NDCG@10` |
| **Reranker Speedup** | `backend/training/export_onnx_reranker.py` | `eval/results/reranker_benchmark.json` | `p50/p95 ms`, `Speedup x`, `Top-5 Overlap`, `Spearman rho` |
| **Generation & Grounding** | `eval/run_generation_eval.py` | `eval/results/generation_eval.json` | `Faithfulness Score`, `Hallucination Rate`, `Citation Precision`, `Abstention Accuracy` |
