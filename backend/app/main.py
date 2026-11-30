"""Khởi tạo ứng dụng FastAPI LegalVN và đăng ký toàn bộ API routers."""

from contextlib import asynccontextmanager
import logging
import threading
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import auth, catalog, chat, dashboard, documents, exports, jobs
from app.core.config import settings
from app.core.database import SessionLocal, init_db
from app.core.logging import setup_logging
from app.services.job_runner import job_manager
from app.services.seed_service import load_seed_catalog

setup_logging()
logger = logging.getLogger(__name__)


def _warmup_semantic_retrieval() -> None:
    """Nạp sẵn FAISS + Embedding + Reranker vào RAM ngay khi server khởi động để câu hỏi đầu tiên phản hồi nhanh."""
    if settings.app_env == "test":
        return
    db = SessionLocal()
    try:
        from app.retrieval.config import get_retrieval_config
        from app.retrieval.pipeline import get_semantic_pipeline

        rcfg = get_retrieval_config()
        if (rcfg.mode or "semantic").lower() == "semantic":
            logger.info("Đang pre-warm Semantic Retrieval (FAISS + Embedding + Reranker) trong nền...")
            get_semantic_pipeline().ensure_ready(db)
            logger.info("Pre-warm Semantic Retrieval hoàn tất — sẵn sàng phục vụ câu hỏi đầu tiên!")
    except Exception as exc:
        logger.warning("Pre-warm Semantic Retrieval bỏ qua: %s", exc)
    finally:
        db.close()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings.ensure_dirs()
    init_db()
    # Tự động nạp danh mục seed ~100 luật nếu bảng catalog đang trống
    db = SessionLocal()
    try:
        load_seed_catalog(db, force=False)
    finally:
        db.close()
    job_manager.start()
    threading.Thread(target=_warmup_semantic_retrieval, name="retrieval-warmup", daemon=True).start()
    yield
    job_manager.shutdown()


app = FastAPI(
    title="LegalVN — Hệ thống Văn bản Pháp luật Việt Nam",
    description="Thu thập, làm sạch, gán nhãn, xuất dữ liệu và hỏi đáp RAG văn bản pháp luật Việt Nam.",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(auth.callback_router)
app.include_router(catalog.router)
app.include_router(jobs.router)
app.include_router(documents.router)
app.include_router(exports.router)
app.include_router(chat.router)
app.include_router(dashboard.router)


@app.get("/api/health")
def health_check():
    """Kiểm tra trạng thái hoạt động của backend."""
    return {
        "status": "ok",
        "app": settings.app_name,
        "env": settings.app_env,
        "db_path": str(settings.db_path),
    }
