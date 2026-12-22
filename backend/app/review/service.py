"""Review, edit, approval (with advisory lock), and rejection service."""

import hashlib
import struct
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit_event
from app.core.config import Settings
from app.core.db import set_tenant_context
from app.core.errors import AppError, ErrorCode
from app.documents import repository as doc_repo
from app.documents.schemas import DocumentDetailResponse
from app.documents.service import get_document_detail
from app.documents.state import DocumentStatus, assert_transition
from app.events.publisher import publish_document_status
from app.models import Document, Invoice, LineItem, Organisation, User, ValidationResult
from app.pipeline.confidence import compute_field_meta, has_flagged_required_field
from app.pipeline.normalise import (
    collapse_spaces,
    compute_financial_year,
    normalise_invoice_number,
    round_money,
    round_qty,
)
from app.validation.engine import has_open_errors, validate_invoice
from app.validation.gstin import normalise_gstin
from app.validation.states import resolve_state_code
from app.validation.types import InvoiceData, LineItemData, ValidationContext

IST = ZoneInfo("Asia/Kolkata")

EDITABLE_TEXT_FIELDS = frozenset(
    {
        "supplier_name",
        "supplier_address",
        "supplier_gstin",
        "buyer_name",
        "buyer_address",
        "buyer_gstin",
        "invoice_number",
        "place_of_supply_code",
        "irn",
    }
)
EDITABLE_MONEY_FIELDS = frozenset(
    {
        "taxable_total",
        "cgst_total",
        "sgst_utgst_total",
        "igst_total",
        "cess_total",
        "round_off",
        "grand_total",
    }
)
EDITABLE_BOOL_FIELDS = frozenset({"is_tax_invoice", "reverse_charge"})


def advisory_lock_key(
    org_id: uuid.UUID,
    supplier_gstin: str,
    invoice_number_norm: str,
    financial_year: str,
) -> int:
    """Deterministic signed int64 key for pg_advisory_xact_lock (D-009)."""
    raw = f"{org_id}|{supplier_gstin}|{invoice_number_norm}|{financial_year}".encode()
    digest = hashlib.sha256(raw).digest()[:8]
    return int(struct.unpack(">q", digest)[0])


def _parse_decimal(value: Any, field_name: str) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value).replace(",", "").strip())
    except InvalidOperation as exc:
        raise AppError(
            ErrorCode.VALIDATION_FAILED,
            f"Invalid numeric value for {field_name}.",
            errors=[{"loc": ["body", "changes", field_name], "msg": "Must be a valid number."}],
        ) from exc


def _parse_date(value: Any) -> date | None:
    if value is None or value == "":
        return None
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError as exc:
        raise AppError(
            ErrorCode.VALIDATION_FAILED,
            "Invalid invoice_date; expected YYYY-MM-DD.",
            errors=[{"loc": ["body", "changes", "invoice_date"], "msg": "Expected YYYY-MM-DD."}],
        ) from exc


def _invoice_to_data(inv: Invoice, lines: list[LineItem]) -> InvoiceData:
    return InvoiceData(
        is_tax_invoice=inv.is_tax_invoice,
        supplier_name=inv.supplier_name,
        supplier_address=inv.supplier_address,
        supplier_gstin=inv.supplier_gstin,
        buyer_name=inv.buyer_name,
        buyer_address=inv.buyer_address,
        buyer_gstin=inv.buyer_gstin,
        invoice_number=inv.invoice_number,
        invoice_number_norm=inv.invoice_number_norm,
        invoice_date=inv.invoice_date,
        financial_year=inv.financial_year,
        place_of_supply_code=inv.place_of_supply_code,
        reverse_charge=inv.reverse_charge,
        taxable_total=inv.taxable_total,
        cgst_total=inv.cgst_total,
        sgst_utgst_total=inv.sgst_utgst_total,
        igst_total=inv.igst_total,
        cess_total=inv.cess_total,
        round_off=inv.round_off,
        grand_total=inv.grand_total,
        irn=inv.irn,
        line_items=tuple(
            LineItemData(
                description=li.description,
                hsn_sac=li.hsn_sac,
                quantity=li.quantity,
                unit=li.unit,
                unit_rate=li.unit_rate,
                discount=li.discount,
                taxable_value=li.taxable_value,
                tax_rate=li.tax_rate,
                cgst=li.cgst,
                sgst_utgst=li.sgst_utgst,
                igst=li.igst,
                cess=li.cess,
                line_total=li.line_total,
            )
            for li in lines
        ),
    )


