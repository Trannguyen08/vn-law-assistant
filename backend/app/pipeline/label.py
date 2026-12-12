"""Module gán nhãn dữ liệu pháp luật: Rule-based (từ điển) + Tùy chọn Claude LLM batch có cache."""

from __future__ import annotations

import hashlib
import json
import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.core.config import settings
from app.pipeline.parse import ParsedNode

logger = logging.getLogger(__name__)

# Từ điển nhận diện lĩnh vực
DOMAIN_KEYWORDS: Dict[str, List[str]] = {
    "Hiến pháp & Tổ chức nhà nước": ["hiến pháp", "quốc hội", "chính phủ", "chủ tịch nước", "hội đồng nhân dân", "ủy ban nhân dân", "tòa án", "viện kiểm sát"],
    "Dân sự": ["dân sự", "hợp đồng", "thừa kế", "sở hữu", "giao dịch dân sự", "bồi thường thiệt hại ngoài hợp đồng", "tài sản"],
    "Hình sự": ["hình sự", "tội phạm", "phạt tù", "chung thân", "tử hình", "truy cứu trách nhiệm hình sự", "án treo"],
    "Lao động": ["lao động", "người sử dụng lao động", "hợp đồng lao động", "tiền lương", "bảo hiểm xã hội", "công đoàn", "thời giờ làm việc", "sa thải"],
    "Đất đai & Bất động sản": ["đất đai", "quyền sử dụng đất", "nhà ở", "kinh doanh bất động sản", "giải phóng mặt bằng", "thu hồi đất", "sổ đỏ"],
    "Doanh nghiệp & Đầu tư": ["doanh nghiệp", "công ty cổ phần", "công ty tnhh", "đầu tư", "đấu thầu", "phá sản", "thương mại", "cạnh tranh", "chứng khoán"],
    "Thuế & Tài chính": ["thuế", "ngân sách", "kế toán", "kiểm toán", "ngân hàng", "tổ chức tín dụng", "hải quan", "phí và lệ phí", "giá"],
    "Giao thông": ["giao thông", "đường bộ", "đường sắt", "hàng không", "hàng hải", "đường thủy", "giấy phép lái xe", "nồng độ cồn"],
    "Hôn nhân & Gia đình": ["hôn nhân", "gia đình", "ly hôn", "kết hôn", "con chung", "cấp dưỡng", "trẻ em", "bình đẳng giới"],
    "An ninh mạng & Công nghệ": ["an ninh mạng", "dữ liệu cá nhân", "giao dịch điện tử", "viễn thông", "công nghệ thông tin", "an toàn thông tin"],
    "Sở hữu trí tuệ": ["sở hữu trí tuệ", "bản quyền", "quyền tác giả", "nhãn hiệu", "sáng chế", "kiểu dáng công nghiệp"],
    "Giáo dục & Y tế": ["giáo dục", "đào tạo", "đại học", "khám bệnh", "chữa bệnh", "dược", "bảo hiểm y tế", "an toàn thực phẩm"],
    "Môi trường & Tài nguyên": ["môi trường", "tài nguyên nước", "khoáng sản", "lâm nghiệp", "thủy sản", "biển đảo"],
    "Hành chính & Tố tụng": ["xử lý vi phạm hành chính", "khiếu nại", "tố cáo", "tố tụng", "thi hành án", "công chức", "viên chức", "căn cước", "cư trú"],
}

# Từ điển nhận diện loại điều khoản cấp Điều
CLAUSE_TYPE_RULES: List[tuple[str, List[str]]] = [
    ("Định nghĩa / Giải thích từ ngữ", ["giải thích từ ngữ", "trong luật này, các từ ngữ dưới đây được hiểu", "được hiểu như sau", "khái niệm"]),
    ("Hành vi bị nghiêm cấm", ["hành vi bị nghiêm cấm", "nghiêm cấm", "cấm các hành vi", "không được thực hiện"]),
    ("Chế tài / Xử phạt", ["xử phạt", "phạt tiền", "phạt tù", "xử lý vi phạm", "tước quyền sử dụng", "bồi thường thiệt hại", "cưỡng chế", "cải tạo không giam giữ"]),
    ("Quyền", ["quyền của", "có quyền", "được quyền", "quyền và lợi ích hợp pháp"]),
    ("Nghĩa vụ / Trách nhiệm", ["nghĩa vụ của", "có nghĩa vụ", "có trách nhiệm", "phải thực hiện", "trách nhiệm của"]),
    ("Thủ tục / Hồ sơ", ["trình tự, thủ tục", "hồ sơ gồm", "thời hạn giải quyết", "nộp hồ sơ", "cấp giấy phép", "đăng ký"]),
    ("Phạm vi & Đối tượng áp dụng", ["phạm vi điều chỉnh", "đối tượng áp dụng", "nguyên tắc chung", "nguyên tắc cơ bản"]),
    ("Điều khoản thi hành", ["hiệu lực thi hành", "quy định chuyển tiếp", "tổ chức thực hiện", "luật này có hiệu lực"]),
]

