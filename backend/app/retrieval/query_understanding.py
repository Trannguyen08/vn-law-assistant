"""Module Hiểu câu hỏi (Query Understanding) cho chatbot tra cứu luật Việt Nam.

Các bước (mỗi bước bật/tắt độc lập qua config/retrieval.yaml):
1. Gộp lịch sử hội thoại thành câu hỏi độc lập (history rewrite).
2. Viết lại câu hỏi đời thường sang ngôn ngữ pháp lý (legal rewrite).
3. Multi-query: sinh 3 cách diễn đạt khác nhau để tìm song song + RRF.
4. Phân loại lĩnh vực pháp lý kèm độ tin cậy (confidence); chỉ filter nếu >= ngưỡng config.
5. Tách câu hỏi phức hợp thành các câu con (sub-questions).
6. Mở rộng truy vấn bằng từ điển đồng nghĩa pháp lý (config/legal_synonyms.yaml).

Đầu ra của LLM bắt buộc theo JSON schema rõ ràng (Pydantic), có timeout và fallback an toàn về câu hỏi gốc.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import httpx
import yaml
from pydantic import BaseModel, Field, ValidationError

from app.core.config import ROOT_DIR, settings
from app.retrieval.config import RetrievalConfig, get_retrieval_config

logger = logging.getLogger(__name__)

KNOWN_DOMAINS: List[str] = [
    "Thuế & Tài chính",
    "Hình sự",
    "Lao động",
    "Lao động & BHXH",
    "Dân sự",
    "Doanh nghiệp & Đầu tư",
    "Hôn nhân & Gia đình",
    "Giao thông",
    "An ninh mạng & Công nghệ",
    "An ninh mạng & CNTT",
    "Đất đai",
    "Đất đai & Bất động sản",
    "Nhà ở & Xây dựng",
    "Giáo dục",
    "Y tế",
    "Môi trường & Tài nguyên",
    "Hành chính & Tố tụng",
    "Hành chính & Cư trú",
    "Quốc phòng & An ninh",
    "Hiến pháp & Tổ chức nhà nước",
]


class QueryUnderstandingSchema(BaseModel):
    """Schema JSON bắt buộc cho đầu ra của LLM Query Understanding."""

    standalone_question: str = Field(..., description="Câu hỏi độc lập sau khi gộp lịch sử hội thoại.")
    legal_query: str = Field(..., description="Câu hỏi đã chuyển sang thuật ngữ pháp lý Việt Nam chuẩn.")
    multi_queries: List[str] = Field(
        default_factory=list,
        description="Tối đa 3 cách diễn đạt khác nhau cho cùng câu hỏi để tăng độ phủ tìm kiếm.",
    )
    predicted_domain: Optional[str] = Field(
        default=None,
        description="Lĩnh vực pháp luật phù hợp nhất trong danh sách chuẩn, hoặc null nếu không chắc.",
    )
    domain_confidence: float = Field(
        default=0.0,
        ge=0.0,
        le=1.0,
        description="Độ tin cậy phân loại lĩnh vực trong khoảng [0.0, 1.0].",
    )
    sub_questions: List[str] = Field(
        default_factory=list,
        description="Nếu câu hỏi phức hợp có nhiều ý độc lập, tách thành các câu hỏi con; nếu đơn giản để rỗng.",
    )


def load_legal_synonyms(path: Optional[Path] = None) -> List[Dict[str, List[str]]]:
    syn_path = path or (ROOT_DIR / "config" / "legal_synonyms.yaml")
    if not syn_path.exists():
        return []
    raw = yaml.safe_load(syn_path.read_text(encoding="utf-8")) or {}
    return list(raw.get("synonyms") or [])


def expand_query_with_synonyms(
    query: str,
    synonyms: List[Dict[str, List[str]]],
    max_terms: int = 4,
) -> Optional[str]:
    """Thay thế trực tiếp cụm từ đời thường bằng thuật ngữ pháp lý chuẩn (loại nhiễu văn nói cho BM25 & Reranker)."""
    rewritten = (query or "").strip()
    low = rewritten.lower()
    matched_legal: List[str] = []
    seen = set()
    replaced_any = False
    for entry in synonyms:
        colloquials = sorted((entry.get("colloquial") or []), key=len, reverse=True)
        legals = entry.get("legal") or []
        hit_colloq = next((c for c in colloquials if c.lower() in low), None)
        if hit_colloq:
            for term in legals:
                t_low = term.lower()
                if t_low not in low and t_low not in seen:
                    seen.add(t_low)
                    matched_legal.append(term)
                    if len(matched_legal) >= max_terms:
                        break
            if legals:
                rewritten = re.sub(re.escape(hit_colloq), legals[0], rewritten, flags=re.IGNORECASE)
                low = rewritten.lower()
                replaced_any = True
        if len(matched_legal) >= max_terms:
            break
    if not matched_legal:
        return None
    if replaced_any:
        extra = [t for t in matched_legal if t.lower() not in rewritten.lower()]
        return f"{rewritten} {' '.join(extra)}".strip() if extra else rewritten.strip()
    return f"{rewritten} {' '.join(matched_legal)}".strip()


_INFORMAL_MAP = [
    (re.compile(r"\b(k|ko|kh|kô)\b", re.IGNORECASE), "không"),
    (re.compile(r"\b(đc|dc)\b", re.IGNORECASE), "được"),
    (re.compile(r"\b(bnh|bn)\b", re.IGNORECASE), "bao nhiêu"),
    (re.compile(r"\bgplx\b", re.IGNORECASE), "giấy phép lái xe"),
    (re.compile(r"\bcccd\b", re.IGNORECASE), "căn cước công dân"),
    (re.compile(r"\bbhxh\b", re.IGNORECASE), "bảo hiểm xã hội"),
    (re.compile(r"\bbhyt\b", re.IGNORECASE), "bảo hiểm y tế"),
    (re.compile(r"\b(hđlđ|hdld)\b", re.IGNORECASE), "hợp đồng lao động"),
    (re.compile(r"\btncn\b", re.IGNORECASE), "thu nhập cá nhân"),
]


def normalize_informal_vi(text: str) -> str:
    """Chuẩn hóa nhanh viết tắt/teencode tiếng Việt (0.1ms, không cần gọi LLM)."""
    out = (text or "").strip()
    for pat, repl in _INFORMAL_MAP:
        out = pat.sub(repl, out)
    return re.sub(r"\s+", " ", out).strip()


# ---------------------------------------------------------------------------
# Local Trained Query Router (trained by backend/training/train_query_router.py)
# ---------------------------------------------------------------------------
_ROUTER_CACHE: Optional[Any] = None
_ROUTER_LOAD_ATTEMPTED: bool = False
_ANAPHORA_RE = re.compile(
    r"\b(trường hợp trên|trường hợp đó|vừa nêu|vừa rồi|quy định này|điều đó|mức phạt đó|vậy còn|thế còn|còn nếu|như vậy thì|bên kia)\b",
    re.IGNORECASE,
)


def _load_query_router(model_path: Optional[Path] = None) -> Optional[Any]:
    global _ROUTER_CACHE, _ROUTER_LOAD_ATTEMPTED
    if model_path is None and _ROUTER_LOAD_ATTEMPTED:
        return _ROUTER_CACHE
    target = model_path or (settings.data_path / "models" / "query_router.joblib")
    if model_path is None:
        _ROUTER_LOAD_ATTEMPTED = True
    if not target.exists():
        return None
    try:
        import joblib

        bundle = joblib.load(target)
        router = bundle.get("router") if isinstance(bundle, dict) else bundle
        if model_path is None:
            _ROUTER_CACHE = router
        return router
    except Exception as exc:
        logger.warning("Không nạp được Query Router tại %s: %s", target, exc)
        return None


def predict_query_route(
    question: str,
    *,
    model_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Phân loại nhánh truy vấn cục bộ (<2ms): direct_search | needs_rewrite | out_of_scope."""
    t0 = time.perf_counter()
    router = _load_query_router(model_path=model_path)
    if router is None or not (question or "").strip():
        return {"route": "unknown", "confidence": 0.0, "router_ms": 0.0}
    try:
        probs = router.predict_proba([question.strip()])[0]
        idx = int(probs.argmax())
        route = str(router.classes_[idx])
        conf = round(float(probs[idx]), 4)
        # Bảo vệ an toàn: nếu câu có đại từ hồi chỉ rõ rệt -> ép sang needs_rewrite
        if route == "direct_search" and _ANAPHORA_RE.search(question):
            route = "needs_rewrite"
            conf = max(conf, 0.85)
        return {
            "route": route,
            "confidence": conf,
            "router_ms": round((time.perf_counter() - t0) * 1000.0, 3),
        }
    except Exception:
        return {"route": "unknown", "confidence": 0.0, "router_ms": 0.0}


