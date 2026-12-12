"""Typed application settings. Every value comes from the environment (or a local .env file)."""

import re
import secrets
from functools import lru_cache
from typing import Any, Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    environment: Literal["development", "test", "production"] = "development"
    app_name: str = "Relatus"
    log_level: str = "INFO"
    cors_origins: list[str] = []

    # Storage
    database_url: str = "postgresql+psycopg://ragchat@localhost:5432/ragchat"
    database_pool_size: int = 10
    text_search_config: str = "english"

    # Login
    jwt_secret: SecretStr = SecretStr("")
    access_token_minutes: int = 15
    refresh_token_days: int = 14
    require_email_verification: bool = False
    code_ttl_minutes: int = 10
    code_max_attempts: int = 5
    password_min_length: int = 10
    refresh_reuse_grace_seconds: int = 10

    # Email. Without a host, messages go to the server log and production refuses to start, unless
    # ALLOW_NO_EMAIL accepts that nobody can reset a forgotten password.
    allow_no_email: bool = False
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: SecretStr = SecretStr("")
    smtp_from: str = "no-reply@localhost"

    # Limits
    auth_requests_per_minute: int = 10
    chat_requests_per_minute: int = 20
    uploads_per_hour: int = 60
    max_message_chars: int = 8000
    max_upload_mb: int = 20
    max_documents_per_user: int = 500
    max_pages_per_document: int = 1000
    max_passages_per_document: int = 10_000
    # For the whole site, to protect a small hosting plan. 0 means no limit.
    site_questions_per_day: int = 0
    site_passages_per_day: int = 0

    # Language model. "ollama" uses its native API; "openai" works with vLLM, llama.cpp, LM Studio, etc.
    llm_provider: Literal["ollama", "openai", "fake"] = "ollama"
    llm_base_url: str = "http://localhost:11434"
    llm_api_key: SecretStr = SecretStr("")
    llm_model: str = "granite4.1:3b"
    llm_context_tokens: int = 8192
    llm_max_output_tokens: int = 1024
    llm_temperature: float = 0.2
    llm_timeout_seconds: float = 120
    llm_max_concurrency: int = 4
    # Extra fields for an OpenAI-compatible server, as JSON, such as {"reasoning_effort": "low"}.
    llm_extra_body: dict[str, Any] = {}
    # Added to every length limit for models that think before they answer.
    llm_thinking_tokens: int = 0
    # With an OpenAI-compatible server: answers instead when the first model's usage limit is reached.
    llm_fallback_model: str = ""

    # Embeddings. "onnx" runs the model inside this server, for hosts without a model server.
    embedding_provider: Literal["ollama", "openai", "onnx", "fake"] = "ollama"
    embedding_base_url: str = "http://localhost:11434"
    embedding_api_key: SecretStr = SecretStr("")
    embedding_model: str = "qwen3-embedding:0.6b"
    embedding_dimensions: int = 1024
    embedding_repo: str = "onnx-community/Qwen3-Embedding-0.6B-ONNX"
    embedding_revision: str = "c25a394dd583836952667c12f008335071b3f43d"
    embedding_file: str = "onnx/model_q4f16.onnx"
    # Passages are short; a larger window only reserves memory (2.4 GB instead of under 1 GB).
    embedding_context_tokens: int = 2048
    embedding_query_prefix: str = (
        "Instruct: Given a question, retrieve passages that answer the question\nQuery: "
    )

    # Reranker
    reranker_provider: Literal["onnx", "fake"] = "onnx"
    reranker_repo: str = "cross-encoder/ms-marco-MiniLM-L12-v2"
    reranker_revision: str = (
        "7b0235231ca2674cb8ca8f022859a6eba2b1c968"  # an exact version, so it cannot change
    )
    reranker_file: str = "onnx/model.onnx"
    reranker_max_tokens: int = 512

    # Retrieval
    candidates_per_retriever: int = 40
    rerank_candidates: int = 30
    context_chunks: int = 6
    rrf_k: int = 60
    bm25_k1: float = 1.2
    bm25_b: float = 0.75
    # Reranker score (0-1) bands: below `weak` the documents are ignored, above `strong` they lead.
    relevance_weak: float = 0.05
    relevance_strong: float = 0.5
    # The reranker misses some indirect questions, so embedding similarity can also let passages through.
    # This depends on the embedding model: measure it again with `evals` after changing the model.
    similarity_weak: float = 0.5
    # Names and codes such as "BX-200" mean little to either model; matching the rarer words counts instead.
    coverage_weak: float = 0.5

    # Chunking
    chunk_tokens: int = 320
    chunk_overlap_tokens: int = 48
    ocr_enabled: bool = True
    ocr_languages: str = "eng"

    # Conversation memory
    history_tokens: int = 1800
    summarize_after_messages: int = 12

    # Background work
    run_worker_in_api: bool = True
    # For hosts that stop the server between requests: files are read while the upload waits.
    ingest_during_upload: bool = False
    parse_timeout_seconds: int = 600
    worker_poll_seconds: float = 1.0
    ingestion_max_attempts: int = 3
    ingestion_stale_minutes: int = 15
    audit_retention_days: int = 180

    metrics_token: SecretStr = SecretStr("")
    trace_content: bool = Field(default=False, description="Store rewritten queries in message traces.")

    @field_validator("text_search_config")
    @classmethod
    def _safe_identifier(cls, value: str) -> str:
        if not re.fullmatch(r"[a-z_]+", value):
            raise ValueError("text_search_config must be a PostgreSQL configuration name such as 'english'")
        return value

    @field_validator("database_url")
    @classmethod
    def _psycopg_driver(cls, value: str) -> str:
        return re.sub(r"^postgres(ql)?://", "postgresql+psycopg://", value)

    @model_validator(mode="after")
    def _validate(self) -> "Settings":
        if self.relevance_weak > self.relevance_strong:
            raise ValueError("relevance_weak must not be greater than relevance_strong")
        key = self.jwt_secret.get_secret_value()
        if self.environment == "production":
            if len(key) < 32:
                raise ValueError("JWT_SECRET must be set to at least 32 characters in production")
            if not self.smtp_host and not self.allow_no_email:
                raise ValueError("SMTP_HOST must be set in production so password resets can be delivered")
            if not self.smtp_host and self.require_email_verification:
                raise ValueError("REQUIRE_EMAIL_VERIFICATION needs SMTP_HOST")
            if "fake" in (self.llm_provider, self.embedding_provider, self.reranker_provider):
                raise ValueError("Fake models are for tests only")
        elif not key:
            # Random per process: nobody can forge tokens, at the cost of logging in again after a restart.
            self.jwt_secret = SecretStr(secrets.token_urlsafe(48))
        return self

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def can_send_codes(self) -> bool:
        """Outside production the server log stands in for a mailbox."""
        return bool(self.smtp_host) or not self.is_production


@lru_cache
def get_settings() -> Settings:
    return Settings()
