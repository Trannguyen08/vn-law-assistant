"""Pipeline điều phối truy hồi ngữ nghĩa: Query Understanding -> Hybrid Search -> Rerank -> Legal Post-processing."""

from __future__ import annotations

import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.retrieval.config import RetrievalConfig, get_retrieval_config
from app.retrieval.hybrid_retriever import HybridRetriever

logger = logging.getLogger(__name__)


def _parse_iso_date(val: Optional[str]) -> Optional[str]:
    """Chuẩn hóa chuỗi ngày (DD/MM/YYYY hoặc YYYY-MM-DD) về YYYY-MM-DD để so sánh thời điểm hiệu lực."""
    s = (val or "").strip()
    if not s:
        return None
    m_iso = re.match(r"^(\d{4})-(\d{2})-(\d{2})", s)
    if m_iso:
        return f"{m_iso.group(1)}-{m_iso.group(2)}-{m_iso.group(3)}"
    m_vn = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})", s)
    if m_vn:
        return f"{m_vn.group(3)}-{int(m_vn.group(2)):02d}-{int(m_vn.group(1)):02d}"
    return None


def _is_not_yet_effective_at(item: Dict[str, Any], as_of_iso: str) -> bool:
    """Trả về True nếu văn bản có ngày hiệu lực SAU mốc `as_of_iso` (chưa có hiệu lực ở thời điểm sự việc)."""
    eff = _parse_iso_date(item.get("ngay_hieu_luc"))
    if eff and eff > as_of_iso:
        return True
    # Dự phòng: nếu số hiệu có năm > năm của as_of_iso (vd. 168/2024 có hiệu lực 01/01/2025 hoặc luật 2025 khi tra cứu 2022)
    sh = str(item.get("so_hieu") or "")
    m_yr = re.search(r"/((?:19|20)\d{2})/", sh)
    if m_yr:
        doc_yr = int(m_yr.group(1))
        as_of_yr = int(as_of_iso[:4])
        if doc_yr > as_of_yr:
            return True
    return False


def _is_expired_status(status: Optional[str]) -> bool:
    low = (status or "").strip().lower()
    return low == "hết hiệu lực" or low.startswith("hết hiệu lực toàn bộ")


_DRAFT_QUERY_CUES = (
    "dự thảo", "dự kiến", "đề xuất", "đang lấy ý kiến", "sắp ban hành",
    "dự án luật", "dự án nghị định", "sửa đổi mới", "quy định mới dự kiến",
)


def _is_draft_query(question: str) -> bool:
    low = (question or "").strip().lower()
    return any(cue in low for cue in _DRAFT_QUERY_CUES)


def _is_draft_candidate(item: Dict[str, Any]) -> bool:
    loai = (item.get("loai_van_ban") or "").strip().lower()
    st = (item.get("tinh_trang_hieu_luc") or "").strip().lower()
    return loai == "dự thảo" or st.startswith("dự thảo")


def _deduplicate_by_article(hits: List[Dict[str, Any]], max_per_article: int = 3) -> List[Dict[str, Any]]:
    """Khử trùng theo (document_id, dieu, khoan) và giới hạn tối đa `max_per_article` Khoản/Điều.
    Cho phép các Điều xử phạt lớn (như Điều 6, Điều 7 Nghị định 168/2024/NĐ-CP có 14-16 Khoản)
    đưa đúng Khoản cần tìm vào Cross-Encoder Reranker thay vì bị Khoản 1 hoặc chunk cha che mất.
    """
    seen_clause = set()
    article_counts: Dict[tuple, int] = {}
    unique: List[Dict[str, Any]] = []
    for h in hits:
        doc_id = h.get("document_id")
        dieu = str(h.get("dieu") or "").strip().lower()
        khoan = str(h.get("khoan") or "").strip().lower()
        if dieu:
            clause_key = (doc_id, dieu, khoan)
            if clause_key in seen_clause:
                continue
            art_key = (doc_id, dieu)
            if article_counts.get(art_key, 0) >= max_per_article:
                continue
            seen_clause.add(clause_key)
            article_counts[art_key] = article_counts.get(art_key, 0) + 1
        else:
            c_key = ("chunk", h.get("chunk_id"))
            if c_key in seen_clause:
                continue
            seen_clause.add(c_key)
        unique.append(h)
    return unique


