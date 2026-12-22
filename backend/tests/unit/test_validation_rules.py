from datetime import date
from decimal import Decimal

from app.validation.engine import has_escalation_trigger, has_open_errors, validate_invoice
from app.validation.rules import (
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
from app.validation.types import InvoiceData, LineItemData, ValidationContext

ORG_GSTIN = "27AAPFU0939F1ZV"
SUPPLIER_MH = "27AABCU9603R1ZN"
CTX = ValidationContext(organisation_gstin=ORG_GSTIN, today_ist=date(2026, 12, 21))


def _valid_invoice(**overrides: object) -> InvoiceData:
    defaults: dict[str, object] = {
        "is_tax_invoice": True,
        "supplier_name": "Bharat Components",
        "supplier_gstin": SUPPLIER_MH,
        "buyer_gstin": ORG_GSTIN,
        "invoice_number": "INV/2026/001",
        "invoice_number_norm": "INV/2026/001",
        "invoice_date": date(2026, 11, 5),
        "financial_year": "2026-27",
        "place_of_supply_code": "27",
        "taxable_total": Decimal("10000.00"),
        "cgst_total": Decimal("900.00"),
        "sgst_utgst_total": Decimal("900.00"),
        "igst_total": Decimal("0.00"),
        "cess_total": None,
        "round_off": Decimal("0.00"),
        "grand_total": Decimal("11800.00"),
        "line_items": (
            LineItemData(
                description="Cotton fabric",
                hsn_sac="5208",
                taxable_value=Decimal("10000.00"),
                cgst=Decimal("900.00"),
                sgst_utgst=Decimal("900.00"),
                line_total=Decimal("11800.00"),
            ),
        ),
    }
    defaults.update(overrides)
    return InvoiceData(**defaults)  # type: ignore[arg-type]


def test_valid_invoice_has_zero_issues() -> None:
    issues = validate_invoice(_valid_invoice(), CTX)
    assert issues == []
    assert has_open_errors(issues) is False
    assert has_escalation_trigger(issues) is False


def test_v0_not_tax_invoice_and_missing_required() -> None:
    inv = _valid_invoice(is_tax_invoice=False, supplier_name=None, line_items=())
    issues = rule_v0_required_fields(inv, CTX)
    fields = {i.field_path for i in issues}
    assert {"is_tax_invoice", "supplier_name", "line_items"} <= fields
    assert all(i.severity == "error" for i in issues)


def test_v1_gstin_pass_fail_skip() -> None:
    assert rule_v1_gstin_valid(_valid_invoice(), CTX) == []
    assert rule_v1_gstin_valid(_valid_invoice(supplier_gstin=None, buyer_gstin=None), CTX) == []
    issues = rule_v1_gstin_valid(_valid_invoice(supplier_gstin="27AAPFU0939F1ZW"), CTX)
    assert len(issues) == 1 and issues[0].rule_id == "V1"


def test_v2_invoice_number_pass_fail_skip() -> None:
    assert rule_v2_invoice_number(_valid_invoice(invoice_number="2026-27/INV/01"), CTX) == []
    assert rule_v2_invoice_number(_valid_invoice(invoice_number=None), CTX) == []
    assert len(rule_v2_invoice_number(_valid_invoice(invoice_number="A" * 17), CTX)) == 1
    assert len(rule_v2_invoice_number(_valid_invoice(invoice_number="INV 001"), CTX)) == 1
    assert len(rule_v2_invoice_number(_valid_invoice(invoice_number="INV#001"), CTX)) == 1


def test_v3_date_not_future() -> None:
    assert rule_v3_date_not_future(_valid_invoice(invoice_date=date(2026, 12, 21)), CTX) == []
    assert rule_v3_date_not_future(_valid_invoice(invoice_date=None), CTX) == []
    assert len(rule_v3_date_not_future(_valid_invoice(invoice_date=date(2026, 12, 22)), CTX)) == 1


def test_v4_lines_sum_to_taxable() -> None:
    assert rule_v4_lines_sum_to_taxable(_valid_invoice(), CTX) == []
    # Tolerance of ₹1.00 allowed
    inv_ok = _valid_invoice(taxable_total=Decimal("10001.00"))
    assert rule_v4_lines_sum_to_taxable(inv_ok, CTX) == []
    # Skips when any value is null
    inv_skip = _valid_invoice(line_items=(LineItemData(description="x", taxable_value=None),))
    assert rule_v4_lines_sum_to_taxable(inv_skip, CTX) == []
    # Fails outside tolerance
    inv_bad = _valid_invoice(taxable_total=Decimal("10005.00"))
    assert len(rule_v4_lines_sum_to_taxable(inv_bad, CTX)) == 1


def test_v5_grand_total() -> None:
    assert rule_v5_grand_total(_valid_invoice(), CTX) == []
    assert rule_v5_grand_total(_valid_invoice(grand_total=None), CTX) == []
    inv_bad = _valid_invoice(grand_total=Decimal("11900.00"))
    assert len(rule_v5_grand_total(inv_bad, CTX)) == 1


def test_v6_tax_type_warning() -> None:
    assert rule_v6_tax_type(_valid_invoice(), CTX) == []
    assert rule_v6_tax_type(_valid_invoice(place_of_supply_code=None), CTX) == []
    # Both kinds charged
    both = _valid_invoice(igst_total=Decimal("100.00"))
    assert len(rule_v6_tax_type(both, CTX)) == 1
    assert rule_v6_tax_type(both, CTX)[0].severity == "warning"
    # Inter-state with CGST/SGST
    inter_bad = _valid_invoice(place_of_supply_code="29")
    assert len(rule_v6_tax_type(inter_bad, CTX)) == 1
    # Intra-state with IGST
    intra_bad = _valid_invoice(
        cgst_total=Decimal("0.00"), sgst_utgst_total=Decimal("0.00"), igst_total=Decimal("1800.00")
    )
    assert len(rule_v6_tax_type(intra_bad, CTX)) == 1


def test_v7_cgst_equals_sgst() -> None:
    assert rule_v7_cgst_equals_sgst(_valid_invoice(), CTX) == []
    assert (
        rule_v7_cgst_equals_sgst(_valid_invoice(cgst_total=None, sgst_utgst_total=None), CTX) == []
    )
    assert (
        len(rule_v7_cgst_equals_sgst(_valid_invoice(sgst_utgst_total=Decimal("850.00")), CTX)) == 1
    )


def test_v8_hsn_sac() -> None:
    assert rule_v8_hsn_sac(_valid_invoice(), CTX) == []
    skip = _valid_invoice(line_items=(LineItemData(description="x", hsn_sac=None),))
    assert rule_v8_hsn_sac(skip, CTX) == []
    bad = _valid_invoice(line_items=(LineItemData(description="x", hsn_sac="123"),))
    assert len(rule_v8_hsn_sac(bad, CTX)) == 1


def test_v9_duplicate_does_not_trigger_escalation() -> None:
    dup_ctx = ValidationContext(
        organisation_gstin=ORG_GSTIN, today_ist=date(2026, 12, 21), duplicate_matches=("doc-1",)
    )
    issues = rule_v9_duplicate(_valid_invoice(), dup_ctx)
    assert len(issues) == 1 and issues[0].severity == "error"
    assert has_escalation_trigger(issues) is False
    # Skips when key incomplete
    assert rule_v9_duplicate(_valid_invoice(financial_year=None), dup_ctx) == []


def test_v10_buyer_matches_org() -> None:
    assert rule_v10_buyer_matches_org(_valid_invoice(), CTX) == []
    assert rule_v10_buyer_matches_org(_valid_invoice(buyer_gstin=None), CTX) == []
    assert len(rule_v10_buyer_matches_org(_valid_invoice(buyer_gstin=SUPPLIER_MH), CTX)) == 1


def test_v11_line_totals() -> None:
    assert rule_v11_line_totals(_valid_invoice(), CTX) == []
    skip = _valid_invoice(
        line_items=(
            LineItemData(description="x", taxable_value=Decimal("100.00"), line_total=None),
        )
    )
    assert rule_v11_line_totals(skip, CTX) == []
    bad = _valid_invoice(
        line_items=(
            LineItemData(
                description="x",
                taxable_value=Decimal("100.00"),
                cgst=Decimal("9.00"),
                sgst_utgst=Decimal("9.00"),
                line_total=Decimal("150.00"),
            ),
        )
    )
    assert len(rule_v11_line_totals(bad, CTX)) == 1
