import uuid

from sqlalchemy import asc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Invite, Organisation, User


async def get_user_by_email(session: AsyncSession, email_lower: str) -> User | None:
    result = await session.execute(select(User).where(User.email == email_lower))
    return result.scalar_one_or_none()


async def get_user_in_org(
    session: AsyncSession, user_id: uuid.UUID, org_id: uuid.UUID, *, for_update: bool = False
) -> User | None:
    stmt = select(User).where(User.id == user_id, User.org_id == org_id)
    if for_update:
        stmt = stmt.with_for_update()
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def list_active_admins_for_update(session: AsyncSession, org_id: uuid.UUID) -> list[User]:
    result = await session.execute(
        select(User)
        .where(User.org_id == org_id, User.role == "admin", User.active.is_(True))
        .with_for_update()
    )
    return list(result.scalars().all())


async def list_users_in_org(
    session: AsyncSession,
    org_id: uuid.UUID,
    *,
    limit: int,
    cursor_id: uuid.UUID | None = None,
) -> list[User]:
    stmt = select(User).where(User.org_id == org_id)
    if cursor_id is not None:
        stmt = stmt.where(User.id > cursor_id)
    stmt = stmt.order_by(asc(User.id)).limit(limit + 1)
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def insert_invite(session: AsyncSession, invite: Invite) -> Invite:
    session.add(invite)
    await session.flush()
    return invite


async def get_invite_by_hash(session: AsyncSession, token_hash: str) -> Invite | None:
    result = await session.execute(
        select(Invite).where(Invite.token_hash == token_hash).with_for_update()
    )
    return result.scalar_one_or_none()


async def insert_user(session: AsyncSession, user: User) -> User:
    session.add(user)
    await session.flush()
    return user


async def get_organisation_for_update(
    session: AsyncSession, org_id: uuid.UUID
) -> Organisation | None:
    result = await session.execute(
        select(Organisation).where(Organisation.id == org_id).with_for_update()
    )
    return result.scalar_one_or_none()
