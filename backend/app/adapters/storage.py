import hashlib
import hmac
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

from app.core.config import Settings


@dataclass(frozen=True)
class SignedFileUrl:
    url: str
    expires_at: datetime


class StorageAdapter(Protocol):
    def put(self, key: str, data: bytes, content_type: str) -> None: ...
    def get(self, key: str) -> bytes: ...
    def delete(self, key: str) -> None: ...
    def signed_url(
        self, key: str, *, document_id: str, expires_seconds: int = 300
    ) -> SignedFileUrl: ...


def build_local_file_token(
    *, document_id: str, storage_key: str, secret: str, expires_at_ts: int
) -> str:
    payload = f"{document_id}:{storage_key}:{expires_at_ts}".encode()
    sig = hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    return f"{expires_at_ts}.{sig}"


def verify_local_file_token(
    *, token: str, document_id: str, storage_key: str, secret: str, now_ts: int | None = None
) -> bool:
    try:
        exp_str, sig = token.split(".", 1)
        expires_at_ts = int(exp_str)
    except ValueError:
        return False
    current_ts = int(time.time()) if now_ts is None else now_ts
    if expires_at_ts < current_ts:
        return False
    expected = build_local_file_token(
        document_id=document_id,
        storage_key=storage_key,
        secret=secret,
        expires_at_ts=expires_at_ts,
    ).split(".", 1)[1]
    return hmac.compare_digest(sig, expected)


class LocalStorageAdapter:
    """Stores files on disk under storage_path with strict traversal guards."""

    def __init__(self, base_path: str, secret: str) -> None:
        self._base = Path(base_path).resolve()
        self._secret = secret
        self._base.mkdir(parents=True, exist_ok=True)

    def _resolve(self, key: str) -> Path:
        target = (self._base / key).resolve()
        if not target.is_relative_to(self._base):
            raise ValueError("Storage key escapes base directory.")
        return target

    def put(self, key: str, data: bytes, content_type: str) -> None:
        target = self._resolve(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

    def get(self, key: str) -> bytes:
        return self._resolve(key).read_bytes()

    def delete(self, key: str) -> None:
        target = self._resolve(key)
        if target.exists():
            target.unlink()

    def signed_url(
        self, key: str, *, document_id: str, expires_seconds: int = 300
    ) -> SignedFileUrl:
        expires_at = datetime.now(UTC) + timedelta(seconds=expires_seconds)
        token = build_local_file_token(
            document_id=document_id,
            storage_key=key,
            secret=self._secret,
            expires_at_ts=int(expires_at.timestamp()),
        )
        return SignedFileUrl(
            url=f"/api/v1/documents/{document_id}/file/content?token={token}",
            expires_at=expires_at,
        )


class S3StorageAdapter:
    """Private encrypted S3 bucket with short-lived presigned URLs."""

    def __init__(self, bucket: str, region: str) -> None:
        import boto3

        self._bucket = bucket
        self._client: Any = boto3.client("s3", region_name=region)

    def put(self, key: str, data: bytes, content_type: str) -> None:
        self._client.put_object(
            Bucket=self._bucket,
            Key=key,
            Body=data,
            ContentType=content_type,
            ServerSideEncryption="AES256",
        )

    def get(self, key: str) -> bytes:
        resp = self._client.get_object(Bucket=self._bucket, Key=key)
        return bytes(resp["Body"].read())

    def delete(self, key: str) -> None:
        self._client.delete_object(Bucket=self._bucket, Key=key)

    def signed_url(
        self, key: str, *, document_id: str, expires_seconds: int = 300
    ) -> SignedFileUrl:
        expires_at = datetime.now(UTC) + timedelta(seconds=expires_seconds)
        url: str = self._client.generate_presigned_url(
            "get_object",
            Params={"Bucket": self._bucket, "Key": key},
            ExpiresIn=expires_seconds,
        )
        return SignedFileUrl(url=url, expires_at=expires_at)


class FakeStorageAdapter:
    """In-memory storage adapter for tests."""

    def __init__(self, secret: str = "fake-secret") -> None:
        self.files: dict[str, tuple[bytes, str]] = {}
        self.fail_put: Exception | None = None
        self._secret = secret

    def put(self, key: str, data: bytes, content_type: str) -> None:
        if self.fail_put is not None:
            raise self.fail_put
        self.files[key] = (data, content_type)

    def get(self, key: str) -> bytes:
        return self.files[key][0]

    def delete(self, key: str) -> None:
        self.files.pop(key, None)

    def signed_url(
        self, key: str, *, document_id: str, expires_seconds: int = 300
    ) -> SignedFileUrl:
        expires_at = datetime.now(UTC) + timedelta(seconds=expires_seconds)
        token = build_local_file_token(
            document_id=document_id,
            storage_key=key,
            secret=self._secret,
            expires_at_ts=int(expires_at.timestamp()),
        )
        return SignedFileUrl(
            url=f"/api/v1/documents/{document_id}/file/content?token={token}",
            expires_at=expires_at,
        )


def build_storage_adapter(settings: Settings) -> StorageAdapter:
    if settings.storage_backend == "local":
        return LocalStorageAdapter(settings.storage_path, settings.jwt_secret)
    return S3StorageAdapter(settings.s3_bucket, settings.aws_region)
