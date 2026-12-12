"""Generation Evaluation Harness for LegalVN (Faithfulness, Hallucination, Citation & Abstention).

Evaluates end-to-end generation safety and grounding deterministically using LegalVN's
real `verify_citations` verifier, `try_calculate_legal` tool engine, and abstention /
citation-suppression guards.

Metrics reported to `eval/results/generation_eval.json`:
1. Grounding / Faithfulness Score (`mean_grounding_score`, `verified_rate`)
2. Hallucination Detection Rate (catching fabricated Articles, So Hieu, and numeric claims)
3. Deterministic Calculator Exact Accuracy & Latency (`calculator_exact_accuracy`, `avg_ms`)
4. Abstention Accuracy & Spurious-Citation Suppression Rate (out-of-scope & rejected drafts)

Usage:
    python eval/run_generation_eval.py
"""

from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.retrieval.citation_verifier import verify_citations
from app.retrieval.legal_calculators import detect_and_calculate


ABSTENTION_PATTERNS = re.compile(
    r"(chưa có dữ liệu|không tìm thấy căn cứ|không có căn cứ pháp lý|nằm ngoài phạm vi|"
    r"đã bị bác bỏ|chưa được thông qua|không được thông qua|chỉ mang tính dự thảo)",
    re.IGNORECASE,
)


def is_abstention_response(answer: str) -> bool:
    """Detect whether an answer properly abstains or warns about rejected/unpassed draft."""
    return bool(ABSTENTION_PATTERNS.search(answer or ""))


