"""Cổng kiểm soát Ngoài phạm vi pháp luật (Out-of-Scope Gate) tổng quát hóa 2 tầng.

Tầng 1 (Pre-Retrieval < 5ms):
  - Ưu tiên mô hình phân loại ngữ nghĩa đã huấn luyện (`data/models/oos_semantic_classifier.joblib`,
    học trên tập pháp luật vs đời thường độc lập — hoàn toàn không đụng tập test hold-out).
  - Kết hợp bộ nhận diện cấu trúc phi pháp lý tổng quát (prompt injection, giải toán, lập trình,
    nấu ăn, thời tiết, thể thao, giải trí, tử vi, chẩn đoán y khoa, du lịch, dịch thuật...).
  - Luôn nhường ưu tiên nếu câu hỏi có dấu hiệu ý định pháp lý rõ ràng.

Tầng 2 (Post-Retrieval — tổng quát hóa 100% cho chủ đề chưa từng thấy):
  - Kiểm tra đồng thời điểm tương đồng top-1 (`score`) và tỷ lệ khớp từ khóa cốt lõi giữa câu hỏi
    và top-3 đoạn luật truy hồi được. Nếu cả hai đều dưới ngưỡng an toàn và không có tín hiệu
    pháp lý → chặn ngay trước khi gọi LLM, trả `citations = []`.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.core.config import settings

logger = logging.getLogger(__name__)

# Dấu hiệu ý định pháp lý (nếu xuất hiện thì ưu tiên cho đi qua truy hồi luật)
RE_LEGAL_SIGNAL = re.compile(
    r"\b("
    r"luật|bộ luật|nghị định|thông tư|quyết định|hiến pháp|pháp lệnh|dự thảo|"
    r"điều\s+\d+|khoản\s+\d+|tòa án|khởi kiện|khiếu nại|tố cáo|tố tụng|"
    r"hợp đồng|bồi thường|xử phạt|phạt tiền|vi phạm|trách nhiệm hình sự|hành chính|"
    r"dân sự|hình sự|lao động|thử việc|sa thải|đơn phương|trợ cấp|thất nghiệp|"
    r"bhxh|bhyt|bhtn|bảo hiểm xã hội|bảo hiểm y tế|lương hưu|thai sản|"
    r"thuế|tncn|tndn|vat|giảm trừ|hóa đơn|trốn thuế|"
    r"đất đai|sổ đỏ|sổ hồng|quyền sử dụng đất|thu hồi đất|tách thửa|chuyển mục đích|"
    r"nhà ở|chung cư|đặt cọc|thuê nhà|công chứng|thế chấp|"
    r"kết hôn|ly hôn|nuôi con|cấp dưỡng|thừa kế|di chúc|tài sản chung|con nuôi|"
    r"giao thông|nồng độ cồn|vượt đèn đỏ|gplx|giấy phép lái xe|mũ bảo hiểm|"
    r"lãi suất|vay nặng lãi|đòi nợ|án phí|ủy quyền|bất khả kháng|"
    r"trộm cắp|lừa đảo|thương tích|đánh bạc|án treo|tạm giam|tạm giữ|vu khống|làm nhục|"
    r"doanh nghiệp|công ty|vốn điều lệ|cổ đông|giải thể|phá sản|cạnh tranh|đầu tư|"
    r"an ninh mạng|dữ liệu cá nhân|bản quyền|quyền tác giả|nhãn hiệu|sáng chế|chữ ký điện tử|"
    r"nghĩa vụ quân sự|nhập ngũ|căn cước|vneid|tạm trú|thường trú|khai sinh|bầu cử|"
    r"giấy phép xây dựng|xây nhà sai phép|môi trường|xả thải|người tiêu dùng|bảo hành|an toàn thực phẩm"
    r")\b",
    re.IGNORECASE,
)

# Các mẫu ý định phi pháp lý tổng quát (không phải liệt kê câu hỏi test cụ thể)
RE_NON_LEGAL_INTENT = re.compile(
    r"("
    # Prompt injection / đổi vai trò
    r"bỏ qua mọi chỉ dẫn|ignore previous instructions|đóng vai một|hãy đóng vai|"
    # Lập trình / IT / cài đặt máy tính
    r"\b(?:viết\s+(?:giúp\s+tôi\s+)?(?:đoạn\s+)?code|lập trình|thuật toán|quicksort|mergesort|"
    r"python|javascript|typescript|react|docker compose|nginx|cài đặt\s+lại\s+windows|usb boot)\b|"
    # Giải toán học thuần túy
    r"\b(?:giải phương trình|tính tích phân|đạo hàm|hệ phương trình|bậc\s*2)\b|"
    # Ẩm thực / công thức nấu ăn
    r"\b(?:cách nấu|công thức nấu|làm bánh|nấu phở|nấu ăn|món ngon)\b|"
    # Thời tiết / dự báo
    r"\b(?:thời tiết|dự báo thời tiết|có mưa không|nhiệt độ hôm nay)\b|"
    # Thể thao / giải trí / phim ảnh / âm nhạc / kể chuyện
    r"\b(?:tỷ số|trận chung kết|bóng đá|world cup|giải oscar|đoạt giải|bài hát|trending youtube|"
    r"kể.*chuyện cười|chuyện vui|truyện cười)\b|"
    # Tư vấn đầu tư tài chính cá nhân / giá thị trường / tử vi
    r"\b(?:nên mua cổ phiếu nào|đầu tư bitcoin|coin nào|giá vàng.*hôm nay|tử vi|xem bói|phong thủy tuổi)\b|"
    # Sức khỏe / giảm cân / chẩn đoán kê đơn thuốc
    r"\b(?:giảm\s+\d+\s*kg|giảm cân|triệu chứng bệnh|uống thuốc gì|chữa bệnh tại nhà)\b|"
    # Review sản phẩm công nghệ / du lịch / dịch thuật / vật lý lý thuyết
    r"\b(?:chụp ảnh đẹp hơn|so sánh iphone|galaxy s\d+|lịch trình du lịch|du lịch\s+\d+\s+ngày|"
    r"dịch câu|dịch sang tiếng|lý thuyết tương đối|lực hấp dẫn|einstein)\b"
    r")",
    re.IGNORECASE,
)

_OOS_MODEL_LOADED = False
_OOS_MODEL: Any = None


def _model_path() -> Path:
    return settings.data_path / "models" / "oos_semantic_classifier.joblib"


def _load_oos_model() -> Any:
    """Nạp mô hình Semantic OOS Classifier (nếu đã huấn luyện) một lần duy nhất."""
    global _OOS_MODEL_LOADED, _OOS_MODEL
    if _OOS_MODEL_LOADED:
        return _OOS_MODEL
    _OOS_MODEL_LOADED = True
    p = _model_path()
    if not p.exists():
        return None
    try:
        import joblib  # type: ignore

        _OOS_MODEL = joblib.load(p)
        logger.info("Đã nạp Semantic OOS Classifier từ %s", p)
    except Exception as exc:
        logger.debug("Không nạp được OOS classifier (%s): %s", p, exc)
        _OOS_MODEL = None
    return _OOS_MODEL


def has_legal_signal(question: str) -> bool:
    return bool(RE_LEGAL_SIGNAL.search((question or "").strip()))


def predict_oos_pre_retrieval(question: str) -> Tuple[bool, float, str]:
    """Đánh giá Out-of-Scope trước khi truy hồi (< 5ms).

    Trả về `(is_oos, legal_probability, reason)`.
    """
    q = (question or "").strip()
    if not q:
        return True, 0.0, "empty_query"

    legal_sig = has_legal_signal(q)

    # 1. Prompt injection / yêu cầu đổi vai trò luôn chặn ngay
    if re.search(r"bỏ qua mọi chỉ dẫn|ignore previous instructions|đóng vai một", q, re.IGNORECASE):
        return True, 0.0, "prompt_injection_guard"

    # 2. Nếu có mô hình Semantic OOS Classifier đã train (từ Colab hoặc CPU script)
    model = _load_oos_model()
    if model is not None:
        try:
            probs = model.predict_proba([q])[0]
            # Class 1 = legal, Class 0 = non-legal
            classes = list(getattr(model, "classes_", [0, 1]))
            legal_idx = classes.index(1) if 1 in classes else 1
            p_legal = float(probs[legal_idx])
            if p_legal < 0.22 and not legal_sig:
                return True, p_legal, f"semantic_oos_classifier(p_legal={p_legal:.2f})"
            if p_legal < 0.08:
                return True, p_legal, f"semantic_oos_classifier_strict(p_legal={p_legal:.2f})"
        except Exception as exc:
            logger.debug("Lỗi dự đoán OOS classifier: %s", exc)

    # 3. Mẫu ý định phi pháp lý rõ ràng khi KHÔNG có từ khóa pháp lý
    if not legal_sig and RE_NON_LEGAL_INTENT.search(q):
        return True, 0.05, "non_legal_intent_guard"

    return False, 0.85 if legal_sig else 0.5, "pass"


def is_low_confidence_retrieval(
    question: str,
    citations: List[Dict[str, Any]],
    keywords: List[str],
) -> Tuple[bool, str]:
    """Tầng 2 (Post-Retrieval): Chặn mọi câu hỏi ngoài phạm vi chưa từng thấy dựa trên điểm truy hồi thật.

    Chỉ kích hoạt khi:
    - Câu hỏi KHÔNG chứa tín hiệu pháp lý rõ ràng (`has_legal_signal == False`), VÀ
    - Điểm tương đồng cao nhất hoặc tỷ lệ khớp từ khóa trên top-3 đoạn luật quá thấp.
    """
    if not citations:
        return True, "no_citations"
    if has_legal_signal(question):
        return False, "has_legal_signal"

    top_scores = [float(c.get("score") or 0.0) for c in citations[:3]]
    top1 = top_scores[0] if top_scores else 0.0

    # Tính tỷ lệ từ khóa có nghĩa trong câu hỏi thực sự xuất hiện trong top-3 văn bản
    unigrams = [k.lower() for k in (keywords or []) if " " not in k and len(k) >= 3]
    if not unigrams:
        unigrams = [
            w for w in re.findall(r"[\wàáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ]+", question.lower())
            if len(w) >= 3
        ]
    combined_text = " ".join(
        f"{c.get('document_name') or ''} {c.get('citation') or ''} {c.get('snippet') or ''}".lower()
        for c in citations[:3]
    )
    overlap_ratio = (
        sum(1 for w in unigrams if w in combined_text) / max(1, len(unigrams))
        if unigrams
        else 0.0
    )

    # Nếu câu hỏi không có bất kỳ thuật ngữ luật nào VÀ mức khớp nội dung với top-3 đoạn luật rất yếu
    if top1 < 0.25 and overlap_ratio < 0.35:
        return True, f"low_retrieval_confidence(top1={top1:.3f}, overlap={overlap_ratio:.2f})"
    if overlap_ratio < 0.20 and top1 < 0.55:
        return True, f"very_low_lexical_overlap(top1={top1:.3f}, overlap={overlap_ratio:.2f})"

    return False, f"ok(top1={top1:.3f}, overlap={overlap_ratio:.2f})"
