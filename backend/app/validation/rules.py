"""Pure GST validation rules V0-V11 per docs/PRD.md section 11."""

import re
from collections.abc import Callable
from decimal import Decimal

from app.validation.gstin import is_valid_gstin, normalise_gstin
from app.validation.types import RULE_VERSION, TOLERANCE, InvoiceData, Issue, ValidationContext

INVOICE_NUMBER_PATTERN = re.compile(r"^[A-Za-z0-9\-/]{1,16}$")
HSN_SAC_PATTERN = re.compile(r"^(?:\d{4}|\d{6}|\d{8})$")
ZERO = Decimal("0")


def _d(value: Decimal | None) -> Decimal:
    return ZERO if value is None else value


def _issue(rule_id: str, severity: str, field_path: str, message: str) -> Issue:
    return Issue(
        rule_id=rule_id,
        rule_version=RULE_VERSION,
        severity="error" if severity == "error" else "warning",
        field_path=field_path,
        message=message,
    )


def rule_v0_required_fields(inv: InvoiceData, ctx: ValidationContext) -> list[Issue]:
    issues: list[Issue] = []
    if not inv.is_tax_invoice:
        issues.append(
            _issue(
                "V0", "error", "is_tax_invoice", "Document is not classified as a GST tax invoice."
            )
        )
    required = [
        ("supplier_name", inv.supplier_name, "Supplier name is required."),
        ("supplier_gstin", inv.supplier_gstin, "Supplier GSTIN is required."),
        ("buyer_gstin", inv.buyer_gstin, "Buyer GSTIN is required."),
        ("invoice_number", inv.invoice_number, "Invoice number is required."),
        ("invoice_date", inv.invoice_date, "Invoice date is required."),
        ("taxable_total", inv.taxable_total, "Taxable total is required."),
        ("grand_total", inv.grand_total, "Grand total is required."),
    ]
    for field_name, val, msg in required:
        if val is None or (isinstance(val, str) and not val.strip()):
            issues.append(_issue("V0", "error", field_name, msg))

    has_valid_line = any(
        (li.description is not None and li.description.strip() != "")
        and li.taxable_value is not None
        for li in inv.line_items
    )
    if not has_valid_line:
        issues.append(
            _issue(
                "V0",
                "error",
                "line_items",
                "At least one line item with description and taxable value is required.",
            )
        )
    return issues


def rule_v1_gstin_valid(inv: InvoiceData, ctx: ValidationContext) -> list[Issue]:
    issues: list[Issue] = []
    if inv.supplier_gstin is not None and not is_valid_gstin(inv.supplier_gstin):
        issues.append(
            _issue(
                "V1",
                "error",
                "supplier_gstin",
                "Supplier GSTIN failed format, state code, or check-digit validation.",
            )
        )
    if inv.buyer_gstin is not None and not is_valid_gstin(inv.buyer_gstin):
        issues.append(
            _issue(
                "V1",
                "error",
                "buyer_gstin",
                "Buyer GSTIN failed format, state code, or check-digit validation.",
            )
        )
    return issues


def rule_v2_invoice_number(inv: InvoiceData, ctx: ValidationContext) -> list[Issue]:
    if inv.invoice_number is None:
        return []
    trimmed = inv.invoice_number.strip()
    if not INVOICE_NUMBER_PATTERN.match(trimmed):
        return [
            _issue(
                "V2",
                "error",
                "invoice_number",
                "Invoice number must be 1-16 characters using letters, digits, '-' or '/'.",
            )
        ]
    return []


def rule_v3_date_not_future(inv: InvoiceData, ctx: ValidationContext) -> list[Issue]:
    if inv.invoice_date is None:
        return []
    if inv.invoice_date > ctx.today_ist:
        return [
            _issue(
                "V3",
                "error",
                "invoice_date",
                f"Invoice date ({inv.invoice_date.isoformat()}) cannot be in the future.",
            )
        ]
    return []


def rule_v4_lines_sum_to_taxable(inv: InvoiceData, ctx: ValidationContext) -> list[Issue]:
    if inv.taxable_total is None or not inv.line_items:
        return []
    if any(li.taxable_value is None for li in inv.line_items):
        return []
    lines_sum = sum((_d(li.taxable_value) for li in inv.line_items), ZERO)
    if abs(lines_sum - inv.taxable_total) > TOLERANCE:
        return [
            _issue(
                "V4",
                "error",
                "taxable_total",
                f"Sum of line taxable values ({lines_sum:.2f}) does not match "
                f"taxable total ({inv.taxable_total:.2f}).",
            )
        ]
    return []


