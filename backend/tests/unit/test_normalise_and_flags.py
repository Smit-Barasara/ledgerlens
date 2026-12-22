from datetime import date
from decimal import Decimal

from app.pipeline.confidence import compute_field_meta, has_flagged_required_field
from app.pipeline.normalise import (
    compute_financial_year,
    normalise_invoice,
    normalise_invoice_number,
    round_money,
    round_qty,
)
from app.pipeline.schema import Invoice, LineItem
from app.validation.types import Issue


def test_financial_year_indian_april_boundary() -> None:
    assert compute_financial_year(date(2026, 3, 31)) == "2025-26"
    assert compute_financial_year(date(2026, 4, 1)) == "2026-27"
    assert compute_financial_year(date(2027, 1, 15)) == "2026-27"
    assert compute_financial_year(None) is None


def test_rounding_money_vs_qty() -> None:
    # Half-up rounding for money (2 places)
    assert round_money(Decimal("10.005")) == Decimal("10.01")
    assert round_money(Decimal("10.014")) == Decimal("10.01")
    # Qty retains 3 decimal places
    assert round_qty(Decimal("1.2345")) == Decimal("1.235")


def test_normalise_preserves_printed_invoice_number() -> None:
    raw = Invoice(
        supplier_name="  Bharat   Components  ",
        supplier_gstin="27 aabcu 9603r1zn",
        invoice_number="inv / 01",
        invoice_date=date(2026, 11, 5),
        place_of_supply_code="Maharashtra",
        taxable_total=Decimal("100.005"),
        line_items=[LineItem(description="  Item   A  ", quantity=Decimal("2.500"))],
    )
    norm = normalise_invoice(raw)
    assert norm.supplier_name == "Bharat Components"
    assert norm.supplier_gstin == "27AABCU9603R1ZN"
    assert norm.invoice_number == "inv / 01"
    assert norm.invoice_number_norm == normalise_invoice_number("inv / 01") == "INV/01"
    assert norm.place_of_supply_code == "27"
    assert norm.taxable_total == Decimal("100.01")
    assert norm.financial_year == "2026-27"


def test_field_flags_and_edited_clears_first_three() -> None:
    inv = normalise_invoice(
        Invoice(
            supplier_name="ACME",
            supplier_gstin="27AABCU9603R1ZN",
            buyer_gstin=None,
            invoice_number="INV/1",
            invoice_date=date(2026, 11, 5),
            taxable_total=Decimal("100.00"),
            grand_total=Decimal("118.00"),
        )
    )
    other = normalise_invoice(
        Invoice(
            supplier_name="ACME",
            supplier_gstin="27AABCU9603R1ZN",
            invoice_number="INV/2",
            invoice_date=date(2026, 11, 5),
            taxable_total=Decimal("100.00"),
            grand_total=Decimal("118.00"),
        )
    )
    issues = [Issue("V2", "v1", "error", "invoice_number", "Bad number")]
    meta = compute_field_meta(
        invoice=inv,
        issues=issues,
        source_text="Invoice No INV/1 Date 05/11/2026 Total 118.00",
        previous_invoice=other,
    )
    assert "MISSING" in meta["buyer_gstin"]["flags"]
    assert "NOT_IN_TEXT" in meta["supplier_gstin"]["flags"]
    assert "MODELS_DISAGREE" in meta["invoice_number"]["flags"]
    assert "RULE_FAILED" in meta["invoice_number"]["flags"]
    assert has_flagged_required_field(meta) is True

    # If invoice_number was edited, first 3 flags clear while RULE_FAILED stays.
    edited_meta = compute_field_meta(
        invoice=inv,
        issues=issues,
        source_text="unrelated",
        previous_invoice=other,
        existing_meta={"invoice_number": {"flags": [], "edited": True}},
    )
    assert edited_meta["invoice_number"]["flags"] == ["RULE_FAILED"]
    assert edited_meta["invoice_number"]["edited"] is True
