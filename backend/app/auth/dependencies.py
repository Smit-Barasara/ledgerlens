import uuid
from collections.abc import Callable
from functools import lru_cache

import jwt
from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.email import EmailAdapter, build_email_adapter
from app.auth import repository
from app.core.config import Settings, get_settings
from app.core.db import get_db, set_tenant_context
from app.core.errors import AppError, ErrorCode
from app.core.logging import org_id_log_var
from app.core.security import (
    ACCESS_COOKIE_NAME,
    CSRF_COOKIE_NAME,
    CSRF_HEADER_NAME,
    decode_access_token,
    verify_csrf_token,
)
from app.models import User


@lru_cache(maxsize=1)
def _cached_email_adapter() -> EmailAdapter:
    return build_email_adapter(get_settings())


def get_email_adapter() -> EmailAdapter:
    return _cached_email_adapter()


def require_csrf(request: Request) -> None:
    cookie_token = request.cookies.get(CSRF_COOKIE_NAME)
    header_token = request.headers.get(CSRF_HEADER_NAME)
    if not verify_csrf_token(cookie_token, header_token):
        raise AppError(ErrorCode.CSRF_FAILED, "Missing or invalid CSRF token.")


async def get_current_user(
    request: Request,
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> User:
    token = request.cookies.get(ACCESS_COOKIE_NAME)
    if not token:
        raise AppError(ErrorCode.UNAUTHENTICATED, "Authentication required.")

    try:
        payload = decode_access_token(token, settings)
        user_id = uuid.UUID(payload["sub"])
        org_id = uuid.UUID(payload["org_id"])
    except (jwt.PyJWTError, KeyError, ValueError) as exc:
        raise AppError(ErrorCode.UNAUTHENTICATED, "Invalid or expired session.") from exc

    user = await repository.get_user_by_id_in_org(session, user_id, org_id)
    if user is None or not user.active:
        raise AppError(ErrorCode.UNAUTHENTICATED, "Invalid or expired session.")

    await set_tenant_context(session, user.org_id)
    org_id_log_var.set(str(user.org_id))
    return user


def require_role(*allowed_roles: str) -> Callable[..., User]:
    def _checker(user: User = Depends(get_current_user)) -> User:
        if user.role not in allowed_roles:
            raise AppError(ErrorCode.FORBIDDEN, "You do not have permission for this action.")
        return user

    return _checker
