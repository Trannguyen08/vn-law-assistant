"""Train Local Query Router Classifier to bypass LLM Call #1 in < 2ms on CPU.

Classifies Vietnamese user queries into 3 routes:
- `direct_search`: Self-contained legal query -> skip LLM rewrite (saves 1.5s - 4.0s).
- `needs_rewrite`: Follow-up / anaphoric query referencing prior turns -> run LLM rewrite.
- `out_of_scope`:  Clearly non-legal query -> fast-path abstention without FAISS/LLM.

Leakage prevention:
- Excludes all questions from `config/golden_eval_100.yaml`.
- Uses stratified 80/20 holdout split.

Outputs:
- Model:  `data/models/query_router.joblib`
- Report: `eval/results/query_router_eval.json`

Usage:
    python backend/training/train_query_router.py
"""

from __future__ import annotations

import json
import random
import re
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Tuple

import joblib
import numpy as np
import yaml
from sklearn.calibration import CalibratedClassifierCV
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics import accuracy_score, classification_report, f1_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.svm import LinearSVC

ROOT_DIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


FOLLOWUP_TEMPLATES = [
    "Vậy trường hợp trên thì mức phạt là bao nhiêu?",
    "Còn nếu tái phạm thì bị xử lý thế nào?",
    "Thế còn đối với người dưới 18 tuổi thì sao?",
    "Nếu họ không đồng ý thì tôi phải làm gì tiếp theo?",
    "Áp dụng cho xe ô tô thì có khác không?",
    "Mức phạt đó có bị tước bằng lái không?",
    "Quy định này có hiệu lực từ khi nào?",
    "Điều luật vừa nêu có ngoại lệ nào không?",
    "Trường hợp của tôi như vậy có được miễn không?",
    "Thời hạn giải quyết thủ tục đó mất bao lâu?",
    "Hồ sơ cần chuẩn bị cho việc này gồm những giấy tờ gì?",
    "Vậy công ty làm thế có đúng luật không?",
    "Nếu quá hạn đó thì tính lãi phạt thế nào?",
    "Còn trường hợp thứ hai thì giải quyết ra sao?",
    "Người kia có quyền kháng cáo quyết định này không?",
    "Nộp đơn ở đâu cho vụ việc này?",
    "Thế còn tài sản chung trong trường hợp đó chia thế nào?",
    "Như vậy tôi có được bồi thường thêm không?",
    "Mức đóng đó tính trên lương nào?",
    "Nếu làm việc ở khu vực nặng nhọc thì có được giảm tuổi không?",
    "Vậy bên bán có phải đền cọc không?",
    "Tình huống trên có bị truy cứu hình sự không?",
    "Còn nếu có 2 người phụ thuộc thì giảm bao nhiêu?",
    "Thế còn ngày nghỉ lễ tết thì tính nhân mấy?",
    "Điều khoản đó nằm ở Nghị định nào hướng dẫn?",
    "Vậy nếu tôi nghỉ ngang luôn thì mất quyền lợi gì?",
    "Còn trường hợp ly hôn thuận tình thì có nhanh hơn không?",
    "Nếu không có giấy tờ đó thì thay thế bằng gì?",
    "Người nước ngoài trong tình huống này áp dụng giống vậy không?",
    "Mức trần đó có thay đổi theo luật mới chưa?",
]

FOLLOWUP_PREFIXES = [
    "Vậy còn",
    "Thế còn",
    "Nếu trường hợp đó",
    "Còn với tình huống trên",
    "Như vậy thì",
    "Áp dụng cho trường hợp này",
    "Điều đó có",
    "Quy định vừa rồi",
    "Trong vụ việc trên",
    "Nếu bên kia",
]

FOLLOWUP_SUFFIXES = [
    "thì xử lý ra sao?",
    "có bị phạt thêm không?",
    "cần nộp hồ sơ ở đâu?",
    "thời hạn bao lâu?",
    "có ngoại lệ nào không?",
    "được bồi thường bao nhiêu?",
    "áp dụng từ ngày nào?",
    "có cần hòa giải trước không?",
    "tính theo mức lương nào?",
    "có bị trừ điểm bằng lái không?",
]

