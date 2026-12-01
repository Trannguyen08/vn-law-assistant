"""Cấu hình ứng dụng đọc từ biến môi trường và file .env."""

from pathlib import Path
from urllib.parse import quote_plus
from pydantic_settings import BaseSettings, SettingsConfigDict


ROOT_DIR = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    """Cấu hình trung tâm cho backend LegalVN."""

    model_config = SettingsConfigDict(
        env_file=str(ROOT_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "LegalVN"
    app_env: str = "development"
    host: str = "0.0.0.0"
    port: int = 8000

    admin_token: str = "admin123"

    # Database (PostgreSQL mặc định, có thể tùy chỉnh qua .env)
    db_engine: str = "postgresql"  # postgresql | sqlite
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_db: str = "legalvn"
    postgres_user: str = "legalvn"
    postgres_password: str = "legalvn_secret"
    database_url: str = ""
    db_pool_size: int = 10
    db_max_overflow: int = 20
    db_pool_recycle: int = 1800
    db_echo: bool = False

    # Google OAuth & JWT (chỉ hỗ trợ đăng nhập bằng Google)
    auth_google_client_id: str = ""
    auth_google_client_secret: str = ""
    auth_google_redirect_uri: str = "http://localhost:5173/auth-api/google/callback"
    frontend_url: str = "http://localhost:5173"
    jwt_secret_key: str = ""
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 30
    jwt_refresh_token_expire_days: int = 7

    anthropic_api_key: str = ""
    claude_model: str = "claude-3-5-sonnet-20241022"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.1-flash-lite"
    enable_llm_labeling: bool = False

    crawl_rate_limit_rps: float = 1.0
    crawl_timeout_seconds: int = 25
    crawl_max_retries: int = 3
    crawl_user_agent: str = (
        "LegalVN-GraduationDemoBot/1.0 (+academic-research; contact: demo@local)"
    )

    enable_dense_embedding: bool = False
    embedding_model: str = "intfloat/multilingual-e5-small"

    data_dir: str = str(ROOT_DIR / "data")
    config_dir: str = str(ROOT_DIR / "config")

    @property
    def data_path(self) -> Path:
        p = Path(self.data_dir)
        return p if p.is_absolute() else (ROOT_DIR / p).resolve()

    @property
    def config_path(self) -> Path:
        p = Path(self.config_dir)
        return p if p.is_absolute() else (ROOT_DIR / p).resolve()

    @property
    def raw_dir(self) -> Path:
        return self.data_path / "raw"

    @property
    def processed_dir(self) -> Path:
        return self.data_path / "processed"

    @property
    def exports_dir(self) -> Path:
        return self.data_path / "exports"

    @property
    def index_dir(self) -> Path:
        return self.data_path / "index"

    @property
    def db_path(self) -> Path:
        return self.data_path / "app.db"

    @property
    def effective_database_url(self) -> str:
        """Trả về SQLAlchemy URL hoàn chỉnh từ DATABASE_URL hoặc các biến POSTGRES_* trong .env."""
        raw = (self.database_url or "").strip()
        if raw:
            if raw.startswith("postgres://"):
                return raw.replace("postgres://", "postgresql+psycopg2://", 1)
            if raw.startswith("postgresql://"):
                return raw.replace("postgresql://", "postgresql+psycopg2://", 1)
            return raw

        if (self.db_engine or "").strip().lower() == "sqlite":
            return f"sqlite:///{self.db_path.as_posix()}"

        user = quote_plus(self.postgres_user)
        pwd = quote_plus(self.postgres_password)
        return (
            f"postgresql+psycopg2://{user}:{pwd}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def is_postgres(self) -> bool:
        return self.effective_database_url.startswith("postgresql")

    @property
    def masked_database_url(self) -> str:
        """Hiển thị chuỗi kết nối an toàn (ẩn mật khẩu) cho healthcheck/log."""
        if not self.is_postgres:
            return self.effective_database_url
        return (
            f"postgresql://{self.postgres_user}:***"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    def ensure_dirs(self) -> None:
        """Tạo sẵn các thư mục dữ liệu nếu chưa tồn tại."""
        for d in (
            self.data_path,
            self.raw_dir,
            self.processed_dir,
            self.exports_dir,
            self.index_dir,
            self.config_path,
        ):
            d.mkdir(parents=True, exist_ok=True)


settings = Settings()
settings.ensure_dirs()
