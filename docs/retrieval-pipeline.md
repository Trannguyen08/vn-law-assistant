# Tài liệu Pipeline Truy hồi Ngữ nghĩa (Semantic Retrieval) — LegalVN

## 1. Tổng quan kiến trúc

Tầng truy hồi ngữ nghĩa được thiết kế để hiểu câu hỏi theo **văn nói đời thường** của người Việt (vd: *"sếp đuổi việc không báo trước thì sao"*) và ánh xạ chính xác tới các điều khoản pháp luật tương ứng (*"đơn phương chấm dứt hợp đồng lao động"*, *"thời hạn báo trước"*), đồng thời vẫn giữ khả năng khớp chính xác số Điều / số hiệu văn bản nhờ Hybrid Search (FAISS + BM25 + RRF).

```mermaid
flowchart TD
    Q["Câu hỏi người dùng + Lịch sử hội thoại"] --> QU["1. Query Understanding (Gemini + Từ điển đồng nghĩa)"]
    QU -->|"Rewrite pháp lý + Multi-query + Sub-queries + Domain routing"| HS["2. Hybrid Search (FAISS Semantic + BM25 + RRF k=60)"]
    HS -->|"Top 30 ứng viên"| RR["3. Cross-Encoder Reranker"]
    RR -->|"Top 5-6 ứng viên"| LP["4. Legal Post-Processor (Hiệu lực + Mở rộng Điều cha)"]
    LP -->|"Ngữ cảnh + Cảnh báo hiệu lực"| GEN["5. Grounded LLM Generation (Gemini / Claude / Extractive)"]
    GEN --> ANS["Câu trả lời kèm Trích dẫn Điều/Khoản + Lưu ý tham khảo"]
```

Toàn bộ tham số (chế độ `semantic` / `legacy`, tên model, top-k, trọng số RRF, bật/tắt từng bước, ngưỡng phân loại lĩnh vực, timeout) được cấu hình tập trung tại [`config/retrieval.yaml`](../config/retrieval.yaml). Code tìm kiếm cũ (`LegalSearchIndex`) vẫn được giữ nguyên sau cờ `mode: legacy` để dễ so sánh và rollback.

---

## 2. Chi tiết các thành phần

| Thành phần | File | Chức năng chính |
| :--- | :--- | :--- |
| Config loader | `backend/app/retrieval/config.py`, `config/retrieval.yaml` | Nạp toàn bộ tham số, chọn thiết bị `auto/cuda/cpu`, không hard-code |
| Structural Chunker | `backend/app/retrieval/chunker.py`, `backend/scripts/reindex.py` | Chia theo `Điều → Khoản → Điểm`, lưu `structure_path`, `parent_chunk_id`, `embed_text` có tiền tố ngữ cảnh (giữ nguyên `content` gốc), idempotent |
| Vector Store | `backend/app/retrieval/vector_store.py` | `intfloat/multilingual-e5-small` (tự thêm `"query: "` / `"passage: "`), lưu FAISS `IndexFlatIP` tại `data/index/` (gitignored) |
| Hybrid Retriever | `backend/app/retrieval/hybrid_retriever.py` | Kết hợp FAISS + BM25 pre-tokenized bằng RRF (`k=60`), hỗ trợ multi-query RRF & filter metadata |
| Reranker | `backend/app/retrieval/reranker.py` | Cross-encoder (`cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`, cấu hình được sang `BAAI/bge-reranker-v2-m3` trên GPU) chấm lại top-30 → top-6 |
| Query Understanding | `backend/app/retrieval/query_understanding.py`, `config/legal_synonyms.yaml` | Gộp history, rewrite pháp lý, multi-query (3 câu), phân loại lĩnh vực theo ngưỡng tin cậy, tách câu phức hợp, mở rộng từ điển đồng nghĩa, JSON schema Pydantic + fallback an toàn |
| Legal Post-Processor | `backend/app/retrieval/legal_postprocessor.py` | Ưu tiên văn bản còn hiệu lực, gắn cảnh báo văn bản hết hiệu lực / hết hiệu lực một phần, kéo kèm Điều cha cho Khoản/Điểm, hook quan hệ văn bản |
| Grounded RAG | `backend/app/services/rag_service.py` | Prompt bắt buộc trích dẫn từ ngữ cảnh, từ chối khi không đủ căn cứ, luôn kèm cảnh báo hiệu lực & lưu ý tham khảo, log độ trễ từng bước |

---

