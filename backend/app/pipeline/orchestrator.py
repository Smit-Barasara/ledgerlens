"""Invoice processing pipeline orchestrator."""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import and_, delete, select, update
from sqlalchemy.orm import Session

from app.adapters.storage import StorageAdapter
from app.core.config import Settings
from app.core.db import set_sync_tenant_context
from app.core.logging import document_id_log_var, get_logger, org_id_log_var
from app.documents.state import MAX_PROCESSING_ATTEMPTS, DocumentStatus
from app.events.publisher import publish_document_status
from app.models import (
    AuditEvent,
    Document,
    ExtractionAttempt,
    Invoice,
    LineItem,
    Organisation,
    ValidationResult,
)
from app.pipeline.budget import RedisBudgetController, calculate_cost_usd
from app.pipeline.confidence import compute_field_meta, has_flagged_required_field
from app.pipeline.extractor import ExtractionError, Extractor
from app.pipeline.images import render_pages_to_png
from app.pipeline.normalise import normalise_invoice
from app.pipeline.ocr import OcrEngine
from app.pipeline.schema import REQUIRED_HEADER_FIELDS, ExtractionResult, PageInput
from app.pipeline.text import extract_pdf_text
from app.validation.engine import has_escalation_trigger, validate_invoice
from app.validation.types import InvoiceData, Issue, ValidationContext

logger = get_logger(__name__)
IST = ZoneInfo("Asia/Kolkata")
LEASE_DURATION = timedelta(minutes=5)


def claim_document(
    session: Session,
    *,
    org_id: uuid.UUID,
    document_id: uuid.UUID,
    now: datetime | None = None,
) -> tuple[Document, uuid.UUID] | None:
    """Atomically claim a document with a fresh 5-minute lease token."""
    current = now or datetime.now(UTC)
    set_sync_tenant_context(session, org_id)
    lease_token = uuid.uuid4()
    stmt = (
        update(Document)
        .where(
            Document.id == document_id,
            Document.org_id == org_id,
            Document.deleted_at.is_(None),
            (
                Document.status.in_([DocumentStatus.UPLOADED.value, DocumentStatus.QUEUED.value])
                | and_(
                    Document.status == DocumentStatus.PROCESSING.value,
                    Document.lease_expires_at < current,
                )
            ),
        )
        .values(
            status=DocumentStatus.PROCESSING.value,
            lease_token=lease_token,
            lease_expires_at=current + LEASE_DURATION,
            attempts=Document.attempts + 1,
            blocked_reason=None,
            updated_at=current,
        )
        .returning(Document)
    )
    row = session.execute(stmt).scalar_one_or_none()
    if row is None:
        session.rollback()
        return None
    session.commit()
    return row, lease_token


def renew_lease(
    session: Session,
    *,
    org_id: uuid.UUID,
    document_id: uuid.UUID,
    lease_token: uuid.UUID,
) -> bool:
    current = datetime.now(UTC)
    result = session.execute(
        update(Document)
        .where(
            Document.id == document_id,
            Document.org_id == org_id,
            Document.lease_token == lease_token,
            Document.status == DocumentStatus.PROCESSING.value,
        )
        .values(lease_expires_at=current + LEASE_DURATION, updated_at=current)
    )
    session.commit()
    return (result.rowcount or 0) == 1  # type: ignore[attr-defined]


def _missing_required_count(inv: InvoiceData) -> int:
    count = sum(
        1
        for f in REQUIRED_HEADER_FIELDS
        if getattr(inv, f, None) is None
        or (isinstance(getattr(inv, f, None), str) and not str(getattr(inv, f)).strip())
    )
    if not any(li.description and li.taxable_value is not None for li in inv.line_items):
        count += 1
    return count


def _error_count(issues: list[Issue]) -> int:
    return sum(1 for i in issues if i.severity == "error")


