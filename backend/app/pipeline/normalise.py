"""Normalisation per docs/PRD.md section 10.5. Never repairs look-alike characters."""

import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from app.pipeline.schema import Invoice, LineItem
from app.validation.gstin import normalise_gstin
from app.validation.states import resolve_state_code
from app.validation.types import InvoiceData, LineItemData

TWO_PLACES = Decimal("0.01")
THREE_PLACES = Decimal("0.001")
_WHITESPACE = re.compile(r"\s+")


def collapse_spaces(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = _WHITESPACE.sub(" ", value).strip()
    return cleaned or None


def normalise_invoice_number(value: str | None) -> str | None:
    if value is None:
        return None
    compact = "".join(value.split()).upper()
    return compact or None


def round_money(value: Decimal | None) -> Decimal | None:
    if value is None:
        return None
    return value.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def round_qty(value: Decimal | None) -> Decimal | None:
    if value is None:
        return None
    return value.quantize(THREE_PLACES, rounding=ROUND_HALF_UP)


def compute_financial_year(inv_date: date | None) -> str | None:
    """Indian financial year runs 1 April to 31 March, formatted as YYYY-YY."""
    if inv_date is None:
        return None
    start_year = inv_date.year if inv_date.month >= 4 else inv_date.year - 1
    end_short = (start_year + 1) % 100
    return f"{start_year}-{end_short:02d}"


def normalise_line_item(item: LineItem) -> LineItemData:
    return LineItemData(
        description=collapse_spaces(item.description),
        hsn_sac=collapse_spaces(item.hsn_sac),
        quantity=round_qty(item.quantity),
        unit=collapse_spaces(item.unit),
        unit_rate=round_qty(item.unit_rate),
        discount=round_money(item.discount),
        taxable_value=round_money(item.taxable_value),
        tax_rate=round_qty(item.tax_rate),
        cgst=round_money(item.cgst),
        sgst_utgst=round_money(item.sgst_utgst),
        igst=round_money(item.igst),
        cess=round_money(item.cess),
        line_total=round_money(item.line_total),
    )


def normalise_invoice(raw: Invoice) -> InvoiceData:
    supplier_gstin = normalise_gstin(raw.supplier_gstin) if raw.supplier_gstin else None
    buyer_gstin = normalise_gstin(raw.buyer_gstin) if raw.buyer_gstin else None
    printed_inv_no = collapse_spaces(raw.invoice_number)
    return InvoiceData(
        is_tax_invoice=raw.is_tax_invoice,
        supplier_name=collapse_spaces(raw.supplier_name),
        supplier_address=collapse_spaces(raw.supplier_address),
        supplier_gstin=supplier_gstin or None,
        buyer_name=collapse_spaces(raw.buyer_name),
        buyer_address=collapse_spaces(raw.buyer_address),
        buyer_gstin=buyer_gstin or None,
        invoice_number=printed_inv_no,
        invoice_number_norm=normalise_invoice_number(printed_inv_no),
        invoice_date=raw.invoice_date,
        financial_year=compute_financial_year(raw.invoice_date),
        place_of_supply_code=resolve_state_code(raw.place_of_supply_code),
        reverse_charge=raw.reverse_charge,
        taxable_total=round_money(raw.taxable_total),
        cgst_total=round_money(raw.cgst_total),
        sgst_utgst_total=round_money(raw.sgst_utgst_total),
        igst_total=round_money(raw.igst_total),
        cess_total=round_money(raw.cess_total),
        round_off=round_money(raw.round_off),
        grand_total=round_money(raw.grand_total),
        irn=collapse_spaces(raw.irn),
        line_items=tuple(normalise_line_item(li) for li in raw.line_items),
    )
