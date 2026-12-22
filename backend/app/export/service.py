from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit_event
from app.core.db import set_tenant_context
from app.core.errors import AppError, ErrorCode
from app.documents.state import DocumentStatus
from app.export.writers import write_csv_bytes, write_xlsx_bytes
from app.models import Document, Export, Invoice, User
from app.validation.gstin import normalise_gstin

MAX_EXPORT_ROWS = 5000


async def generate_export(
    session: AsyncSession,
    *,
    actor: User,
    export_format: str,
    date_from: date | None,
    date_to: date | None,
    supplier_gstin: str | None,
) -> tuple[bytes, str, str, int]:
    if export_format not in {"csv", "xlsx"}:
        raise AppError(ErrorCode.VALIDATION_FAILED, "Format must be 'csv' or 'xlsx'.")

    await set_tenant_context(session, actor.org_id)
    stmt = (
        select(Invoice, Document.id)
        .join(Document, Document.id == Invoice.document_id)
        .where(
            Invoice.org_id == actor.org_id,
            Document.deleted_at.is_(None),
            Document.status == DocumentStatus.APPROVED.value,
        )
        .order_by(Invoice.invoice_date.asc(), Invoice.invoice_number.asc())
        .limit(MAX_EXPORT_ROWS + 1)
    )
    if date_from is not None:
        stmt = stmt.where(Invoice.invoice_date >= date_from)
    if date_to is not None:
        stmt = stmt.where(Invoice.invoice_date <= date_to)
    if supplier_gstin:
        stmt = stmt.where(Invoice.supplier_gstin == normalise_gstin(supplier_gstin))

    rows_raw = (await session.execute(stmt)).all()
    if len(rows_raw) > MAX_EXPORT_ROWS:
        raise AppError(
            ErrorCode.EXPORT_TOO_LARGE,
            f"Export exceeds {MAX_EXPORT_ROWS} invoices. Narrow the date range or supplier filter.",
        )

    rows = [
        (
            str(doc_id),
            inv.invoice_number,
            inv.invoice_date.isoformat() if inv.invoice_date else "",
            inv.financial_year,
            inv.supplier_name,
            inv.supplier_gstin,
            inv.buyer_gstin,
            inv.place_of_supply_code,
            f"{inv.taxable_total:.2f}" if inv.taxable_total is not None else "",
            f"{inv.cgst_total:.2f}" if inv.cgst_total is not None else "",
            f"{inv.sgst_utgst_total:.2f}" if inv.sgst_utgst_total is not None else "",
            f"{inv.igst_total:.2f}" if inv.igst_total is not None else "",
            f"{inv.cess_total:.2f}" if inv.cess_total is not None else "",
            f"{inv.round_off:.2f}" if inv.round_off is not None else "",
            f"{inv.grand_total:.2f}" if inv.grand_total is not None else "",
            inv.irn,
            inv.override_reason,
            inv.approved_at.isoformat() if inv.approved_at else "",
        )
        for inv, doc_id in rows_raw
    ]

    if export_format == "csv":
        data = write_csv_bytes(rows)
        media_type = "text/csv; charset=utf-8"
        filename = "ledgerlens_export.csv"
    else:
        data = write_xlsx_bytes(rows)
        media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        filename = "ledgerlens_export.xlsx"

    export_row = Export(
        org_id=actor.org_id,
        user_id=actor.id,
        format=export_format,
        filters={
            "from": date_from.isoformat() if date_from else None,
            "to": date_to.isoformat() if date_to else None,
            "supplier_gstin": normalise_gstin(supplier_gstin) if supplier_gstin else None,
        },
        row_count=len(rows),
    )
    session.add(export_row)
    await session.flush()
    await record_audit_event(
        session,
        org_id=actor.org_id,
        actor_id=actor.id,
        entity_type="export",
        entity_id=export_row.id,
        action="export.created",
        changes={"format": export_format, "row_count": len(rows)},
    )
    await session.commit()
    return data, media_type, filename, len(rows)
