import base64
import uuid
from datetime import UTC, date, datetime

from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.queue import QueueAdapter
from app.adapters.storage import SignedFileUrl, StorageAdapter, verify_local_file_token
from app.audit.service import record_audit_event
from app.core.config import Settings
from app.core.db import set_tenant_context
from app.core.errors import AppError, ErrorCode
from app.core.logging import document_id_log_var, get_logger, request_id_var
from app.documents import repository
from app.documents.files import validate_upload
from app.documents.schemas import (
    DocumentDetailResponse,
    DocumentListItem,
    InvoiceDetailResponse,
    IssueResponse,
    LineItemResponse,
)
from app.documents.state import DocumentStatus, assert_transition, can_delete
from app.events.publisher import publish_document_status
from app.models import Document, Invoice, User, ValidationResult

logger = get_logger(__name__)


def _encode_cursor(created_at: datetime, doc_id: uuid.UUID) -> str:
    raw = f"{created_at.isoformat()}|{doc_id}"
    return base64.urlsafe_b64encode(raw.encode("utf-8")).decode("ascii")


def _decode_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        raw = base64.urlsafe_b64decode(cursor.encode("ascii")).decode("utf-8")
        ts_str, id_str = raw.split("|", 1)
        return datetime.fromisoformat(ts_str), uuid.UUID(id_str)
    except Exception as exc:
        raise AppError(ErrorCode.VALIDATION_FAILED, "Invalid cursor value.") from exc


async def upload_document(
    session: AsyncSession,
    *,
    actor: User,
    filename: str | None,
    data: bytes,
    settings: Settings,
    storage: StorageAdapter,
    queue: QueueAdapter,
) -> tuple[Document, bool]:
    await set_tenant_context(session, actor.org_id)

    now = datetime.now(UTC)
    utc_day_start = datetime(now.year, now.month, now.day, tzinfo=UTC)
    today_count = await repository.count_documents_uploaded_today(
        session, actor.org_id, utc_day_start
    )
    if today_count >= settings.daily_document_limit:
        raise AppError(
            ErrorCode.DAILY_LIMIT_REACHED,
            f"Daily upload limit ({settings.daily_document_limit}) reached.",
        )

    validated = validate_upload(
        data=data,
        filename=filename,
        max_file_mb=settings.max_file_mb,
        max_pages=settings.max_pages,
    )

    existing = await repository.find_active_by_sha256(session, actor.org_id, validated.sha256)
    if existing is not None:
        return existing, True

    document_id = uuid.uuid4()
    storage_key = f"orgs/{actor.org_id}/{document_id}/original"
    # Save to storage before creating DB row so storage failures leave no orphan row.
    storage.put(storage_key, data, validated.mime_type)

    doc = Document(
        id=document_id,
        org_id=actor.org_id,
        original_name=validated.safe_name,
        mime_type=validated.mime_type,
        size_bytes=validated.size_bytes,
        page_count=validated.page_count,
        sha256=validated.sha256,
        storage_key=storage_key,
        status=DocumentStatus.UPLOADED.value,
        version=1,
        attempts=0,
        uploaded_by=actor.id,
    )
    try:
        await repository.insert_document(session, doc)
        await record_audit_event(
            session,
            org_id=actor.org_id,
            actor_id=actor.id,
            entity_type="document",
            entity_id=doc.id,
            action="document.uploaded",
            changes={"original_name": doc.original_name, "size_bytes": doc.size_bytes},
        )
        await session.commit()
    except IntegrityError:
        await session.rollback()
        # Race on unique (org_id, sha256): clean up extra file and return winner.
        try:
            storage.delete(storage_key)
        except Exception:
            logger.warning("storage.cleanup_failed", storage_key=storage_key)
        winner = await repository.find_active_by_sha256(session, actor.org_id, validated.sha256)
        if winner is None:
            raise
        return winner, True

    document_id_log_var.set(str(doc.id))
    # Enqueue after commit; if enqueue fails, row stays UPLOADED for the sweeper.
    try:
        queue.enqueue_document(
            document_id=doc.id,
            org_id=actor.org_id,
            request_id=request_id_var.get(),
        )
        updated = await repository.mark_queued_if_uploaded(session, actor.org_id, doc.id)
        await session.commit()
        if updated:
            doc.status = DocumentStatus.QUEUED.value
            publish_document_status(
                redis_url=settings.redis_url,
                org_id=actor.org_id,
                document_id=doc.id,
                status=doc.status,
            )
    except Exception:
        await session.rollback()
        logger.warning("queue.enqueue_failed_leaving_uploaded", document_id=str(doc.id))

    return doc, False


