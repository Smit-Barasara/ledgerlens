"""Local development seed script. Never run in production."""

import asyncio
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit_event
from app.auth import repository as auth_repo
from app.core.config import get_settings
from app.core.db import get_async_app_sessionmaker, set_tenant_context
from app.core.logging import get_logger
from app.core.security import hash_password
from app.models import Organisation, User

logger = get_logger(__name__)

DEMO_USERS = [
    ("Admin User", "admin@demo.example.com", "admin", "LedgerLensDemoAdmin!1"),
    ("Reviewer User", "reviewer@demo.example.com", "reviewer", "LedgerLensDemoReview!1"),
    ("Viewer User", "viewer@demo.example.com", "viewer", "LedgerLensDemoView!1"),
]
LEGACY_DEMO_EMAILS = (
    "admin@demo.local",
    "reviewer@demo.local",
    "viewer@demo.local",
)


async def _migrate_legacy_demo_users(session: AsyncSession) -> bool:
    legacy_admin = await auth_repo.get_user_by_email(session, LEGACY_DEMO_EMAILS[0])
    if legacy_admin is None:
        return False

    updates = []
    for (_, email, _, _), legacy_email in zip(DEMO_USERS, LEGACY_DEMO_EMAILS, strict=True):
        user = await auth_repo.get_user_by_email(session, legacy_email)
        if user is None:
            continue
        if await auth_repo.get_user_by_email(session, email) is not None:
            raise RuntimeError(f"Cannot migrate demo account: {email} is already in use.")
        updates.append((user, email))

    for user, email in updates:
        user.email = email
    await session.commit()
    logger.info("seed.migrated_legacy_demo_users", count=len(updates))
    return True


async def seed() -> None:
    settings = get_settings()
    if settings.app_env == "production":
        raise RuntimeError("Refusing to run demo seed in production.")

    factory = get_async_app_sessionmaker()
    async with factory() as session:
        existing_admin = await auth_repo.get_user_by_email(session, DEMO_USERS[0][1])
        if existing_admin is not None:
            logger.info("seed.skipped_already_exists")
            return

        if await _migrate_legacy_demo_users(session):
            return

        org_id = uuid.uuid4()
        await set_tenant_context(session, org_id)
        org = Organisation(
            id=org_id,
            name="Acme Textiles Pvt Ltd",
            gstin="27AAPFU0939F1ZV",
        )
        await auth_repo.insert_organisation(session, org)

        first_admin_id: uuid.UUID | None = None
        for name, email, role, password in DEMO_USERS:
            user = User(
                id=uuid.uuid4(),
                org_id=org_id,
                name=name,
                email=email,
                password_hash=hash_password(password),
                role=role,
                active=True,
            )
            await auth_repo.insert_user(session, user)
            if first_admin_id is None:
                first_admin_id = user.id

        await record_audit_event(
            session,
            org_id=org_id,
            actor_id=first_admin_id,
            entity_type="organisation",
            entity_id=org_id,
            action="organisation.seeded",
        )
        await session.commit()
        logger.info("seed.complete", org_id=str(org_id))


if __name__ == "__main__":
    asyncio.run(seed())
