from decimal import Decimal
from functools import lru_cache
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

LOCAL_DEFAULT_JWT_SECRET = "local-only-change-in-production-32-bytes-min"


class Settings(BaseSettings):
    """Typed application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: Literal["local", "test", "staging", "production"] = "local"
    app_base_url: str = "http://localhost:5173"

    database_url_app: str = "postgresql+psycopg://ll_app:local_app@db:5432/ledgerlens"
    database_url_system: str = "postgresql+psycopg://ll_system:local_system@db:5432/ledgerlens"
    database_url_owner: str = "postgresql+psycopg://ll_owner:local_owner@db:5432/ledgerlens"
    redis_url: str = "redis://redis:6379/0"

    jwt_secret: str = LOCAL_DEFAULT_JWT_SECRET
    jwt_issuer: str = "ledgerlens"
    access_token_minutes: int = Field(default=15, ge=1, le=60)
    refresh_token_days: int = Field(default=7, ge=1, le=30)
    cookie_secure: bool = True
    password_min_length: int = Field(default=12, ge=12, le=128)
    lockout_max_attempts: int = Field(default=5, ge=1, le=20)
    lockout_minutes: int = Field(default=15, ge=1, le=120)
    invite_expire_hours: int = Field(default=72, ge=1, le=168)
    password_reset_expire_hours: int = Field(default=1, ge=1, le=24)

    storage_backend: Literal["local", "s3"] = "local"
    storage_path: str = "/data/files"
    s3_bucket: str = ""
    aws_region: str = "ap-south-1"

    anthropic_api_key: str = ""
    groq_api_key: str = ""
    extractor: Literal["fake", "claude", "groq"] = "fake"
    model_primary: str = "claude-haiku-5-5"
    model_escalation: str = "claude-sonnet-5-5"
    groq_model_primary: str = "qwen/qwen3.8-27b"
    groq_model_escalation: str = "qwen/qwen3.8-27b"

    daily_model_budget_usd: Decimal = Field(default=Decimal("2.00"), ge=Decimal("0"))
    daily_document_limit: int = Field(default=100, ge=1)
    max_file_mb: int = Field(default=10, ge=1, le=50)
    max_pages: int = Field(default=5, ge=1, le=20)

    email_backend: Literal["console", "fake", "ses"] = "console"
    sentry_dsn: str = ""

    @model_validator(mode="after")
    def validate_production_safety(self) -> "Settings":
        if self.extractor == "groq" and not self.groq_api_key.strip():
            raise ValueError("GROQ_API_KEY must be configured when EXTRACTOR=groq.")
        if self.app_env == "production":
            errors: list[str] = []
            if self.jwt_secret == LOCAL_DEFAULT_JWT_SECRET:
                errors.append("JWT_SECRET must not use the local default in production.")
            if len(self.jwt_secret.encode("utf-8")) < 32:
                errors.append("JWT_SECRET must be at least 32 bytes in production.")
            if self.extractor == "fake":
                errors.append("EXTRACTOR=fake is forbidden in production.")
            if self.email_backend == "console":
                errors.append("EMAIL_BACKEND=console is forbidden in production.")
            if self.storage_backend == "local":
                errors.append("STORAGE_BACKEND=local is forbidden in production.")
            if not self.cookie_secure:
                errors.append("COOKIE_SECURE must be true in production.")
            if not self.s3_bucket:
                errors.append("S3_BUCKET must be configured in production.")
            if errors:
                raise ValueError("Unsafe production configuration: " + " ".join(errors))
        return self

    @property
    def extraction_provider(self) -> str:
        return {"fake": "fake", "claude": "anthropic", "groq": "groq"}[self.extractor]

    @property
    def extraction_model_primary(self) -> str:
        if self.extractor == "fake":
            return "fake"
        if self.extractor == "groq":
            return self.groq_model_primary
        return self.model_primary

    @property
    def extraction_model_escalation(self) -> str:
        if self.extractor == "fake":
            return "fake"
        if self.extractor == "groq":
            return self.groq_model_escalation
        return self.model_escalation


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