async def list_documents(
    session: AsyncSession,
    *,
    actor: User,
    status: str | None = None,
    q: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    limit: int = 25,
    cursor: str | None = None,
) -> tuple[list[DocumentListItem], str | None]:
    await set_tenant_context(session, actor.org_id)
    cursor_ts: datetime | None = None
    cursor_id: uuid.UUID | None = None
    if cursor:
        cursor_ts, cursor_id = _decode_cursor(cursor)

    safe_limit = max(1, min(limit, 100))
    rows = await repository.list_documents_in_org(
        session,
        actor.org_id,
        status=status,
        q=q,
        date_from=date_from,
        date_to=date_to,
        limit=safe_limit,
        cursor_created_at=cursor_ts,
        cursor_id=cursor_id,
    )
    has_more = len(rows) > safe_limit
    page = rows[:safe_limit]
    items: list[DocumentListItem] = []
    for doc, inv in page:
        items.append(
            DocumentListItem(
                id=doc.id,
                original_name=doc.original_name,
                mime_type=doc.mime_type,
                size_bytes=doc.size_bytes,
                page_count=doc.page_count,
                status=doc.status,
                version=doc.version,
                blocked_reason=doc.blocked_reason,
                failure_code=doc.failure_code,
                supplier_name=inv.supplier_name if inv else None,
                supplier_gstin=inv.supplier_gstin if inv else None,
                invoice_number=inv.invoice_number if inv else None,
                invoice_date=inv.invoice_date if inv else None,
                grand_total=f"{inv.grand_total:.2f}"
                if inv and inv.grand_total is not None
                else None,
                created_at=doc.created_at,
                updated_at=doc.updated_at,
            )
        )
    next_cursor = (
        _encode_cursor(page[-1][0].created_at, page[-1][0].id) if has_more and page else None
    )
    return items, next_cursor


async def get_document_detail(
    session: AsyncSession,
    *,
    org_id: uuid.UUID,
    document_id: uuid.UUID,
) -> DocumentDetailResponse:
    await set_tenant_context(session, org_id)
    doc = await repository.get_document_in_org(session, org_id, document_id)
    if doc is None:
        raise AppError(ErrorCode.NOT_FOUND, "Document not found.")

    inv = await repository.get_invoice_for_document(session, org_id, document_id)
    lines = (
        await repository.get_line_items_for_invoice(session, org_id, inv.id)
        if inv is not None
        else []
    )
    issues = await repository.get_validation_results_for_document(session, org_id, document_id)

    return DocumentDetailResponse(
        id=doc.id,
        status=doc.status,
        version=doc.version,
        attempts=doc.attempts,
        original_name=doc.original_name,
        mime_type=doc.mime_type,
        size_bytes=doc.size_bytes,
        page_count=doc.page_count,
        blocked_reason=doc.blocked_reason,
        failure_code=doc.failure_code,
        created_at=doc.created_at,
        updated_at=doc.updated_at,
        invoice=InvoiceDetailResponse.model_validate(inv) if inv is not None else None,
        line_items=[LineItemResponse.model_validate(li) for li in lines],
        field_meta=inv.field_meta if inv is not None else {},
        original_data=inv.original_data if inv is not None else None,
        issues=[IssueResponse.model_validate(i) for i in issues],
    )


