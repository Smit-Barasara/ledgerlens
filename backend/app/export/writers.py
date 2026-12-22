"""CSV and XLSX export writers with spreadsheet formula-injection escaping."""

import csv
import io
from collections.abc import Iterable, Sequence
from typing import Any

FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")

EXPORT_COLUMNS: tuple[str, ...] = (
    "document_id",
    "invoice_number",
    "invoice_date",
    "financial_year",
    "supplier_name",
    "supplier_gstin",
    "buyer_gstin",
    "place_of_supply_code",
    "taxable_total",
    "cgst_total",
    "sgst_utgst_total",
    "igst_total",
    "cess_total",
    "round_off",
    "grand_total",
    "irn",
    "override_reason",
    "approved_at",
)


def escape_formula_cell(value: Any) -> Any:
    """Prefix dangerous text cells with a single quote to stop Excel/Sheets formula execution."""
    if isinstance(value, str) and value.startswith(FORMULA_PREFIXES):
        return f"'{value}"
    return value


def write_csv_bytes(
    rows: Iterable[Sequence[Any]], headers: Sequence[str] = EXPORT_COLUMNS
) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(headers)
    for row in rows:
        writer.writerow([escape_formula_cell("" if v is None else v) for v in row])
    return buf.getvalue().encode("utf-8-sig")


def write_xlsx_bytes(
    rows: Iterable[Sequence[Any]], headers: Sequence[str] = EXPORT_COLUMNS
) -> bytes:
    from openpyxl import Workbook

    wb = Workbook(write_only=True)
    ws = wb.create_sheet(title="Approved Invoices")
    ws.append(list(headers))
    for row in rows:
        ws.append([escape_formula_cell(v) for v in row])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
