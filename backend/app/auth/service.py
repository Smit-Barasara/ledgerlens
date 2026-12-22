import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.email import EmailAdapter, EmailMessage
from app.audit.service import record_audit_event
from app.auth import repository
from app.core.config import Settings
from app.core.db import set_tenant_context
from app.core.errors import AppError, ErrorCode
from app.core.security import (
    create_access_token,
    generate_opaque_token,
    hash_password,
    hash_token,
    verify_password,
)
from app.models import Organisation, PasswordReset, RefreshToken, User
from app.validation.gstin import is_valid_gstin, normalise_gstin

# Precomputed Argon2id hash used to equalize timing when a login email does not exist.
_DUMMY_PASSWORD_HASH = hash_password("dummy-timing-equalization-password")


@dataclass(frozen=True)
class AuthTokens:
    access_token: str
    refresh_token: str


async def register_organisation(
    session: AsyncSession,
    *,
    organisation_name: str,
    gstin: str,
    name: str,
    email: str,
    password: str,
) -> User:
    norm_gstin = normalise_gstin(gstin)
    if not is_valid_gstin(norm_gstin):
        raise AppError(
            ErrorCode.VALIDATION_FAILED,
            "Organisation GSTIN is invalid.",
            errors=[{"loc": ["body", "gstin"], "msg": "Invalid GSTIN format or check digit."}],
        )

    email_lower = email.strip().lower()
    existing = await repository.get_user_by_email(session, email_lower)
    if existing is not None:
        raise AppError(ErrorCode.EMAIL_TAKEN, "An account with this email already exists.")

    org_id = uuid.uuid4()
    await set_tenant_context(session, org_id)

    org = Organisation(id=org_id, name=organisation_name.strip(), gstin=norm_gstin)
    await repository.insert_organisation(session, org)

    user = User(
        id=uuid.uuid4(),
        org_id=org_id,
        name=name.strip(),
        email=email_lower,
        password_hash=hash_password(password),
        role="admin",
        active=True,
    )
    try:
        await repository.insert_user(session, user)
    except IntegrityError as exc:
        await session.rollback()
        raise AppError(ErrorCode.EMAIL_TAKEN, "An account with this email already exists.") from exc

    await record_audit_event(
        session,
        org_id=org_id,
        actor_id=user.id,
        entity_type="organisation",
        entity_id=org_id,
        action="organisation.registered",
        changes={"name": org.name, "gstin": org.gstin},
    )
    await session.commit()
    return user


async def login(
    session: AsyncSession,
    *,
    email: str,
    password: str,
    settings: Settings,
    now: datetime | None = None,
) -> tuple[User, AuthTokens]:
    current_time = now or datetime.now(UTC)
    email_lower = email.strip().lower()
    user = await repository.get_user_by_email(session, email_lower)

    if user is None:
        verify_password(password, _DUMMY_PASSWORD_HASH)
        raise AppError(ErrorCode.INVALID_CREDENTIALS, "Invalid email or password.")

    if not user.active:
        verify_password(password, user.password_hash)
        raise AppError(ErrorCode.INVALID_CREDENTIALS, "Invalid email or password.")

    if user.locked_until is not None and user.locked_until > current_time:
        verify_password(password, _DUMMY_PASSWORD_HASH)
        raise AppError(ErrorCode.INVALID_CREDENTIALS, "Invalid email or password.")

    if not verify_password(password, user.password_hash):
        user.failed_logins += 1
        if user.failed_logins >= settings.lockout_max_attempts:
            user.locked_until = current_time + timedelta(minutes=settings.lockout_minutes)
        await session.commit()
        raise AppError(ErrorCode.INVALID_CREDENTIALS, "Invalid email or password.")

    user.failed_logins = 0
    user.locked_until = None
    await set_tenant_context(session, user.org_id)

    raw_refresh = generate_opaque_token()
    refresh_row = RefreshToken(
        user_id=user.id,
        family_id=uuid.uuid4(),
        token_hash=hash_token(raw_refresh),
        expires_at=current_time + timedelta(days=settings.refresh_token_days),
    )
    await repository.insert_refresh_token(session, refresh_row)

    access_token = create_access_token(
        user_id=user.id,
        org_id=user.org_id,
        role=user.role,
        settings=settings,
        now=current_time,
    )
    await session.commit()
    return user, AuthTokens(access_token=access_token, refresh_token=raw_refresh)