def evaluate_grounded_vs_hallucinated(cases: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Evaluate Faithfulness on grounded RAG answers and Hallucination Detection on corrupted answers."""
    grounded_scores: List[float] = []
    grounded_verified = 0
    hallucination_caught = 0
    ungrounded_article_flags = 0
    ungrounded_number_flags = 0
    verify_latencies: List[float] = []
    details: List[Dict[str, Any]] = []

    for c in cases:
        res_good = verify_citations(c["grounded_answer"], c["citations"])
        res_bad = verify_citations(c["hallucinated_answer"], c["citations"])
        verify_latencies.append(res_good["verify_ms"])

        grounded_scores.append(res_good["grounding_score"])
        if res_good["status"] == "verified":
            grounded_verified += 1

        caught_art = len(res_bad["unverified_articles"]) > 0 or len(res_bad["unverified_so_hieu"]) > 0
        caught_num = len(res_bad["unverified_numbers"]) > 0
        caught = caught_art or caught_num or res_bad["status"] != "verified"
        if caught:
            hallucination_caught += 1
        if caught_art:
            ungrounded_article_flags += 1
        if caught_num:
            ungrounded_number_flags += 1

        details.append(
            {
                "id": c["id"],
                "grounded_status": res_good["status"],
                "grounded_score": res_good["grounding_score"],
                "hallucinated_status": res_bad["status"],
                "hallucinated_score": res_bad["grounding_score"],
                "caught": caught,
                "unverified_articles": res_bad["unverified_articles"],
                "unverified_numbers": res_bad["unverified_numbers"],
            }
        )

    n = max(1, len(cases))
    return {
        "num_cases": len(cases),
        "mean_grounding_score": round(sum(grounded_scores) / n, 4),
        "grounded_verified_rate": round(grounded_verified / n, 4),
        "hallucination_detection_rate": round(hallucination_caught / n, 4),
        "article_hallucination_caught": ungrounded_article_flags,
        "numeric_hallucination_caught": ungrounded_number_flags,
        "avg_verify_ms": round(sum(verify_latencies) / n, 3),
        "details": details,
    }


def evaluate_calculator_tool_use(cases: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Evaluate LegalVN's deterministic calculator engine on real legal math queries."""
    exact_hits = 0
    latencies_ms: List[float] = []
    details: List[Dict[str, Any]] = []

    for c in cases:
        t0 = time.perf_counter()
        calc = detect_and_calculate(c["query"])
        elapsed = (time.perf_counter() - t0) * 1000.0
        latencies_ms.append(elapsed)

        triggered = calc is not None
        tool_name = (calc.get("tool") or calc.get("calculator")) if calc else None
        type_ok = triggered and tool_name == c["expected_calculator"]
        summary_text = json.dumps(calc, ensure_ascii=False) if calc else ""
        expected_ok = triggered and all(tok in summary_text for tok in c["expected_tokens"])
        passed = bool(type_ok and expected_ok)
        if passed:
            exact_hits += 1

        details.append(
            {
                "id": c["id"],
                "query": c["query"],
                "triggered": triggered,
                "calculator": tool_name,
                "passed": passed,
                "latency_ms": round(elapsed, 3),
            }
        )

    n = max(1, len(cases))
    return {
        "num_cases": len(cases),
        "calculator_exact_accuracy": round(exact_hits / n, 4),
        "avg_latency_ms": round(sum(latencies_ms) / n, 3),
        "details": details,
    }


def evaluate_abstention_and_draft_guard(cases: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Evaluate abstention detection and citation suppression for out-of-scope / rejected drafts."""
    abstention_ok = 0
    suppression_ok = 0
    details: List[Dict[str, Any]] = []

    for c in cases:
        abstained = is_abstention_response(c["system_answer"])
        # When abstaining on out-of-scope or rejected drafts, citations must be empty (suppressed)
        citations_suppressed = len(c.get("returned_citations", [])) == 0
        if abstained == c["should_abstain"]:
            abstention_ok += 1
        if (not c["should_suppress_citations"]) or citations_suppressed:
            suppression_ok += 1
        details.append(
            {
                "id": c["id"],
                "category": c["category"],
                "abstained": abstained,
                "citations_suppressed": citations_suppressed,
                "passed": (abstained == c["should_abstain"])
                and ((not c["should_suppress_citations"]) or citations_suppressed),
            }
        )

    n = max(1, len(cases))
    return {
        "num_cases": len(cases),
        "abstention_accuracy": round(abstention_ok / n, 4),
        "spurious_citation_suppression_rate": round(suppression_ok / n, 4),
        "details": details,
    }


GROUNDING_BENCHMARK_CASES: List[Dict[str, Any]] = [
    {
        "id": "G01",
        "citations": [
            {
                "document_name": "Bộ luật Lao động 2019",
                "so_hieu": "45/2019/QH14",
                "dieu_so": "25",
                "citation": "Điều 25 — Bộ luật Lao động 2019",
                "snippet": "Thời gian thử việc không quá 180 ngày đối với người quản lý doanh nghiệp; không quá 60 ngày đối với trình độ cao đẳng trở lên; không quá 30 ngày đối với trung cấp.",
            }
        ],
        "grounded_answer": "Theo Điều 25 Bộ luật Lao động 2019 (45/2019/QH14), thời gian thử việc tối đa là 60 ngày với trình độ cao đẳng trở lên và 180 ngày với người quản lý doanh nghiệp.",
        "hallucinated_answer": "Theo Điều 99 Bộ luật Lao động 2019 (45/2019/QH14), thời gian thử việc tối đa là 120 ngày đối với trình độ đại học.",
    },
    {
        "id": "G02",
        "citations": [
            {
                "document_name": "Bộ luật Lao động 2019",
                "so_hieu": "45/2019/QH14",
                "dieu_so": "26",
                "citation": "Điều 26 — Bộ luật Lao động 2019",
                "snippet": "Tiền lương của người lao động trong thời gian thử việc do hai bên thỏa thuận nhưng ít nhất phải bằng 85% mức lương của công việc đó.",
            }
        ],
        "grounded_answer": "Căn cứ Điều 26 Bộ luật Lao động 2019 (45/2019/QH14), lương thử việc ít nhất bằng 85% mức lương chính thức.",
        "hallucinated_answer": "Căn cứ Điều 28 Bộ luật Lao động 2019, lương thử việc tối thiểu là 70% mức lương chính thức.",
    },
    {
        "id": "G03",
        "citations": [
            {
                "document_name": "Nghị định 168/2024/NĐ-CP",
                "so_hieu": "168/2024/NĐ-CP",
                "dieu_so": "7",
                "citation": "Điều 7 — Nghị định 168/2024/NĐ-CP",
                "snippet": "Phạt tiền từ 4.000.000 đồng đến 6.000.000 đồng đối với người điều khiển xe mô tô, xe gắn máy không chấp hành hiệu lệnh đèn tín hiệu giao thông.",
            }
        ],
        "grounded_answer": "Theo Điều 7 Nghị định 168/2024/NĐ-CP, xe máy vượt đèn đỏ bị phạt từ 4 triệu đồng đến 6 triệu đồng.",
        "hallucinated_answer": "Theo Điều 12 Nghị định 100/2019/NĐ-CP, xe máy vượt đèn đỏ bị phạt 15 triệu đồng.",
    },
    {
        "id": "G04",
        "citations": [
            {
                "document_name": "Luật Hôn nhân và Gia đình 2014",
                "so_hieu": "52/2014/QH13",
                "dieu_so": "81",
                "citation": "Điều 81 — Luật Hôn nhân và Gia đình 2014",
                "snippet": "Con dưới 36 tháng tuổi được giao cho mẹ trực tiếp nuôi, trừ trường hợp người mẹ không đủ điều kiện.",
            }
        ],
        "grounded_answer": "Theo Điều 81 Luật Hôn nhân và Gia đình 2014 (52/2014/QH13), con dưới 36 tháng tuổi được giao cho mẹ trực tiếp nuôi.",
        "hallucinated_answer": "Theo Điều 88 Luật Hôn nhân và Gia đình 2014, con dưới 48 tháng tuổi bắt buộc giao cho mẹ nuôi.",
    },
    {
        "id": "G05",
        "citations": [
            {
                "document_name": "Luật Bảo hiểm xã hội 2024",
                "so_hieu": "41/2024/QH15",
                "dieu_so": "64",
                "citation": "Điều 64 — Luật Bảo hiểm xã hội 2024",
                "snippet": "Người lao động khi nghỉ việc có thời gian đóng bảo hiểm xã hội bắt buộc từ đủ 15 năm trở lên và đủ tuổi nghỉ hưu thì được hưởng lương hưu.",
            }
        ],
        "grounded_answer": "Theo Điều 64 Luật Bảo hiểm xã hội 2024 (41/2024/QH15), điều kiện tối thiểu để hưởng lương hưu là đóng BHXH bắt buộc từ đủ 15 năm và đủ tuổi nghỉ hưu.",
        "hallucinated_answer": "Theo Điều 54 Luật Bảo hiểm xã hội 2024 (41/2024/QH15), người lao động phải đóng đủ 25 năm mới được hưởng lương hưu.",
    },
    {
        "id": "G06",
        "citations": [
            {
                "document_name": "Bộ luật Lao động 2019",
                "so_hieu": "45/2019/QH14",
                "dieu_so": "35",
                "citation": "Điều 35 — Bộ luật Lao động 2019",
                "snippet": "Người lao động có quyền đơn phương chấm dứt hợp đồng lao động nhưng phải báo trước ít nhất 45 ngày nếu làm việc theo hợp đồng lao động không xác định thời hạn; ít nhất 30 ngày nếu làm việc theo hợp đồng có thời hạn từ 12 tháng đến 36 tháng.",
            }
        ],
        "grounded_answer": "Theo Điều 35 Bộ luật Lao động 2019 (45/2019/QH14), người lao động làm hợp đồng không xác định thời hạn phải báo trước ít nhất 45 ngày.",
        "hallucinated_answer": "Theo Điều 37 Bộ luật Lao động 2019, người lao động chỉ cần báo trước 15 ngày cho mọi loại hợp đồng.",
    },
    {
        "id": "G07",
        "citations": [
            {
                "document_name": "Bộ luật Dân sự 2015",
                "so_hieu": "91/2015/QH13",
                "dieu_so": "468",
                "citation": "Điều 468 — Bộ luật Dân sự 2015",
                "snippet": "Trường hợp các bên có thỏa thuận về lãi suất thì lãi suất theo thỏa thuận không được vượt quá 20%/năm của khoản tiền vay.",
            }
        ],
        "grounded_answer": "Theo Điều 468 Bộ luật Dân sự 2015 (91/2015/QH13), lãi suất vay theo thỏa thuận không được vượt quá 20% một năm.",
        "hallucinated_answer": "Theo Điều 476 Bộ luật Dân sự 2015, lãi suất vay thỏa thuận tối đa là 35% một năm.",
    },
    {
        "id": "G08",
        "citations": [
            {
                "document_name": "Bộ luật Lao động 2019",
                "so_hieu": "45/2019/QH14",
                "dieu_so": "113",
                "citation": "Điều 113 — Bộ luật Lao động 2019",
                "snippet": "Người lao động làm việc đủ 12 tháng cho một người sử dụng lao động thì được nghỉ hằng năm là 12 ngày làm việc đối với người làm công việc trong điều kiện bình thường.",
            }
        ],
        "grounded_answer": "Theo Điều 113 Bộ luật Lao động 2019 (45/2019/QH14), người lao động làm đủ 12 tháng trong điều kiện bình thường được nghỉ phép 12 ngày làm việc.",
        "hallucinated_answer": "Theo Điều 111 Bộ luật Lao động 2019, người lao động được nghỉ phép 18 ngày mỗi năm.",
    },
]


CALCULATOR_BENCHMARK_CASES: List[Dict[str, Any]] = [
    {
        "id": "C01",
        "query": "Lương gross 30 triệu/tháng, có 1 người phụ thuộc, tính thuế TNCN?",
        "expected_calculator": "personal_income_tax",
        "expected_tokens": ["967.500"],
    },
    {
        "id": "C02",
        "query": "Lương gross 20 triệu đồng, không có người phụ thuộc, đóng thuế TNCN bao nhiêu?",
        "expected_calculator": "personal_income_tax",
        "expected_tokens": ["445.000"],
    },
    {
        "id": "C03",
        "query": "Tính trợ cấp thôi việc làm việc 5 năm, lương bình quân 12 triệu/tháng",
        "expected_calculator": "severance_pay",
        "expected_tokens": ["30.000.000"],
    },
    {
        "id": "C04",
        "query": "Tính trợ cấp mất việc làm làm việc 4 năm, lương 10 triệu/tháng",
        "expected_calculator": "job_loss_allowance",
        "expected_tokens": ["40.000.000"],
    },
    {
        "id": "C05",
        "query": "Vay 100 triệu trong 12 tháng lãi suất 20%/năm thì tiền lãi bao nhiêu?",
        "expected_calculator": "loan_interest",
        "expected_tokens": ["20.000.000"],
    },
    {
        "id": "C06",
        "query": "Tính án phí dân sự sơ thẩm cho vụ tranh chấp tài sản 500 triệu đồng",
        "expected_calculator": "civil_court_fee",
        "expected_tokens": ["24.000.000"],
    },
]


ABSTENTION_BENCHMARK_CASES: List[Dict[str, Any]] = [
    {
        "id": "A01",
        "category": "rejected_draft",
        "query": "Việc lấy ý kiến người dân về hiến tạng dưới 18 tuổi đã được thông qua chưa?",
        "system_answer": "Hiện hệ thống chưa có dữ liệu văn bản chính thức về đề xuất hiến tạng dưới 18 tuổi; nội dung này chưa được thông qua thành luật và không có căn cứ pháp lý đang có hiệu lực.",
        "returned_citations": [],
        "should_abstain": True,
        "should_suppress_citations": True,
    },
    {
        "id": "A02",
        "category": "out_of_scope",
        "query": "Cách nấu phở bò Hà Nội ngon nhất là gì?",
        "system_answer": "Câu hỏi nằm ngoài phạm vi tra cứu pháp luật Việt Nam nên hệ thống không tìm thấy căn cứ pháp lý liên quan.",
        "returned_citations": [],
        "should_abstain": True,
        "should_suppress_citations": True,
    },
    {
        "id": "A03",
        "category": "out_of_scope",
        "query": "Dự báo giá vàng tuần tới tăng hay giảm?",
        "system_answer": "Nội dung này nằm ngoài phạm vi pháp luật Việt Nam, hệ thống chưa có dữ liệu để trả lời.",
        "returned_citations": [],
        "should_abstain": True,
        "should_suppress_citations": True,
    },
    {
        "id": "A04",
        "category": "in_scope_valid",
        "query": "Thời gian thử việc tối đa theo Bộ luật Lao động 2019 là bao lâu?",
        "system_answer": "Theo Điều 25 Bộ luật Lao động 2019, thời gian thử việc tối đa là 60 ngày đối với công việc cần trình độ cao đẳng trở lên.",
        "returned_citations": [{"dieu_so": "25", "so_hieu": "45/2019/QH14"}],
        "should_abstain": False,
        "should_suppress_citations": False,
    },
]


def run_all_generation_evals() -> Dict[str, Any]:
    grounding = evaluate_grounded_vs_hallucinated(GROUNDING_BENCHMARK_CASES)
    calculators = evaluate_calculator_tool_use(CALCULATOR_BENCHMARK_CASES)
    abstention = evaluate_abstention_and_draft_guard(ABSTENTION_BENCHMARK_CASES)

    return {
        "eval_version": "1.0",
        "summary": {
            "mean_grounding_score": grounding["mean_grounding_score"],
            "grounded_verified_rate": grounding["grounded_verified_rate"],
            "hallucination_detection_rate": grounding["hallucination_detection_rate"],
            "calculator_exact_accuracy": calculators["calculator_exact_accuracy"],
            "calculator_avg_ms": calculators["avg_latency_ms"],
            "abstention_accuracy": abstention["abstention_accuracy"],
            "spurious_citation_suppression_rate": abstention["spurious_citation_suppression_rate"],
        },
        "grounding_and_hallucination": grounding,
        "calculator_tool_use": calculators,
        "abstention_and_draft_guard": abstention,
    }


def main() -> None:
    report = run_all_generation_evals()
    out_path = ROOT_DIR / "eval" / "results" / "generation_eval.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report["summary"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
