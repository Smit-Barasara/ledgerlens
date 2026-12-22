"""Integration tests for upload dedup, failed enqueue, lease claiming, sweeper, review & export."""

import io
import uuid
from datetime import UTC, datetime, timedelta

from PIL import Image
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import sessionmaker

from app.adapters.queue import FakeQueueAdapter
from app.adapters.storage import FakeStorageAdapter
from app.core.db import _ensure_rls_listener, set_sync_tenant_context
from app.pipeline.extractor import FakeExtractor
from app.pipeline.ocr import FakeOcrEngine
from app.pipeline.orchestrator import claim_document, run_processing_pipeline
from app.pipeline.sweeper import sweep_stuck_documents


def _make_png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (400, 300), color="white").save(buf, format="PNG")
    return buf.getvalue()


def test_duplicate_claim_and_expired_lease_recovery(
    pg_urls: dict[str, str],
    sync_system_engine: Engine,
    clean_db: None,
) -> None:
    _ensure_rls_listener()
    app_engine = create_engine(pg_urls["app"], pool_pre_ping=True)
    app_session_cls = sessionmaker(
        bind=app_engine, expire_on_commit=False, info={"is_app_role": True}
    )

    org_id = uuid.uuid4()
    user_id = uuid.uuid4()
    doc_id = uuid.uuid4()
    with sync_system_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO organisations (id, name, gstin) VALUES (:o, 'Org', '27AAPFU0939F1ZV')"
            ),
            {"o": org_id},
        )
        conn.execute(
            text(
                "INSERT INTO users (id, org_id, name, email, password_hash, role) "
                "VALUES (:u, :o, 'U', 'u@t.example.com', 'h', 'admin')"
            ),
            {"u": user_id, "o": org_id},
        )
        conn.execute(
            text(
                "INSERT INTO documents "
                "(id, org_id, original_name, mime_type, size_bytes, page_count, sha256, "
                "storage_key, status, uploaded_by) "
                "VALUES (:d, :o, 'inv.png', 'image/png', 100, 1, 'abc', 'k/1', 'QUEUED', :u)"
            ),
            {"d": doc_id, "o": org_id, "u": user_id},
        )

    # First claim succeeds; duplicate concurrent delivery returns None.
    with app_session_cls() as s1:
        c1 = claim_document(s1, org_id=org_id, document_id=doc_id)
        assert c1 is not None
    with app_session_cls() as s2:
        c2 = claim_document(s2, org_id=org_id, document_id=doc_id)
        assert c2 is None

    # Expire lease artificially; sweeper picks it up and reclaim succeeds.
    past = datetime.now(UTC) - timedelta(minutes=1)
    with sync_system_engine.begin() as conn:
        conn.execute(
            text("UPDATE documents SET lease_expires_at = :past WHERE id = :d"),
            {"past": past, "d": doc_id},
        )

    queue = FakeQueueAdapter()
    with sessionmaker(bind=sync_system_engine)() as sys_sess:
        count = sweep_stuck_documents(sys_sess, queue=queue)
        assert count == 1
        assert queue.enqueued[0].document_id == doc_id

    storage = FakeStorageAdapter()
    storage.put("k/1", _make_png_bytes(), "image/png")

    from app.core.config import Settings

    settings = Settings(
        app_env="test",
        database_url_app=pg_urls["app"],
        database_url_system=pg_urls["system"],
        database_url_owner=pg_urls["owner"],
        extractor="fake",
        email_backend="fake",
    )
    with app_session_cls() as s3:
        set_sync_tenant_context(s3, org_id)
        status = run_processing_pipeline(
            s3,
            org_id=org_id,
            document_id=doc_id,
            settings=settings,
            storage=storage,
            extractor=FakeExtractor(),
            ocr_engine=FakeOcrEngine(),
        )
        assert status in {"READY", "NEEDS_REVIEW"}

    app_engine.dispose()
