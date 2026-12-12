"""Khởi tạo ứng dụng FastAPI LegalVN và đăng ký toàn bộ API routers."""

from contextlib import asynccontextmanager
import logging
import threading
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import auth, catalog, chat, dashboard, documents, exports, jobs, legal_graph, public_updates, tools
from app.core.config import settings
from app.core.database import SessionLocal, check_db_connection, init_db
from app.core.logging import setup_logging
from app.services.job_runner import job_manager
from app.services.legal_graph_service import sync_sublaws_seed
from app.services.seed_service import load_seed_catalog
from app.services.worker_scheduler import worker_scheduler

setup_logging()
logger = logging.getLogger(__name__)


def _warmup_semantic_retrieval() -> None:
    """Nạp sẵn FAISS + Embedding + Reranker vào RAM ngay khi server khởi động để câu hỏi đầu tiên phản hồi nhanh."""
    if settings.app_env == "test" or settings.is_serverless:
        return
    db = SessionLocal()
    try:
        from app.retrieval.config import get_retrieval_config
        from app.retrieval.pipeline import get_semantic_pipeline

        rcfg = get_retrieval_config()
        if (rcfg.mode or "semantic").lower() == "semantic":
            logger.info("Đang pre-warm Semantic Retrieval (FAISS + Embedding + LTR + Router) trong nền...")
            pipe = get_semantic_pipeline()
            pipe.ensure_ready(db)
            try:
                from app.retrieval.query_understanding import predict_query_route

                predict_query_route("Thời gian thử việc tối đa là bao lâu?")
                pipe.hybrid.vector_store.encode_query("warmup")
                rr = pipe._get_reranker()
                if rr is not None:
                    rr._load_ltr_bundle()
            except Exception:
                pass
            logger.info("Pre-warm Semantic Retrieval hoàn tất — sẵn sàng phục vụ câu hỏi đầu tiên!")
    except Exception as exc:
        logger.warning("Pre-warm Semantic Retrieval bỏ qua: %s", exc)
    finally:
        db.close()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings.validate_production_security()
    settings.ensure_dirs()
    init_db()
    # Tự động nạp danh mục seed ~100 luật nếu bảng catalog đang trống & đồng bộ Legal Graph dưới luật
    db = SessionLocal()
    try:
        load_seed_catalog(db, force=False)
        from app.models.db_models import DocumentRelation

        if db.query(DocumentRelation).count() == 0:
            sync_sublaws_seed(db)
    finally:
        db.close()
    if not settings.is_serverless:
        job_manager.start()
        if settings.app_env != "test":
            worker_scheduler.start()
        threading.Thread(target=_warmup_semantic_retrieval, name="retrieval-warmup", daemon=True).start()
        try:
            from app.services.official_pdf_service import prewarm_ocr_engine_async

            prewarm_ocr_engine_async()
        except Exception:
            pass
    yield
    if not settings.is_serverless:
        worker_scheduler.shutdown()
        job_manager.shutdown()


app = FastAPI(
    title="LegalVN — Hệ thống Văn bản Pháp luật Việt Nam",
    description="Thu thập, làm sạch, gán nhãn, xuất dữ liệu và hỏi đáp RAG văn bản pháp luật Việt Nam.",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "X-Admin-Token"],
)

app.include_router(auth.router)
app.include_router(auth.callback_router)
app.include_router(catalog.router)
app.include_router(jobs.router)
app.include_router(documents.router)
app.include_router(exports.router)
app.include_router(chat.router)
app.include_router(dashboard.router)
app.include_router(legal_graph.public_router)
app.include_router(legal_graph.router)
app.include_router(public_updates.router)
app.include_router(tools.router)


@app.get("/api/health")
def health_check():
    """Kiểm tra trạng thái hoạt động của backend và cơ sở dữ liệu."""
    return {
        "status": "ok",
        "app": settings.app_name,
        "env": settings.app_env,
        "db_engine": "postgresql" if settings.is_postgres else "sqlite",
        "db_url": settings.masked_database_url,
        "db_connected": check_db_connection(),
        "serverless": settings.is_serverless,
        "needs_external_db": bool(settings.is_serverless and not settings.is_postgres),
    }
