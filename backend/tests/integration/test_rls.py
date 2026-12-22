import uuid

import pytest
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import sessionmaker

from app.core.db import _ensure_rls_listener, set_sync_tenant_context


def test_rls_blocks_without_context_and_isolates_orgs(
    pg_urls: dict[str, str],
    sync_system_engine: Engine,
    clean_db: None,
) -> None:
    _ensure_rls_listener()
    app_engine = create_engine(pg_urls["app"], pool_pre_ping=True)
    app_session_cls = sessionmaker(
        bind=app_engine, expire_on_commit=False, info={"is_app_role": True}
    )

    org_a = uuid.uuid4()
    org_b = uuid.uuid4()
    user_a = uuid.uuid4()
    user_b = uuid.uuid4()
    doc_a = uuid.uuid4()
    doc_b = uuid.uuid4()

    with sync_system_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO organisations (id, name, gstin) VALUES "
                "(:oa, 'Org A', '27AAPFU0939F1ZV'), (:ob, 'Org B', '27AAPFU0939F1ZV')"
            ),
            {"oa": org_a, "ob": org_b},
        )
        conn.execute(
            text(
                "INSERT INTO users (id, org_id, name, email, password_hash, role) VALUES "
                "(:ua, :oa, 'A', 'a@a.example.com', 'hash', 'admin'), "
                "(:ub, :ob, 'B', 'b@b.example.com', 'hash', 'admin')"
            ),
            {"ua": user_a, "oa": org_a, "ub": user_b, "ob": org_b},
        )
        conn.execute(
            text(
                "INSERT INTO documents "
                "(id, org_id, original_name, mime_type, size_bytes, page_count, sha256, "
                "storage_key, status, uploaded_by) VALUES "
                "(:da, :oa, 'a.pdf', 'application/pdf', 10, 1, 'a', 'k/a', 'UPLOADED', :ua), "
                "(:db, :ob, 'b.pdf', 'application/pdf', 10, 1, 'b', 'k/b', 'UPLOADED', :ub)"
            ),
            {"da": doc_a, "oa": org_a, "ua": user_a, "db": doc_b, "ob": org_b, "ub": user_b},
        )

    # Without tenant context, ll_app sees zero rows.
    with app_session_cls() as session:
        assert session.execute(text("SELECT id FROM organisations")).all() == []
        assert session.execute(text("SELECT id FROM documents")).all() == []

    # With org_a context, ll_app only sees org_a and keeps context across commit().
    with app_session_cls() as session:
        set_sync_tenant_context(session, org_a)
        assert [r[0] for r in session.execute(text("SELECT id FROM organisations")).all()] == [
            org_a
        ]
        assert [r[0] for r in session.execute(text("SELECT id FROM documents")).all()] == [doc_a]
        session.commit()
        # New transaction in the same session still enforces org_a context via after_begin.
        assert [r[0] for r in session.execute(text("SELECT id FROM documents")).all()] == [doc_a]

        # Attempt to insert into org_b fails RLS WITH CHECK.
        with pytest.raises(ProgrammingError):
            session.execute(
                text(
                    "INSERT INTO audit_events (id, org_id, entity_type, entity_id, action) "
                    "VALUES (:id, :ob, 'document', :db, 'hack')"
                ),
                {"id": uuid.uuid4(), "ob": org_b, "db": doc_b},
            )
        session.rollback()

    # ll_system can see both orgs.
    with sync_system_engine.connect() as conn:
        ids = {r[0] for r in conn.execute(text("SELECT id FROM documents")).all()}
        assert ids == {doc_a, doc_b}

    app_engine.dispose()


def test_audit_events_are_immutable_for_ll_app(
    pg_urls: dict[str, str],
    sync_system_engine: Engine,
    clean_db: None,
) -> None:
    _ensure_rls_listener()
    org_id = uuid.uuid4()
    event_id = uuid.uuid4()
    with sync_system_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO organisations (id, name, gstin) VALUES (:id, 'Org', '27AAPFU0939F1ZV')"
            ),
            {"id": org_id},
        )
        conn.execute(
            text(
                "INSERT INTO audit_events (id, org_id, entity_type, entity_id, action) "
                "VALUES (:eid, :oid, 'org', :oid, 'created')"
            ),
            {"eid": event_id, "oid": org_id},
        )

    app_engine = create_engine(pg_urls["app"], pool_pre_ping=True)
    app_session_cls = sessionmaker(
        bind=app_engine, expire_on_commit=False, info={"is_app_role": True}
    )

    with app_session_cls() as session:
        set_sync_tenant_context(session, org_id)
        assert session.execute(text("SELECT id FROM audit_events")).scalar_one() == event_id

        with pytest.raises(ProgrammingError):
            session.execute(
                text("UPDATE audit_events SET action = 'tampered' WHERE id = :eid"),
                {"eid": event_id},
            )
        session.rollback()

        set_sync_tenant_context(session, org_id)
        with pytest.raises(ProgrammingError):
            session.execute(
                text("DELETE FROM audit_events WHERE id = :eid"),
                {"eid": event_id},
            )
        session.rollback()

    app_engine.dispose()
