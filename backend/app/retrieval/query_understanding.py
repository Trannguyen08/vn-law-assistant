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
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import httpx
import yaml
from pydantic import BaseModel, Field, ValidationError

from app.core.config import ROOT_DIR, settings
from app.retrieval.config import RetrievalConfig, get_retrieval_config

logger = logging.getLogger(__name__)

KNOWN_DOMAINS: List[str] = [
    "Lao động",
    "Dân sự",
    "Doanh nghiệp & Đầu tư",
    "Hôn nhân & Gia đình",
    "Giao thông",
    "An ninh mạng & Công nghệ",
    "Đất đai & Bất động sản",
    "Hành chính & Tố tụng",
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
    """Mở rộng câu hỏi đời thường bằng các cụm thuật ngữ pháp lý tương ứng trong từ điển."""
    low = (query or "").lower()
    matched_legal: List[str] = []
    seen = set()
    for entry in synonyms:
        colloquials = entry.get("colloquial") or []
        legals = entry.get("legal") or []
        if any(c.lower() in low for c in colloquials):
            for term in legals:
                t_low = term.lower()
                if t_low not in low and t_low not in seen:
                    seen.add(t_low)
                    matched_legal.append(term)
                    if len(matched_legal) >= max_terms:
                        break
        if len(matched_legal) >= max_terms:
            break
    if not matched_legal:
        return None
    return f"{query.strip()} ({', '.join(matched_legal)})"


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
        model = str(self.config.llm.get("gemini_model", "gemini-3.1-flash-lite"))
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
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
        resp = httpx.post(url, headers=headers, json=payload, timeout=timeout)
        resp.raise_for_status()
        data = resp.json()
        return data["candidates"][0]["content"]["parts"][0]["text"]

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
            "- Phân loại lĩnh vực theo ĐỐI TƯỢNG PHÁP LÝ CHÍNH của câu hỏi (vd: công chức hỏi về 'mở công ty/thành lập doanh nghiệp' -> 'Doanh nghiệp & Đầu tư', KHÔNG phải 'Hiến pháp & Tổ chức nhà nước').\n"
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
        queries = [question]
        if bool(self.config.query_understanding.get("enable_synonym_expansion", True)):
            expanded = expand_query_with_synonyms(question, self._synonyms)
            if expanded:
                queries.append(expanded)
        return {
            "original_question": question,
            "standalone_question": question,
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

        timeout = float(qcfg.get("llm_timeout_seconds", 15.0))
        prompt = self._build_prompt(q_clean, history)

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

        # Quyết định áp dụng domain filter (chỉ khi bật, không có filter tường minh, domain hợp lệ & confidence >= ngưỡng)
        threshold = float(qcfg.get("domain_confidence_threshold", 0.78))
        predicted_domain = parsed.predicted_domain if parsed.predicted_domain in KNOWN_DOMAINS else None
        applied_domain = explicit_domain
        if (
            not applied_domain
            and bool(qcfg.get("enable_domain_classification", True))
            and predicted_domain
            and parsed.domain_confidence >= threshold
        ):
            applied_domain = predicted_domain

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