## 3. Kết quả đánh giá thực nghiệm (`eval/dataset_draft.jsonl`, N = 60 câu văn nói)

| Cấu hình | Recall@5 | Recall@10 | MRR | Độ trễ TB (ms) | Miss@10 |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `baseline` (BM25 cũ) | 0.7167 | 0.7833 | 0.6515 | 1140.5 | 13 |
| `hybrid` (FAISS + BM25 + RRF) | 0.8667 | 0.8667 | 0.8097 | 644.1 | 8 |
| `rerank` (+ Cross-Encoder) | 0.9000 | 0.9000 | 0.8542 | 8060.0 | 6 |
| `full` (+ Query Understanding + Synonyms) | **0.9333** | **0.9333** | **0.8972** | 13497.5 | **4** |

### Độ trễ trung bình từng bước trên `full` pipeline (CPU-only PyTorch)
- `rewrite_ms` (Gemini `gemini-3.1-flash-lite` + từ điển): ~4065 ms (bao gồm một vài lần retry/timeout mạng)
- `search_ms` (Multi-query FAISS + BM25 + RRF): ~1191 ms
- `rerank_ms` (Cross-Encoder top-30 trên CPU): ~8241 ms *(sẽ giảm xuống ~150–300 ms khi cài PyTorch CUDA cho RTX 3050)*
- `postprocess_ms` (Hiệu lực + mở rộng Điều cha): ~0.5 ms

---

## 4. Hướng dẫn chạy

### 4.1. Re-index (idempotent — chạy nhiều lần không trùng)
```powershell
$env:PYTHONPATH = "backend"
.\backend\.venv\Scripts\python.exe backend\scripts\reindex.py
```

### 4.2. Chạy đánh giá (Evaluation)
```powershell
$env:PYTHONPATH = "backend"
.\backend\.venv\Scripts\python.exe eval\run_eval.py --mode baseline --out eval\results\baseline.json
.\backend\.venv\Scripts\python.exe eval\run_eval.py --mode hybrid   --out eval\results\hybrid.json
.\backend\.venv\Scripts\python.exe eval\run_eval.py --mode rerank   --out eval\results\rerank.json
.\backend\.venv\Scripts\python.exe eval\run_eval.py --mode full     --out eval\results\full.json
.\backend\.venv\Scripts\python.exe eval\run_eval.py --compare
```

### 4.3. Chạy Chatbot & Kiểm thử
```powershell
# Chạy unit & e2e tests (offline)
$env:PYTHONPATH = "backend"
.\backend\.venv\Scripts\python.exe -m pytest backend\tests -k "not live_crawl" -v

# Chạy Backend API
Set-Location backend
.\.venv\Scripts\uvicorn.exe app.main:app --reload --port 8000

# Chạy Frontend (terminal khác)
Set-Location frontend
npm run dev
```

---

## 5. Đề xuất phát triển tiếp
1. **Bổ sung bảng quan hệ văn bản (`document_relations`)**: Schema `documents` hiện tại chưa lưu quan hệ `amended_by` (sửa đổi, bổ sung), `guided_by` (nghị định/thông tư hướng dẫn), `replaced_by` (thay thế). Khi bổ sung bảng `document_relations(source_doc_id, target_doc_id, relation_type)` và crawl metadata quan hệ từ `vbpl.vn`, chỉ cần cài đặt hàm `LegalPostProcessor.find_related_documents()`.
2. **Bật PyTorch CUDA trên RTX 3050**: Cài `torch` bản `cu121`/`cu124` trong `backend/.venv` sẽ giảm độ trễ `rerank_ms` từ ~8s xuống <0.3s và cho phép nâng model trong `config/retrieval.yaml` lên `BAAI/bge-m3` + `BAAI/bge-reranker-v2-m3`.
3. **Khử trùng văn bản trong DB**: Hiện `data/app.db` có 2 bản ghi trùng cho Luật Đất đai 2024 (`doc_7` bản demo 4 điều và `doc_17` bản đầy đủ 260 điều). Gộp/xóa bản demo rút gọn khi đã crawl đủ bản VBPL sẽ tăng thêm MRR.
4. **Duyệt lại bộ `eval/dataset_draft.jsonl`**: Bộ 60 câu hiện đang là bản nháp sinh bằng LLM (`is_draft: true`), cần rà soát lại các câu hỏi trỏ vào `Điều 1` (Phạm vi điều chỉnh) thay vì điều nội dung cụ thể.
