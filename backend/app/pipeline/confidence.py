"""Field flags per docs/PRD.md section 10.6."""

import re
from datetime import date
from decimal import Decimal
from typing import Any

from app.pipeline.schema import REQUIRED_HEADER_FIELDS
from app.validation.types import InvoiceData, Issue

_DIGITS_ONLY = re.compile(r"[^0-9.]")
_ALNUM_ONLY = re.compile(r"[^A-Za-z0-9]")

GROUNDING_FIELDS: tuple[str, ...] = (
    "supplier_gstin",
    "buyer_gstin",
    "invoice_number",
    "invoice_date",
    "taxable_total",
    "cgst_total",
    "sgst_utgst_total",
    "igst_total",
    "cess_total",
    "grand_total",
)


def _alnum(text: str) -> str:
    return _ALNUM_ONLY.sub("", text).upper()


def _date_candidates(d: date) -> list[str]:
    return [
        d.isoformat(),
        d.strftime("%d-%m-%Y"),
        d.strftime("%d/%m/%Y"),
        d.strftime("%d.%m.%Y"),
        d.strftime("%d %b %Y"),
        d.strftime("%d %B %Y"),
        d.strftime("%d-%b-%Y"),
    ]


def _value_in_text(field_name: str, value: object, source_text: str) -> bool:
    if value is None or not source_text.strip():
        return True
    upper_text = source_text.upper()
    compact_text = _alnum(source_text)

    if field_name in {"supplier_gstin", "buyer_gstin", "invoice_number"}:
        return _alnum(str(value)) in compact_text
    if field_name == "invoice_date" and isinstance(value, date):
        return any(cand.upper() in upper_text for cand in _date_candidates(value))
    if isinstance(value, Decimal):
        plain = f"{value:.2f}"
        no_trailing = plain.rstrip("0").rstrip(".")
        text_numbers = _DIGITS_ONLY.sub(" ", source_text).split()
        return (
            plain in text_numbers
            or no_trailing in text_numbers
            or plain in source_text.replace(",", "")
        )
    return True


def compute_field_meta(
    *,
    invoice: InvoiceData,
    issues: list[Issue],
    source_text: str,
    previous_invoice: InvoiceData | None = None,
    existing_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    meta: dict[str, Any] = {}
    rule_failed_fields = {i.field_path for i in issues}
    prev_meta = existing_meta or {}

    tracked_fields = set(REQUIRED_HEADER_FIELDS) | set(GROUNDING_FIELDS) | rule_failed_fields

    for field_name in sorted(tracked_fields):
        if "." in field_name or field_name in {"line_items", "is_tax_invoice"}:
            continue
        edited = bool(prev_meta.get(field_name, {}).get("edited", False))
        flags: list[str] = []
        val = getattr(invoice, field_name, None)

        if not edited:
            if field_name in REQUIRED_HEADER_FIELDS and (
                val is None or (isinstance(val, str) and not val.strip())
            ):
                flags.append("MISSING")
            if (
                field_name in GROUNDING_FIELDS
                and val is not None
                and not _value_in_text(field_name, val, source_text)
            ):
                flags.append("NOT_IN_TEXT")
            if previous_invoice is not None:
                prev_val = getattr(previous_invoice, field_name, None)
                if prev_val != val:
                    flags.append("MODELS_DISAGREE")

        if field_name in rule_failed_fields:
            flags.append("RULE_FAILED")

        if flags or edited:
            meta[field_name] = {"flags": flags, "edited": edited}

    return meta


def has_flagged_required_field(field_meta: dict[str, Any]) -> bool:
    for field_name in REQUIRED_HEADER_FIELDS:
        flags = field_meta.get(field_name, {}).get("flags", [])
        if flags:
            return True
    return False
