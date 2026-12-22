import uuid
from datetime import UTC, date, datetime

from sqlalchemy import and_, asc, desc, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Document, Invoice, LineItem, ValidationResult


async def count_documents_uploaded_today(
    session: AsyncSession, org_id: uuid.UUID, utc_day_start: datetime
) -> int:
    result = await session.execute(
        select(func.count(Document.id)).where(
            Document.org_id == org_id,
            Document.created_at >= utc_day_start,
        )
    )
    return int(result.scalar_one())


async def find_active_by_sha256(
    session: AsyncSession, org_id: uuid.UUID, sha256: str
) -> Document | None:
    result = await session.execute(
        select(Document).where(
            Document.org_id == org_id,
            Document.sha256 == sha256,
            Document.deleted_at.is_(None),
        )
    )
    return result.scalar_one_or_none()


async def insert_document(session: AsyncSession, doc: Document) -> Document:
    session.add(doc)
    await session.flush()
    return doc


async def mark_queued_if_uploaded(
    session: AsyncSession, org_id: uuid.UUID, document_id: uuid.UUID
) -> bool:
    result = await session.execute(
        update(Document)
        .where(
            Document.id == document_id,
            Document.org_id == org_id,
            Document.status == "UPLOADED",
            Document.deleted_at.is_(None),
        )
        .values(status="QUEUED", updated_at=datetime.now(UTC))
    )
    return (result.rowcount or 0) == 1  # type: ignore[attr-defined]


async def get_document_in_org(
    session: AsyncSession,
    org_id: uuid.UUID,
    document_id: uuid.UUID,
    *,
    for_update: bool = False,
) -> Document | None:
    stmt = select(Document).where(
        Document.id == document_id,
        Document.org_id == org_id,
        Document.deleted_at.is_(None),
    )
    if for_update:
        stmt = stmt.with_for_update()
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def get_invoice_for_document(
    session: AsyncSession, org_id: uuid.UUID, document_id: uuid.UUID
) -> Invoice | None:
    result = await session.execute(
        select(Invoice).where(Invoice.org_id == org_id, Invoice.document_id == document_id)
    )
    return result.scalar_one_or_none()


async def get_line_items_for_invoice(
    session: AsyncSession, org_id: uuid.UUID, invoice_id: uuid.UUID
) -> list[LineItem]:
    result = await session.execute(
        select(LineItem)
        .where(LineItem.org_id == org_id, LineItem.invoice_id == invoice_id)
        .order_by(asc(LineItem.position))
    )
    return list(result.scalars().all())


async def get_validation_results_for_document(
    session: AsyncSession, org_id: uuid.UUID, document_id: uuid.UUID
) -> list[ValidationResult]:
    result = await session.execute(
        select(ValidationResult)
        .where(ValidationResult.org_id == org_id, ValidationResult.document_id == document_id)
        .order_by(asc(ValidationResult.rule_id), asc(ValidationResult.field_path))
    )
    return list(result.scalars().all())


async def list_documents_in_org(
    session: AsyncSession,
    org_id: uuid.UUID,
    *,
    status: str | None = None,
    q: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    limit: int = 25,
    cursor_created_at: datetime | None = None,
    cursor_id: uuid.UUID | None = None,
) -> list[tuple[Document, Invoice | None]]:
    stmt = (
        select(Document, Invoice)
        .outerjoin(
            Invoice,
            and_(Invoice.document_id == Document.id, Invoice.org_id == Document.org_id),
        )
        .where(Document.org_id == org_id, Document.deleted_at.is_(None))
    )
    if status:
        stmt = stmt.where(Document.status == status)
    if q:
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Document.original_name.ilike(pattern),
                Invoice.supplier_name.ilike(pattern),
                Invoice.supplier_gstin.ilike(pattern),
                Invoice.invoice_number.ilike(pattern),
            )
        )
    if date_from is not None:
        stmt = stmt.where(func.date(Document.created_at) >= date_from)
    if date_to is not None:
        stmt = stmt.where(func.date(Document.created_at) <= date_to)
    if cursor_created_at is not None and cursor_id is not None:
        stmt = stmt.where(
            or_(
                Document.created_at < cursor_created_at,
                and_(Document.created_at == cursor_created_at, Document.id < cursor_id),
            )
        )

    stmt = stmt.order_by(desc(Document.created_at), desc(Document.id)).limit(limit + 1)
    result = await session.execute(stmt)
    return [(row[0], row[1]) for row in result.all()]
