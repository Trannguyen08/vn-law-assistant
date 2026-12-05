"""Máy quét Rủi ro Hợp đồng kiểu Redline (Contract Risk Scanner):
- Tự động che PII (Nghị định 13/2023/NĐ-CP) trước khi phân tích.
- Tách từng điều khoản hợp đồng, phát hiện điều khoản TRÁI LUẬT (đỏ) / BẤT LỢI (vàng) / AN TOÀN (xanh).
- Gắn thẳng document_id & dieu_so trong DB để mở PDF highlight đối chiếu + cung cấp câu sửa lại đúng luật.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.core.pii_redactor import redact_pii
from app.models.db_models import Document

# Tập quy tắc phát hiện rủi ro pháp lý hợp đồng Việt Nam (100% deterministic, không bịa luật)
CONTRACT_RISK_RULES: List[Dict[str, Any]] = [
    {
        "id": "labor_probation_over_60d",
        "types": ("lao_dong", "chung"),
        "severity": "danger",
        "penalty_points": 18,
        "pattern": re.compile(r"thử\s+việc.{0,60}(?:90\s*ngày|3\s*tháng|4\s*tháng|6\s*tháng|120\s*ngày)", re.IGNORECASE),
        "title": "Thời gian thử việc vượt quá giới hạn luật định",
        "explanation": "Theo Điều 25 BLLĐ 2019, thời gian thử việc tối đa chỉ là 60 ngày đối với công việc cần trình độ từ cao đẳng trở lên (chỉ tối đa 180 ngày cho người quản lý doanh nghiệp).",
        "so_hieu": "45/2019/QH14",
        "dieu_so": "25",
        "legal_basis": "Điều 25, Bộ luật Lao động 2019 (45/2019/QH14)",
        "suggested_rewrite": "Thời gian thử việc là tối đa 60 ngày kể từ ngày bắt đầu làm việc theo đúng Điều 25 Bộ luật Lao động 2019.",
    },
    {
        "id": "labor_probation_salary_low",
        "types": ("lao_dong", "chung"),
        "severity": "danger",
        "penalty_points": 18,
        "pattern": re.compile(r"(?:lương\s+thử\s+việc|thử\s+việc).{0,60}(?:50%|60%|70%|75%|80%|không\s+lương|không\s+hưởng\s+lương)", re.IGNORECASE),
        "title": "Lương thử việc thấp hơn 85% mức lương chính thức",
        "explanation": "Điều 26 BLLĐ 2019 bắt buộc tiền lương trong thời gian thử việc phải ít nhất bằng 85% mức lương của công việc đó.",
        "so_hieu": "45/2019/QH14",
        "dieu_so": "26",
        "legal_basis": "Điều 26, Bộ luật Lao động 2019 (45/2019/QH14)",
        "suggested_rewrite": "Tiền lương trong thời gian thử việc bằng ít nhất 85% mức lương chính thức của công việc đảm nhận theo Điều 26 Bộ luật Lao động 2019.",
    },
    {
        "id": "labor_keep_original_docs",
        "types": ("lao_dong", "chung"),
        "severity": "danger",
        "penalty_points": 20,
        "pattern": re.compile(r"(?:giữ\s+bản\s+chính|giữ\s+bản\s+gốc|nộp\s+bản\s+gốc|đặt\s+cọc\s+tiền|ký\s+quỹ).{0,50}(?:bằng\s+tốt\s+nghiệp|cccd|cmnd|hộ\s+chiếu|giấy\s+tờ|hợp\s+đồng\s+lao\s+động)", re.IGNORECASE),
        "title": "Cấm giữ bản chính giấy tờ tùy thân / bằng cấp hoặc yêu cầu đặt cọc khi giao kết HĐLĐ",
        "explanation": "Điều 17 BLLĐ 2019 nghiêm cấm người sử dụng lao động giữ bản chính giấy tờ tùy thân, văn bằng, chứng chỉ hoặc yêu cầu đặt cọc tiền/tài sản để bảo đảm thực hiện HĐLĐ.",
        "so_hieu": "45/2019/QH14",
        "dieu_so": "17",
        "legal_basis": "Điều 17, Bộ luật Lao động 2019 (45/2019/QH14)",
        "suggested_rewrite": "Người lao động chỉ cung cấp bản sao chứng thực giấy tờ liên quan; Công ty không giữ bản chính giấy tờ tùy thân, văn bằng và không yêu cầu đặt cọc tiền.",
    },
    {
        "id": "labor_dismiss_no_notice",
        "types": ("lao_dong", "chung"),
        "severity": "danger",
        "penalty_points": 20,
        "pattern": re.compile(r"(?:chấm\s+dứt\s+hợp\s+đồng|cho\s+nghỉ\s+việc|sa\s+thải).{0,60}(?:bất\s+cứ\s+lúc\s+nào|không\s+cần\s+báo\s+trước|không\s+cần\s+lý\s+do|ngay\s+lập\s+tức)", re.IGNORECASE),
        "title": "Điều khoản cho phép công ty đuổi việc không báo trước / không lý do (Trái luật)",
        "explanation": "Điều 36 BLLĐ 2019 chỉ cho phép NSDLĐ đơn phương chấm dứt HĐLĐ khi có căn cứ luật định và phải báo trước ít nhất 45 ngày (HĐ không xác định thời hạn) hoặc 30 ngày (HĐ xác định thời hạn).",
        "so_hieu": "45/2019/QH14",
        "dieu_so": "36",
        "legal_basis": "Điều 36 & Điều 41, Bộ luật Lao động 2019 (45/2019/QH14)",
        "suggested_rewrite": "Việc đơn phương chấm dứt hợp đồng lao động phải tuân thủ đúng căn cứ và thời hạn báo trước (45 ngày hoặc 30 ngày) theo Điều 36 Bộ luật Lao động 2019.",
    },
    {
        "id": "labor_no_bhxh",
        "types": ("lao_dong", "chung"),
        "severity": "danger",
        "penalty_points": 16,
        "pattern": re.compile(r"(?:không\s+đóng|miễn\s+đóng|tự\s+túc\s+đóng).{0,40}(?:bảo\s+hiểm\s+xã\s+hội|bhxh)", re.IGNORECASE),
        "title": "Thỏa thuận không đóng BHXH bắt buộc (Trái luật)",
        "explanation": "Người lao động làm việc theo HĐLĐ từ đủ 01 tháng trở lên thuộc đối tượng tham gia BHXH bắt buộc; mọi thỏa thuận trốn đóng BHXH đều vô hiệu.",
        "so_hieu": "45/2019/QH14",
        "dieu_so": "168",
        "legal_basis": "Điều 168, Bộ luật Lao động 2019 & Luật BHXH",
        "suggested_rewrite": "Hai bên thực hiện đóng đầy đủ BHXH, BHYT, BHTN bắt buộc theo đúng tỷ lệ quy định của pháp luật hiện hành.",
    },
    {
        "id": "labor_salary_deduction_fine",
        "types": ("lao_dong", "chung"),
        "severity": "danger",
        "penalty_points": 15,
        "pattern": re.compile(r"(?:phạt\s+tiền|cắt\s+lương|trừ\s+lương|khấu\s+trừ\s+50%|trừ\s+100%\s+lương).{0,50}(?:đi\s+muộn|vi\s+phạm|kỷ\s+luật|lỗi)", re.IGNORECASE),
        "title": "Cấm phạt tiền, cắt lương thay cho xử lý kỷ luật lao động",
        "explanation": "Điều 127 BLLĐ 2019 nghiêm cấm dùng hình thức phạt tiền, cắt lương thay việc xử lý kỷ luật lao động.",
        "so_hieu": "45/2019/QH14",
        "dieu_so": "127",
        "legal_basis": "Điều 127, Bộ luật Lao động 2019 (45/2019/QH14)",
        "suggested_rewrite": "Việc xử lý vi phạm kỷ luật thực hiện theo nội quy lao động và quy định tại Bộ luật Lao động 2019; không áp dụng phạt tiền hoặc cắt lương trái luật.",
    },
    {
        "id": "rental_evict_no_notice",
        "types": ("thue_nha", "chung"),
        "severity": "danger",
        "penalty_points": 18,
        "pattern": re.compile(r"(?:lấy\s+lại\s+nhà|chấm\s+dứt\s+cho\s+thuê|buộc\s+dọn\s+đi).{0,60}(?:bất\s+cứ\s+lúc\s+nào|không\s+cần\s+báo\s+trước|trong\s+vòng\s+[1-7]\s*ngày|ngay\s+lập\s+tức)", re.IGNORECASE),
        "title": "Chủ nhà đòi lại nhà trước hạn không báo trước 30 ngày",
        "explanation": "Luật Nhà ở 2023 quy định bên đơn phương chấm dứt hợp đồng thuê nhà ở phải thông báo cho bên kia biết trước ít nhất 30 ngày (trừ khi các bên có thỏa thuận khác phù hợp luật).",
        "so_hieu": "27/2023/QH15",
        "dieu_so": "172",
        "legal_basis": "Điều 172, Luật Nhà ở 2023 (27/2023/QH15)",
        "suggested_rewrite": "Bên đơn phương chấm dứt hợp đồng thuê nhà ở phải có căn cứ hợp pháp và thông báo bằng văn bản cho bên kia trước ít nhất 30 ngày.",
    },
    {
        "id": "rental_keep_deposit_unfair",
        "types": ("thue_nha", "chung"),
        "severity": "warning",
        "penalty_points": 12,
        "pattern": re.compile(r"(?:không\s+hoàn\s+trả\s+tiền\s+cọc|mất\s+toàn\s+bộ\s+tiền\s+cọc|tịch\s+thu\s+cọc).{0,60}(?:mọi\s+trường\s+hợp|bất\s+kể\s+lý\s+do|chủ\s+nhà\s+bán\s+nhà)", re.IGNORECASE),
        "title": "Điều khoản mất tiền cọc bất lợi một chiều",
        "explanation": "Theo Điều 328 BLDS 2015, nghĩa vụ phạt cọc phải bình đẳng hai chiều: nếu bên cho thuê vi phạm thì phải trả lại tiền cọc và một khoản tiền tương đương tiền cọc.",
        "so_hieu": "91/2015/QH13",
        "dieu_so": "328",
        "legal_basis": "Điều 328, Bộ luật Dân sự 2015 (91/2015/QH13)",
        "suggested_rewrite": "Nếu bên thuê vi phạm hợp đồng thì mất tiền cọc; nếu bên cho thuê vi phạm hoặc lấy lại nhà trái thỏa thuận thì phải hoàn trả tiền cọc và bồi thường một khoản tương đương số tiền cọc.",
    },
    {
        "id": "loan_usury_over_20pct",
        "types": ("vay_tien", "chung"),
        "severity": "danger",
        "penalty_points": 22,
        "pattern": re.compile(r"lãi\s+suất.{0,40}(?:(?:[2-9][1-9]|[3-9]\d|\d{3,})\s*%\s*/?\s*năm|(?:[2-9]|[1-9]\d)\s*%\s*/?\s*tháng)", re.IGNORECASE),
        "title": "Lãi suất vay vượt mức trần 20%/năm (Trái luật Dân sự)",
        "explanation": "Điều 468 BLDS 2015 quy định lãi suất vay theo thỏa thuận giữa các cá nhân/tổ chức không được vượt quá 20%/năm; phần vượt quá 20%/năm không có hiệu lực.",
        "so_hieu": "91/2015/QH13",
        "dieu_so": "468",
        "legal_basis": "Điều 468, Bộ luật Dân sự 2015 (91/2015/QH13)",
        "suggested_rewrite": "Lãi suất cho vay theo thỏa thuận không vượt quá 20%/năm tính trên số tiền vay theo đúng Điều 468 Bộ luật Dân sự 2015.",
    },
    {
        "id": "general_waive_right_to_sue",
        "types": ("lao_dong", "thue_nha", "vay_tien", "chung"),
        "severity": "danger",
        "penalty_points": 18,
        "pattern": re.compile(r"(?:từ\s+bỏ\s+quyền\s+khiếu\s+nại|không\s+được\s+khởi\s+kiện|cam\s+kết\s+không\s+khiếu\s+kiện|không\s+khiếu\s+nại\s+ra\s+tòa)", re.IGNORECASE),
        "title": "Điều khoản tước quyền khiếu nại / khởi kiện ra Tòa án (Vô hiệu)",
        "explanation": "Quyền khởi kiện, khiếu nại để bảo vệ quyền và lợi ích hợp pháp là quyền hiến định; thỏa thuận tước bỏ quyền khởi kiện bị coi là vô hiệu theo Điều 123 BLDS 2015.",
        "so_hieu": "91/2015/QH13",
        "dieu_so": "123",
        "legal_basis": "Điều 123, Bộ luật Dân sự 2015 (91/2015/QH13)",
        "suggested_rewrite": "Mọi tranh chấp phát sinh được ưu tiên giải quyết bằng thương lượng; nếu không thành, mỗi bên có quyền yêu cầu Tòa án nhân dân có thẩm quyền giải quyết theo pháp luật.",
    },
    {
        "id": "general_unilateral_amend",
        "types": ("lao_dong", "thue_nha", "vay_tien", "chung"),
        "severity": "warning",
        "penalty_points": 10,
        "pattern": re.compile(r"(?:toàn\s+quyền\s+thay\s+đổi|đơn\s+phương\s+sửa\s+đổi|tự\s+ý\s+điều\s+chỉnh).{0,50}(?:giá|lương|điều\s+khoản|hợp\s+đồng).{0,40}(?:không\s+cần\s+đồng\s+ý|không\s+cần\s+thông\s+báo)", re.IGNORECASE),
        "title": "Điều khoản cho phép một bên tự ý sửa giá/lương không cần thỏa thuận",
        "explanation": "Việc sửa đổi hợp đồng phải có sự đồng ý của cả hai bên (Điều 421 BLDS 2015); điều khoản cho phép một bên tự ý thay đổi gây rủi ro cao cho bên yếu thế.",
        "so_hieu": "91/2015/QH13",
        "dieu_so": "421",
        "legal_basis": "Điều 421, Bộ luật Dân sự 2015 (91/2015/QH13)",
        "suggested_rewrite": "Mọi sửa đổi, bổ sung nội dung hợp đồng phải được hai bên thống nhất và lập thành phụ lục hợp đồng bằng văn bản.",
    },
]


def _detect_contract_type(text: str) -> str:
    low = (text or "").lower()
    if any(k in low for k in ("hợp đồng lao động", "người sử dụng lao động", "thử việc", "bảo hiểm xã hội")):
        return "lao_dong"
    if any(k in low for k in ("hợp đồng thuê nhà", "bên cho thuê", "tiền thuê nhà", "phòng trọ")):
        return "thue_nha"
    if any(k in low for k in ("hợp đồng vay", "bên cho vay", "lãi suất", "trả nợ")):
        return "vay_tien"
    return "chung"


def _split_contract_clauses(text: str) -> List[str]:
    """Tách hợp đồng thành từng Điều/đoạn rõ ràng để tô màu redline trực quan."""
    cleaned = re.sub(r"\r\n?", "\n", (text or "").strip())
    # Ưu tiên tách theo 'Điều X.' hoặc xuống dòng kép
    if len(re.findall(r"(?im)^(?:Điều\s+\d+[\.\:]|\d+\.\s+)", cleaned)) >= 2:
        parts = re.split(r"(?im)(?=^(?:Điều\s+\d+[\.\:]|\d+\.\s+))", cleaned)
    else:
        parts = re.split(r"\n{2,}|\n", cleaned)
    clauses = [p.strip() for p in parts if p and len(p.strip()) >= 12]
    return clauses[:80]


def scan_contract_text(
    db: Session,
    text: str,
    *,
    contract_type: str = "auto",
) -> Dict[str, Any]:
    """Quét rủi ro hợp đồng kiểu Redline + chấm điểm an toàn + gắn link PDF điều luật gốc."""
    safe_text, pii_types = redact_pii((text or "").strip())
    detected_type = _detect_contract_type(safe_text) if contract_type == "auto" else contract_type
    clauses_raw = _split_contract_clauses(safe_text)

    # Cache map so_hieu -> document_id từ PostgreSQL để bấm mở PDF highlight ngay lập tức
    needed_sh = list({r["so_hieu"] for r in CONTRACT_RISK_RULES})
    doc_id_by_sh: Dict[str, int] = {}
    for d_id, d_sh in db.query(Document.id, Document.so_hieu).filter(Document.so_hieu.in_(needed_sh)).all():
        if d_sh:
            doc_id_by_sh[d_sh] = int(d_id)

    clauses_out: List[Dict[str, Any]] = []
    total_penalty = 0
    danger_count = 0
    warning_count = 0
    safe_count = 0

    for idx, c_txt in enumerate(clauses_raw, start=1):
        matched_rule: Optional[Dict[str, Any]] = None
        for rule in CONTRACT_RISK_RULES:
            if detected_type not in rule["types"] and "chung" not in rule["types"]:
                continue
            if rule["pattern"].search(c_txt):
                matched_rule = rule
                break

        if matched_rule:
            sev = matched_rule["severity"]
            total_penalty += int(matched_rule["penalty_points"])
            if sev == "danger":
                danger_count += 1
            else:
                warning_count += 1
            clauses_out.append(
                {
                    "id": f"clause_{idx}",
                    "index": idx,
                    "text": c_txt,
                    "status": sev,
                    "rule_id": matched_rule["id"],
                    "issue_title": matched_rule["title"],
                    "explanation": matched_rule["explanation"],
                    "legal_basis": matched_rule["legal_basis"],
                    "so_hieu": matched_rule["so_hieu"],
                    "document_id": doc_id_by_sh.get(matched_rule["so_hieu"]),
                    "dieu_so": matched_rule["dieu_so"],
                    "suggested_rewrite": matched_rule["suggested_rewrite"],
                }
            )
        else:
            safe_count += 1
            clauses_out.append(
                {
                    "id": f"clause_{idx}",
                    "index": idx,
                    "text": c_txt,
                    "status": "safe",
                    "rule_id": None,
                    "issue_title": None,
                    "explanation": None,
                    "legal_basis": None,
                    "so_hieu": None,
                    "document_id": None,
                    "dieu_so": None,
                    "suggested_rewrite": None,
                }
            )

    safety_score = max(0, min(100, 100 - total_penalty))
    if safety_score >= 85:
        risk_level = "An toàn"
    elif safety_score >= 60:
        risk_level = "Cần lưu ý chỉnh sửa"
    else:
        risk_level = "Rủi ro pháp lý cao"

    return {
        "contract_type": detected_type,
        "safety_score": safety_score,
        "risk_level": risk_level,
        "total_clauses": len(clauses_out),
        "danger_count": danger_count,
        "warning_count": warning_count,
        "safe_count": safe_count,
        "pii_redacted_types": pii_types,
        "clauses": clauses_out,
    }
