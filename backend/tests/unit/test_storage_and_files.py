from pathlib import Path

import pytest

from app.adapters.storage import (
    LocalStorageAdapter,
    build_local_file_token,
    verify_local_file_token,
)
from app.documents.files import detect_mime_from_magic, sanitise_filename


def test_local_storage_roundtrip_and_traversal_guard(tmp_path: Path) -> None:
    storage = LocalStorageAdapter(str(tmp_path), "secret")
    storage.put("orgs/1/doc/original", b"hello", "application/pdf")
    assert storage.get("orgs/1/doc/original") == b"hello"
    with pytest.raises(ValueError, match="escapes"):
        storage.put("../../escape.txt", b"bad", "text/plain")
    storage.delete("orgs/1/doc/original")
    storage.delete("orgs/1/doc/original")  # idempotent


def test_local_file_token_verification_and_expiry() -> None:
    tok = build_local_file_token(
        document_id="doc-1", storage_key="orgs/1/doc-1/original", secret="s", expires_at_ts=2000
    )
    assert (
        verify_local_file_token(
            token=tok,
            document_id="doc-1",
            storage_key="orgs/1/doc-1/original",
            secret="s",
            now_ts=1500,
        )
        is True
    )
    assert (
        verify_local_file_token(
            token=tok,
            document_id="doc-1",
            storage_key="orgs/1/doc-1/original",
            secret="s",
            now_ts=2500,
        )
        is False
    )
    assert (
        verify_local_file_token(
            token=tok,
            document_id="doc-2",
            storage_key="orgs/1/doc-1/original",
            secret="s",
            now_ts=1500,
        )
        is False
    )


def test_magic_byte_detection_and_filename_sanitise() -> None:
    assert detect_mime_from_magic(b"%PDF-1.7\n...") == "application/pdf"
    assert detect_mime_from_magic(b"\xff\xd8\xff\xe0...") == "image/jpeg"
    assert detect_mime_from_magic(b"\x89PNG\r\n\x1a\n...") == "image/png"
    assert detect_mime_from_magic(b"MZexecutable") is None
    assert sanitise_filename(r"C:\fakepath\bill.pdf") == "bill.pdf"
    assert sanitise_filename("../../etc/passwd") == "passwd"
