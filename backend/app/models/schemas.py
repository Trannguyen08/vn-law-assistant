"""Pydantic schemas cho API request/response."""

from datetime import datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field


class CatalogItemBase(BaseModel):
    ten: str
    so_hieu: Optional[str] = None
    nam: Optional[int] = None
    loai_van_ban: str = "Luật"
    linh_vuc: Optional[str] = None
    tu_khoa: Optional[str] = None
    nguon: str = "vbpl"
    url: Optional[str] = None


class CatalogItemCreate(CatalogItemBase):
    pass


class CatalogItemOut(CatalogItemBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    trang_thai: str
    error_message: Optional[str] = None
    document_id: Optional[int] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class LabelCreate(BaseModel):
    document_id: int
    node_id: Optional[int] = None
    category: str
    value: str
    source: str = "manual"
    confidence: float = 1.0


class LabelUpdate(BaseModel):
    category: Optional[str] = None
    value: Optional[str] = None
    source: str = "manual"
    confidence: Optional[float] = None


class LabelOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    document_id: int
    node_id: Optional[int] = None
    category: str
    value: str
    source: str
    confidence: float


class LegalNodeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    document_id: int
    parent_id: Optional[int] = None
    level: str
    so_thu_tu: Optional[str] = None
    article_number: Optional[int] = None
    tieu_de: Optional[str] = None
    noi_dung: str = ""
    thu_tu: int = 0
    labels: List[LabelOut] = Field(default_factory=list)


class DocumentSummaryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    so_hieu: Optional[str] = None
    ten: str
    loai_van_ban: str
    co_quan_ban_hanh: Optional[str] = None
    ngay_ban_hanh: Optional[str] = None
    ngay_hieu_luc: Optional[str] = None
    nam: Optional[int] = None
    tinh_trang_hieu_luc: str
    linh_vuc: Optional[str] = None
    nguon: str
    url: str
    quality_score: float
    total_articles: int
    scope_info: Optional[str] = None
    crawled_at: Optional[datetime] = None


class DocumentDetailOut(DocumentSummaryOut):
    raw_text: Optional[str] = None
    clean_text: Optional[str] = None
    quality_report: Optional[Dict[str, Any]] = None
    nodes: List[LegalNodeOut] = Field(default_factory=list)
    labels: List[LabelOut] = Field(default_factory=list)


class CrawlJobCreate(BaseModel):
    ten_job: Optional[str] = None
    loai_job: str = "crawl"  # crawl | resolve | reindex | demo_seed
    source: str = "vbpl"
    scope_mode: str = "selected"  # selected | all | filter
    catalog_ids: List[int] = Field(default_factory=list)
    filter_linh_vuc: Optional[str] = None
    filter_nam: Optional[int] = None
    filter_loai_van_ban: Optional[str] = None

    # Mức chi tiết
    detail_mode: str = "full"  # full | first_n | range | chapters | metadata_only
    first_n: Optional[int] = None
    article_start: Optional[int] = None
    article_end: Optional[int] = None
    selected_chapters: List[str] = Field(default_factory=list)

    # Pipeline flags
    do_clean: bool = True
    do_label_rule: bool = True
    do_label_llm: bool = False
    do_index: bool = True

    # Export formats
    export_formats: List[str] = Field(default_factory=list)

    # Execution options
    overwrite: bool = False
    rate_limit_rps: float = 1.0
    cron_expression: Optional[str] = None


class CrawlJobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    ten_job: Optional[str] = None
    loai_job: str
    tham_so: Optional[Dict[str, Any]] = None
    trang_thai: str
    tien_do: float
    tong_so: int
    so_van_ban_ok: int
    so_van_ban_loi: int
    failed_items: Optional[List[Dict[str, Any]]] = None
    export_files: Optional[List[Dict[str, Any]]] = None
    log: str = ""
    cron_expression: Optional[str] = None
    created_at: Optional[datetime] = None
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None


class ExportRequest(BaseModel):
    document_ids: List[int]
    formats: List[str] = Field(default_factory=lambda: ["json"])
    merged: bool = False
    article_start: Optional[int] = None
    article_end: Optional[int] = None


class ExportHistoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    filename: str
    format: str
    document_ids: List[int] = Field(default_factory=list)
    file_size: int
    scope_desc: Optional[str] = None
    created_at: Optional[datetime] = None


class ChatRequest(BaseModel):
    question: str
    history: List[Dict[str, str]] = Field(default_factory=list)
    session_id: Optional[int] = None
    document_id: Optional[int] = None
    linh_vuc: Optional[str] = None
    as_of_date: Optional[str] = None
    top_k: int = 5
    stream: bool = True


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    name: str
    avatar_url: Optional[str] = None
    role: str = "user"
    created_at: Optional[datetime] = None
    last_login_at: Optional[datetime] = None


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserOut


class ChatSessionCreate(BaseModel):
    title: Optional[str] = None


class ChatSessionUpdate(BaseModel):
    title: str


class ChatMessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    session_id: int
    role: str
    content: str
    citations: List[Dict[str, Any]] = Field(default_factory=list)
    key_badges: List[str] = Field(default_factory=list)
    match_terms: List[str] = Field(default_factory=list)
    mode: Optional[str] = None
    created_at: Optional[datetime] = None


class ChatSessionSummaryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    message_count: int = 0
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class ChatSessionDetailOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    messages: List[ChatMessageOut] = Field(default_factory=list)


class CitationOut(BaseModel):
    chunk_id: int
    document_id: int
    document_name: str
    so_hieu: Optional[str] = None
    citation: str
    url: str
    snippet: str
    score: float


class SettingsUpdate(BaseModel):
    anthropic_api_key: Optional[str] = None
    claude_model: Optional[str] = None
    enable_llm_labeling: Optional[bool] = None
    crawl_rate_limit_rps: Optional[float] = None
    enable_dense_embedding: Optional[bool] = None
    embedding_model: Optional[str] = None
    enabled_sources: Optional[List[str]] = None
