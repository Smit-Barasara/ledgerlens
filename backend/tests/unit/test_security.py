import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest

from app.core.config import Settings
from app.core.security import (
    create_access_token,
    decode_access_token,
    generate_csrf_token,
    generate_opaque_token,
    hash_password,
    hash_token,
    verify_csrf_token,
    verify_password,
)


def test_password_hash_and_verify() -> None:
    hashed = hash_password("correct horse battery staple")
    assert hashed.startswith("$argon2id$")
    assert verify_password("correct horse battery staple", hashed) is True
    assert verify_password("wrong password", hashed) is False
    assert verify_password("anything", "not-a-valid-hash") is False


def test_token_hash_is_deterministic_sha256() -> None:
    token = generate_opaque_token()
    assert len(token) >= 32
    digest = hash_token(token)
    assert len(digest) == 64
    assert digest == hash_token(token)
    assert digest != token


def test_csrf_double_submit() -> None:
    tok = generate_csrf_token()
    assert verify_csrf_token(tok, tok) is True
    assert verify_csrf_token(tok, "different") is False
    assert verify_csrf_token(None, tok) is False
    assert verify_csrf_token(tok, None) is False


def test_access_token_roundtrip_and_expiry() -> None:
    settings = Settings(app_env="test", jwt_secret="x" * 32, access_token_minutes=15)
    uid = uuid.uuid4()
    oid = uuid.uuid4()
    now = datetime.now(UTC)

    token = create_access_token(
        user_id=uid,
        org_id=oid,
        role="admin",
        settings=settings,
        now=now,
    )
    payload = decode_access_token(token, settings)
    assert payload["sub"] == str(uid)
    assert payload["org_id"] == str(oid)
    assert payload["role"] == "admin"
    assert payload["iss"] == settings.jwt_issuer

    expired = create_access_token(
        user_id=uid,
        org_id=oid,
        role="admin",
        settings=settings,
        now=now - timedelta(minutes=20),
    )
    with pytest.raises(jwt.ExpiredSignatureError):
        decode_access_token(expired, settings)