def _split_compound_question(question: str) -> List[str]:
    """Tách câu hỏi ghép hoặc tình huống dài nhiều mệnh đề thành tối đa 3 truy vấn con độc lập
    để tránh loãng ngữ nghĩa (embedding dilution) khi người dùng gộp 2-3 vấn đề pháp lý trong 1 câu.
    """
    q = (question or "").strip()
    if len(q) < 20:
        return []

    words = q.split()
    # 1. Tình huống dài nhiều câu (> 24 từ, ngăn cách bởi dấu chấm / chấm phẩy / chấm hỏi)
    if len(words) >= 24:
        raw_sents = [s.strip() for s in re.split(r"[.!?;]+\s+", q) if len(s.strip().split()) >= 5]
        if len(raw_sents) >= 2:
            # Lọc câu mở đầu mang bối cảnh + tối đa 2 câu hỏi/vấn đề chính
            sub_qs: List[str] = []
            # Gắn câu cuối (thường chứa câu hỏi chính) với các mệnh đề bối cảnh quan trọng
            for sent in raw_sents:
                if sent not in sub_qs:
                    sub_qs.append(sent)
            if len(sub_qs) >= 2:
                return sub_qs[:3]

    if " và " not in q.lower() and " đồng thời " not in q.lower():
        return []
    # Không tách các cụm danh từ cố định chứa 'và' (vd: 'Hôn nhân và Gia đình', 'xe máy và ô tô', 'nam và nữ', 'quyền và nghĩa vụ')
    fixed_pairs = re.compile(
        r"(?:hôn nhân và gia đình|xe máy và ô tô|ô tô và xe máy|nam và nữ|quyền và nghĩa vụ|"
        r"quyền và nhiệm vụ|đất ở và đất|trách nhiệm và quyền|bồi thường và hỗ trợ|sửa đổi và bổ sung|"
        r"đầu tư và kinh doanh|thành lập và quản lý|vợ và chồng)",
        re.IGNORECASE,
    )
    if fixed_pairs.search(q):
        return []
    parts = re.split(r"\s+(?:và|đồng thời)\s+", q, maxsplit=1, flags=re.IGNORECASE)
    if len(parts) != 2:
        return []
    left, right = parts[0].strip(), parts[1].strip()
    if len(left.split()) < 3 or len(right.split()) < 3:
        return []
    # Giữ phần bối cảnh đầu câu trước từ 'thì' / ',' nếu có (vd: 'Ly hôn thì ...')
    prefix_m = re.match(r"^([^,?]+?(?:\bthì\b|\bkhi\b|,)\s+)", left, re.IGNORECASE)
    prefix = prefix_m.group(1) if prefix_m else ""
    q1 = left
    q2 = f"{prefix}{right}" if (prefix and prefix.lower() not in right.lower()) else right
    return [q1, q2]


