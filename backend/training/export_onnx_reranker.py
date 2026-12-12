"""Export Cross-Encoder Reranker to ONNX FP32 & Dynamic INT8 and benchmark on CPU.

Exports `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` to:
- `data/models/reranker_onnx/model.onnx`      (FP32)
- `data/models/reranker_onnx/model_int8.onnx` (Dynamic INT8 quantized)

Then benchmarks PyTorch FP32 vs ONNX FP32 vs ONNX INT8 on realistic Vietnamese legal
query-passage batches (matching `config/retrieval.yaml`: input_top_k=8, max_length=256),
recording p50/p95 latency, speedup factor, model size reduction, Top-5 overlap, and
Spearman rank correlation to `eval/results/reranker_benchmark.json`.

Usage:
    python backend/training/export_onnx_reranker.py
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

import numpy as np
import onnxruntime as ort
import torch
from onnxruntime.quantization import QuantType, quantize_dynamic
from scipy.stats import spearmanr
from transformers import AutoModelForSequenceClassification, AutoTokenizer

ROOT_DIR = Path(__file__).resolve().parents[2]


BENCHMARK_QUERIES: List[Tuple[str, List[str]]] = [
    (
        "Thời gian thử việc tối đa theo Bộ luật Lao động 2019 là bao lâu?",
        [
            "Bộ luật Lao động 2019 > Điều 25. Thời gian thử việc: Không quá 180 ngày đối với công việc của người quản lý doanh nghiệp; không quá 60 ngày đối với công việc có chức danh nghề nghiệp cần trình độ chuyên môn, kỹ thuật từ cao đẳng trở lên; không quá 30 ngày đối với trung cấp; không quá 06 ngày làm việc đối với công việc khác.",
            "Bộ luật Lao động 2019 > Điều 26. Tiền lương thử việc: Tiền lương của người lao động trong thời gian thử việc do hai bên thỏa thuận nhưng ít nhất phải bằng 85% mức lương của công việc đó.",
            "Bộ luật Lao động 2019 > Điều 24. Thử việc: Người sử dụng lao động và người lao động có thể thỏa thuận nội dung thử việc ghi trong hợp đồng lao động hoặc thỏa thuận về thử việc bằng việc giao kết hợp đồng thử việc.",
            "Bộ luật Lao động 2019 > Điều 27. Kết thúc thời gian thử việc: Khi kết thúc thời gian thử việc, người sử dụng lao động phải thông báo kết quả thử việc cho người lao động.",
            "Bộ luật Lao động 2019 > Điều 35. Quyền đơn phương chấm dứt hợp đồng lao động của người lao động: Báo trước ít nhất 45 ngày nếu làm việc theo hợp đồng không xác định thời hạn.",
            "Bộ luật Lao động 2019 > Điều 113. Nghỉ hằng năm: Người lao động làm việc đủ 12 tháng cho một người sử dụng lao động thì được nghỉ hằng năm 12 ngày làm việc.",
            "Luật Bảo hiểm xã hội 2024 > Điều 2. Đối tượng tham gia bảo hiểm xã hội bắt buộc bao gồm người làm việc theo hợp đồng lao động không xác định thời hạn, có thời hạn từ đủ 01 tháng trở lên.",
            "Bộ luật Dân sự 2015 > Điều 385. Khái niệm hợp đồng: Hợp đồng là sự thỏa thuận giữa các bên về việc xác lập, thay đổi hoặc chấm dứt quyền, nghĩa vụ dân sự.",
        ],
    ),
    (
        "Chạy xe máy vượt đèn đỏ bị phạt bao nhiêu tiền theo Nghị định 168?",
        [
            "Nghị định 168/2024/NĐ-CP > Điều 7. Xử phạt người điều khiển xe mô tô, xe gắn máy: Phạt tiền từ 4.000.000 đồng đến 6.000.000 đồng đối với hành vi không chấp hành hiệu lệnh của đèn tín hiệu giao thông (vượt đèn đỏ).",
            "Nghị định 168/2024/NĐ-CP > Điều 6. Xử phạt người điều khiển xe ô tô: Phạt tiền từ 18.000.000 đồng đến 20.000.000 đồng đối với người điều khiển xe ô tô không chấp hành hiệu lệnh đèn tín hiệu giao thông.",
            "Luật Trật tự, an toàn giao thông đường bộ 2024 > Điều 11. Chấp hành báo hiệu đường bộ: Tín hiệu đèn màu đỏ là cấm đi.",
            "Nghị định 168/2024/NĐ-CP > Điều 7. Phạt tiền từ 2.000.000 đồng đến 3.000.000 đồng đối với hành vi điều khiển xe mô tô có nồng độ cồn chưa vượt quá 50 miligam/100 mililít máu.",
            "Luật Xử lý vi phạm hành chính > Điều 23. Phạt tiền trong xử phạt vi phạm hành chính.",
            "Nghị định 168/2024/NĐ-CP > Điều 51. Trừ điểm giấy phép lái xe đối với các hành vi vi phạm nghiêm trọng trật tự an toàn giao thông.",
            "Luật Đường bộ 2024 > Điều 1. Phạm vi điều chỉnh về hoạt động đường bộ và quản lý nhà nước về hoạt động đường bộ.",
            "Bộ luật Hình sự 2015 > Điều 260. Tội vi phạm quy định về tham gia giao thông đường bộ gây thiệt hại nghiêm trọng.",
        ],
    ),
    (
        "Thủ tục đơn phương ly hôn và quyền nuôi con dưới 36 tháng tuổi?",
        [
            "Luật Hôn nhân và Gia đình 2014 > Điều 81. Việc trông nom, chăm sóc, nuôi dưỡng, giáo dục con sau khi ly hôn: Con dưới 36 tháng tuổi được giao cho mẹ trực tiếp nuôi, trừ trường hợp người mẹ không đủ điều kiện để trực tiếp trông nom, chăm sóc, nuôi dưỡng, giáo dục con.",
            "Luật Hôn nhân và Gia đình 2014 > Điều 56. Ly hôn theo yêu cầu của một bên: Khi vợ hoặc chồng yêu cầu ly hôn mà hòa giải tại Tòa án không thành thì Tòa án giải quyết cho ly hôn nếu có căn cứ về việc vợ, chồng có hành vi bạo lực gia đình hoặc vi phạm nghiêm trọng quyền, nghĩa vụ.",
            "Luật Hôn nhân và Gia đình 2014 > Điều 51. Quyền yêu cầu giải quyết ly hôn: Chồng không có quyền yêu cầu ly hôn trong trường hợp vợ đang có thai, sinh con hoặc đang nuôi con dưới 12 tháng tuổi.",
            "Luật Hôn nhân và Gia đình 2014 > Điều 59. Nguyên tắc giải quyết tài sản của vợ chồng khi ly hôn: Tài sản chung của vợ chồng được chia đôi nhưng có tính đến công sức đóng góp.",
            "Luật Hôn nhân và Gia đình 2014 > Điều 82. Nghĩa vụ, quyền của cha, mẹ không trực tiếp nuôi con sau khi ly hôn: Có nghĩa vụ cấp dưỡng cho con.",
            "Bộ luật Tố tụng dân sự 2015 > Điều 35. Thẩm quyền của Tòa án nhân dân cấp huyện trong giải quyết tranh chấp hôn nhân gia đình.",
            "Luật Hòa giải, đối thoại tại Tòa án 2020 > Điều 16. Quyền lựa chọn hòa giải trước khi thụ lý vụ án dân sự.",
            "Bộ luật Dân sự 2015 > Điều 651. Người thừa kế theo pháp luật gồm hàng thừa kế thứ nhất là vợ, chồng, cha đẻ, mẹ đẻ, con đẻ.",
        ],
    ),
    (
        "Điều kiện hưởng lương hưu theo Luật Bảo hiểm xã hội 2024 cần đóng tối thiểu bao nhiêu năm?",
        [
            "Luật Bảo hiểm xã hội 2024 > Điều 64. Đối tượng và điều kiện hưởng lương hưu: Người lao động khi nghỉ việc có thời gian đóng bảo hiểm xã hội bắt buộc từ đủ 15 năm trở lên và đủ tuổi nghỉ hưu theo quy định thì được hưởng lương hưu.",
            "Luật Bảo hiểm xã hội 2024 > Điều 66. Mức lương hưu hằng tháng: Đối với lao động nữ bằng 45% mức bình quân tiền lương làm căn cứ đóng BHXH tương ứng 15 năm đóng BHXH.",
            "Luật Bảo hiểm xã hội 2024 > Điều 70. Hưởng bảo hiểm xã hội một lần: Quy định các trường hợp được rút BHXH một lần đối với người bắt đầu tham gia trước và sau ngày 01/7/2025.",
            "Bộ luật Lao động 2019 > Điều 169. Tuổi nghỉ hưu trong điều kiện lao động bình thường được điều chỉnh theo lộ trình cho đến khi đủ 62 tuổi đối với lao động nam vào năm 2028 và đủ 60 tuổi đối với lao động nữ vào năm 2035.",
            "Luật Bảo hiểm xã hội 2024 > Điều 31. Tiền lương làm căn cứ đóng bảo hiểm xã hội bắt buộc.",
            "Luật Bảo hiểm xã hội 2024 > Điều 51. Thời gian hưởng chế độ khi sinh con là 06 tháng đối với lao động nữ.",
            "Luật Việc làm > Điều 49. Điều kiện hưởng trợ cấp thất nghiệp khi chấm dứt hợp đồng lao động.",
            "Luật Thuế thu nhập cá nhân > Điều 4. Thu nhập được miễn thuế gồm tiền lương hưu do Quỹ bảo hiểm xã hội chi trả.",
        ],
    ),
]


def export_reranker_to_onnx(
    model_name: str,
    output_dir: Path,
    *,
    max_length: int = 256,
    opset: int = 14,
) -> Tuple[Path, Path]:
    """Export HuggingFace Cross-Encoder to ONNX FP32 and Dynamic INT8."""
    output_dir.mkdir(parents=True, exist_ok=True)
    fp32_path = output_dir / "model.onnx"
    int8_path = output_dir / "model_int8.onnx"

    try:
        tokenizer = AutoTokenizer.from_pretrained(model_name, local_files_only=True)
        model = AutoModelForSequenceClassification.from_pretrained(model_name, local_files_only=True)
    except Exception:
        tokenizer = AutoTokenizer.from_pretrained(model_name)
        model = AutoModelForSequenceClassification.from_pretrained(model_name)

    model.eval()
    tokenizer.save_pretrained(str(output_dir))

    dummy = tokenizer(
        ["Thời gian thử việc tối đa là bao lâu?"],
        ["Điều 25 Bộ luật Lao động 2019 quy định thời gian thử việc."],
        padding=True,
        truncation=True,
        max_length=max_length,
        return_tensors="pt",
    )
    input_names = [k for k in ("input_ids", "attention_mask", "token_type_ids") if k in dummy]
    dummy_tuple = tuple(dummy[k] for k in input_names)
    dynamic_axes = {k: {0: "batch_size", 1: "seq_len"} for k in input_names}
    dynamic_axes["logits"] = {0: "batch_size"}

    with torch.no_grad():
        torch.onnx.export(
            model,
            dummy_tuple,
            str(fp32_path),
            input_names=input_names,
            output_names=["logits"],
            dynamic_axes=dynamic_axes,
            opset_version=opset,
            do_constant_folding=True,
            dynamo=False,
        )

    quantize_dynamic(
        model_input=str(fp32_path),
        model_output=str(int8_path),
        weight_type=QuantType.QInt8,
    )
    return fp32_path, int8_path


def _score_torch(
    model: Any,
    tokenizer: Any,
    query: str,
    docs: Sequence[str],
    max_length: int = 256,
) -> np.ndarray:
    enc = tokenizer(
        [query] * len(docs),
        list(docs),
        padding=True,
        truncation=True,
        max_length=max_length,
        return_tensors="pt",
    )
    with torch.no_grad():
        logits = model(**enc).logits.squeeze(-1).cpu().numpy()
    return np.asarray(logits, dtype=np.float32).reshape(-1)


def _score_onnx(
    session: ort.InferenceSession,
    tokenizer: Any,
    query: str,
    docs: Sequence[str],
    max_length: int = 256,
) -> np.ndarray:
    enc = tokenizer(
        [query] * len(docs),
        list(docs),
        padding=True,
        truncation=True,
        max_length=max_length,
        return_tensors="np",
    )
    valid_inputs = {inp.name for inp in session.get_inputs()}
    ort_inputs = {k: np.asarray(v, dtype=np.int64) for k, v in enc.items() if k in valid_inputs}
    logits = session.run(None, ort_inputs)[0]
    return np.asarray(logits, dtype=np.float32).reshape(-1)


def run_cpu_benchmark(
    model_name: str,
    fp32_path: Path,
    int8_path: Path,
    *,
    max_length: int = 256,
    repeats: int = 3,
) -> Dict[str, Any]:
    """Benchmark PyTorch FP32 vs ONNX FP32 vs ONNX INT8 on CPU."""
    try:
        tokenizer = AutoTokenizer.from_pretrained(str(fp32_path.parent), local_files_only=True)
        torch_model = AutoModelForSequenceClassification.from_pretrained(model_name, local_files_only=True)
    except Exception:
        tokenizer = AutoTokenizer.from_pretrained(model_name)
        torch_model = AutoModelForSequenceClassification.from_pretrained(model_name)
    torch_model.eval()

    sess_opts = ort.SessionOptions()
    sess_opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    ort_fp32 = ort.InferenceSession(str(fp32_path), sess_options=sess_opts, providers=["CPUExecutionProvider"])
    ort_int8 = ort.InferenceSession(str(int8_path), sess_options=sess_opts, providers=["CPUExecutionProvider"])

    # Warmup
    q0, d0 = BENCHMARK_QUERIES[0]
    _score_torch(torch_model, tokenizer, q0, d0, max_length=max_length)
    _score_onnx(ort_fp32, tokenizer, q0, d0, max_length=max_length)
    _score_onnx(ort_int8, tokenizer, q0, d0, max_length=max_length)

    torch_times: List[float] = []
    onnx_fp32_times: List[float] = []
    onnx_int8_times: List[float] = []

    torch_scores_all: List[np.ndarray] = []
    onnx_fp32_scores_all: List[np.ndarray] = []
    onnx_int8_scores_all: List[np.ndarray] = []

    for r in range(repeats):
        for query, docs in BENCHMARK_QUERIES:
            t0 = time.perf_counter()
            s_torch = _score_torch(torch_model, tokenizer, query, docs, max_length=max_length)
            torch_times.append((time.perf_counter() - t0) * 1000.0)

            t1 = time.perf_counter()
            s_fp32 = _score_onnx(ort_fp32, tokenizer, query, docs, max_length=max_length)
            onnx_fp32_times.append((time.perf_counter() - t1) * 1000.0)

            t2 = time.perf_counter()
            s_int8 = _score_onnx(ort_int8, tokenizer, query, docs, max_length=max_length)
            onnx_int8_times.append((time.perf_counter() - t2) * 1000.0)

            if r == 0:
                torch_scores_all.append(s_torch)
                onnx_fp32_scores_all.append(s_fp32)
                onnx_int8_scores_all.append(s_int8)

    def _ranking_agreement(ref_list: List[np.ndarray], cand_list: List[np.ndarray]) -> Dict[str, float]:
        top1_hits = 0
        top5_overlaps: List[float] = []
        spearmans: List[float] = []
        for ref, cand in zip(ref_list, cand_list):
            ref_rank = np.argsort(-ref)
            cand_rank = np.argsort(-cand)
            if int(ref_rank[0]) == int(cand_rank[0]):
                top1_hits += 1
            k = min(5, len(ref))
            overlap = len(set(ref_rank[:k].tolist()) & set(cand_rank[:k].tolist())) / k
            top5_overlaps.append(overlap)
            rho, _ = spearmanr(ref, cand)
            spearmans.append(float(rho))
        return {
            "top1_agreement": round(top1_hits / len(ref_list), 4),
            "top5_overlap": round(float(np.mean(top5_overlaps)), 4),
            "spearman_rho": round(float(np.mean(spearmans)), 4),
        }

    def _stats(times_ms: List[float]) -> Dict[str, float]:
        arr = np.asarray(times_ms, dtype=np.float64)
        return {
            "mean_ms": round(float(np.mean(arr)), 2),
            "p50_ms": round(float(np.percentile(arr, 50)), 2),
            "p95_ms": round(float(np.percentile(arr, 95)), 2),
        }

    t_stat = _stats(torch_times)
    f_stat = _stats(onnx_fp32_times)
    i_stat = _stats(onnx_int8_times)

    fp32_mb = round(fp32_path.stat().st_size / (1024 * 1024), 2)
    int8_mb = round(int8_path.stat().st_size / (1024 * 1024), 2)

    return {
        "model_name": model_name,
        "max_length": max_length,
        "candidates_per_query": len(BENCHMARK_QUERIES[0][1]),
        "num_timed_batches": len(torch_times),
        "pytorch_fp32": t_stat,
        "onnx_fp32": {
            **f_stat,
            "model_size_mb": fp32_mb,
            "speedup_vs_pytorch": round(t_stat["mean_ms"] / max(0.01, f_stat["mean_ms"]), 2),
            "fidelity_vs_pytorch": _ranking_agreement(torch_scores_all, onnx_fp32_scores_all),
        },
        "onnx_int8": {
            **i_stat,
            "model_size_mb": int8_mb,
            "size_reduction_pct": round((1.0 - int8_mb / max(0.01, fp32_mb)) * 100.0, 1),
            "speedup_vs_pytorch": round(t_stat["mean_ms"] / max(0.01, i_stat["mean_ms"]), 2),
            "fidelity_vs_pytorch": _ranking_agreement(torch_scores_all, onnx_int8_scores_all),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Export Cross-Encoder Reranker to ONNX INT8 and benchmark on CPU.")
    parser.add_argument("--model-name", type=str, default="cross-encoder/mmarco-mMiniLMv2-L12-H384-v1")
    parser.add_argument("--output-dir", type=Path, default=ROOT_DIR / "data" / "models" / "reranker_onnx")
    parser.add_argument("--report-out", type=Path, default=ROOT_DIR / "eval" / "results" / "reranker_benchmark.json")
    parser.add_argument("--max-length", type=int, default=256)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()

    fp32_path, int8_path = export_reranker_to_onnx(
        args.model_name,
        args.output_dir,
        max_length=args.max_length,
    )
    report = run_cpu_benchmark(
        args.model_name,
        fp32_path,
        int8_path,
        max_length=args.max_length,
        repeats=args.repeats,
    )
    args.report_out.parent.mkdir(parents=True, exist_ok=True)
    args.report_out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