def _find_duplicate_ids(
    session: Session, org_id: uuid.UUID, doc_id: uuid.UUID, inv: InvoiceData
) -> tuple[str, ...]:
    if not (inv.supplier_gstin and inv.invoice_number_norm and inv.financial_year):
        return ()
    rows = session.execute(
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
    ).all()
    return tuple(str(r[0]) for r in rows)


def _save_attempt(
    session: Session,
    *,
    org_id: uuid.UUID,
    document_id: uuid.UUID,
    sequence: int,
    provider: str,
    model: str,
    prompt_version: str,
    raw_output: dict[str, Any] | None,
    input_tokens: int,
    output_tokens: int,
    cost_usd: Decimal,
    latency_ms: int,
    error_code: str | None,
) -> None:
    session.add(
        ExtractionAttempt(
            org_id=org_id,
            document_id=document_id,
            sequence=sequence,
            provider=provider,
            model=model,
            prompt_version=prompt_version,
            raw_output=raw_output,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=cost_usd,
            latency_ms=latency_ms,
            error_code=error_code,
        )
    )
    session.commit()


def _requeue_or_fail(
    session: Session,
    *,
    org_id: uuid.UUID,
    document_id: uuid.UUID,
    lease_token: uuid.UUID,
    attempts: int,
    error_code: str,
    retryable: bool,
    blocked_reason: str | None = None,
    decrement_attempt: bool = False,
    redis_url: str,
) -> str:
    now = datetime.now(UTC)
    if blocked_reason:
        target = DocumentStatus.QUEUED.value
        new_attempts = max(0, attempts - (1 if decrement_attempt else 0))
    elif retryable and attempts < MAX_PROCESSING_ATTEMPTS:
        target = DocumentStatus.QUEUED.value
        new_attempts = attempts
    else:
        target = DocumentStatus.FAILED.value
        new_attempts = attempts

    res = session.execute(
        update(Document)
        .where(
            Document.id == document_id,
            Document.org_id == org_id,
            Document.lease_token == lease_token,
        )
        .values(
            status=target,
            attempts=new_attempts,
            lease_token=None,
            lease_expires_at=None,
            blocked_reason=blocked_reason,
            failure_code=error_code if target == DocumentStatus.FAILED.value else None,
            updated_at=now,
        )
    )
    if (res.rowcount or 0) == 1:  # type: ignore[attr-defined]
        session.add(
            AuditEvent(
                org_id=org_id,
                actor_id=None,
                entity_type="document",
                entity_id=document_id,
                action="document.failed"
                if target == DocumentStatus.FAILED.value
                else "document.requeued",
                changes={"error_code": error_code, "blocked_reason": blocked_reason},
            )
        )
        session.commit()
        publish_document_status(
            redis_url=redis_url, org_id=org_id, document_id=document_id, status=target
        )
    else:
        session.rollback()
    return target