def rule_v5_grand_total(inv: InvoiceData, ctx: ValidationContext) -> list[Issue]:
    if inv.taxable_total is None or inv.grand_total is None:
        return []
    expected = (
        inv.taxable_total
        + _d(inv.cgst_total)
        + _d(inv.sgst_utgst_total)
        + _d(inv.igst_total)
        + _d(inv.cess_total)
        + _d(inv.round_off)
    )
    if abs(expected - inv.grand_total) > TOLERANCE:
        return [
            _issue(
                "V5",
                "error",
                "grand_total",
                "Taxable value plus taxes does not match the grand total.",
            )
        ]
    return []


def rule_v6_tax_type(inv: InvoiceData, ctx: ValidationContext) -> list[Issue]:
    if not inv.place_of_supply_code:
        return []
    has_cgst_sgst = (_d(inv.cgst_total) > ZERO) or (_d(inv.sgst_utgst_total) > ZERO)
    has_igst = _d(inv.igst_total) > ZERO

    if has_cgst_sgst and has_igst:
        return [
            _issue(
                "V6",
                "warning",
                "igst_total",
                "Both CGST/SGST and IGST are charged on the same invoice.",
            )
        ]

    if inv.supplier_gstin and len(inv.supplier_gstin) >= 2:
        supplier_state = inv.supplier_gstin[:2]
        same_state = supplier_state == inv.place_of_supply_code
        if same_state and has_igst:
            return [
                _issue(
                    "V6",
                    "warning",
                    "igst_total",
                    "Intra-state supply normally charges CGST/SGST instead of IGST.",
                )
            ]
        if not same_state and has_cgst_sgst:
            return [
                _issue(
                    "V6",
                    "warning",
                    "cgst_total",
                    "Inter-state supply normally charges IGST instead of CGST/SGST.",
                )
            ]
    return []


def rule_v7_cgst_equals_sgst(inv: InvoiceData, ctx: ValidationContext) -> list[Issue]:
    if inv.cgst_total is None and inv.sgst_utgst_total is None:
        return []
    cgst = _d(inv.cgst_total)
    sgst = _d(inv.sgst_utgst_total)
    if abs(cgst - sgst) > TOLERANCE:
        return [
            _issue(
                "V7",
                "warning",
                "sgst_utgst_total",
                f"CGST ({cgst:.2f}) does not match SGST/UTGST ({sgst:.2f}).",
            )
        ]
    return []


def rule_v8_hsn_sac(inv: InvoiceData, ctx: ValidationContext) -> list[Issue]:
    issues: list[Issue] = []
    for idx, li in enumerate(inv.line_items):
        if li.hsn_sac is None:
            continue
        cleaned = "".join(li.hsn_sac.split())
        if not HSN_SAC_PATTERN.match(cleaned):
            issues.append(
                _issue(
                    "V8",
                    "warning",
                    f"line_items.{idx}.hsn_sac",
                    "HSN/SAC code must be 4, 6, or 8 digits.",
                )
            )
    return issues


def rule_v9_duplicate(inv: InvoiceData, ctx: ValidationContext) -> list[Issue]:
    if not (inv.supplier_gstin and inv.invoice_number_norm and inv.financial_year):
        return []
    if ctx.duplicate_matches:
        return [
            _issue(
                "V9",
                "error",
                "invoice_number",
                "Another approved invoice has the same supplier GSTIN, invoice number, and financial year.",
            )
        ]
    return []


def rule_v10_buyer_matches_org(inv: InvoiceData, ctx: ValidationContext) -> list[Issue]:
    if inv.buyer_gstin is None:
        return []
    if normalise_gstin(inv.buyer_gstin) != normalise_gstin(ctx.organisation_gstin):
        return [
            _issue(
                "V10",
                "warning",
                "buyer_gstin",
                "Buyer GSTIN does not match your organisation's GSTIN.",
            )
        ]
    return []


def rule_v11_line_totals(inv: InvoiceData, ctx: ValidationContext) -> list[Issue]:
    issues: list[Issue] = []
    for idx, li in enumerate(inv.line_items):
        if li.line_total is None or li.taxable_value is None:
            continue
        expected = li.taxable_value + _d(li.cgst) + _d(li.sgst_utgst) + _d(li.igst) + _d(li.cess)
        if abs(expected - li.line_total) > TOLERANCE:
            issues.append(
                _issue(
                    "V11",
                    "warning",
                    f"line_items.{idx}.line_total",
                    f"Line {idx + 1}: taxable plus taxes ({expected:.2f}) does not match "
                    f"line total ({li.line_total:.2f}).",
                )
            )
    return issues


RuleFn = Callable[[InvoiceData, ValidationContext], list[Issue]]

ALL_RULES: tuple[RuleFn, ...] = (
    rule_v0_required_fields,
    rule_v1_gstin_valid,
    rule_v2_invoice_number,
    rule_v3_date_not_future,
    rule_v4_lines_sum_to_taxable,
    rule_v5_grand_total,
    rule_v6_tax_type,
    rule_v7_cgst_equals_sgst,
    rule_v8_hsn_sac,
    rule_v9_duplicate,
    rule_v10_buyer_matches_org,
    rule_v11_line_totals,
)
