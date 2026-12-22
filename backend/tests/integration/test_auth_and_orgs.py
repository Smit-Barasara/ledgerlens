import httpx

from app.adapters.email import FakeEmailAdapter

VALID_GSTIN = "27AAPFU0939F1ZV"
STRONG_PW = "SecurePassphrase123!"


async def _register(
    client: httpx.AsyncClient,
    *,
    org_name: str,
    email: str,
    gstin: str = VALID_GSTIN,
    password: str = STRONG_PW,
) -> httpx.Response:
    return await client.post(
        "/api/v1/auth/register",
        json={
            "organisation_name": org_name,
            "gstin": gstin,
            "name": "Owner User",
            "email": email,
            "password": password,
        },
    )


async def _login(
    client: httpx.AsyncClient, email: str, password: str = STRONG_PW
) -> tuple[httpx.Response, str]:
    resp = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    csrf = resp.cookies.get("ll_csrf", "")
    return resp, csrf


async def test_register_login_me_and_refresh_reuse_revokes_family(
    client: httpx.AsyncClient,
) -> None:
    bad = await _register(
        client, org_name="Bad", email="bad@a.example.com", gstin="27AAPFU0939F1ZW"
    )
    assert bad.status_code == 422
    assert bad.json()["code"] == "VALIDATION_FAILED"

    reg = await _register(client, org_name="Org Alpha", email="admin@alpha.example.com")
    assert reg.status_code == 201, reg.text
    assert reg.json()["role"] == "admin"

    dup = await _register(client, org_name="Org Alpha 2", email="ADMIN@alpha.example.com")
    assert dup.status_code == 409
    assert dup.json()["code"] == "EMAIL_TAKEN"

    login_resp, csrf = await _login(client, "admin@alpha.example.com")
    assert login_resp.status_code == 200
    assert csrf

    me = await client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.json()["organisation"]["name"] == "Org Alpha"

    old_refresh = login_resp.cookies.get("ll_refresh")
    assert old_refresh

    # Missing CSRF rejected.
    no_csrf = await client.post("/api/v1/auth/refresh")
    assert no_csrf.status_code == 403
    assert no_csrf.json()["code"] == "CSRF_FAILED"

    # Valid refresh rotates token.
    rotated = await client.post("/api/v1/auth/refresh", headers={"X-CSRF-Token": csrf})
    assert rotated.status_code == 200
    new_csrf = rotated.cookies.get("ll_csrf", "")

    # Reusing the old refresh token revokes the entire family.
    client.cookies.set("ll_refresh", old_refresh, path="/api/v1/auth")
    reused = await client.post("/api/v1/auth/refresh", headers={"X-CSRF-Token": new_csrf})
    assert reused.status_code == 401

    new_refresh = rotated.cookies.get("ll_refresh")
    assert new_refresh
    client.cookies.set("ll_refresh", new_refresh, path="/api/v1/auth")
    after_revoke = await client.post("/api/v1/auth/refresh", headers={"X-CSRF-Token": new_csrf})
    assert after_revoke.status_code == 401


async def test_lockout_after_five_failed_logins(client: httpx.AsyncClient) -> None:
    await _register(client, org_name="Lock Org", email="lock@org.example.com")
    for _ in range(5):
        resp, _ = await _login(client, "lock@org.example.com", password="WrongPassword123!")
        assert resp.status_code == 401
        assert resp.json()["code"] == "INVALID_CREDENTIALS"

    # Even the correct password fails while locked.
    locked, _ = await _login(client, "lock@org.example.com", password=STRONG_PW)
    assert locked.status_code == 401
    assert locked.json()["code"] == "INVALID_CREDENTIALS"


async def test_invite_roles_last_admin_and_cross_tenant_isolation(
    client: httpx.AsyncClient,
    fake_email: FakeEmailAdapter,
) -> None:
    await _register(client, org_name="Org One", email="admin1@one.example.com")
    await _register(client, org_name="Org Two", email="admin2@two.example.com")

    # Log in as Org Two admin to grab their ID.
    login_two, _ = await _login(client, "admin2@two.example.com")
    org_two_admin_id = login_two.json()["id"]

    # Log in as Org One admin.
    login_one, csrf = await _login(client, "admin1@one.example.com")
    org_one_admin_id = login_one.json()["id"]

    # Cross-tenant PATCH returns 404 NOT_FOUND.
    cross = await client.patch(
        f"/api/v1/users/{org_two_admin_id}",
        headers={"X-CSRF-Token": csrf},
        json={"role": "viewer"},
    )
    assert cross.status_code == 404
    assert cross.json()["code"] == "NOT_FOUND"

    # Last active admin cannot be demoted or deactivated.
    last_demote = await client.patch(
        f"/api/v1/users/{org_one_admin_id}",
        headers={"X-CSRF-Token": csrf},
        json={"role": "reviewer"},
    )
    assert last_demote.status_code == 409
    assert last_demote.json()["code"] == "LAST_ADMIN"

    # Invite a reviewer.
    inv = await client.post(
        "/api/v1/users/invites",
        headers={"X-CSRF-Token": csrf},
        json={"email": "rev@one.example.com", "role": "reviewer"},
    )
    assert inv.status_code == 201
    assert len(fake_email.sent) == 1
    invite_token = fake_email.sent[0].action_url.rsplit("/", 1)[1]

    # Accept invite.
    accept = await client.post(
        "/api/v1/invites/accept",
        json={"token": invite_token, "name": "Rev User", "password": STRONG_PW},
    )
    assert accept.status_code == 201
    assert accept.json()["role"] == "reviewer"

    # Token is single-use.
    reuse = await client.post(
        "/api/v1/invites/accept",
        json={"token": invite_token, "name": "Again", "password": STRONG_PW},
    )
    assert reuse.status_code == 422

    # Org One user list only contains Org One users (2, not 3).
    users_resp = await client.get("/api/v1/users")
    assert users_resp.status_code == 200
    assert len(users_resp.json()["items"]) == 2

    # Reviewer cannot access admin routes.
    _, rev_csrf = await _login(client, "rev@one.example.com")
    forbidden = await client.get("/api/v1/users")
    assert forbidden.status_code == 403
    assert forbidden.json()["code"] == "FORBIDDEN"
    forbidden_org = await client.patch(
        "/api/v1/organisation",
        headers={"X-CSRF-Token": rev_csrf},
        json={"name": "Nope"},
    )
    assert forbidden_org.status_code == 403


async def test_password_reset_flow(
    client: httpx.AsyncClient,
    fake_email: FakeEmailAdapter,
) -> None:
    await _register(client, org_name="Reset Org", email="user@reset.example.com")

    # Unknown email still returns 202 and sends nothing.
    unknown = await client.post(
        "/api/v1/auth/password-reset", json={"email": "missing@reset.example.com"}
    )
    assert unknown.status_code == 202
    assert len(fake_email.sent) == 0

    known = await client.post(
        "/api/v1/auth/password-reset", json={"email": "user@reset.example.com"}
    )
    assert known.status_code == 202
    assert len(fake_email.sent) == 1
    token = fake_email.sent[0].action_url.rsplit("/", 1)[1]

    confirm = await client.post(
        "/api/v1/auth/password-reset/confirm",
        json={"token": token, "password": "BrandNewStrongPassword!1"},
    )
    assert confirm.status_code == 204

    old_login, _ = await _login(client, "user@reset.example.com", password=STRONG_PW)
    assert old_login.status_code == 401
    new_login, _ = await _login(
        client, "user@reset.example.com", password="BrandNewStrongPassword!1"
    )
    assert new_login.status_code == 200
