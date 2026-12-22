import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, field_serializer


def _fmt_money(v: Decimal | None) -> str | None:
    return f"{v:.2f}" if v is not None else None


def _fmt_qty(v: Decimal | None) -> str | None:
    return f"{v:.3f}" if v is not None else None


class UploadDocumentResponse(BaseModel):
    id: uuid.UUID
    status: str
    duplicate: bool = False


class DocumentListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    original_name: str
    mime_type: str
    size_bytes: int
    page_count: int
    status: str
    version: int
    blocked_reason: str | None = None
    failure_code: str | None = None
    supplier_name: str | None = None
    supplier_gstin: str | None = None
    invoice_number: str | None = None
    invoice_date: date | None = None
    grand_total: str | None = None
    created_at: datetime
    updated_at: datetime


class DocumentListResponse(BaseModel):
    items: list[DocumentListItem]
    next_cursor: str | None = None


class FileUrlResponse(BaseModel):
    url: str
    expires_at: datetime


class IssueResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    rule_id: str
    rule_version: str
    severity: str
    field_path: str
    message: str


class LineItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    position: int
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

    @field_serializer(
        "discount", "taxable_value", "cgst", "sgst_utgst", "igst", "cess", "line_total"
    )
    def serialize_money(self, v: Decimal | None) -> str | None:
        return _fmt_money(v)

    @field_serializer("quantity", "unit_rate", "tax_rate")
    def serialize_qty(self, v: Decimal | None) -> str | None:
        return _fmt_qty(v)


class InvoiceDetailResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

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
    override_reason: str | None = None
    approved_by: uuid.UUID | None = None
    approved_at: datetime | None = None
    rejected_reason: str | None = None

    @field_serializer(
        "taxable_total",
        "cgst_total",
        "sgst_utgst_total",
        "igst_total",
        "cess_total",
        "round_off",
        "grand_total",
    )
    def serialize_money(self, v: Decimal | None) -> str | None:
        return _fmt_money(v)


class DocumentDetailResponse(BaseModel):
    id: uuid.UUID
    status: str
    version: int
    attempts: int
    original_name: str
    mime_type: str
    size_bytes: int
    page_count: int
    blocked_reason: str | None = None
    failure_code: str | None = None
    created_at: datetime
    updated_at: datetime
    invoice: InvoiceDetailResponse | None = None
    line_items: list[LineItemResponse] = []
    field_meta: dict[str, Any] = {}
    original_data: dict[str, Any] | None = None
    issues: list[IssueResponse] = []
