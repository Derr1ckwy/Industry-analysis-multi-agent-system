from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables and `.env`."""

    app_name: str = "NEV Sales Report API"
    app_version: str = "0.10.0"
    environment: str = "development"
    debug: bool = False
    api_prefix: str = "/api"
    database_url: str = "sqlite:///./data/research.db"
    storage_dir: Path = Path("data")
    workflow_checkpoint_path: Path = Path("data/workflow_checkpoints.sqlite")
    chroma_dir: Path | None = None
    cors_origins: str = "http://localhost:5173"
    max_upload_bytes: int = Field(default=20 * 1024 * 1024, ge=1)
    max_sales_upload_bytes: int = Field(default=5 * 1024 * 1024, ge=1)
    max_web_bytes: int = Field(default=5 * 1024 * 1024, ge=1)
    web_request_timeout_seconds: float = Field(default=15.0, gt=0, le=120)
    max_web_redirects: int = Field(default=5, ge=0, le=10)
    public_sales_dataset_url: str = ""
    public_sales_supplemental_urls: str = ""
    public_sales_allowed_domains: str = "caam.org.cn,gov.cn,miit.gov.cn"
    public_sales_max_candidates: int = Field(default=5, ge=1, le=10)
    public_sales_max_index_pages: int = Field(default=12, ge=1, le=100)
    public_sales_history_months: int = Field(default=12, ge=2, le=36)
    public_sales_delay_seconds: float = Field(default=0.5, ge=0, le=10)
    web_user_agent: str = "NEVSalesReportSystem/0.8"
    retrieval_backend: Literal["lexical", "chroma"] = "lexical"
    embedding_provider: Literal["openai_compatible"] = "openai_compatible"
    embedding_api_key: SecretStr | None = None
    embedding_base_url: str = "https://open.bigmodel.cn/api/paas/v4"
    embedding_model: str = "embedding-3"
    embedding_request_timeout_seconds: float = Field(default=60.0, gt=0, le=300)
    embedding_batch_size: int = Field(default=16, ge=1, le=64)
    model_provider: Literal["offline", "openai_compatible"] = "offline"
    model_api_key: SecretStr | None = None
    model_base_url: str = ""
    model_name: str = ""
    model_request_timeout_seconds: float = Field(default=60.0, gt=0, le=300)
    model_temperature: float = Field(default=0.2, ge=0, le=2)
    model_max_tokens: int = Field(default=4096, ge=256, le=32768)
    model_section_max_tokens: int = Field(default=2048, ge=256, le=32768)
    model_editor_max_tokens: int = Field(default=8192, ge=1024, le=32768)
    model_max_attempts: int = Field(default=2, ge=1, le=5)
    model_retry_backoff_seconds: float = Field(default=0.5, ge=0, le=10)
    sse_poll_interval_seconds: float = Field(default=0.5, gt=0, le=10)
    sse_heartbeat_seconds: float = Field(default=15.0, gt=0, le=60)
    workflow_max_workers: int = Field(default=2, ge=1, le=8)
    workflow_max_pending: int = Field(default=16, ge=1, le=100)
    text_chunk_size: int = Field(default=1200, ge=64, le=10000)
    text_chunk_overlap: int = Field(default=150, ge=0, le=2000)

    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="IRA_",
        extra="ignore",
    )

    @property
    def chroma_path(self) -> Path:
        return self.chroma_dir or self.storage_dir / "chroma"

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @model_validator(mode="after")
    def validate_chunk_settings(self) -> "Settings":
        if self.workflow_max_pending < self.workflow_max_workers:
            raise ValueError("IRA_WORKFLOW_MAX_PENDING must be >= IRA_WORKFLOW_MAX_WORKERS")
        if self.text_chunk_overlap >= self.text_chunk_size:
            raise ValueError("IRA_TEXT_CHUNK_OVERLAP must be smaller than IRA_TEXT_CHUNK_SIZE")
        if self.retrieval_backend == "chroma":
            if self.embedding_api_key is None or not self.embedding_api_key.get_secret_value():
                raise ValueError("IRA_EMBEDDING_API_KEY is required for Chroma retrieval")
            if not self.embedding_base_url.strip():
                raise ValueError("IRA_EMBEDDING_BASE_URL is required for Chroma retrieval")
            if not self.embedding_model.strip():
                raise ValueError("IRA_EMBEDDING_MODEL is required for Chroma retrieval")
        if self.model_provider != "offline":
            if self.model_api_key is None or not self.model_api_key.get_secret_value():
                raise ValueError("IRA_MODEL_API_KEY is required for the configured model provider")
            if not self.model_base_url.strip():
                raise ValueError("IRA_MODEL_BASE_URL is required for the configured model provider")
            if not self.model_name.strip():
                raise ValueError("IRA_MODEL_NAME is required for the configured model provider")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
