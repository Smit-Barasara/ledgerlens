"""Synthetic GST invoice dataset generator per docs/PRD.md section 16."""

import argparse
import io
import json
import random
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from PIL import Image, ImageFilter

from app.validation.gstin import compute_gstin_check_char

DATA_DIR = Path(__file__).resolve().parent / "data"

SUPPLIERS = [
    ("Bharat Components Pvt Ltd", "27", "AABCU9603R1Z"),
    ("Kaveri Fabrics LLP", "29", "AADCK4421M1Z"),
    ("Narmada Plastics India", "24", "ABCFN7710E1Z"),
    ("Vindhya Electricals", "07", "AAACV2098L1Z"),
    ("Godavari Paper Mills", "36", "AABCG5512P1Z"),
    ("Coromandel Steel Works", "33", "AAACC8832K1Z"),
]

BUYER_GSTIN = "27AAPFU0939F1ZV"
BUYER_NAME = "Acme Textiles Pvt Ltd"
ITEMS = [
    ("Cotton fabric roll", "5208", Decimal("18")),
    ("Polyester yarn cone", "5402", Decimal("12")),
    ("Industrial fasteners", "7318", Decimal("18")),
    ("Corrugated packing box", "4819", Decimal("12")),
    ("LED panel light 24W", "9405", Decimal("18")),
    ("Thermal printer roll", "4811", Decimal("18")),
    ("Safety gloves pair", "6116", Decimal("5")),
    ("Copper cable 2.5mm", "8544", Decimal("18")),
]

# 12 distinct layout configs; layouts 8-11 are the held-out split (4 layouts).
LAYOUTS = [
    {"id": f"layout_{i:02d}", "header_align": "left" if i % 2 == 0 else "center", "accent": i % 4}
    for i in range(12)
]
HELD_OUT_LAYOUT_IDS = {f"layout_{i:02d}" for i in range(8, 12)}