# Regex trích xuất thực thể pháp lý (mức phạt, thời hạn, cơ quan)
RE_MONEY = re.compile(r"\b\d+(?:[.,]\d+)*\s*(?:triệu|tỷ|nghìn|ngàn)?\s*đồng\b", re.IGNORECASE)
RE_DURATION = re.compile(r"\b\d+\s*(?:ngày làm việc|ngày|tháng|năm|giờ)\b", re.IGNORECASE)
RE_AGENCY = re.compile(
    r"\b(?:Quốc hội|Chính phủ|Thủ tướng Chính phủ|Bộ [A-ZĐ][a-zà-ỹ\s]{2,30}|Ủy ban nhân dân|Tòa án nhân dân|Viện kiểm sát nhân dân|Hội đồng nhân dân)\b"
)


def infer_domain_rule(title: str, text: str, existing_domain: Optional[str] = None) -> tuple[str, float]:
    """Suy luận lĩnh vực pháp luật bằng từ điển (ưu tiên tuyệt đối tên luật, bỏ qua lời mở đầu 'Căn cứ Hiến pháp/Quốc hội')."""
    if existing_domain and existing_domain.strip():
        return existing_domain.strip(), 0.95

    title_low = (title or "").lower()
    # 1. So khớp trên tên văn bản trước
    best_domain = None
    best_hits = 0
    for domain, keywords in DOMAIN_KEYWORDS.items():
        hits = sum(1 for kw in keywords if kw in title_low)
        if hits > best_hits:
            best_hits = hits
            best_domain = domain
    if best_domain and best_hits > 0:
        return best_domain, round(min(0.95, 0.75 + 0.1 * best_hits), 2)

    # 2. Nếu tên chưa khớp, kiểm tra phần nội dung sau Điều 1 (tránh lời mở đầu 'Quốc hội / Hiến pháp')
    body_start = text.find("Điều 1")
    body = (text[body_start : body_start + 3500] if body_start != -1 else text[:3000]).lower()
    preamble_noise = {"hiến pháp", "quốc hội", "chính phủ"}
    best_domain = "Hành chính & Tố tụng"
    best_hits = 0
    for domain, keywords in DOMAIN_KEYWORDS.items():
        hits = sum(1 for kw in keywords if kw not in preamble_noise and kw in body)
        if hits > best_hits:
            best_hits = hits
            best_domain = domain
    confidence = min(0.9, 0.55 + 0.08 * best_hits) if best_hits > 0 else 0.45
    return best_domain, round(confidence, 2)


def label_document_rule_based(
    metadata: Dict[str, Any],
    clean_text: str,
    nodes: List[ParsedNode],
) -> List[Dict[str, Any]]:
    """
    Gán nhãn cấp văn bản và cấp Điều bằng rule/từ điển.
    Trả về list dict: {node_temp_id (or None), category, value, source, confidence}.
    """
    labels: List[Dict[str, Any]] = []
    title = metadata.get("ten") or ""
    domain, dom_conf = infer_domain_rule(title, clean_text, metadata.get("linh_vuc"))

    # Nhãn cấp văn bản
    labels.append({
        "node_temp_id": None,
        "category": "linh_vuc",
        "value": domain,
        "source": "rule",
        "confidence": dom_conf,
    })
    if metadata.get("loai_van_ban"):
        labels.append({
            "node_temp_id": None,
            "category": "loai_van_ban",
            "value": metadata["loai_van_ban"],
            "source": "rule",
            "confidence": 0.95,
        })
    if metadata.get("tinh_trang_hieu_luc"):
        labels.append({
            "node_temp_id": None,
            "category": "tinh_trang",
            "value": metadata["tinh_trang_hieu_luc"],
            "source": "rule",
            "confidence": 0.9,
        })

    # Nhãn cấp Điều
    for node in nodes:
        if node.level != "dieu":
            continue
        combined = f"{node.tieu_de} {node.noi_dung}".lower()
        matched_types = []
        for ctype, kws in CLAUSE_TYPE_RULES:
            hits = sum(1 for kw in kws if kw in combined)
            if hits > 0:
                matched_types.append((ctype, min(0.95, 0.65 + 0.1 * hits)))

        if not matched_types:
            matched_types.append(("Quy định chung", 0.5))

        for ctype, conf in matched_types[:2]:
            labels.append({
                "node_temp_id": node.temp_id,
                "category": "loai_dieu_khoan",
                "value": ctype,
                "source": "rule",
                "confidence": round(conf, 2),
            })

        # Trích xuất từ khóa từ tiêu đề Điều
        if node.tieu_de and len(node.tieu_de) > 3:
            labels.append({
                "node_temp_id": node.temp_id,
                "category": "tu_khoa",
                "value": node.tieu_de[:120],
                "source": "rule",
                "confidence": 0.8,
            })

        # Trích xuất thực thể (mức phạt, thời hạn, cơ quan)
        raw_article = f"{node.tieu_de} {node.noi_dung}"
        for m in list(RE_MONEY.findall(raw_article))[:2]:
            labels.append({
                "node_temp_id": node.temp_id,
                "category": "thuc_the",
                "value": f"Mức tiền: {m.strip()}",
                "source": "rule",
                "confidence": 0.85,
            })
        for d in list(dict.fromkeys(RE_DURATION.findall(raw_article)))[:2]:
            labels.append({
                "node_temp_id": node.temp_id,
                "category": "thuc_the",
                "value": f"Thời hạn: {d.strip()}",
                "source": "rule",
                "confidence": 0.8,
            })
        for ag in list(dict.fromkeys(RE_AGENCY.findall(raw_article)))[:2]:
            labels.append({
                "node_temp_id": node.temp_id,
                "category": "thuc_the",
                "value": f"Cơ quan: {ag.strip()}",
                "source": "rule",
                "confidence": 0.85,
            })

    return labels