def _rewrite_followup_locally(question: str, history: List[Dict[str, str]]) -> str:
    """Nối ngữ cảnh câu hỏi tiếp nối cực nhanh (<1ms) bằng câu hỏi gần nhất trong lịch sử, tránh tốn 6-8s gọi LLM."""
    last_user = ""
    for msg in reversed(history or []):
        if (msg.get("role") or "").lower() == "user" and (msg.get("content") or "").strip():
            last_user = str(msg["content"]).strip()
            break
    if not last_user:
        return question
    # Gộp chủ đề câu trước + câu hỏi tiếp nối thành truy vấn độc lập gọn gàng
    base_topic = last_user.rstrip("?.! ").strip()[:140]
    return f"{base_topic} — {question.strip()}"


class QueryUnderstander:
    """Điều phối phân tích và mở rộng câu hỏi pháp luật bằng LLM + từ điển đồng nghĩa + fallback."""

    def __init__(
        self,
        config: Optional[RetrievalConfig] = None,
        *,
        llm_callable: Optional[Callable[[str, float], str]] = None,
    ):
        self.config = config or get_retrieval_config()
        self._llm_callable = llm_callable
        syn_rel = str(self.config.query_understanding.get("synonyms_file", "config/legal_synonyms.yaml"))
        syn_path = Path(syn_rel) if Path(syn_rel).is_absolute() else (ROOT_DIR / syn_rel)
        self._synonyms = load_legal_synonyms(syn_path)

    def _call_gemini_json(self, prompt: str, timeout: float) -> str:
        api_key = os.getenv("GEMINI_API_KEY", "").strip() or getattr(settings, "gemini_api_key", "").strip()
        if not api_key:
            raise RuntimeError("GEMINI_API_KEY is not configured")
        primary = str(self.config.llm.get("gemini_model", "gemini-3.1-flash-lite"))
        candidates = [primary]
        if "gemini-3-flash-preview" not in candidates:
            candidates.append("gemini-3-flash-preview")

        headers = {"x-goog-api-key": api_key, "Content-Type": "application/json"}
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.1,
                "maxOutputTokens": 350,
                "responseMimeType": "application/json",
                "thinkingConfig": {"thinkingBudget": 0},
            },
        }
        last_exc: Optional[Exception] = None
        for model in candidates:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            try:
                resp = httpx.post(url, headers=headers, json=payload, timeout=timeout)
                resp.raise_for_status()
                data = resp.json()
                return data["candidates"][0]["content"]["parts"][0]["text"]
            except Exception as exc:
                last_exc = exc
                continue
        raise last_exc or RuntimeError("Gemini query understanding failed")

    def _build_prompt(
        self,
        question: str,
        history: Optional[List[Dict[str, str]]],
    ) -> str:
        qcfg = self.config.query_understanding
        hist_text = ""
        if qcfg.get("enable_history_rewrite", True) and history:
            recent = history[-6:]
            lines = [f"- {m.get('role', 'user')}: {m.get('content', '')[:300]}" for m in recent]
            hist_text = "LỊCH SỬ HỘI THOẠI GẦN NHẤT:\n" + "\n".join(lines) + "\n\n"

        multi_n = int(qcfg.get("multi_query_count", 3))
        domains_str = ", ".join(f'"{d}"' for d in KNOWN_DOMAINS)

        return (
            "Bạn là chuyên gia phân tích câu hỏi pháp luật Việt Nam cho hệ thống tìm kiếm văn bản luật.\n"
            f"{hist_text}"
            f"CÂU HỎI HIỆN TẠI: {question}\n\n"
            "QUY TẮC QUAN TRỌNG:\n"
            "- Chỉ dùng LỊCH SỬ HỘI THOẠI nếu câu hỏi hiện tại phụ thuộc ngữ cảnh trước (vd: 'thế còn...', 'vậy thì...', 'trường hợp đó...'). "
            "Nếu câu hỏi hiện tại đổi sang chủ đề mới hoàn toàn thì BỎ QUA lịch sử.\n"
            "- Luôn chuẩn hóa ngôn ngữ đời thường/viết tắt (vd: 'k' -> 'không', 'đóng thuế' -> 'nộp thuế/trốn thuế', 'có bị sao không' -> 'bị xử phạt vi phạm hành chính hoặc truy cứu trách nhiệm hình sự như thế nào').\n"
            "- Khi câu hỏi hỏi về hậu quả pháp lý / chế tài (vd: 'có bị sao không', 'phạt bao nhiêu'), `multi_queries` PHẢI bao gồm cả 2 góc nhìn: (1) xử phạt vi phạm hành chính theo Nghị định chuyên ngành và (2) truy cứu trách nhiệm hình sự theo Bộ luật Hình sự (nếu có tội danh tương ứng như Tội trốn thuế, Tội vi phạm quy định giao thông...).\n"
            "- Phân loại lĩnh vực theo ĐỐI TƯỢNG PHÁP LÝ CHÍNH của câu hỏi (vd: 'kinh doanh không đóng thuế' -> 'Thuế & Tài chính'; 'mở công ty' -> 'Doanh nghiệp & Đầu tư').\n"
            "- Nếu câu hỏi hỏi 2 ý độc lập (vd: 'có bị cấm hay trừ điểm bằng lái không'), hãy tách rõ vào `sub_questions`.\n\n"
            "Trả về DUY NHẤT 1 JSON hợp lệ (không markdown, không giải thích) đúng schema sau:\n"
            "{\n"
            '  "standalone_question": "Câu hỏi độc lập đầy đủ ngữ cảnh",\n'
            '  "legal_query": "Viết lại câu hỏi bằng thuật ngữ pháp lý Việt Nam chính xác (vd: đuổi việc -> đơn phương chấm dứt hợp đồng lao động)",\n'
            f'  "multi_queries": ["Cách diễn đạt pháp lý 1", "Cách diễn đạt 2"] (tối đa {multi_n} câu),\n'
            f'  "predicted_domain": Chọn 1 lĩnh vực trong [{domains_str}] hoặc null nếu không chắc chắn,\n'
            '  "domain_confidence": Số thực từ 0.0 đến 1.0,\n'
            '  "sub_questions": ["Câu con 1", "Câu con 2"] (chỉ tách nếu có từ 2 ý pháp lý độc lập trở lên, còn không thì [])\n'
            "}\n"
        )

    def _fallback_result(
        self,
        question: str,
        explicit_domain: Optional[str],
        reason: str,
    ) -> Dict[str, Any]:
        norm_q = normalize_informal_vi(question)
        queries = [norm_q] if norm_q else [question]
        if bool(self.config.query_understanding.get("enable_synonym_expansion", True)):
            expanded = expand_query_with_synonyms(norm_q or question, self._synonyms)
            if expanded and expanded not in queries:
                queries.append(expanded)
            # Nếu câu hỏi khớp cụm pháp lý cốt lõi (vd: 'tự vệ' -> 'phòng vệ chính đáng', 'vượt quá giới hạn phòng vệ chính đáng'),
            # sinh thêm 1 truy vấn tập trung thuần thuật ngữ pháp lý để kéo đủ cả Điều loại trừ TNHS lẫn Điều tội danh liên quan
            low_q = (norm_q or question).lower()
            extra_terms: List[str] = []
            for entry in self._synonyms:
                colloqs = entry.get("colloquial") or []
                if any(c.lower() in low_q for c in colloqs):
                    for t in (entry.get("legal") or [])[:2]:
                        if t not in extra_terms:
                            extra_terms.append(t)
            if len(extra_terms) >= 2:
                focused = " ".join(extra_terms[:4])
                if focused not in queries:
                    queries.append(focused)
        return {
            "original_question": question,
            "standalone_question": norm_q or question,
            "legal_query": queries[-1],
            "multi_queries": queries[1:],
            "sub_questions": [],
            "predicted_domain": explicit_domain,
            "domain_confidence": 1.0 if explicit_domain else 0.0,
            "applied_domain_filter": explicit_domain,
            "search_queries": queries,
            "used_fallback": True,
            "fallback_reason": reason,
        }

    def understand(
        self,
        question: str,
        *,
        history: Optional[List[Dict[str, str]]] = None,
        explicit_domain: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Phân tích câu hỏi, sinh danh sách truy vấn mở rộng và quyết định có filter lĩnh vực không."""
        qcfg = self.config.query_understanding
        q_clean = (question or "").strip()
        if not q_clean:
            return self._fallback_result(q_clean, explicit_domain, "empty_question")

        if not bool(qcfg.get("enabled", True)):
            return self._fallback_result(q_clean, explicit_domain, "disabled_in_config")

        # Chạy Local Query Router (<2ms) để bỏ qua LLM Call #1 cho câu hỏi tự đủ nghĩa (kể cả multi-turn)
        route_info = predict_query_route(q_clean)
        if self._llm_callable is None:
            if not history:
                res = self._fallback_result(q_clean, explicit_domain, "fast_local_single_turn")
                res.update(
                    {
                        "router_decision": route_info["route"],
                        "router_confidence": route_info["confidence"],
                        "router_ms": route_info["router_ms"],
                    }
                )
                return res
            if route_info["route"] == "direct_search" and route_info["confidence"] >= 0.72:
                res = self._fallback_result(q_clean, explicit_domain, "fast_local_router_direct_search")
                res.update(
                    {
                        "router_decision": route_info["route"],
                        "router_confidence": route_info["confidence"],
                        "router_ms": route_info["router_ms"],
                    }
                )
                return res
            if route_info["route"] == "out_of_scope" and route_info["confidence"] >= 0.85:
                res = self._fallback_result(q_clean, explicit_domain, "fast_local_router_out_of_scope")
                res.update(
                    {
                        "router_decision": route_info["route"],
                        "router_confidence": route_info["confidence"],
                        "router_ms": route_info["router_ms"],
                    }
                )
                return res
            # Với câu hỏi nối ngữ cảnh (multi-turn follow-up): mặc định nối ngữ cảnh cục bộ (<1ms)
            # thay vì chờ LLM rewrite tốn +6-8s TTFB (trừ khi bật rõ use_llm_for_followup: true).
            if not bool(qcfg.get("use_llm_for_followup", False)):
                merged_q = _rewrite_followup_locally(q_clean, history)
                res = self._fallback_result(merged_q, explicit_domain, "fast_local_followup_carryover")
                res["original_question"] = q_clean
                res.update(
                    {
                        "router_decision": route_info["route"],
                        "router_confidence": route_info["confidence"],
                        "router_ms": route_info["router_ms"],
                    }
                )
                return res

        timeout = min(float(qcfg.get("llm_timeout_seconds", 6.0)), 6.0)
        prompt = self._build_prompt(normalize_informal_vi(q_clean), history)

        try:
            raw_json = (
                self._llm_callable(prompt, timeout)
                if self._llm_callable is not None
                else self._call_gemini_json(prompt, timeout)
            )
            # Bóc khối ```json ... ``` nếu LLM lỡ bọc markdown
            cleaned = raw_json.strip()
            if cleaned.startswith("```"):
                cleaned = cleaned.strip("`")
                if cleaned.lower().startswith("json"):
                    cleaned = cleaned[4:].strip()
            parsed = QueryUnderstandingSchema.model_validate(json.loads(cleaned))
        except (httpx.TimeoutException, httpx.HTTPError, json.JSONDecodeError, ValidationError, Exception) as exc:
            logger.warning("Query understanding LLM lỗi/timeout (%s) -> fallback câu hỏi gốc.", exc)
            return self._fallback_result(q_clean, explicit_domain, str(exc))

        # Lắp ghép danh sách truy vấn theo đúng các cờ bật/tắt trong config
        standalone = (
            parsed.standalone_question.strip()
            if (qcfg.get("enable_history_rewrite", True) and parsed.standalone_question.strip())
            else q_clean
        )
        legal_q = (
            parsed.legal_query.strip()
            if (qcfg.get("enable_legal_rewrite", True) and parsed.legal_query.strip())
            else standalone
        )

        search_queries: List[str] = []
        seen = set()

        def _add_q(text: Optional[str]) -> None:
            if not text:
                return
            t = text.strip()
            if t and t.lower() not in seen:
                seen.add(t.lower())
                search_queries.append(t)

        # Luôn ưu tiên legal_query + standalone gốc để vừa khớp ngữ nghĩa pháp lý vừa không mất ngữ cảnh gốc
        _add_q(legal_q)
        _add_q(standalone)

        if bool(qcfg.get("enable_synonym_expansion", True)):
            syn_expanded = expand_query_with_synonyms(standalone, self._synonyms)
            _add_q(syn_expanded)

        if bool(qcfg.get("enable_multi_query", True)):
            max_mq = int(qcfg.get("multi_query_count", 3))
            for mq in parsed.multi_queries[:max_mq]:
                _add_q(mq)

        sub_qs: List[str] = []
        if bool(qcfg.get("enable_decompose_complex", True)):
            sub_qs = [s.strip() for s in parsed.sub_questions if s and s.strip()][:3]
            for sq in sub_qs:
                _add_q(sq)

        # CHỈ áp dụng hard domain filter khi người dùng TƯỜNG MINH chọn lĩnh vực trên UI.
        # Không lọc cứng theo predicted_domain của LLM vì câu hỏi pháp lý thường xuyên lĩnh vực
        # (vd: Thuế + Hình sự + Doanh nghiệp; Giao thông + Hình sự).
        predicted_domain = parsed.predicted_domain if parsed.predicted_domain in KNOWN_DOMAINS else None
        applied_domain = explicit_domain

        return {
            "original_question": q_clean,
            "standalone_question": standalone,
            "legal_query": legal_q,
            "multi_queries": parsed.multi_queries[: int(qcfg.get("multi_query_count", 3))],
            "sub_questions": sub_qs,
            "predicted_domain": predicted_domain,
            "domain_confidence": round(float(parsed.domain_confidence), 4),
            "applied_domain_filter": applied_domain,
            "search_queries": search_queries[:3],
            "used_fallback": False,
            "fallback_reason": None,
        }
