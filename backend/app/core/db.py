import asyncio
import sys
import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings

# psycopg3 async requires SelectorEventLoop on Windows.
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

tenant_org_id_var: ContextVar[uuid.UUID | None] = ContextVar("tenant_org_id", default=None)

_async_app_engine: AsyncEngine | None = None
_async_app_sessionmaker: async_sessionmaker[AsyncSession] | None = None
_sync_app_engine: Engine | None = None
_sync_app_sessionmaker: sessionmaker[Session] | None = None
_sync_system_engine: Engine | None = None
_sync_system_sessionmaker: sessionmaker[Session] | None = None


# Register global listener once.
_rls_listener_registered = False


def _ensure_rls_listener() -> None:
    global _rls_listener_registered
    if _rls_listener_registered:
        return

    @event.listens_for(Session, "after_begin")
    def _apply_tenant_context(session: Session, transaction: object, connection: object) -> None:
        if not session.info.get("is_app_role", False):
            return
        org_id = session.info.get("org_id") or tenant_org_id_var.get()
        if org_id is not None:
            connection.execute(  # type: ignore[attr-defined]
                text("SELECT set_config('app.org_id', :org_id, true)"),
                {"org_id": str(org_id)},
            )

    _rls_listener_registered = True


def get_async_app_engine() -> AsyncEngine:
    global _async_app_engine
    if _async_app_engine is None:
        settings = get_settings()
        _ensure_rls_listener()
        _async_app_engine = create_async_engine(
            settings.database_url_app,
            pool_pre_ping=True,
            pool_size=10,
            max_overflow=10,
        )
    return _async_app_engine


def get_async_app_sessionmaker() -> async_sessionmaker[AsyncSession]:
    global _async_app_sessionmaker
    if _async_app_sessionmaker is None:
        _async_app_sessionmaker = async_sessionmaker(
            bind=get_async_app_engine(),
            class_=AsyncSession,
            expire_on_commit=False,
            info={"is_app_role": True},
        )
    return _async_app_sessionmaker


def get_sync_app_engine() -> Engine:
    global _sync_app_engine
    if _sync_app_engine is None:
        settings = get_settings()
        _ensure_rls_listener()
        _sync_app_engine = create_engine(
            settings.database_url_app,
            pool_pre_ping=True,
            pool_size=5,
            max_overflow=5,
        )
    return _sync_app_engine


def get_sync_app_sessionmaker() -> sessionmaker[Session]:
    global _sync_app_sessionmaker
    if _sync_app_sessionmaker is None:
        _sync_app_sessionmaker = sessionmaker(
            bind=get_sync_app_engine(),
            expire_on_commit=False,
            info={"is_app_role": True},
        )
    return _sync_app_sessionmaker


def get_sync_system_engine() -> Engine:
    """Privileged BYPASSRLS engine. Only sweeper and global budget may use this."""
    global _sync_system_engine
    if _sync_system_engine is None:
        settings = get_settings()
        _sync_system_engine = create_engine(
            settings.database_url_system,
            pool_pre_ping=True,
            pool_size=2,
            max_overflow=2,
        )
    return _sync_system_engine


def get_sync_system_sessionmaker() -> sessionmaker[Session]:
    global _sync_system_sessionmaker
    if _sync_system_sessionmaker is None:
        _sync_system_sessionmaker = sessionmaker(
            bind=get_sync_system_engine(),
            expire_on_commit=False,
            info={"is_app_role": False},
        )
    return _sync_system_sessionmaker


async def get_db() -> AsyncIterator[AsyncSession]:
    factory = get_async_app_sessionmaker()
    async with factory() as session:
        yield session


async def set_tenant_context(session: AsyncSession, org_id: uuid.UUID) -> None:
    """Set tenant org_id on both session metadata (for future txns) and the active txn."""
    session.info["org_id"] = org_id
    tenant_org_id_var.set(org_id)
    if session.in_transaction():
        await session.execute(
            text("SELECT set_config('app.org_id', :org_id, true)"),
            {"org_id": str(org_id)},
        )


def set_sync_tenant_context(session: Session, org_id: uuid.UUID) -> None:
    session.info["org_id"] = org_id
    tenant_org_id_var.set(org_id)
    if session.in_transaction():
        session.execute(
            text("SELECT set_config('app.org_id', :org_id, true)"),
            {"org_id": str(org_id)},
        )


@contextmanager
def sync_app_session(org_id: uuid.UUID | None = None) -> Iterator[Session]:
    factory = get_sync_app_sessionmaker()
    with factory() as session:
        if org_id is not None:
            set_sync_tenant_context(session, org_id)
        yield session


async def dispose_engines() -> None:
    global _async_app_engine, _async_app_sessionmaker
    global _sync_app_engine, _sync_app_sessionmaker
    global _sync_system_engine, _sync_system_sessionmaker
    if _async_app_engine is not None:
        await _async_app_engine.dispose()
        _async_app_engine = None
        _async_app_sessionmaker = None
    if _sync_app_engine is not None:
        _sync_app_engine.dispose()
        _sync_app_engine = None
        _sync_app_sessionmaker = None
    if _sync_system_engine is not None:
        _sync_system_engine.dispose()
        _sync_system_engine = None
        _sync_system_sessionmaker = None
