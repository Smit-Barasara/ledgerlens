from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field


class LineItem(BaseModel):
    description: str | None = None
    hsn_sac: str | None = None
    quantity: Decimal | None = None
    unit: str | None = None
    unit_rate: Decimal | None = None
    discount: Decimal | None = None
    taxable_value: Decimal | None = None
    tax_rate: Decimal | None = None  # total percent
    cgst: Decimal | None = None
    sgst_utgst: Decimal | None = None
    igst: Decimal | None = None
    cess: Decimal | None = None
    line_total: Decimal | None = None


class Invoice(BaseModel):
    is_tax_invoice: bool = True
    supplier_name: str | None = None
    supplier_address: str | None = None
    supplier_gstin: str | None = None
    buyer_name: str | None = None
    buyer_address: str | None = None
    buyer_gstin: str | None = None
    invoice_number: str | None = None
    invoice_date: date | None = None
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
    line_items: list[LineItem] = Field(default_factory=list)


REQUIRED_HEADER_FIELDS: tuple[str, ...] = (
    "supplier_name",
    "supplier_gstin",
    "buyer_gstin",
    "invoice_number",
    "invoice_date",
    "taxable_total",
    "grand_total",
)


@dataclass(frozen=True)
class PageInput:
    page_number: int
    png_bytes: bytes
    text: str


@dataclass(frozen=True)
class ExtractionResult:
    parsed: Invoice | None
    raw_output: dict[str, Any] | None
    input_tokens: int
    output_tokens: int
    latency_ms: int
    provider: str
    model: str
    prompt_version: str
    error_code: str | None = None
