"""Sweeper & retention tasks. Only this module (and global budget) may use ll_system."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, or_, select, update
from sqlalchemy.orm import Session

from app.adapters.queue import QueueAdapter
from app.adapters.storage import StorageAdapter
from app.core.logging import get_logger
from app.documents.state import DocumentStatus
from app.models import Document

logger = get_logger(__name__)

RETENTION_DAYS = 180


def sweep_stuck_documents(
    session: Session,
    *,
    queue: QueueAdapter,
    now: datetime | None = None,
) -> int:
    """Re-enqueue stuck UPLOADED, unblocked QUEUED, expired leases, and rolled-over BUDGET rows."""
    current = now or datetime.now(UTC)
    utc_day_start = datetime(current.year, current.month, current.day, tzinfo=UTC)

    # Clear BUDGET blocks from previous UTC day and enqueue immediately.
    unblocked = session.execute(
        update(Document)
        .where(
            Document.deleted_at.is_(None),
            Document.status == DocumentStatus.QUEUED.value,
            Document.blocked_reason == "BUDGET",
            Document.updated_at < utc_day_start,
        )
        .values(blocked_reason=None, updated_at=current)
        .returning(Document.id, Document.org_id)
    ).all()
    session.commit()

    enqueued_count = 0
    seen: set[tuple[object, object]] = set()
    for doc_id, org_id in unblocked:
        queue.enqueue_document(document_id=doc_id, org_id=org_id)
        seen.add((doc_id, org_id))
        enqueued_count += 1

    stuck_rows = session.execute(
        select(Document.id, Document.org_id).where(
            Document.deleted_at.is_(None),
            or_(
                and_(
                    Document.status == DocumentStatus.UPLOADED.value,
                    Document.created_at < current - timedelta(minutes=1),
                ),
                and_(
                    Document.status == DocumentStatus.QUEUED.value,
                    Document.blocked_reason.is_(None),
                    Document.updated_at < current - timedelta(minutes=10),
                ),
                and_(
                    Document.status == DocumentStatus.PROCESSING.value,
                    Document.lease_expires_at < current,
                ),
            ),
        )
    ).all()

    for doc_id, org_id in stuck_rows:
        if (doc_id, org_id) in seen:
            continue
        queue.enqueue_document(document_id=doc_id, org_id=org_id)
        enqueued_count += 1

    if enqueued_count:
        logger.info("sweeper.enqueued", count=enqueued_count)
    return enqueued_count


def purge_expired_files(
    session: Session,
    *,
    storage: StorageAdapter,
    now: datetime | None = None,
) -> int:
    """Purge raw files older than 180 days per docs/PRD.md section 13."""
    cutoff = (now or datetime.now(UTC)) - timedelta(days=RETENTION_DAYS)
    rows = session.execute(
        select(Document.id, Document.storage_key).where(
            Document.created_at < cutoff,
            Document.deleted_at.is_(None),
            Document.status.in_([DocumentStatus.APPROVED.value, DocumentStatus.REJECTED.value]),
        )
    ).all()
    purged = 0
    for doc_id, key in rows:
        try:
            storage.delete(key)
            purged += 1
        except Exception:
            logger.warning("retention.purge_failed", document_id=str(doc_id))
    return purged
