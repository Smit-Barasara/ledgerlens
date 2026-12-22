from app.export.writers import escape_formula_cell, write_csv_bytes


def test_escape_formula_injection_prefixes() -> None:
    assert escape_formula_cell("=SUM(A1:A2)") == "'=SUM(A1:A2)"
    assert escape_formula_cell("+cmd|' /C calc'!A0") == "'+cmd|' /C calc'!A0"
    assert escape_formula_cell("-10+20") == "'-10+20"
    assert escape_formula_cell("@SUM(1,2)") == "'@SUM(1,2)"
    assert escape_formula_cell("\t=1") == "'\t=1"
    assert escape_formula_cell("\r=1") == "'\r=1"
    assert escape_formula_cell("Normal Supplier Name") == "Normal Supplier Name"
    assert escape_formula_cell(123.45) == 123.45


def test_write_csv_bytes_escapes_dangerous_cells() -> None:
    out = write_csv_bytes([("doc-1", '=HYPERLINK("http://evil")')], headers=("id", "supplier"))
    text = out.decode("utf-8-sig")
    assert "'=HYPERLINK" in text
