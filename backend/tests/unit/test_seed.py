from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.auth.schemas import LoginRequest
from app.scripts import seed


@pytest.mark.parametrize("name,email,role,password", seed.DEMO_USERS)
def test_demo_credentials_have_valid_login_emails(
    name: str, email: str, role: str, password: str
) -> None:
    LoginRequest(email=email, password=password)


@pytest.mark.asyncio
async def test_seed_migrates_existing_demo_emails(monkeypatch: pytest.MonkeyPatch) -> None:
    legacy_users = {email: SimpleNamespace(email=email) for email in seed.LEGACY_DEMO_EMAILS}

    async def get_user_by_email(_session: object, email: str) -> object | None:
        return legacy_users.get(email)

    monkeypatch.setattr(seed.auth_repo, "get_user_by_email", get_user_by_email)
    session = AsyncMock()

    migrated = await seed._migrate_legacy_demo_users(session)

    assert migrated
    assert [legacy_users[email].email for email in seed.LEGACY_DEMO_EMAILS] == [
        user[1] for user in seed.DEMO_USERS
    ]
    session.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_seed_refuses_legacy_email_migration_on_collision(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    users = {old_email: SimpleNamespace(email=old_email) for old_email in seed.LEGACY_DEMO_EMAILS}
    users[seed.DEMO_USERS[0][1]] = SimpleNamespace(email=seed.DEMO_USERS[0][1])

    async def get_user_by_email(_session: object, email: str) -> object | None:
        return users.get(email)

    monkeypatch.setattr(seed.auth_repo, "get_user_by_email", get_user_by_email)
    session = AsyncMock()

    with pytest.raises(RuntimeError, match="already in use"):
        await seed._migrate_legacy_demo_users(session)

    assert users[seed.LEGACY_DEMO_EMAILS[0]].email == seed.LEGACY_DEMO_EMAILS[0]
    session.commit.assert_not_awaited()