def _llm_cache_path() -> Path:
    p = settings.data_path / "llm_label_cache.json"
    return p


def _load_llm_cache() -> Dict[str, Any]:
    p = _llm_cache_path()
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def _save_llm_cache(cache: Dict[str, Any]) -> None:
    p = _llm_cache_path()
    p.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")


def label_articles_with_llm(
    doc_title: str,
    nodes: List[ParsedNode],
    max_articles: int = 15,
) -> List[Dict[str, Any]]:
    """
    Gán nhãn nâng cao bằng Claude API theo batch (có cache và giới hạn chi phí).
    Nếu chưa cấu hình ANTHROPIC_API_KEY thì trả về danh sách rỗng an toàn.
    """
    if not settings.anthropic_api_key:
        logger.info("Bỏ qua gán nhãn LLM vì chưa cấu hình ANTHROPIC_API_KEY.")
        return []

    dieu_nodes = [n for n in nodes if n.level == "dieu"][:max_articles]
    if not dieu_nodes:
        return []

    cache = _load_llm_cache()
    results: List[Dict[str, Any]] = []
    uncached: List[ParsedNode] = []

    for node in dieu_nodes:
        key = hashlib.md5(f"{doc_title}|{node.so_thu_tu}|{node.noi_dung[:400]}".encode("utf-8")).hexdigest()
        if key in cache:
            for item in cache[key]:
                results.append({**item, "node_temp_id": node.temp_id})
        else:
            uncached.append(node)

    if not uncached:
        return results

    try:
        from anthropic import Anthropic

        client = Anthropic(api_key=settings.anthropic_api_key)
        batch_text = "\n\n".join(
            f"[ID={n.temp_id}] Điều {n.so_thu_tu}. {n.tieu_de}\n{n.noi_dung[:500]}"
            for n in uncached[:10]
        )
        prompt = (
            f"Bạn là chuyên gia pháp lý Việt Nam. Hãy gán nhãn cho các điều luật sau của '{doc_title}'.\n"
            "Trả về JSON array dạng: "
            '[{"id": <temp_id>, "loai_dieu_khoan": "<1 nhãn ngắn>", "tu_khoa": ["<kw1>", "<kw2>"]}]. '
            "Chỉ trả về JSON hợp lệ, không thêm giải thích.\n\n"
            f"{batch_text}"
        )
        msg = client.messages.create(
            model=settings.claude_model,
            max_tokens=1200,
            messages=[{"role": "user", "content": prompt}],
        )
        raw_out = msg.content[0].text.strip()
        m = re.search(r"\[.*\]", raw_out, re.DOTALL)
        parsed = json.loads(m.group(0)) if m else []
        node_by_id = {n.temp_id: n for n in uncached}

        for row in parsed:
            nid = row.get("id")
            node = node_by_id.get(nid)
            if not node:
                continue
            item_labels = []
            if row.get("loai_dieu_khoan"):
                item_labels.append({
                    "category": "loai_dieu_khoan",
                    "value": str(row["loai_dieu_khoan"])[:120],
                    "source": "llm",
                    "confidence": 0.9,
                })
            for kw in (row.get("tu_khoa") or [])[:3]:
                item_labels.append({
                    "category": "tu_khoa",
                    "value": str(kw)[:120],
                    "source": "llm",
                    "confidence": 0.88,
                })
            key = hashlib.md5(f"{doc_title}|{node.so_thu_tu}|{node.noi_dung[:400]}".encode("utf-8")).hexdigest()
            cache[key] = item_labels
            for it in item_labels:
                results.append({**it, "node_temp_id": nid})

        _save_llm_cache(cache)
    except Exception as exc:
        logger.warning("Gán nhãn LLM gặp lỗi (bỏ qua an toàn): %s", exc)

    return results