class SemanticRetrievalPipeline:
    """Điều phối toàn bộ tầng truy hồi và ghi nhận độ trễ từng bước (ms)."""

    def __init__(
        self,
        config: Optional[RetrievalConfig] = None,
        *,
        use_reranker: Optional[bool] = None,
        use_query_understanding: Optional[bool] = None,
        use_legal_rules: Optional[bool] = None,
    ):
        self.config = config or get_retrieval_config()
        self.hybrid = HybridRetriever(self.config)

        self.use_reranker = (
            bool(self.config.reranker.get("enabled", True))
            if use_reranker is None
            else use_reranker
        )
        self.use_query_understanding = (
            bool(self.config.query_understanding.get("enabled", True))
            if use_query_understanding is None
            else use_query_understanding
        )
        self.use_legal_rules = True if use_legal_rules is None else use_legal_rules

        self._reranker = None
        self._query_understander = None
        self._legal_postprocessor = None

    @classmethod
    def from_mode(cls, mode: str, config: Optional[RetrievalConfig] = None) -> "SemanticRetrievalPipeline":
        """Khởi tạo pipeline theo preset đánh giá: hybrid | rerank | full."""
        cfg = config or get_retrieval_config()
        if mode == "hybrid":
            return cls(cfg, use_reranker=False, use_query_understanding=False, use_legal_rules=False)
        if mode == "rerank":
            return cls(cfg, use_reranker=True, use_query_understanding=False, use_legal_rules=False)
        if mode == "full":
            return cls(cfg, use_reranker=True, use_query_understanding=True, use_legal_rules=True)
        raise ValueError(f"Unsupported retrieval mode: {mode}")

    def _get_reranker(self):
        if not self.use_reranker:
            return None
        if self._reranker is None:
            from app.retrieval.reranker import CrossEncoderReranker

            self._reranker = CrossEncoderReranker(self.config)
        return self._reranker

    def _get_query_understander(self):
        if not self.use_query_understanding:
            return None
        if self._query_understander is None:
            from app.retrieval.query_understanding import QueryUnderstander

            self._query_understander = QueryUnderstander(self.config)
        return self._query_understander

    def _get_legal_postprocessor(self):
        if not self.use_legal_rules:
            return None
        if self._legal_postprocessor is None:
            try:
                from app.retrieval.legal_postprocessor import LegalPostProcessor

                self._legal_postprocessor = LegalPostProcessor(self.config)
            except ImportError:
                return None
        return self._legal_postprocessor

    def ensure_ready(self, db: Session) -> None:
        self.hybrid.ensure_ready(db)
        if self.use_reranker:
            reranker = self._get_reranker()
            if reranker is not None:
                reranker.ensure_loaded()

    def sync_documents(self, db: Session, document_ids: List[int]) -> Dict[str, Any]:
        """Cập nhật tăng dần FAISS + BM25 chỉ cho các văn bản mới/vừa sửa."""
        return self.hybrid.sync_documents(db, document_ids)

    def remove_documents(self, document_ids: List[int]) -> Dict[str, Any]:
        """Xóa các văn bản đã bị xóa khỏi FAISS + BM25."""
        return self.hybrid.remove_documents(document_ids)

    def rebuild_all(self, db: Session) -> Dict[str, Any]:
        """Rebuild toàn bộ FAISS + BM25."""
        return self.hybrid.rebuild_all(db)

    def retrieve(
        self,
        db: Session,
        *,
        question: str,
        history: Optional[List[Dict[str, str]]] = None,
        document_id: Optional[int] = None,
        linh_vuc: Optional[str] = None,
        top_k: Optional[int] = None,
        as_of_date: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Chạy full retrieval pipeline và trả về hits + metadata phân tích + timings_ms."""
        timings: Dict[str, float] = {
            "rewrite_ms": 0.0,
            "search_ms": 0.0,
            "rerank_ms": 0.0,
            "postprocess_ms": 0.0,
        }
        t_total = time.perf_counter()

        # 1. Query Understanding
        queries = [question]
        effective_domain = linh_vuc
        qu_info: Dict[str, Any] = {
            "original_question": question,
            "standalone_question": question,
            "legal_query": question,
            "search_queries": [question],
            "predicted_domain": None,
            "domain_confidence": 0.0,
            "applied_domain_filter": linh_vuc,
        }

        if self.use_query_understanding:
            t0 = time.perf_counter()
            qu = self._get_query_understander()
            if qu is not None:
                qu_info = qu.understand(question, history=history, explicit_domain=linh_vuc)
                queries = qu_info.get("search_queries") or [question]
                if not effective_domain and qu_info.get("applied_domain_filter"):
                    effective_domain = qu_info["applied_domain_filter"]
            timings["rewrite_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)

        # 2. Hybrid Search (FAISS + BM25 + RRF)
        t1 = time.perf_counter()
        rerank_input_k = int(self.config.reranker.get("input_top_k", 12))
        final_k = int(top_k or self.config.reranker.get("output_top_k", 5))
        # Nếu là câu hỏi kép (2 ý độc lập nối bằng 'và') -> chạy tìm kiếm SONG SONG cho 2 vế rồi trộn vòng tròn!
        sub_qs = _split_compound_question(question)
        if len(sub_qs) == 2 and not document_id:
            from app.core.database import SessionLocal

            qu = self._get_query_understander()

            def _search_subquery(sq: str) -> List[Dict[str, Any]]:
                sq_queries = [sq]
                if qu is not None:
                    sq_info = qu.understand(sq, history=None, explicit_domain=effective_domain)
                    sq_queries = sq_info.get("search_queries") or [sq]
                sub_db = SessionLocal()
                try:
                    sq_cands = self.hybrid.search_multi_queries(
                        sub_db,
                        queries=sq_queries,
                        top_k=max(rerank_input_k * 2, 20),
                        document_id=None,
                        linh_vuc=effective_domain or linh_vuc,
                    )
                finally:
                    sub_db.close()
                if not as_of_date:
                    sq_active = [c for c in sq_cands if not _is_expired_status(c.get("tinh_trang_hieu_luc"))]
                    if len(sq_active) >= 2:
                        sq_cands = sq_active
                return _deduplicate_by_article(sq_cands, max_per_article=1)[:rerank_input_k]

            with ThreadPoolExecutor(max_workers=2) as pool:
                sub_cands_list = list(pool.map(_search_subquery, sub_qs))
            timings["search_ms"] = round((time.perf_counter() - t1) * 1000.0, 2)

            t2_sub = time.perf_counter()
            reranker_obj = self._get_reranker()
            sub_results: List[List[Dict[str, Any]]] = []
            for sq, sq_cands in zip(sub_qs, sub_cands_list):
                if reranker_obj is not None and sq_cands:
                    sq_cands = reranker_obj.rerank(sq, sq_cands[:rerank_input_k], top_k=4)
                sub_results.append(sq_cands[:4])
            timings["rerank_ms"] = round((time.perf_counter() - t2_sub) * 1000.0, 2)

            # Trộn vòng tròn (round-robin) đảm bảo CẢ 2 Ý đều có mặt trong top kết quả!
            merged_sub: List[Dict[str, Any]] = []
            seen_cids: set[int] = set()
            for idx_r in range(4):
                for lst in sub_results:
                    if idx_r < len(lst):
                        item = lst[idx_r]
                        cid = int(item.get("chunk_id") or 0)
                        if cid not in seen_cids:
                            seen_cids.add(cid)
                            merged_sub.append(item)
            if merged_sub:
                final_k = max(final_k, 6)
                t3 = time.perf_counter()
                warnings: List[str] = []
                related_docs: List[Dict[str, Any]] = []
                if self.use_legal_rules:
                    post = self._get_legal_postprocessor()
                    if post is not None:
                        merged_sub, warnings, related_docs = post.process_with_relations(
                            db, merged_sub[:final_k], as_of_date=as_of_date
                        )
                timings["postprocess_ms"] = round((time.perf_counter() - t3) * 1000.0, 2)
                timings["total_retrieval_ms"] = round((time.perf_counter() - t_total) * 1000.0, 2)
                return {
                    "hits": merged_sub[:final_k],
                    "query_info": qu_info,
                    "warnings": warnings,
                    "related_documents": related_docs,
                    "timings_ms": timings,
                }

        # Lấy dư rộng hơn (60+) trước khi lọc văn bản hết hiệu lực & khử trùng theo Khoản
        raw_fetch_k = max(rerank_input_k * 5, final_k * 8, 60) if self.use_reranker else max(final_k * 4, 30)

        if linh_vuc:
            # Người dùng chọn lọc tường minh -> hard filter theo lĩnh vực
            candidates = self.hybrid.search_multi_queries(
                db,
                queries=queries,
                top_k=raw_fetch_k,
                document_id=document_id,
                linh_vuc=linh_vuc,
            )
        elif effective_domain:
            # Tự động phân loại lĩnh vực có độ tin cậy cao (>= 0.85) -> lọc cứng đúng lĩnh vực để loại nhiễu chéo
            # Chỉ fallback toàn cục nếu trong lĩnh vực đó có < 2 ứng viên
            candidates = self.hybrid.search_multi_queries(
                db,
                queries=queries,
                top_k=raw_fetch_k,
                document_id=document_id,
                linh_vuc=effective_domain,
            )
            if len(_deduplicate_by_article(candidates)) < 2:
                logger.info(
                    "Auto domain filter '%s' chỉ có < 2 Điều -> fallback tìm toàn bộ.",
                    effective_domain,
                )
                candidates = self.hybrid.search_multi_queries(
                    db,
                    queries=queries,
                    top_k=raw_fetch_k,
                    document_id=document_id,
                    linh_vuc=None,
                )
                qu_info["applied_domain_filter"] = None
        else:
            candidates = self.hybrid.search_multi_queries(
                db,
                queries=queries,
                top_k=raw_fetch_k,
                document_id=document_id,
                linh_vuc=None,
            )

        # Ưu tiên loại bỏ văn bản đã "Hết hiệu lực" toàn bộ TRƯỚC khi đưa vào Reranker
        # Nếu người dùng bật Cỗ máy thời gian (`as_of_date`), lọc bỏ các văn bản CHƯA có hiệu lực tại mốc ngày đó!
        as_of_iso = _parse_iso_date(as_of_date)
        if as_of_iso:
            time_filtered = [c for c in candidates if not _is_not_yet_effective_at(c, as_of_iso)]
            if time_filtered:
                candidates = time_filtered
        else:
            active_candidates = [c for c in candidates if not _is_expired_status(c.get("tinh_trang_hieu_luc"))]
            if len(active_candidates) >= final_k:
                candidates = active_candidates

        # Xử lý thông minh cho văn bản 'Dự thảo':
        # - Câu hỏi thường: ưu tiên văn bản chính thức đã ban hành (chỉ fallback sang Dự thảo nếu không có luật chính thức phù hợp).
        # - Câu hỏi về dự thảo / dự kiến / đề xuất: cho phép rà soát đầy đủ trên cả tập Dự thảo!
        if not _is_draft_query(question) and not document_id:
            official_only = [c for c in candidates if not _is_draft_candidate(c)]
            if len(official_only) >= 2:
                candidates = official_only

        # Khử trùng theo (document_id, dieu, khoan) trước khi đưa vào Reranker
        candidates = _deduplicate_by_article(candidates, max_per_article=3)

        # 2b. Multi-hop Legal Graph Retrieval (Plan 2):
        # Nếu Top ứng viên là Luật/Bộ luật, tự động kéo thêm tối đa 3 chunk liên quan nhất từ Nghị định hướng dẫn/sửa đổi
        # còn hiệu lực trong Legal Graph vào pool Reranker (độ trễ < 20ms).
        if self.use_legal_rules and candidates and not document_id:
            try:
                from app.services.legal_graph_service import get_related_documents_for_ids

                top_doc_ids = list(dict.fromkeys(
                    int(c["document_id"]) for c in candidates[:4] if c.get("document_id") is not None
                ))
                if top_doc_ids:
                    rel_docs = get_related_documents_for_ids(db, top_doc_ids, limit=4)
                    guide_doc_ids = [
                        int(r["document_id"])
                        for r in rel_docs
                        if r.get("is_in_database")
                        and r.get("document_id")
                        and r.get("direction") == "incoming"
                        and r.get("relation_type") in ("guides", "amends")
                        and int(r["document_id"]) not in top_doc_ids
                    ][:2]
                    if guide_doc_ids:
                        existing_ids = {c.get("chunk_id") for c in candidates}
                        mh_query = qu_info.get("legal_query") or question
                        extra_hits: List[Dict[str, Any]] = []
                        for g_doc_id in guide_doc_ids:
                            g_hits = self.hybrid._search_bm25(
                                query=mh_query,
                                top_k=2,
                                document_id=g_doc_id,
                            )
                            for gh in g_hits:
                                if gh.get("chunk_id") not in existing_ids and not _is_expired_status(
                                    gh.get("tinh_trang_hieu_luc")
                                ):
                                    existing_ids.add(gh.get("chunk_id"))
                                    gh["multi_hop_source"] = "legal_graph"
                                    extra_hits.append(gh)
                        if extra_hits:
                            candidates = candidates[: max(rerank_input_k, 14)] + extra_hits[:3]
            except Exception as exc:
                logger.debug("Multi-hop Legal Graph bỏ qua do lỗi nhẹ: %s", exc)

        timings["search_ms"] = round((time.perf_counter() - t1) * 1000.0, 2)

        # 3. Cross-Encoder Reranker + Self-healing domain fallback
        hits = candidates
        is_compound = len(qu_info.get("sub_questions") or []) >= 2
        if self.use_reranker and candidates:
            t2 = time.perf_counter()
            reranker = self._get_reranker()
            if reranker is not None:
                rerank_query = (
                    qu_info.get("standalone_question")
                    if is_compound
                    else (qu_info.get("legal_query") or qu_info.get("standalone_question") or question)
                )
                hits = reranker.rerank(
                    query=rerank_query,
                    candidates=candidates[: max(rerank_input_k, 16)],
                    top_k=final_k,
                    relaxed=is_compound,
                )
                # Với câu hỏi phức hợp (2+ ý độc lập): đảm bảo mỗi sub-question đều giữ được ít nhất 1 Điều tốt nhất
                if is_compound and candidates:
                    sub_qs = (qu_info.get("sub_questions") or [])[:2]
                    seen_keys = {
                        (h.get("document_id"), str(h.get("dieu") or h.get("chunk_id"))) for h in hits
                    }
                    for sq in sub_qs:
                        sq_ranked = reranker.rerank(
                            query=sq,
                            candidates=candidates[:rerank_input_k],
                            top_k=2,
                            relaxed=True,
                        )
                        sq_top_score = float(sq_ranked[0].get("rerank_score", -99.0)) if sq_ranked else -99.0
                        for best_hit in sq_ranked:
                            bkey = (best_hit.get("document_id"), str(best_hit.get("dieu") or best_hit.get("chunk_id")))
                            bsc = float(best_hit.get("rerank_score", -99.0))
                            if bkey not in seen_keys and bsc >= sq_top_score - 3.5 and bsc > -8.0:
                                seen_keys.add(bkey)
                                hits.append(best_hit)
                                break
                    hits = hits[:final_k]
                # Self-healing: nếu auto-domain filter (không phải user chọn) cho top_score < -6.0
                # nghĩa là đã phân loại nhầm lĩnh vực -> tự động tìm lại toàn cục không filter domain
                if (
                    effective_domain
                    and not linh_vuc
                    and (not hits or float(hits[0].get("rerank_score", 0.0)) < -6.0)
                ):
                    logger.info(
                        "Auto-domain '%s' có top rerank_score < 0 -> self-healing fallback tìm toàn cục.",
                        effective_domain,
                    )
                    global_cands = _deduplicate_by_article(
                        self.hybrid.search_multi_queries(
                            db,
                            queries=queries,
                            top_k=raw_fetch_k,
                            document_id=document_id,
                            linh_vuc=None,
                        )
                    )
                    global_hits = reranker.rerank(
                        query=rerank_query,
                        candidates=global_cands[:rerank_input_k],
                        top_k=final_k,
                        relaxed=is_compound,
                    )
                    if global_hits and (
                        not hits
                        or float(global_hits[0].get("rerank_score", -99.0))
                        > float(hits[0].get("rerank_score", -99.0)) + 0.5
                    ):
                        hits = global_hits
                        qu_info["applied_domain_filter"] = None
            timings["rerank_ms"] = round((time.perf_counter() - t2) * 1000.0, 2)
        else:
            hits = candidates[:final_k]

        # 4. Legal Post-Processing (hiệu lực, mốc thời gian, mở rộng Điều cha, Legal Graph)
        warnings: List[str] = []
        related_documents: List[Dict[str, Any]] = []
        if self.use_legal_rules and hits:
            t3 = time.perf_counter()
            pp = self._get_legal_postprocessor()
            if pp is not None:
                hits, warnings, related_documents = pp.process_with_relations(
                    db, hits, as_of_date=as_of_date
                )
            timings["postprocess_ms"] = round((time.perf_counter() - t3) * 1000.0, 2)

        timings["total_retrieval_ms"] = round((time.perf_counter() - t_total) * 1000.0, 2)
        logger.info(
            "Retrieval done | rewrite=%.1fms search=%.1fms rerank=%.1fms post=%.1fms total=%.1fms hits=%d related=%d",
            timings["rewrite_ms"],
            timings["search_ms"],
            timings["rerank_ms"],
            timings["postprocess_ms"],
            timings["total_retrieval_ms"],
            len(hits),
            len(related_documents),
        )
        return {
            "hits": hits,
            "query_info": qu_info,
            "warnings": warnings,
            "related_documents": related_documents,
            "timings_ms": timings,
        }


_singleton_pipeline: Optional[SemanticRetrievalPipeline] = None


def get_semantic_pipeline() -> SemanticRetrievalPipeline:
    global _singleton_pipeline
    if _singleton_pipeline is None:
        _singleton_pipeline = SemanticRetrievalPipeline()
    return _singleton_pipeline