def run_processing_pipeline(
    session: Session,
    *,
    org_id: uuid.UUID,
    document_id: uuid.UUID,
    settings: Settings,
    storage: StorageAdapter,
    extractor: Extractor,
    ocr_engine: OcrEngine,
    budget: RedisBudgetController | None = None,
) -> str | None:
    """Execute steps 1-11 from section 6.2. Returns final status or None if not claimed."""
    org_id_log_var.set(str(org_id))
    document_id_log_var.set(str(document_id))

    claimed = claim_document(session, org_id=org_id, document_id=document_id)
    if claimed is None:
        return None
    doc, lease_token = claimed
    attempts = doc.attempts

    org = session.execute(select(Organisation).where(Organisation.id == org_id)).scalar_one()
    org_gstin = org.gstin

    # Step 2: Check budget before spending. Budget blocks do NOT consume an attempt.
    primary_model = settings.extraction_model_primary
    reserved_micro: int | None = 0
    if budget is not None and primary_model != "fake":
        try:
            reserved_micro = budget.reserve(primary_model, doc.page_count)
        except ValueError:
            logger.error("pipeline.model_pricing_missing", model=primary_model)
            return _requeue_or_fail(
                session,
                org_id=org_id,
                document_id=document_id,
                lease_token=lease_token,
                attempts=attempts,
                error_code="MODEL_PRICING_MISSING",
                retryable=False,
                redis_url=settings.redis_url,
            )
        if reserved_micro is None:
            return _requeue_or_fail(
                session,
                org_id=org_id,
                document_id=document_id,
                lease_token=lease_token,
                attempts=attempts,
                error_code="BUDGET_EXHAUSTED",
                retryable=True,
                blocked_reason="BUDGET",
                decrement_attempt=True,
                redis_url=settings.redis_url,
            )

    # Step 3: Download file.
    try:
        file_bytes = storage.get(doc.storage_key)
    except Exception:
        if budget is not None and reserved_micro:
            budget.release(reserved_micro)
        return _requeue_or_fail(
            session,
            org_id=org_id,
            document_id=document_id,
            lease_token=lease_token,
            attempts=attempts,
            error_code="STORAGE_OUTAGE",
            retryable=True,
            redis_url=settings.redis_url,
        )

    if not renew_lease(session, org_id=org_id, document_id=document_id, lease_token=lease_token):
        return None

    # Step 4 & 5: Render PNGs and extract text layer / OCR fallback.
    try:
        png_pages = render_pages_to_png(file_bytes, doc.mime_type)
        page_texts: list[str] = []
        if doc.mime_type == "application/pdf":
            extracted_pages = extract_pdf_text(file_bytes)
            for idx, pt in enumerate(extracted_pages):
                if pt.needs_ocr and idx < len(png_pages):
                    ocr_res = ocr_engine.extract(png_pages[idx])
                    page_texts.append(ocr_res.text)
                else:
                    page_texts.append(pt.text)
        else:
            for png in png_pages:
                ocr_res = ocr_engine.extract(png)
                page_texts.append(ocr_res.text)
    except Exception:
        if budget is not None and reserved_micro:
            budget.release(reserved_micro)
        return _requeue_or_fail(
            session,
            org_id=org_id,
            document_id=document_id,
            lease_token=lease_token,
            attempts=attempts,
            error_code="CORRUPT_FILE",
            retryable=False,
            redis_url=settings.redis_url,
        )

    pages = [
        PageInput(
            page_number=i + 1,
            png_bytes=png,
            text=page_texts[i] if i < len(page_texts) else "",
        )
        for i, png in enumerate(png_pages)
    ]
    combined_text = "\n".join(p.text for p in pages)
    if not renew_lease(session, org_id=org_id, document_id=document_id, lease_token=lease_token):
        return None

    # Step 6: Primary model call.
    try:
        res1: ExtractionResult = extractor.extract(pages, None, primary_model)
    except ExtractionError as exc:
        if budget is not None and reserved_micro:
            budget.release(reserved_micro)
        _save_attempt(
            session,
            org_id=org_id,
            document_id=document_id,
            sequence=attempts,
            provider=settings.extraction_provider,
            model=primary_model,
            prompt_version="extract_v1",
            raw_output=None,
            input_tokens=0,
            output_tokens=0,
            cost_usd=Decimal("0"),
            latency_ms=0,
            error_code=exc.code,
        )
        return _requeue_or_fail(
            session,
            org_id=org_id,
            document_id=document_id,
            lease_token=lease_token,
            attempts=attempts,
            error_code=exc.code,
            retryable=exc.retryable,
            redis_url=settings.redis_url,
        )

    cost1 = (
        budget.reconcile(primary_model, reserved_micro or 0, res1.input_tokens, res1.output_tokens)
        if budget is not None
        else calculate_cost_usd(primary_model, res1.input_tokens, res1.output_tokens)
    )
    _save_attempt(
        session,
        org_id=org_id,
        document_id=document_id,
        sequence=attempts,
        provider=res1.provider,
        model=res1.model,
        prompt_version=res1.prompt_version,
        raw_output=res1.raw_output,
        input_tokens=res1.input_tokens,
        output_tokens=res1.output_tokens,
        cost_usd=cost1,
        latency_ms=res1.latency_ms,
        error_code=res1.error_code,
    )

    # Step 7: Normalise & validate first attempt.
    today_ist = datetime.now(IST).date()
    inv1: InvoiceData | None = normalise_invoice(res1.parsed) if res1.parsed is not None else None
    issues1: list[Issue] = []
    if inv1 is not None:
        dups1 = _find_duplicate_ids(session, org_id, document_id, inv1)
        issues1 = validate_invoice(
            inv1,
            ValidationContext(
                organisation_gstin=org_gstin, today_ist=today_ist, duplicate_matches=dups1
            ),
        )

    chosen_inv = inv1
    chosen_issues = issues1
    other_inv: InvoiceData | None = None

    # Step 8: Escalate once if invalid output or V0-V5 fail (never for duplicate V9 alone).
    should_escalate = (inv1 is None) or has_escalation_trigger(issues1)
    if should_escalate and renew_lease(
        session, org_id=org_id, document_id=document_id, lease_token=lease_token
    ):
        esc_model = settings.extraction_model_escalation
        esc_reserved: int | None = 0
        if budget is not None and esc_model != "fake":
            try:
                esc_reserved = budget.reserve(esc_model, doc.page_count)
            except ValueError:
                logger.error("pipeline.escalation_pricing_missing", model=esc_model)
                esc_reserved = None
        if esc_reserved is not None:
            failure_notes = (
                [f"{i.rule_id}: {i.message}" for i in issues1 if i.severity == "error"]
                if inv1 is not None
                else ["Previous output was invalid or incomplete."]
            )
            try:
                res2 = extractor.extract(pages, failure_notes, esc_model)
                cost2 = (
                    budget.reconcile(esc_model, esc_reserved, res2.input_tokens, res2.output_tokens)
                    if budget is not None
                    else calculate_cost_usd(esc_model, res2.input_tokens, res2.output_tokens)
                )
                _save_attempt(
                    session,
                    org_id=org_id,
                    document_id=document_id,
                    sequence=attempts * 10 + 2,
                    provider=res2.provider,
                    model=res2.model,
                    prompt_version=res2.prompt_version,
                    raw_output=res2.raw_output,
                    input_tokens=res2.input_tokens,
                    output_tokens=res2.output_tokens,
                    cost_usd=cost2,
                    latency_ms=res2.latency_ms,
                    error_code=res2.error_code,
                )
                if res2.parsed is not None:
                    inv2 = normalise_invoice(res2.parsed)
                    dups2 = _find_duplicate_ids(session, org_id, document_id, inv2)
                    issues2 = validate_invoice(
                        inv2,
                        ValidationContext(
                            organisation_gstin=org_gstin,
                            today_ist=today_ist,
                            duplicate_matches=dups2,
                        ),
                    )
                    if inv1 is None:
                        chosen_inv, chosen_issues = inv2, issues2
                    else:
                        score1 = (_error_count(issues1), _missing_required_count(inv1))
                        score2 = (_error_count(issues2), _missing_required_count(inv2))
                        if score2 < score1:
                            chosen_inv, chosen_issues, other_inv = inv2, issues2, inv1
                        else:
                            other_inv = inv2
            except ExtractionError:
                if budget is not None and esc_reserved:
                    budget.release(esc_reserved)

    if chosen_inv is None:
        return _requeue_or_fail(
            session,
            org_id=org_id,
            document_id=document_id,
            lease_token=lease_token,
            attempts=attempts,
            error_code=res1.error_code or "INVALID_OUTPUT",
            retryable=False,
            redis_url=settings.redis_url,
        )

    # Step 9: Compute field flags & final status.
    field_meta = compute_field_meta(
        invoice=chosen_inv,
        issues=chosen_issues,
        source_text=combined_text,
        previous_invoice=other_inv,
    )
    has_errors = any(i.severity == "error" for i in chosen_issues)
    target_status = (
        DocumentStatus.READY.value
        if (not has_errors and not has_flagged_required_field(field_meta))
        else DocumentStatus.NEEDS_REVIEW.value
    )

    # Step 10: Single lease-guarded commit replacing invoice, lines, validation results.
    now = datetime.now(UTC)
    updated_doc = session.execute(
        update(Document)
        .where(
            Document.id == document_id,
            Document.org_id == org_id,
            Document.lease_token == lease_token,
            Document.status == DocumentStatus.PROCESSING.value,
        )
        .values(
            status=target_status,
            lease_token=None,
            lease_expires_at=None,
            blocked_reason=None,
            failure_code=None,
            version=Document.version + 1,
            updated_at=now,
        )
    )
    if (updated_doc.rowcount or 0) != 1:  # type: ignore[attr-defined]
        session.rollback()
        logger.warning("pipeline.lease_lost_before_commit", document_id=str(document_id))
        return None

    session.execute(
        delete(ValidationResult).where(
            ValidationResult.org_id == org_id, ValidationResult.document_id == document_id
        )
    )
    session.execute(
        delete(Invoice).where(Invoice.org_id == org_id, Invoice.document_id == document_id)
    )

    inv_row = Invoice(
        id=uuid.uuid4(),
        org_id=org_id,
        document_id=document_id,
        is_tax_invoice=chosen_inv.is_tax_invoice,
        supplier_name=chosen_inv.supplier_name,
        supplier_address=chosen_inv.supplier_address,
        supplier_gstin=chosen_inv.supplier_gstin,
        buyer_name=chosen_inv.buyer_name,
        buyer_address=chosen_inv.buyer_address,
        buyer_gstin=chosen_inv.buyer_gstin,
        invoice_number=chosen_inv.invoice_number,
        invoice_number_norm=chosen_inv.invoice_number_norm,
        invoice_date=chosen_inv.invoice_date,
        financial_year=chosen_inv.financial_year,
        place_of_supply_code=chosen_inv.place_of_supply_code,
        reverse_charge=chosen_inv.reverse_charge,
        taxable_total=chosen_inv.taxable_total,
        cgst_total=chosen_inv.cgst_total,
        sgst_utgst_total=chosen_inv.sgst_utgst_total,
        igst_total=chosen_inv.igst_total,
        cess_total=chosen_inv.cess_total,
        round_off=chosen_inv.round_off,
        grand_total=chosen_inv.grand_total,
        irn=chosen_inv.irn,
        field_meta=field_meta,
        original_data={
            "invoice": {
                k: (
                    str(v)
                    if isinstance(v, (Decimal,))
                    else (v.isoformat() if hasattr(v, "isoformat") else v)
                )
                for k, v in chosen_inv.__dict__.items()
                if k != "line_items"
            }
        },
    )
    session.add(inv_row)
    session.flush()

    for idx, li in enumerate(chosen_inv.line_items, start=1):
        session.add(
            LineItem(
                org_id=org_id,
                invoice_id=inv_row.id,
                position=idx,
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
        )

    for issue in chosen_issues:
        session.add(
            ValidationResult(
                org_id=org_id,
                document_id=document_id,
                rule_id=issue.rule_id,
                rule_version=issue.rule_version,
                severity=issue.severity,
                field_path=issue.field_path,
                message=issue.message,
            )
        )

    session.add(
        AuditEvent(
            org_id=org_id,
            actor_id=None,
            entity_type="document",
            entity_id=document_id,
            action="document.processed",
            changes={"status": target_status, "issues_count": len(chosen_issues)},
        )
    )
    session.commit()

    # Step 11: Publish SSE event AFTER commit.
    publish_document_status(
        redis_url=settings.redis_url,
        org_id=org_id,
        document_id=document_id,
        status=target_status,
    )
    return target_status