async def get_file_url(
    session: AsyncSession,
    *,
    actor: User,
    document_id: uuid.UUID,
    storage: StorageAdapter,
) -> SignedFileUrl:
    await set_tenant_context(session, actor.org_id)
    doc = await repository.get_document_in_org(session, actor.org_id, document_id)
    if doc is None:
        raise AppError(ErrorCode.NOT_FOUND, "Document not found.")
    return storage.signed_url(doc.storage_key, document_id=str(doc.id), expires_seconds=300)


async def read_local_file_content(
    session: AsyncSession,
    *,
    actor: User,
    document_id: uuid.UUID,
    token: str,
    settings: Settings,
    storage: StorageAdapter,
) -> tuple[bytes, str, str]:
    await set_tenant_context(session, actor.org_id)
    doc = await repository.get_document_in_org(session, actor.org_id, document_id)
    if doc is None:
        raise AppError(ErrorCode.NOT_FOUND, "Document not found.")
    if not verify_local_file_token(
        token=token,
        document_id=str(doc.id),
        storage_key=doc.storage_key,
        secret=settings.jwt_secret,
    ):
        raise AppError(ErrorCode.FORBIDDEN, "File URL is invalid or expired.")
    return storage.get(doc.storage_key), doc.mime_type, doc.original_name


async def retry_document(
    session: AsyncSession,
    *,
    actor: User,
    document_id: uuid.UUID,
    settings: Settings,
    queue: QueueAdapter,
) -> Document:
    await set_tenant_context(session, actor.org_id)
    doc = await repository.get_document_in_org(session, actor.org_id, document_id, for_update=True)
    if doc is None:
        raise AppError(ErrorCode.NOT_FOUND, "Document not found.")

    assert_transition(doc.status, DocumentStatus.QUEUED.value)
    doc.status = DocumentStatus.QUEUED.value
    doc.attempts = 0
    doc.failure_code = None
    doc.blocked_reason = None
    doc.lease_token = None
    doc.lease_expires_at = None
    doc.updated_at = datetime.now(UTC)

    await record_audit_event(
        session,
        org_id=actor.org_id,
        actor_id=actor.id,
        entity_type="document",
        entity_id=doc.id,
        action="document.retried",
    )
    await session.commit()

    try:
        queue.enqueue_document(
            document_id=doc.id, org_id=actor.org_id, request_id=request_id_var.get()
        )
    except Exception:
        logger.warning("queue.retry_enqueue_failed", document_id=str(doc.id))

    publish_document_status(
        redis_url=settings.redis_url,
        org_id=actor.org_id,
        document_id=doc.id,
        status=doc.status,
    )
    return doc


async def delete_document(
    session: AsyncSession,
    *,
    actor: User,
    document_id: uuid.UUID,
    storage: StorageAdapter,
) -> None:
    await set_tenant_context(session, actor.org_id)
    doc = await repository.get_document_in_org(session, actor.org_id, document_id, for_update=True)
    if doc is None:
        raise AppError(ErrorCode.NOT_FOUND, "Document not found.")
    if not can_delete(doc.status):
        raise AppError(ErrorCode.INVALID_STATE, "Cannot delete a document while it is processing.")

    now = datetime.now(UTC)
    storage_key = doc.storage_key
    doc.deleted_at = now
    doc.updated_at = now

    # Remove extracted data and validation results while keeping the soft-deleted doc row.
    await session.execute(
        delete(ValidationResult).where(
            ValidationResult.org_id == actor.org_id, ValidationResult.document_id == doc.id
        )
    )
    await session.execute(
        delete(Invoice).where(Invoice.org_id == actor.org_id, Invoice.document_id == doc.id)
    )
    await record_audit_event(
        session,
        org_id=actor.org_id,
        actor_id=actor.id,
        entity_type="document",
        entity_id=doc.id,
        action="document.deleted",
    )
    await session.commit()

    try:
        storage.delete(storage_key)
    except Exception:
        logger.warning("storage.delete_failed", document_id=str(doc.id))