async def _find_duplicates(
    session: AsyncSession, org_id: uuid.UUID, doc_id: uuid.UUID, inv: InvoiceData
) -> tuple[str, ...]:
    if not (inv.supplier_gstin and inv.invoice_number_norm and inv.financial_year):
        return ()
    rows = await session.execute(
        select(Invoice.document_id)
        .join(Document, Document.id == Invoice.document_id)
        .where(
            Invoice.org_id == org_id,
            Document.deleted_at.is_(None),
            Document.status == DocumentStatus.APPROVED.value,
            Invoice.document_id != doc_id,
            Invoice.supplier_gstin == inv.supplier_gstin,
            Invoice.invoice_number_norm == inv.invoice_number_norm,
            Invoice.financial_year == inv.financial_year,
        )
    )
    return tuple(str(r[0]) for r in rows.all())


async def _replace_validation_results(
    session: AsyncSession, org_id: uuid.UUID, doc_id: uuid.UUID, issues: list[Any]
) -> None:
    await session.execute(
        delete(ValidationResult).where(
            ValidationResult.org_id == org_id, ValidationResult.document_id == doc_id
        )
    )
    for issue in issues:
        session.add(
            ValidationResult(
                org_id=org_id,
                document_id=doc_id,
                rule_id=issue.rule_id,
                rule_version=issue.rule_version,
                severity=issue.severity,
                field_path=issue.field_path,
                message=issue.message,
            )
        )


def _serialise(val: Any) -> Any:
    if isinstance(val, Decimal):
        return str(val)
    if isinstance(val, date):
        return val.isoformat()
    return val


