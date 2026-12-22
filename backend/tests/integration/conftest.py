import os
import uuid
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import httpx
import psycopg
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from testcontainers.community.postgres import PostgresContainer

from app.adapters.email import FakeEmailAdapter
from app.auth.dependencies import get_email_adapter
from app.core.config import Settings, get_settings
from app.core.db import _ensure_rls_listener, get_db
from app.core.ratelimit import NoopRateLimiter, get_rate_limiter
from app.main import create_app

BACKEND_DIR = Path(__file__).resolve().parents[2]
INIT_ROLES_SQL = BACKEND_DIR.parent / "infra" / "postgres" / "init-roles.sql"


def _to_psycopg_url(url: str) -> str:
    return url.replace("postgresql+psycopg://", "postgresql://")


def _replace_credentials(base_url: str, user: str, password: str) -> str:
    # base_url format: postgresql+psycopg://user:pass@host:port/dbname
    scheme, rest = base_url.split("://", 1)
    _, host_part = rest.split("@", 1)
    return f"{scheme}://{user}:{password}@{host_part}"


@pytest.fixture(scope="session")
def pg_urls() -> Iterator[dict[str, str]]:
    """Provide real Postgres URLs via env var (CI) or Testcontainers (local)."""
    env_admin = os.getenv("TEST_DATABASE_URL_ADMIN")
    if env_admin:
        admin_url = env_admin
        container = None
    else:
        container = PostgresContainer("postgres:16-alpine", driver="psycopg")
        container.start()
        admin_url = container.get_connection_url()

    try:
        # Ensure roles and schema privileges exist.
        sql = INIT_ROLES_SQL.read_text(encoding="utf-8")
        with psycopg.connect(_to_psycopg_url(admin_url), autocommit=True) as conn:
            conn.execute(sql)

        owner_url = _replace_credentials(admin_url, "ll_owner", "local_owner")
        app_url = _replace_credentials(admin_url, "ll_app", "local_app")
        system_url = _replace_credentials(admin_url, "ll_system", "local_system")

        # Run Alembic migrations as ll_owner.
        alembic_cfg = Config(str(BACKEND_DIR / "alembic.ini"))
        alembic_cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
        alembic_cfg.set_main_option("sqlalchemy.url", owner_url)
        command.upgrade(alembic_cfg, "head")

        yield {
            "admin": admin_url,
            "owner": owner_url,
            "app": app_url,
            "system": system_url,
        }
    finally:
        if container is not None:
            container.stop()


@pytest.fixture()
def test_settings(pg_urls: dict[str, str]) -> Settings:
    return Settings(
        app_env="test",
        app_base_url="http://testserver",
        database_url_app=pg_urls["app"],
        database_url_system=pg_urls["system"],
        database_url_owner=pg_urls["owner"],
        jwt_secret="test-secret-key-at-least-32-bytes-long",
        cookie_secure=False,
        extractor="fake",
        email_backend="fake",
    )


@pytest.fixture()
def sync_system_engine(pg_urls: dict[str, str]) -> Iterator[Engine]:
    engine = create_engine(pg_urls["system"], pool_pre_ping=True)
    yield engine
    engine.dispose()


@pytest.fixture()
def clean_db(pg_urls: dict[str, str]) -> Iterator[None]:
    """Truncate test tables as their owner between tests."""
    engine = create_engine(pg_urls["owner"], pool_pre_ping=True)
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "TRUNCATE TABLE exports, audit_events, validation_results, line_items, "
                    "invoices, extraction_attempts, documents, password_resets, invites, "
                    "refresh_tokens, users, organisations CASCADE;"
                )
            )
        yield
    finally:
        engine.dispose()


@pytest.fixture()
def fake_email() -> FakeEmailAdapter:
    return FakeEmailAdapter()


@pytest.fixture()
async def client(
    test_settings: Settings,
    fake_email: FakeEmailAdapter,
    clean_db: None,
) -> AsyncIterator[httpx.AsyncClient]:
    _ensure_rls_listener()
    engine = create_async_engine(test_settings.database_url_app, pool_pre_ping=True)
    session_factory = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        info={"is_app_role": True},
    )

    async def override_get_db() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            yield session

    get_settings.cache_clear()
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_email_adapter] = lambda: fake_email
    app.dependency_overrides[get_rate_limiter] = NoopRateLimiter

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac

    await engine.dispose()


def make_org_id() -> uuid.UUID:
    return uuid.uuid4()
