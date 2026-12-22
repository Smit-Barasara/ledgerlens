import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.email import EmailAdapter, EmailMessage
from app.audit.service import record_audit_event
from app.auth.repository import revoke_all_user_refresh_tokens
from app.core.config import Settings
from app.core.db import set_tenant_context
from app.core.errors import AppError, ErrorCode
from app.core.security import generate_opaque_token, hash_password, hash_token
from app.models import Invite, Organisation, User
from app.organisations import repository
from app.validation.gstin import is_valid_gstin, normalise_gstin


async def create_invite(
    session: AsyncSession,
    *,
    actor: User,
    email: str,
    role: str,
    settings: Settings,
    email_adapter: EmailAdapter,
    now: datetime | None = None,
) -> Invite:
    current_time = now or datetime.now(UTC)
    email_lower = email.strip().lower()
    if await repository.get_user_by_email(session, email_lower) is not None:
        raise AppError(ErrorCode.EMAIL_TAKEN, "An account with this email already exists.")

    raw_token = generate_opaque_token()
    invite = Invite(
        id=uuid.uuid4(),
        org_id=actor.org_id,
        email=email_lower,
        role=role,
        token_hash=hash_token(raw_token),
        expires_at=current_time + timedelta(hours=settings.invite_expire_hours),
        invited_by=actor.id,
    )
    await set_tenant_context(session, actor.org_id)
    await repository.insert_invite(session, invite)
    await record_audit_event(
        session,
        org_id=actor.org_id,
        actor_id=actor.id,
        entity_type="invite",
        entity_id=invite.id,
        action="invite.created",
        changes={"role": role},
    )
    await session.commit()

    invite_url = f"{settings.app_base_url.rstrip('/')}/invite/{raw_token}"
    email_adapter.send(
        EmailMessage(
            to=email_lower,
            subject="You are invited to LedgerLens",
            action_url=invite_url,
            kind="invite",
        )
    )
    return invite


async def accept_invite(
    session: AsyncSession,
    *,
    raw_token: str,
    name: str,
    password: str,
    now: datetime | None = None,
) -> User:
    current_time = now or datetime.now(UTC)
    invite = await repository.get_invite_by_hash(session, hash_token(raw_token))
    if invite is None or invite.accepted_at is not None or invite.expires_at <= current_time:
        raise AppError(ErrorCode.VALIDATION_FAILED, "Invite token is invalid or expired.")

    if await repository.get_user_by_email(session, invite.email) is not None:
        raise AppError(ErrorCode.EMAIL_TAKEN, "An account with this email already exists.")

    await set_tenant_context(session, invite.org_id)
    user = User(
        id=uuid.uuid4(),
        org_id=invite.org_id,
        name=name.strip(),
        email=invite.email,
        password_hash=hash_password(password),
        role=invite.role,
        active=True,
    )
    try:
        await repository.insert_user(session, user)
    except IntegrityError as exc:
        await session.rollback()
        raise AppError(ErrorCode.EMAIL_TAKEN, "An account with this email already exists.") from exc

    invite.accepted_at = current_time
    await record_audit_event(
        session,
        org_id=invite.org_id,
        actor_id=user.id,
        entity_type="invite",
        entity_id=invite.id,
        action="invite.accepted",
        changes={"user_id": str(user.id), "role": user.role},
    )
    await session.commit()
    return user


async def list_users(
    session: AsyncSession,
    *,
    actor: User,
    limit: int = 25,
    cursor: str | None = None,
) -> tuple[list[User], str | None]:
    cursor_id: uuid.UUID | None = None
    if cursor:
        try:
            cursor_id = uuid.UUID(cursor)
        except ValueError as exc:
            raise AppError(ErrorCode.VALIDATION_FAILED, "Invalid cursor value.") from exc

    safe_limit = max(1, min(limit, 100))
    rows = await repository.list_users_in_org(
        session, actor.org_id, limit=safe_limit, cursor_id=cursor_id
    )
    has_more = len(rows) > safe_limit
    items = rows[:safe_limit]
    next_cursor = str(items[-1].id) if has_more and items else None
    return items, next_cursor


async def update_user(
    session: AsyncSession,
    *,
    actor: User,
    target_user_id: uuid.UUID,
    role: str | None,
    active: bool | None,
    now: datetime | None = None,
) -> User:
    current_time = now or datetime.now(UTC)
    await set_tenant_context(session, actor.org_id)

    # Lock active admins first to prevent concurrent demotion/deactivation races.
    active_admins = await repository.list_active_admins_for_update(session, actor.org_id)
    target = await repository.get_user_in_org(
        session, target_user_id, actor.org_id, for_update=True
    )
    if target is None:
        raise AppError(ErrorCode.NOT_FOUND, "User not found.")

    before: dict[str, object] = {"role": target.role, "active": target.active}
    new_role = role if role is not None else target.role
    new_active = active if active is not None else target.active

    was_active_admin = target.role == "admin" and target.active
    stays_active_admin = new_role == "admin" and new_active
    if was_active_admin and not stays_active_admin and len(active_admins) <= 1:
        raise AppError(
            ErrorCode.LAST_ADMIN,
            "The last active admin cannot be demoted or deactivated.",
        )

    target.role = new_role
    target.active = new_active
    after: dict[str, object] = {"role": target.role, "active": target.active}

    if before != after:
        # Revoke active refresh sessions whenever privileges or active status change.
        await revoke_all_user_refresh_tokens(session, target.id, current_time)
        await record_audit_event(
            session,
            org_id=actor.org_id,
            actor_id=actor.id,
            entity_type="user",
            entity_id=target.id,
            action="user.updated",
            changes={"before": before, "after": after},
        )
        await session.commit()
    return target


async def update_organisation(
    session: AsyncSession,
    *,
    actor: User,
    name: str | None,
    gstin: str | None,
) -> Organisation:
    await set_tenant_context(session, actor.org_id)
    org = await repository.get_organisation_for_update(session, actor.org_id)
    if org is None:
        raise AppError(ErrorCode.NOT_FOUND, "Organisation not found.")

    before: dict[str, str] = {"name": org.name, "gstin": org.gstin}
    if name is not None:
        org.name = name.strip()
    if gstin is not None:
        norm_gstin = normalise_gstin(gstin)
        if not is_valid_gstin(norm_gstin):
            raise AppError(
                ErrorCode.VALIDATION_FAILED,
                "Organisation GSTIN is invalid.",
                errors=[{"loc": ["body", "gstin"], "msg": "Invalid GSTIN format or check digit."}],
            )
        org.gstin = norm_gstin

    after: dict[str, str] = {"name": org.name, "gstin": org.gstin}
    if before != after:
        await record_audit_event(
            session,
            org_id=actor.org_id,
            actor_id=actor.id,
            entity_type="organisation",
            entity_id=org.id,
            action="organisation.updated",
            changes={"before": before, "after": after},
        )
        await session.commit()
    return org