# ---------------------------------------------------------------------------
# Supervised ML Classifier Integration (trained by backend/training/train_legal_classifier.py)
# ---------------------------------------------------------------------------
_ML_BUNDLE_CACHE: Optional[Dict[str, Any]] = None
_ML_BUNDLE_LOAD_ATTEMPTED: bool = False


def _load_ml_classifier_bundle(model_path: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    """Lazy-load trained scikit-learn classifier bundle if present on disk."""
    global _ML_BUNDLE_CACHE, _ML_BUNDLE_LOAD_ATTEMPTED
    if model_path is None and _ML_BUNDLE_LOAD_ATTEMPTED:
        return _ML_BUNDLE_CACHE

    target = model_path or (settings.data_path / "models" / "legal_clause_classifier.joblib")
    if model_path is None:
        _ML_BUNDLE_LOAD_ATTEMPTED = True

    if not target.exists():
        return None
    try:
        import joblib

        bundle = joblib.load(target)
        if model_path is None:
            _ML_BUNDLE_CACHE = bundle
        return bundle
    except Exception as exc:
        logger.warning("Không nạp được ML classifier tại %s: %s", target, exc)
        return None


def predict_clause_type_ml(
    title: str,
    content: str,
    *,
    model_path: Optional[Path] = None,
    min_confidence: float = 0.45,
) -> Optional[tuple[str, float]]:
    """Dự đoán loại điều khoản (`loai_dieu_khoan`) bằng mô hình ML đã huấn luyện."""
    bundle = _load_ml_classifier_bundle(model_path=model_path)
    if not bundle or "clause_classifier" not in bundle:
        return None
    clf = bundle["clause_classifier"]
    text = f"{title or ''} {(content or '')[:1200]}".strip()
    if not text:
        return None
    probs = clf.predict_proba([text])[0]
    best_idx = int(probs.argmax())
    conf = float(probs[best_idx])
    if conf < min_confidence:
        return None
    return str(clf.classes_[best_idx]), round(conf, 4)


def predict_domain_ml(
    title: str,
    text: str,
    *,
    model_path: Optional[Path] = None,
    min_confidence: float = 0.50,
) -> Optional[tuple[str, float]]:
    """Dự đoán lĩnh vực pháp luật (`linh_vuc`) bằng mô hình ML đã huấn luyện."""
    bundle = _load_ml_classifier_bundle(model_path=model_path)
    if not bundle or "domain_classifier" not in bundle:
        return None
    clf = bundle["domain_classifier"]
    sample = f"{title or ''} {(text or '')[:1000]}".strip()
    if not sample:
        return None
    probs = clf.predict_proba([sample])[0]
    best_idx = int(probs.argmax())
    conf = float(probs[best_idx])
    if conf < min_confidence:
        return None
    return str(clf.classes_[best_idx]), round(conf, 4)


def label_document_hybrid(
    metadata: Dict[str, Any],
    clean_text: str,
    nodes: List[ParsedNode],
    *,
    model_path: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    """Kết hợp Rule-based + Supervised ML classifier (nếu model đã train) với source='ml_model'."""
    labels = label_document_rule_based(metadata, clean_text, nodes)
    bundle = _load_ml_classifier_bundle(model_path=model_path)
    if not bundle:
        return labels

    title = metadata.get("ten") or ""
    ml_domain = predict_domain_ml(title, clean_text, model_path=model_path)
    if ml_domain and not metadata.get("linh_vuc"):
        dom_val, dom_conf = ml_domain
        for lbl in labels:
            if lbl.get("node_temp_id") is None and lbl.get("category") == "linh_vuc":
                if dom_conf > float(lbl.get("confidence", 0.0)):
                    lbl["value"] = dom_val
                    lbl["source"] = "ml_model"
                    lbl["confidence"] = dom_conf
                break

    for node in nodes:
        if node.level != "dieu":
            continue
        ml_clause = predict_clause_type_ml(node.tieu_de, node.noi_dung, model_path=model_path)
        if ml_clause:
            c_val, c_conf = ml_clause
            labels.append(
                {
                    "node_temp_id": node.temp_id,
                    "category": "loai_dieu_khoan",
                    "value": c_val,
                    "source": "ml_model",
                    "confidence": c_conf,
                }
            )
    return labels