async def edit_document_fields(
    session: AsyncSession,
    *,
    actor: User,
    document_id: uuid.UUID,
    version: int,
    changes: dict[str, Any],
    settings: Settings,
) -> DocumentDetailResponse:
    await set_tenant_context(session, actor.org_id)
    doc = await doc_repo.get_document_in_org(session, actor.org_id, document_id, for_update=True)
    if doc is None:
        raise AppError(ErrorCode.NOT_FOUND, "Document not found.")
    if doc.status not in {DocumentStatus.READY.value, DocumentStatus.NEEDS_REVIEW.value}:
        raise AppError(ErrorCode.INVALID_STATE, f"Document cannot be edited in state {doc.status}.")
    if doc.version != version:
        raise AppError(
            ErrorCode.VERSION_CONFLICT,
            "This document was modified by someone else. Reload to see the latest values.",
        )

    inv = await doc_repo.get_invoice_for_document(session, actor.org_id, document_id)
    if inv is None:
        inv = Invoice(id=uuid.uuid4(), org_id=actor.org_id, document_id=document_id, field_meta={})
        session.add(inv)
        await session.flush()

    existing_meta: dict[str, Any] = dict(inv.field_meta or {})
    diff: dict[str, Any] = {}

    for field_name, raw_val in changes.items():
        if field_name == "line_items":
            continue
        if field_name in EDITABLE_TEXT_FIELDS:
            old_val = getattr(inv, field_name)
            if field_name in {"supplier_gstin", "buyer_gstin"}:
                new_val = normalise_gstin(str(raw_val)) if raw_val else None
            elif field_name == "place_of_supply_code":
                new_val = resolve_state_code(str(raw_val)) if raw_val else None
            else:
                new_val = collapse_spaces(str(raw_val)) if raw_val is not None else None
            if new_val != old_val:
                setattr(inv, field_name, new_val)
                diff[field_name] = {"before": old_val, "after": new_val}
                existing_meta[field_name] = {"flags": [], "edited": True}
        elif field_name == "invoice_date":
            old_date = inv.invoice_date
            new_date = _parse_date(raw_val)
            if new_date != old_date:
                inv.invoice_date = new_date
                inv.financial_year = compute_financial_year(new_date)
                diff[field_name] = {"before": _serialise(old_date), "after": _serialise(new_date)}
                existing_meta[field_name] = {"flags": [], "edited": True}
        elif field_name in EDITABLE_MONEY_FIELDS:
            old_dec = getattr(inv, field_name)
            new_dec = round_money(_parse_decimal(raw_val, field_name))
            if new_dec != old_dec:
                setattr(inv, field_name, new_dec)
                diff[field_name] = {"before": _serialise(old_dec), "after": _serialise(new_dec)}
                existing_meta[field_name] = {"flags": [], "edited": True}
        elif field_name in EDITABLE_BOOL_FIELDS:
            old_bool = getattr(inv, field_name)
            new_bool = bool(raw_val) if raw_val is not None else None
            if field_name == "is_tax_invoice" and new_bool is None:
                new_bool = True
            if new_bool != old_bool:
                setattr(inv, field_name, new_bool)
                diff[field_name] = {"before": old_bool, "after": new_bool}
                existing_meta[field_name] = {"flags": [], "edited": True}
        else:
            raise AppError(
                ErrorCode.VALIDATION_FAILED,
                f"Field '{field_name}' is not editable.",
            )

    # Keep derived duplicate-key field in sync.
    inv.invoice_number_norm = normalise_invoice_number(inv.invoice_number)
    inv.financial_year = compute_financial_year(inv.invoice_date)

    # Replace full line_items list when supplied.
    if "line_items" in changes:
        raw_lines = changes["line_items"]
        if not isinstance(raw_lines, list):
            raise AppError(ErrorCode.VALIDATION_FAILED, "line_items must be a list.")
        await session.execute(
            delete(LineItem).where(LineItem.org_id == actor.org_id, LineItem.invoice_id == inv.id)
        )
        new_lines: list[LineItem] = []
        for idx, item in enumerate(raw_lines, start=1):
            if not isinstance(item, dict):
                raise AppError(ErrorCode.VALIDATION_FAILED, "Each line item must be an object.")
            li = LineItem(
                org_id=actor.org_id,
                invoice_id=inv.id,
                position=idx,
                description=collapse_spaces(item.get("description")),
                hsn_sac=collapse_spaces(item.get("hsn_sac")),
                quantity=round_qty(
                    _parse_decimal(item.get("quantity"), f"line_items.{idx}.quantity")
                ),
                unit=collapse_spaces(item.get("unit")),
                unit_rate=round_qty(
                    _parse_decimal(item.get("unit_rate"), f"line_items.{idx}.unit_rate")
                ),
                discount=round_money(
                    _parse_decimal(item.get("discount"), f"line_items.{idx}.discount")
                ),
                taxable_value=round_money(
                    _parse_decimal(item.get("taxable_value"), f"line_items.{idx}.taxable_value")
                ),
                tax_rate=round_qty(
                    _parse_decimal(item.get("tax_rate"), f"line_items.{idx}.tax_rate")
                ),
                cgst=round_money(_parse_decimal(item.get("cgst"), f"line_items.{idx}.cgst")),
                sgst_utgst=round_money(
                    _parse_decimal(item.get("sgst_utgst"), f"line_items.{idx}.sgst_utgst")
                ),
                igst=round_money(_parse_decimal(item.get("igst"), f"line_items.{idx}.igst")),
                cess=round_money(_parse_decimal(item.get("cess"), f"line_items.{idx}.cess")),
                line_total=round_money(
                    _parse_decimal(item.get("line_total"), f"line_items.{idx}.line_total")
                ),
            )
            session.add(li)
            new_lines.append(li)
        diff["line_items"] = {"count": len(new_lines)}
        await session.flush()
    else:
        new_lines = await doc_repo.get_line_items_for_invoice(session, actor.org_id, inv.id)

    org = (
        await session.execute(select(Organisation).where(Organisation.id == actor.org_id))
    ).scalar_one()
    inv_data = _invoice_to_data(inv, new_lines)
    dups = await _find_duplicates(session, actor.org_id, document_id, inv_data)
    issues = validate_invoice(
        inv_data,
        ValidationContext(
            organisation_gstin=org.gstin,
            today_ist=datetime.now(IST).date(),
            duplicate_matches=dups,
        ),
    )
    field_meta = compute_field_meta(
        invoice=inv_data,
        issues=issues,
        source_text="",
        existing_meta=existing_meta,
    )
    inv.field_meta = field_meta
    inv.updated_at = datetime.now(UTC)

    await _replace_validation_results(session, actor.org_id, document_id, issues)
    next_status = (
        DocumentStatus.READY.value
        if (not has_open_errors(issues) and not has_flagged_required_field(field_meta))
        else DocumentStatus.NEEDS_REVIEW.value
    )
    assert_transition(doc.status, next_status)
    status_changed = doc.status != next_status
    doc.status = next_status
    doc.version += 1
    doc.updated_at = datetime.now(UTC)

    await record_audit_event(
        session,
        org_id=actor.org_id,
        actor_id=actor.id,
        entity_type="document",
        entity_id=document_id,
        action="document.edited",
        changes=diff,
    )
    await session.commit()

    if status_changed:
        publish_document_status(
            redis_url=settings.redis_url,
            org_id=actor.org_id,
            document_id=document_id,
            status=next_status,
        )

    return await get_document_detail(session, org_id=actor.org_id, document_id=document_id)


