"""Module kiểm tra chất lượng văn bản pháp luật đã parse."""

from __future__ import annotations

from typing import Any, Dict, List

from app.pipeline.parse import ParsedNode


def evaluate_document_quality(
    metadata: Dict[str, Any],
    clean_text: str,
    nodes: List[ParsedNode],
) -> Dict[str, Any]:
    """
    Đánh giá chất lượng văn bản sau làm sạch & parse:
    - Kiểm tra số Điều liên tục (phát hiện thiếu/trùng Điều)
    - Kiểm tra Điều rỗng nội dung
    - Kiểm tra metadata cơ bản (tên, số hiệu, ngày ban hành)
    - Tính điểm chất lượng (0 - 100) và sinh danh sách cảnh báo.
    """
    warnings: List[str] = []
    score = 100.0

    dieu_nodes = [n for n in nodes if n.level == "dieu"]
    chuong_nodes = [n for n in nodes if n.level == "chuong"]
    khoan_nodes = [n for n in nodes if n.level == "khoan"]
    diem_nodes = [n for n in nodes if n.level == "diem"]

    # 1. Kiểm tra văn bản có nội dung không
    text_len = len(clean_text.strip()) if clean_text else 0
    if text_len < 100:
        warnings.append("Nội dung văn bản quá ngắn (< 100 ký tự).")
        score -= 40

    # 2. Kiểm tra số lượng Điều
    if not dieu_nodes:
        warnings.append("Không nhận diện được Điều luật nào trong văn bản.")
        score -= 35
    else:
        art_nums = [n.article_number for n in dieu_nodes if n.article_number is not None]
        # Kiểm tra trùng số Điều (bỏ qua các điều bổ sung dạng 12a)
        seen = set()
        duplicates = set()
        for n in dieu_nodes:
            key = n.so_thu_tu.lower()
            if key in seen:
                duplicates.add(n.so_thu_tu)
            seen.add(key)
        if duplicates:
            dup_str = ", ".join(sorted(duplicates)[:10])
            warnings.append(f"Phát hiện số Điều bị trùng: {dup_str}.")
            score -= min(15, 3 * len(duplicates))

        # Kiểm tra liên tục số Điều
        if art_nums:
            min_a, max_a = min(art_nums), max(art_nums)
            expected = set(range(min_a, max_a + 1))
            missing = sorted(expected - set(art_nums))
            if missing:
                miss_preview = ", ".join(str(x) for x in missing[:10])
                extra = f" (+{len(missing) - 10} điều khác)" if len(missing) > 10 else ""
                warnings.append(f"Thiếu số Điều trong chuỗi liên tục ({min_a}..{max_a}): {miss_preview}{extra}.")
                score -= min(20, 2 * len(missing))

        # Kiểm tra Điều rỗng nội dung
        empty_articles = [
            n.so_thu_tu for n in dieu_nodes if not (n.noi_dung and n.noi_dung.strip())
        ]
        if empty_articles:
            emp_preview = ", ".join(empty_articles[:10])
            warnings.append(f"Có {len(empty_articles)} Điều rỗng nội dung: Điều {emp_preview}.")
            score -= min(20, 3 * len(empty_articles))

    # 3. Kiểm tra metadata cơ bản
    if not metadata.get("ten"):
        warnings.append("Thiếu tên văn bản.")
        score -= 10
    if not metadata.get("so_hieu"):
        warnings.append("Thiếu số hiệu văn bản.")
        score -= 5
    if not metadata.get("ngay_ban_hanh") and not metadata.get("nam"):
        warnings.append("Thiếu thông tin ngày/năm ban hành.")
        score -= 5

    score = max(0.0, round(score, 1))
    grade = (
        "Tốt"
        if score >= 85
        else "Khá"
        if score >= 70
        else "Trung bình"
        if score >= 50
        else "Cần kiểm tra"
    )

    return {
        "score": score,
        "grade": grade,
        "stats": {
            "text_length": text_len,
            "total_nodes": len(nodes),
            "chapters": len(chuong_nodes),
            "articles": len(dieu_nodes),
            "clauses": len(khoan_nodes),
            "points": len(diem_nodes),
        },
        "warnings": warnings,
        "is_valid": len(dieu_nodes) > 0 and score >= 50,
    }