async def rotate_refresh_token(
    session: AsyncSession,
    *,
    raw_refresh_token: str | None,
    settings: Settings,
    now: datetime | None = None,
) -> tuple[User, AuthTokens]:
    if not raw_refresh_token:
        raise AppError(ErrorCode.UNAUTHENTICATED, "Refresh token is missing.")

    current_time = now or datetime.now(UTC)
    token_row = await repository.get_refresh_token_by_hash(session, hash_token(raw_refresh_token))
    if token_row is None:
        raise AppError(ErrorCode.UNAUTHENTICATED, "Invalid refresh token.")

    if token_row.used_at is not None:
        # Token reuse detected: revoke the entire family immediately.
        await repository.revoke_refresh_family(session, token_row.family_id, current_time)
        await session.commit()
        raise AppError(ErrorCode.UNAUTHENTICATED, "Session invalidated due to token reuse.")

    if token_row.revoked_at is not None or token_row.expires_at <= current_time:
        raise AppError(ErrorCode.UNAUTHENTICATED, "Refresh token is expired or revoked.")

    user = await repository.get_user_by_id(session, token_row.user_id)
    if user is None or not user.active:
        await repository.revoke_refresh_family(session, token_row.family_id, current_time)
        await session.commit()
        raise AppError(ErrorCode.UNAUTHENTICATED, "Account is no longer active.")

    token_row.used_at = current_time
    new_raw_refresh = generate_opaque_token()
    new_row = RefreshToken(
        user_id=user.id,
        family_id=token_row.family_id,
        token_hash=hash_token(new_raw_refresh),
        expires_at=current_time + timedelta(days=settings.refresh_token_days),
    )
    await repository.insert_refresh_token(session, new_row)

    access_token = create_access_token(
        user_id=user.id,
        org_id=user.org_id,
        role=user.role,
        settings=settings,
        now=current_time,
    )
    await session.commit()
    return user, AuthTokens(access_token=access_token, refresh_token=new_raw_refresh)


async def logout(
    session: AsyncSession,
    *,
    raw_refresh_token: str | None,
    now: datetime | None = None,
) -> None:
    if not raw_refresh_token:
        return
    current_time = now or datetime.now(UTC)
    token_row = await repository.get_refresh_token_by_hash(session, hash_token(raw_refresh_token))
    if token_row is not None:
        await repository.revoke_refresh_family(session, token_row.family_id, current_time)
        await session.commit()


async def get_me(
    session: AsyncSession,
    *,
    user: User,
) -> tuple[User, Organisation]:
    await set_tenant_context(session, user.org_id)
    org = await repository.get_organisation_by_id(session, user.org_id)
    if org is None:
        raise AppError(ErrorCode.NOT_FOUND, "Organisation not found.")
    return user, org


async def request_password_reset(
    session: AsyncSession,
    *,
    email: str,
    settings: Settings,
    email_adapter: EmailAdapter,
    now: datetime | None = None,
) -> None:
    current_time = now or datetime.now(UTC)
    user = await repository.get_user_by_email(session, email.strip().lower())
    if user is None or not user.active:
        return

    raw_token = generate_opaque_token()
    reset_row = PasswordReset(
        user_id=user.id,
        token_hash=hash_token(raw_token),
        expires_at=current_time + timedelta(hours=settings.password_reset_expire_hours),
    )
    await repository.insert_password_reset(session, reset_row)
    await session.commit()

    reset_url = f"{settings.app_base_url.rstrip('/')}/reset/{raw_token}"
    email_adapter.send(
        EmailMessage(
            to=user.email,
            subject="Reset your LedgerLens password",
            action_url=reset_url,
            kind="password_reset",
        )
    )


async def confirm_password_reset(
    session: AsyncSession,
    *,
    raw_token: str,
    new_password: str,
    now: datetime | None = None,
) -> None:
    current_time = now or datetime.now(UTC)
    reset_row = await repository.get_password_reset_by_hash(session, hash_token(raw_token))
    if reset_row is None or reset_row.used_at is not None or reset_row.expires_at <= current_time:
        raise AppError(ErrorCode.VALIDATION_FAILED, "Reset token is invalid or expired.")

    user = await repository.get_user_by_id(session, reset_row.user_id)
    if user is None or not user.active:
        raise AppError(ErrorCode.VALIDATION_FAILED, "Reset token is invalid or expired.")

    user.password_hash = hash_password(new_password)
    user.failed_logins = 0
    user.locked_until = None
    reset_row.used_at = current_time

    await repository.revoke_all_user_refresh_tokens(session, user.id, current_time)
    await set_tenant_context(session, user.org_id)
    await record_audit_event(
        session,
        org_id=user.org_id,
        actor_id=user.id,
        entity_type="user",
        entity_id=user.id,
        action="user.password_reset",
    )
    await session.commit()
