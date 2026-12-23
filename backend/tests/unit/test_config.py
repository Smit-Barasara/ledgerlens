import pytest
from pydantic import ValidationError

from app.core.config import LOCAL_DEFAULT_JWT_SECRET, Settings


def test_local_defaults_allowed() -> None:
    settings = Settings(app_env="local", cookie_secure=False)
    assert settings.extractor == "fake"
    assert settings.model_primary == "claude-haiku-5-5"
    assert settings.model_escalation == "claude-sonnet-5-5"
    assert settings.extraction_model_primary == "fake"


def test_groq_provider_uses_its_own_model_settings() -> None:
    settings = Settings(
        extractor="groq",
        groq_api_key="test-key",
        groq_model_primary="qwen/qwen3.8-27b",
        groq_model_escalation="qwen/qwen3.8-27b",
    )
    assert settings.extraction_provider == "groq"
    assert settings.extraction_model_primary == "qwen/qwen3.8-27b"
    assert settings.extraction_model_escalation == "qwen/qwen3.8-27b"


def test_groq_provider_requires_an_api_key() -> None:
    with pytest.raises(ValidationError, match="GROQ_API_KEY must be configured"):
        Settings(extractor="groq")


def test_production_rejects_unsafe_defaults() -> None:
    with pytest.raises(ValidationError) as exc_info:
        Settings(
            app_env="production",
            jwt_secret=LOCAL_DEFAULT_JWT_SECRET,
            extractor="fake",
            email_backend="console",
            storage_backend="local",
            cookie_secure=False,
            s3_bucket="",
        )
    msg = str(exc_info.value)
    assert "JWT_SECRET" in msg
    assert "EXTRACTOR=fake" in msg
    assert "EMAIL_BACKEND=console" in msg
    assert "STORAGE_BACKEND=local" in msg
    assert "COOKIE_SECURE" in msg
    assert "S3_BUCKET" in msg


def test_production_accepts_safe_config() -> None:
    settings = Settings(
        app_env="production",
        jwt_secret="a" * 32,
        extractor="claude",
        email_backend="ses",
        storage_backend="s3",
        cookie_secure=True,
        s3_bucket="ledgerlens-prod-files",
    )
    assert settings.app_env == "production"


def test_production_rejects_short_jwt_secret() -> None:
    with pytest.raises(ValidationError, match="32 bytes"):
        Settings(
            app_env="production",
            jwt_secret="too-short",
            extractor="claude",
            email_backend="ses",
            storage_backend="s3",
            cookie_secure=True,
            s3_bucket="ledgerlens-prod-files",
        )
