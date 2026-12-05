"""SQLAlchemy ORM models cho hệ thống LegalVN."""

from datetime import datetime, timezone
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship

from app.core.database import Base

# Dùng JSONB gốc trên PostgreSQL và vẫn tương thích JSON trên SQLite
JSONType = JSON().with_variant(JSONB, "postgresql")
TZDateTime = DateTime(timezone=True)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class CatalogItem(Base):
    """Danh mục luật từ seed hoặc người dùng thêm mới để crawl."""

    __tablename__ = "catalog_items"

    id = Column(Integer, primary_key=True, autoincrement=True)
    ten = Column(Text, nullable=False)
    so_hieu = Column(String(120), nullable=True, index=True)
    nam = Column(Integer, nullable=True, index=True)
    loai_van_ban = Column(String(100), default="Luật", index=True)
    linh_vuc = Column(String(150), nullable=True, index=True)
    tu_khoa = Column(Text, nullable=True)
    nguon = Column(String(100), default="vbpl", index=True)
    url = Column(String(1000), nullable=True)
    trang_thai = Column(
        String(50), default="chua_crawl", index=True
    )  # chua_crawl | da_crawl | loi | not_found
    error_message = Column(Text, nullable=True)
    document_id = Column(Integer, ForeignKey("documents.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(TZDateTime, default=utcnow)
    updated_at = Column(TZDateTime, default=utcnow, onupdate=utcnow)

    document = relationship("Document", foreign_keys=[document_id])


class Document(Base):
    """Văn bản pháp luật đã crawl và xử lý."""

    __tablename__ = "documents"

    id = Column(Integer, primary_key=True, autoincrement=True)
    so_hieu = Column(String(120), nullable=True, index=True)
    ten = Column(Text, nullable=False)
    loai_van_ban = Column(String(100), default="Luật", index=True)
    co_quan_ban_hanh = Column(String(255), nullable=True)
    ngay_ban_hanh = Column(String(50), nullable=True)
    ngay_hieu_luc = Column(String(50), nullable=True)
    nam = Column(Integer, nullable=True, index=True)
    tinh_trang_hieu_luc = Column(String(100), default="Còn hiệu lực", index=True)
    linh_vuc = Column(String(150), nullable=True, index=True)
    nguon = Column(String(100), nullable=False, index=True)
    url = Column(String(1000), nullable=False, unique=True)
    content_hash = Column(String(64), nullable=True, index=True)
    raw_path = Column(String(500), nullable=True)
    processed_path = Column(String(500), nullable=True)
    raw_text = Column(Text, nullable=True)
    clean_text = Column(Text, nullable=True)
    quality_score = Column(Float, default=0.0)
    quality_report = Column(JSONType, nullable=True)
    total_articles = Column(Integer, default=0)
    scope_info = Column(String(255), default="Toàn bộ văn bản")
    crawled_at = Column(TZDateTime, default=utcnow)
    updated_at = Column(TZDateTime, default=utcnow, onupdate=utcnow)

    nodes = relationship(
        "LegalNode",
        back_populates="document",
        cascade="all, delete-orphan",
        order_by="LegalNode.thu_tu",
    )
    chunks = relationship(
        "Chunk",
        back_populates="document",
        cascade="all, delete-orphan",
    )
    labels = relationship(
        "Label",
        back_populates="document",
        cascade="all, delete-orphan",
    )


class LegalNode(Base):
    """Cây cấu trúc văn bản: Phần -> Chương -> Mục -> Điều -> Khoản -> Điểm."""

    __tablename__ = "legal_nodes"

    id = Column(Integer, primary_key=True, autoincrement=True)
    document_id = Column(
        Integer, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    parent_id = Column(
        Integer, ForeignKey("legal_nodes.id", ondelete="CASCADE"), nullable=True, index=True
    )
    level = Column(
        String(30), nullable=False, index=True
    )  # phan | chuong | muc | dieu | khoan | diem
    so_thu_tu = Column(String(50), nullable=True)
    article_number = Column(Integer, nullable=True, index=True)
    tieu_de = Column(Text, nullable=True)
    noi_dung = Column(Text, default="")
    thu_tu = Column(Integer, default=0, index=True)

    document = relationship("Document", back_populates="nodes")
    labels = relationship("Label", back_populates="node", cascade="all, delete-orphan")


class Chunk(Base):
    """Đoạn văn bản dùng cho RAG retrieval (gắn với Điều/Khoản)."""

    __tablename__ = "chunks"

    id = Column(Integer, primary_key=True, autoincrement=True)
    document_id = Column(
        Integer, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    node_id = Column(
        Integer, ForeignKey("legal_nodes.id", ondelete="CASCADE"), nullable=True, index=True
    )
    citation = Column(Text, nullable=False)
    content = Column(Text, nullable=False)
    meta = Column(JSONType, nullable=True)
    created_at = Column(TZDateTime, default=utcnow)

    document = relationship("Document", back_populates="chunks")


class Label(Base):
    """Nhãn gán ở cấp văn bản hoặc cấp Điều (rule/llm/manual)."""

    __tablename__ = "labels"

    id = Column(Integer, primary_key=True, autoincrement=True)
    document_id = Column(
        Integer, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    node_id = Column(
        Integer, ForeignKey("legal_nodes.id", ondelete="CASCADE"), nullable=True, index=True
    )
    category = Column(
        String(80), nullable=False, index=True
    )  # linh_vuc | loai_van_ban | tinh_trang | loai_dieu_khoan | tu_khoa | thuc_the
    value = Column(String(255), nullable=False, index=True)
    source = Column(String(30), default="rule", index=True)  # rule | llm | manual
    confidence = Column(Float, default=1.0)
    created_at = Column(TZDateTime, default=utcnow)

    document = relationship("Document", back_populates="labels")
    node = relationship("LegalNode", back_populates="labels")


class CrawlJob(Base):
    """Job thu thập/xử lý dữ liệu nền."""

    __tablename__ = "crawl_jobs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    ten_job = Column(String(255), nullable=True)
    loai_job = Column(String(80), default="crawl", index=True)  # crawl | resolve | reindex | demo_seed
    tham_so = Column(JSONType, nullable=True)
    trang_thai = Column(
        String(40), default="pending", index=True
    )  # pending | running | paused | done | failed | cancelled
    tien_do = Column(Float, default=0.0)
    tong_so = Column(Integer, default=0)
    so_van_ban_ok = Column(Integer, default=0)
    so_van_ban_loi = Column(Integer, default=0)
    failed_items = Column(JSONType, default=list)
    export_files = Column(JSONType, default=list)
    log = Column(Text, default="")
    cron_expression = Column(String(100), nullable=True)
    created_at = Column(TZDateTime, default=utcnow)
    started_at = Column(TZDateTime, nullable=True)
    finished_at = Column(TZDateTime, nullable=True)


class ExportHistory(Base):
    """Lịch sử các file dữ liệu đã xuất."""

    __tablename__ = "export_history"

    id = Column(Integer, primary_key=True, autoincrement=True)
    filename = Column(String(300), nullable=False)
    file_path = Column(String(600), nullable=False)
    format = Column(String(20), nullable=False, index=True)  # json | csv | xlsx | docx | pdf | jsonl
    document_ids = Column(JSONType, default=list)
    file_size = Column(Integer, default=0)
    scope_desc = Column(String(255), nullable=True)
    created_at = Column(TZDateTime, default=utcnow)


class AppSetting(Base):
    """Cài đặt lưu động trong DB (ghi đè cấu hình mặc định trong phiên chạy)."""

    __tablename__ = "app_settings"

    key = Column(String(100), primary_key=True)
    value = Column(Text, nullable=True)
    is_secret = Column(Boolean, default=False)
    updated_at = Column(TZDateTime, default=utcnow, onupdate=utcnow)


class User(Base):
    """Người dùng đăng nhập duy nhất qua Google OAuth."""

    __tablename__ = "users"

    id = Column(Integer, primary_key=True, autoincrement=True)
    google_sub = Column(String(128), nullable=False, unique=True, index=True)
    email = Column(String(255), nullable=False, unique=True, index=True)
    name = Column(String(255), nullable=False, default="")
    avatar_url = Column(String(1000), nullable=True)
    role = Column(String(30), nullable=False, default="user", index=True)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(TZDateTime, default=utcnow)
    last_login_at = Column(TZDateTime, default=utcnow)

    refresh_tokens = relationship(
        "RefreshToken",
        back_populates="user",
        cascade="all, delete-orphan",
    )
    chat_sessions = relationship(
        "ChatSession",
        back_populates="user",
        cascade="all, delete-orphan",
        order_by="ChatSession.updated_at.desc()",
    )


class RefreshToken(Base):
    """Lưu hash của Refresh Token để xoay vòng (rotation) và thu hồi khi đăng xuất."""

    __tablename__ = "refresh_tokens"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    token_hash = Column(String(64), nullable=False, unique=True, index=True)
    expires_at = Column(TZDateTime, nullable=False)
    revoked_at = Column(TZDateTime, nullable=True)
    created_at = Column(TZDateTime, default=utcnow)

    user = relationship("User", back_populates="refresh_tokens")


class ChatSession(Base):
    """Phiên trò chuyện đã lưu của người dùng đã đăng nhập."""

    __tablename__ = "chat_sessions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title = Column(String(255), nullable=False, default="Cuộc trò chuyện mới")
    created_at = Column(TZDateTime, default=utcnow)
    updated_at = Column(TZDateTime, default=utcnow, onupdate=utcnow, index=True)

    user = relationship("User", back_populates="chat_sessions")
    messages = relationship(
        "ChatMessage",
        back_populates="session",
        cascade="all, delete-orphan",
        order_by="ChatMessage.id.asc()",
    )


class ChatMessage(Base):
    """Tin nhắn trong một phiên trò chuyện đã lưu."""

    __tablename__ = "chat_messages"

    id = Column(Integer, primary_key=True, autoincrement=True)
    session_id = Column(
        Integer, ForeignKey("chat_sessions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role = Column(String(20), nullable=False)  # user | assistant
    content = Column(Text, nullable=False, default="")
    citations = Column(JSONType, default=list)
    key_badges = Column(JSONType, default=list)
    match_terms = Column(JSONType, default=list)
    mode = Column(String(30), nullable=True)
    created_at = Column(TZDateTime, default=utcnow)

    session = relationship("ChatSession", back_populates="messages")


class DocumentRelation(Base):
    """Đồ thị liên kết pháp lý giữa các văn bản (hướng dẫn, sửa đổi, thay thế, tham chiếu)."""

    __tablename__ = "document_relations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    source_document_id = Column(
        Integer, ForeignKey("documents.id", ondelete="SET NULL"), nullable=True, index=True
    )
    source_so_hieu = Column(String(120), nullable=False, index=True)
    source_ten = Column(Text, nullable=True)
    target_document_id = Column(
        Integer, ForeignKey("documents.id", ondelete="SET NULL"), nullable=True, index=True
    )
    target_so_hieu = Column(String(120), nullable=False, index=True)
    target_ten = Column(Text, nullable=True)
    relation_type = Column(
        String(40), nullable=False, index=True
    )  # guides | amends | replaces | references
    note = Column(Text, nullable=True)
    source = Column(String(30), default="seed", index=True)  # seed | auto_extract | manual
    confidence = Column(Float, default=1.0)
    created_at = Column(TZDateTime, default=utcnow)

    source_document = relationship("Document", foreign_keys=[source_document_id])
    target_document = relationship("Document", foreign_keys=[target_document_id])


class ChatFeedback(Base):
    """Đánh giá hữu ích / báo sai (👍 / 👎) của người dùng cho từng câu trả lời RAG."""

    __tablename__ = "chat_feedbacks"

    id = Column(Integer, primary_key=True, autoincrement=True)
    message_id = Column(String(64), nullable=True, index=True)
    session_id = Column(Integer, nullable=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    question = Column(Text, nullable=True)
    answer_preview = Column(Text, nullable=True)
    rating = Column(String(16), nullable=False, index=True)  # up | down
    reason = Column(String(120), nullable=True)
    comment = Column(Text, nullable=True)
    created_at = Column(TZDateTime, default=utcnow, index=True)


class QueryAuditLog(Base):
    """Nhật ký giám sát truy vấn RAG (không lưu PII thô — tuân thủ Nghị định 13/2023/NĐ-CP)."""

    __tablename__ = "query_audit_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    ip_hash = Column(String(32), nullable=False, index=True)
    domain = Column(String(120), nullable=True, index=True)
    latency_ms = Column(Float, default=0.0)
    citations_count = Column(Integer, default=0)
    is_out_of_scope = Column(Boolean, default=False, index=True)
    pii_redacted = Column(Boolean, default=False, index=True)
    blocked_injection = Column(Boolean, default=False, index=True)
    created_at = Column(TZDateTime, default=utcnow, index=True)


class ClientActivityEvent(Base):
    """Nhật ký hoạt động của các tính năng Client (So sánh luật, Quét hợp đồng, Tính toán, Tạo đơn, Tin mới)."""

    __tablename__ = "client_activity_events"

    id = Column(Integer, primary_key=True, autoincrement=True)
    event_type = Column(String(40), nullable=False, index=True)  # diff | contract_scan | calculator | form_docx | legal_updates
    summary = Column(String(300), nullable=False, default="")
    metadata_json = Column(JSONType, nullable=True)
    latency_ms = Column(Float, default=0.0)
    status = Column(String(20), default="ok", index=True)  # ok | error
    created_at = Column(TZDateTime, default=utcnow, index=True)
