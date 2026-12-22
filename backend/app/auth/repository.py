import uuid
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Organisation, PasswordReset, RefreshToken, User


async def get_user_by_email(session: AsyncSession, email_lower: str) -> User | None:
    result = await session.execute(select(User).where(User.email == email_lower))
    return result.scalar_one_or_none()


async def get_user_by_id(session: AsyncSession, user_id: uuid.UUID) -> User | None:
    result = await session.execute(select(User).where(User.id == user_id))
    return result.scalar_one_or_none()


async def get_user_by_id_in_org(
    session: AsyncSession, user_id: uuid.UUID, org_id: uuid.UUID
) -> User | None:
    result = await session.execute(select(User).where(User.id == user_id, User.org_id == org_id))
    return result.scalar_one_or_none()


async def get_organisation_by_id(session: AsyncSession, org_id: uuid.UUID) -> Organisation | None:
    result = await session.execute(select(Organisation).where(Organisation.id == org_id))
    return result.scalar_one_or_none()


async def insert_organisation(session: AsyncSession, org: Organisation) -> Organisation:
    session.add(org)
    await session.flush()
    return org


async def insert_user(session: AsyncSession, user: User) -> User:
    session.add(user)
    await session.flush()
    return user


async def insert_refresh_token(session: AsyncSession, token: RefreshToken) -> RefreshToken:
    session.add(token)
    await session.flush()
    return token


async def get_refresh_token_by_hash(session: AsyncSession, token_hash: str) -> RefreshToken | None:
    result = await session.execute(
        select(RefreshToken).where(RefreshToken.token_hash == token_hash).with_for_update()
    )
    return result.scalar_one_or_none()


async def revoke_refresh_family(session: AsyncSession, family_id: uuid.UUID, now: datetime) -> None:
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )


async def revoke_all_user_refresh_tokens(
    session: AsyncSession, user_id: uuid.UUID, now: datetime
) -> None:
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )


async def insert_password_reset(session: AsyncSession, reset: PasswordReset) -> PasswordReset:
    session.add(reset)
    await session.flush()
    return reset


async def get_password_reset_by_hash(
    session: AsyncSession, token_hash: str
) -> PasswordReset | None:
    result = await session.execute(
        select(PasswordReset).where(PasswordReset.token_hash == token_hash).with_for_update()
    )
    return result.scalar_one_or_none()