OUT_OF_SCOPE_SAMPLES = [
    "Cách nấu phở bò Hà Nội ngon nhất là gì?",
    "Hôm nay thời tiết ở TP HCM có mưa không?",
    "Dự báo giá vàng SJC tuần tới tăng hay giảm?",
    "Viết giúp tôi một bài thơ về mùa thu Hà Nội",
    "Kết quả bóng đá đêm qua đội nào thắng?",
    "Hướng dẫn sửa lỗi màn hình xanh Windows 11",
    "Công thức làm bánh mì bơ tỏi tại nhà",
    "Nên mua iPhone 16 hay Samsung Galaxy S25?",
    "Dịch đoạn văn này sang tiếng Anh giúp mình",
    "Lịch chiếu phim rạp CGV cuối tuần này",
    "Cách giảm cân nhanh trong 2 tuần an toàn",
    "Viết code Python sắp xếp mảng nhanh quicksort",
    "Tư vấn cấu hình laptop gaming tầm 20 triệu",
    "Quán bún chả nào ngon ở quận 1?",
    "Đề xuất địa điểm du lịch Đà Lạt 3 ngày 2 đêm",
    "Tỷ giá đô la Mỹ hôm nay là bao nhiêu?",
    "Cách chăm sóc cây sen đá không bị úng nước",
    "Giải phương trình bậc 2 x^2 - 5x + 6 = 0",
    "Tóm tắt nội dung truyện Kiều của Nguyễn Du",
    "Kể cho tôi một câu chuyện cười ngắn",
    "Làm sao để học tiếng Anh giao tiếp hiệu quả?",
    "Cách trị mất ngủ tại nhà bằng thảo dược",
    "Top 10 bộ phim Hàn Quốc hay nhất năm 2025",
    "Hướng dẫn cài đặt Docker trên Ubuntu",
    "Giá bitcoin hôm nay bao nhiêu USD?",
    "Món ăn nào giàu protein cho người tập gym?",
    "Cách pha cà phê muối ngon chuẩn vị Huế",
    "Đội tuyển Việt Nam đá vòng loại World Cup khi nào?",
    "Bói tử vi cung Bạch Dương tuần này",
    "Cách khắc phục lỗi wifi bị chấm than vàng",
]

OUT_OF_SCOPE_PREFIXES = [
    "Hướng dẫn cách",
    "Gợi ý giúp mình",
    "Hôm nay",
    "Review chi tiết",
    "So sánh cấu hình",
    "Viết giúp tôi",
    "Tìm hiểu về",
]

OUT_OF_SCOPE_TOPICS = [
    "nấu bún bò Huế chuẩn vị tại nhà",
    "du lịch Phú Quốc tự túc tiết kiệm",
    "chọn mua tai nghe bluetooth chống ồn",
    "tập gym tăng cơ giảm mỡ cho người mới",
    "chỉnh màu ảnh đẹp trên Lightroom",
    "học lập trình React và TypeScript từ đầu",
    "trồng rau sạch trên sân thượng chung cư",
    "pha trà sữa trân châu đường đen ngon",
    "chơi đàn guitar đệm hát cơ bản",
    "xem phim chiếu rạp cuối tuần này",
    "mua điện thoại chụp ảnh đẹp giá rẻ",
    "đặt vé máy bay đi Đà Nẵng giá tốt",
    "trang trí phòng ngủ nhỏ tối giản",
    "nuôi mèo Anh lông ngắn cho người mới",
    "chăm sóc da mặt dầu mụn buổi tối",
]


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def load_golden_holdout() -> set[str]:
    p = ROOT_DIR / "config" / "golden_eval_100.yaml"
    if not p.exists():
        return set()
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    return {_norm(q.get("question", "")) for q in (data.get("questions") or []) if q.get("question")}