def _q2(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _build_gstin(state: str, pan_part: str) -> str:
    prefix = f"{state}{pan_part}"
    return prefix + compute_gstin_check_char(prefix)


def generate_invoice_record(rng: random.Random, idx: int, layout: dict[str, Any]) -> dict[str, Any]:
    supplier_name, state, pan_part = rng.choice(SUPPLIERS)
    supplier_gstin = _build_gstin(state, pan_part)
    pos_code = state if rng.random() < 0.65 else rng.choice(["27", "29", "24", "07", "33"])
    intra_state = supplier_gstin[:2] == pos_code

    inv_date = date(2026, 4, 1) + timedelta(days=rng.randint(0, 240))
    inv_no = f"INV/{26}/{idx + 1:04d}"
    n_lines = rng.randint(1, 5)
    deliberately_wrong = rng.random() < 0.12

    lines: list[dict[str, Any]] = []
    taxable_total = Decimal("0.00")
    cgst_total = Decimal("0.00")
    sgst_total = Decimal("0.00")
    igst_total = Decimal("0.00")

    for _ in range(n_lines):
        desc, hsn, rate = rng.choice(ITEMS)
        qty = Decimal(rng.randint(1, 50))
        unit_rate = _q2(Decimal(rng.uniform(100, 2500)))
        taxable = _q2(qty * unit_rate)
        if intra_state:
            half_tax = _q2(taxable * rate / Decimal("200"))
            cgst, sgst, igst = half_tax, half_tax, Decimal("0.00")
        else:
            cgst, sgst = Decimal("0.00"), Decimal("0.00")
            igst = _q2(taxable * rate / Decimal("100"))
        line_total = _q2(taxable + cgst + sgst + igst)

        taxable_total += taxable
        cgst_total += cgst
        sgst_total += sgst
        igst_total += igst

        lines.append(
            {
                "description": desc,
                "hsn_sac": hsn,
                "quantity": f"{qty:.3f}",
                "unit": "NOS",
                "unit_rate": f"{unit_rate:.3f}",
                "discount": "0.00",
                "taxable_value": f"{taxable:.2f}",
                "tax_rate": f"{rate:.3f}",
                "cgst": f"{cgst:.2f}",
                "sgst_utgst": f"{sgst:.2f}",
                "igst": f"{igst:.2f}",
                "cess": "0.00",
                "line_total": f"{line_total:.2f}",
            }
        )

    grand_total = _q2(taxable_total + cgst_total + sgst_total + igst_total)
    if deliberately_wrong:
        grand_total = _q2(grand_total + Decimal(rng.choice([10, 50, 100, -25])))

    return {
        "id": f"syn_{idx:04d}",
        "layout_id": layout["id"],
        "split": "holdout" if layout["id"] in HELD_OUT_LAYOUT_IDS else "train",
        "deliberately_wrong_total": deliberately_wrong,
        "multi_page": n_lines >= 4 and rng.random() < 0.35,
        "label": {
            "is_tax_invoice": True,
            "supplier_name": supplier_name,
            "supplier_gstin": supplier_gstin,
            "buyer_name": BUYER_NAME,
            "buyer_gstin": BUYER_GSTIN,
            "invoice_number": inv_no,
            "invoice_date": inv_date.isoformat(),
            "place_of_supply_code": pos_code,
            "taxable_total": f"{taxable_total:.2f}",
            "cgst_total": f"{cgst_total:.2f}",
            "sgst_utgst_total": f"{sgst_total:.2f}",
            "igst_total": f"{igst_total:.2f}",
            "cess_total": "0.00",
            "round_off": "0.00",
            "grand_total": f"{grand_total:.2f}",
            "line_items": lines,
        },
    }


def render_invoice_pdf(record: dict[str, Any], out_path: Path) -> None:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    lbl = record["label"]
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    w, h = A4

    def draw_header(page_no: int) -> float:
        y = h - 48
        c.setFont("Helvetica-Bold", 16)
        c.drawString(40, y, f"TAX INVOICE (Page {page_no})")
        y -= 24
        c.setFont("Helvetica-Bold", 11)
        c.drawString(40, y, f"Supplier: {lbl['supplier_name']}")
        c.setFont("Helvetica", 10)
        c.drawString(40, y - 14, f"Supplier GSTIN: {lbl['supplier_gstin']}")
        c.drawString(330, y, f"Invoice No: {lbl['invoice_number']}")
        c.drawString(330, y - 14, f"Invoice Date: {lbl['invoice_date']}")
        c.drawString(330, y - 28, f"Place of Supply: {lbl['place_of_supply_code']}")
        c.drawString(40, y - 34, f"Buyer: {lbl['buyer_name']}")
        c.drawString(40, y - 48, f"Buyer GSTIN: {lbl['buyer_gstin']}")
        return y - 78

    lines = lbl["line_items"]
    split_at = 2 if record["multi_page"] and len(lines) > 2 else len(lines)
    chunks = [lines[:split_at]]
    if split_at < len(lines):
        chunks.append(lines[split_at:])

    for page_idx, chunk in enumerate(chunks, start=1):
        y = draw_header(page_idx)
        c.setFont("Helvetica-Bold", 9)
        c.drawString(40, y, "Description")
        c.drawString(240, y, "HSN")
        c.drawString(300, y, "Taxable")
        c.drawString(380, y, "CGST/IGST")
        c.drawString(470, y, "Total")
        y -= 16
        c.setFont("Helvetica", 9)
        for li in chunk:
            tax_disp = li["igst"] if Decimal(li["igst"]) > 0 else f"{li['cgst']}+{li['sgst_utgst']}"
            c.drawString(40, y, li["description"][:34])
            c.drawString(240, y, li["hsn_sac"])
            c.drawString(300, y, li["taxable_value"])
            c.drawString(380, y, tax_disp)
            c.drawString(470, y, li["line_total"])
            y -= 16

        if page_idx == len(chunks):
            y -= 16
            c.setFont("Helvetica-Bold", 10)
            c.drawString(300, y, f"Taxable Total: {lbl['taxable_total']}")
            c.drawString(300, y - 14, f"CGST: {lbl['cgst_total']}  SGST: {lbl['sgst_utgst_total']}")
            c.drawString(300, y - 28, f"IGST: {lbl['igst_total']}")
            c.drawString(300, y - 46, f"Grand Total: {lbl['grand_total']}")
        c.showPage()

    c.save()
    out_path.write_bytes(buf.getvalue())


def maybe_augment_image(png_bytes: bytes, rng: random.Random) -> bytes:
    """Apply subtle rotation/blur to simulate scanned invoices."""
    img = Image.open(io.BytesIO(png_bytes)).convert("RGB")
    if rng.random() < 0.35:
        img = img.rotate(rng.uniform(-2.5, 2.5), expand=True, fillcolor="white")
    if rng.random() < 0.25:
        img = img.filter(ImageFilter.GaussianBlur(radius=rng.uniform(0.3, 0.9)))
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


def generate_dataset(count: int = 500, seed: int = 42, out_dir: Path = DATA_DIR) -> list[dict[str, Any]]:
    rng = random.Random(seed)
    pdf_dir = out_dir / "pdfs"
    pdf_dir.mkdir(parents=True, exist_ok=True)

    # First 100 use the 4 held-out layouts (25 each); remaining 400 use the 8 train layouts.
    holdout_layouts = [ly for ly in LAYOUTS if ly["id"] in HELD_OUT_LAYOUT_IDS]
    train_layouts = [ly for ly in LAYOUTS if ly["id"] not in HELD_OUT_LAYOUT_IDS]
    holdout_count = min(100, count // 5)

    manifest: list[dict[str, Any]] = []
    for idx in range(count):
        if idx < holdout_count:
            layout = holdout_layouts[idx % len(holdout_layouts)]
        else:
            layout = train_layouts[idx % len(train_layouts)]
        rec = generate_invoice_record(rng, idx, layout)
        pdf_path = pdf_dir / f"{rec['id']}.pdf"
        render_invoice_pdf(rec, pdf_path)
        rec["pdf_path"] = str(pdf_path)
        manifest.append(rec)

    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate synthetic GST invoices.")
    parser.add_argument("--count", type=int, default=500)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out", type=Path, default=DATA_DIR)
    args = parser.parse_args()
    records = generate_dataset(count=args.count, seed=args.seed, out_dir=args.out)
    holdout = sum(1 for r in records if r["split"] == "holdout")
    print(f"Generated {len(records)} synthetic invoices ({holdout} holdout) at {args.out}")


if __name__ == "__main__":
    main()
