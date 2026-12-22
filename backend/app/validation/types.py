"""Pure validation types. Zero DB, network, or system clock access."""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Literal

Severity = Literal["error", "warning"]

TOLERANCE = Decimal("1.00")
RULE_VERSION = "v1"


@dataclass(frozen=True)
class Issue:
    rule_id: str
    rule_version: str
    severity: Severity
    field_path: str
    message: str


@dataclass(frozen=True)
class LineItemData:
    description: str | None = None
    hsn_sac: str | None = None
    quantity: Decimal | None = None
    unit: str | None = None
    unit_rate: Decimal | None = None
    discount: Decimal | None = None
    taxable_value: Decimal | None = None
    tax_rate: Decimal | None = None
    cgst: Decimal | None = None
    sgst_utgst: Decimal | None = None
    igst: Decimal | None = None
    cess: Decimal | None = None
    line_total: Decimal | None = None


@dataclass(frozen=True)
class InvoiceData:
    is_tax_invoice: bool = True
    supplier_name: str | None = None
    supplier_address: str | None = None
    supplier_gstin: str | None = None
    buyer_name: str | None = None
    buyer_address: str | None = None
    buyer_gstin: str | None = None
    invoice_number: str | None = None
    invoice_number_norm: str | None = None
    invoice_date: date | None = None
    financial_year: str | None = None
    place_of_supply_code: str | None = None
    reverse_charge: bool | None = None
    taxable_total: Decimal | None = None
    cgst_total: Decimal | None = None
    sgst_utgst_total: Decimal | None = None
    igst_total: Decimal | None = None
    cess_total: Decimal | None = None
    round_off: Decimal | None = None
    grand_total: Decimal | None = None
    irn: str | None = None
    line_items: tuple[LineItemData, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class ValidationContext:
    organisation_gstin: str
    today_ist: date
    duplicate_matches: tuple[str, ...] = ()