def build_router_dataset(seed: int = 42) -> Tuple[List[str], List[str]]:
    """Build balanced dataset for (direct_search, needs_rewrite, out_of_scope)."""
    rng = random.Random(seed)
    holdout = load_golden_holdout()

    texts: List[str] = []
    labels: List[str] = []
    seen: set[str] = set()

    def _add(q: str, lbl: str) -> None:
        nq = _norm(q)
        if not nq or nq in holdout or nq in seen:
            return
        seen.add(nq)
        texts.append(q.strip())
        labels.append(lbl)

    # 1. Direct search queries from eval/dataset_draft.jsonl + training triplets
    draft_path = ROOT_DIR / "eval" / "dataset_draft.jsonl"
    if draft_path.exists():
        for line in draft_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                _add(json.loads(line).get("question", ""), "direct_search")

    train_trip = ROOT_DIR / "data" / "training" / "e5_train.jsonl"
    if train_trip.exists():
        trip_lines = train_trip.read_text(encoding="utf-8").splitlines()
        rng.shuffle(trip_lines)
        for line in trip_lines[:350]:
            if line.strip():
                _add(json.loads(line).get("query", ""), "direct_search")

    # Add realistic direct legal queries (short/colloquial)
    direct_extra = [
        "Mức phạt vượt đèn đỏ xe máy theo Nghị định 168 là bao nhiêu?",
        "Thời gian thử việc tối đa theo Bộ luật Lao động 2019?",
        "Điều kiện hưởng bảo hiểm xã hội một lần năm 2025?",
        "Thủ tục đơn phương ly hôn cần giấy tờ gì?",
        "Lương gross 30 triệu 1 người phụ thuộc đóng thuế TNCN bao nhiêu?",
        "Trợ cấp thôi việc cho 5 năm làm việc tính thế nào?",
        "Lãi suất vay dân sự tối đa theo Điều 468 Bộ luật Dân sự?",
        "Con dưới 36 tháng tuổi sau ly hôn giao cho ai nuôi?",
        "Chủ nhà tự ý đuổi người thuê trước hạn hợp đồng có phạm luật không?",
        "Công ty sa thải nhân viên không báo trước phải bồi thường gì?",
        "Độ tuổi kết hôn hợp pháp của nam và nữ tại Việt Nam?",
        "Nồng độ cồn xe máy bị phạt bao nhiêu tiền và trừ mấy điểm GPLX?",
        "Quyền thừa kế không có di chúc chia như thế nào?",
        "Thủ tục đăng ký thành lập công ty TNHH một thành viên?",
        "Mức phạt không đội mũ bảo hiểm khi đi xe máy?",
        "Thời hạn cấp sổ đỏ lần đầu mất bao nhiêu ngày làm việc?",
        "Nghỉ thai sản được hưởng chế độ bảo hiểm xã hội mấy tháng?",
        "Điều kiện hưởng trợ cấp thất nghiệp theo Luật Việc làm?",
        "Hành vi lừa đảo chiếm đoạt tài sản bị phạt tù bao nhiêu năm?",
        "Bị đánh gây thương tích bao nhiêu phần trăm thì khởi tố hình sự?",
    ]
    for q in direct_extra:
        _add(q, "direct_search")

    # 2. Follow-up / needs_rewrite queries
    for q in FOLLOWUP_TEMPLATES:
        _add(q, "needs_rewrite")
    for p in FOLLOWUP_PREFIXES:
        for s in FOLLOWUP_SUFFIXES:
            _add(f"{p} {s}", "needs_rewrite")

    # 3. Out-of-scope queries
    for q in OUT_OF_SCOPE_SAMPLES:
        _add(q, "out_of_scope")
    for p in OUT_OF_SCOPE_PREFIXES:
        for t in OUT_OF_SCOPE_TOPICS:
            _add(f"{p} {t}?", "out_of_scope")

    return texts, labels


def train_query_router(
    texts: List[str],
    labels: List[str],
    *,
    seed: int = 42,
) -> Tuple[Pipeline, Dict[str, Any]]:
    X_train, X_test, y_train, y_test = train_test_split(
        texts, labels, test_size=0.2, random_state=seed, stratify=labels
    )

    t0 = time.perf_counter()
    pipe = Pipeline(
        [
            (
                "tfidf",
                TfidfVectorizer(
                    ngram_range=(1, 2),
                    sublinear_tf=True,
                    min_df=1,
                    max_features=15000,
                    lowercase=True,
                ),
            ),
            (
                "clf",
                CalibratedClassifierCV(
                    LinearSVC(class_weight="balanced", random_state=seed),
                    cv=3,
                    method="sigmoid",
                ),
            ),
        ]
    )
    pipe.fit(X_train, y_train)
    train_s = round(time.perf_counter() - t0, 3)

    # Measure per-query CPU latency
    latencies_ms: List[float] = []
    y_pred: List[str] = []
    for sample in X_test:
        ts = time.perf_counter()
        pred = pipe.predict([sample])[0]
        latencies_ms.append((time.perf_counter() - ts) * 1000.0)
        y_pred.append(str(pred))

    cls_rep = classification_report(y_test, y_pred, output_dict=True, zero_division=0)
    per_class = {
        k: round(float(v["f1-score"]), 4)
        for k, v in cls_rep.items()
        if isinstance(v, dict) and k not in ("macro avg", "weighted avg")
    }

    metrics = {
        "total_samples": len(texts),
        "train_samples": len(X_train),
        "test_samples": len(X_test),
        "accuracy": round(float(accuracy_score(y_test, y_pred)), 4),
        "macro_f1": round(float(f1_score(y_test, y_pred, average="macro", zero_division=0)), 4),
        "weighted_f1": round(float(f1_score(y_test, y_pred, average="weighted", zero_division=0)), 4),
        "train_seconds": train_s,
        "p50_inference_ms": round(float(np.percentile(latencies_ms, 50)), 3),
        "p95_inference_ms": round(float(np.percentile(latencies_ms, 95)), 3),
        "per_class_f1": per_class,
    }
    return pipe, metrics


def main() -> None:
    texts, labels = build_router_dataset(seed=42)
    pipe, metrics = train_query_router(texts, labels, seed=42)

    model_out = ROOT_DIR / "data" / "models" / "query_router.joblib"
    model_out.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump({"version": "1.0", "router": pipe, "metrics": metrics}, model_out, compress=3)

    report = {
        "model_path": str(model_out),
        "model_size_kb": round(model_out.stat().st_size / 1024.0, 1),
        **metrics,
    }
    report_out = ROOT_DIR / "eval" / "results" / "query_router_eval.json"
    report_out.parent.mkdir(parents=True, exist_ok=True)
    report_out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