async def approve_document(
    session: AsyncSession,
    *,
    actor: User,
    document_id: uuid.UUID,
    version: int,
    override_reason: str | None,
    settings: Settings,
) -> DocumentDetailResponse:
    await set_tenant_context(session, actor.org_id)
    doc = await doc_repo.get_document_in_org(session, actor.org_id, document_id, for_update=True)
    if doc is None:
        raise AppError(ErrorCode.NOT_FOUND, "Document not found.")
    assert_transition(doc.status, DocumentStatus.APPROVED.value)
    if doc.version != version:
        raise AppError(
            ErrorCode.VERSION_CONFLICT,
            "This document was modified by someone else. Reload before approving.",
        )

    inv = await doc_repo.get_invoice_for_document(session, actor.org_id, document_id)
    if inv is None:
        raise AppError(ErrorCode.UNRESOLVED_ERRORS, "No extracted invoice data exists.")
    lines = await doc_repo.get_line_items_for_invoice(session, actor.org_id, inv.id)

    # Serialize concurrent approvals on the same duplicate key.
    if inv.supplier_gstin and inv.invoice_number_norm and inv.financial_year:
        lock_key = advisory_lock_key(
            actor.org_id, inv.supplier_gstin, inv.invoice_number_norm, inv.financial_year
        )
        await session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": lock_key})

    org = (
        await session.execute(select(Organisation).where(Organisation.id == actor.org_id))
    ).scalar_one()
    inv_data = _invoice_to_data(inv, lines)
    dups = await _find_duplicates(session, actor.org_id, document_id, inv_data)
    issues = validate_invoice(
        inv_data,
        ValidationContext(
            organisation_gstin=org.gstin,
            today_ist=datetime.now(IST).date(),
            duplicate_matches=dups,
        ),
    )
    await _replace_validation_results(session, actor.org_id, document_id, issues)

    trimmed_override = override_reason.strip() if override_reason else None
    if has_open_errors(issues) and (not trimmed_override or len(trimmed_override) < 10):
        await session.commit()
        raise AppError(
            ErrorCode.UNRESOLVED_ERRORS,
            "Open validation errors require an override reason of at least 10 characters.",
        )

    now = datetime.now(UTC)
    inv.override_reason = trimmed_override
    inv.approved_by = actor.id
    inv.approved_at = now
    inv.updated_at = now

    doc.status = DocumentStatus.APPROVED.value
    doc.version += 1
    doc.updated_at = now

    await record_audit_event(
        session,
        org_id=actor.org_id,
        actor_id=actor.id,
        entity_type="document",
        entity_id=document_id,
        action="document.approved",
        changes={
            "override_reason": trimmed_override,
            "open_errors": sum(1 for i in issues if i.severity == "error"),
        },
    )
    await session.commit()

    publish_document_status(
        redis_url=settings.redis_url,
        org_id=actor.org_id,
        document_id=document_id,
        status=doc.status,
    )
    return await get_document_detail(session, org_id=actor.org_id, document_id=document_id)


async def reject_document(
    session: AsyncSession,
    *,
    actor: User,
    document_id: uuid.UUID,
    version: int,
    reason: str,
    settings: Settings,
) -> DocumentDetailResponse:
    await set_tenant_context(session, actor.org_id)
    doc = await doc_repo.get_document_in_org(session, actor.org_id, document_id, for_update=True)
    if doc is None:
        raise AppError(ErrorCode.NOT_FOUND, "Document not found.")
    assert_transition(doc.status, DocumentStatus.REJECTED.value)
    if doc.version != version:
        raise AppError(
            ErrorCode.VERSION_CONFLICT,
            "This document was modified by someone else. Reload before rejecting.",
        )

    inv = await doc_repo.get_invoice_for_document(session, actor.org_id, document_id)
    if inv is None:
        inv = Invoice(id=uuid.uuid4(), org_id=actor.org_id, document_id=document_id, field_meta={})
        session.add(inv)
        await session.flush()

    now = datetime.now(UTC)
    inv.rejected_reason = reason.strip()
    inv.updated_at = now
    doc.status = DocumentStatus.REJECTED.value
    doc.version += 1
    doc.updated_at = now

    await record_audit_event(
        session,
        org_id=actor.org_id,
        actor_id=actor.id,
        entity_type="document",
        entity_id=document_id,
        action="document.rejected",
        changes={"reason": inv.rejected_reason},
    )
    await session.commit()

    publish_document_status(
        redis_url=settings.redis_url,
        org_id=actor.org_id,
        document_id=document_id,
        status=doc.status,
    )
    return await get_document_detail(session, org_id=actor.org_id, document_id=document_id)
