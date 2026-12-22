"""Reproducible evaluation runner. Defaults to regex baseline; blocks paid calls unless opted in."""

import argparse
import json
import re
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

from evals.generate import DATA_DIR, generate_dataset
from evals.score import score_predictions

REPORTS_DIR = Path(__file__).resolve().parent / "reports"

_PATTERNS = {
    "supplier_gstin": re.compile(r"Supplier GSTIN:\s*([0-9A-Z]{15})"),
    "buyer_gstin": re.compile(r"Buyer GSTIN:\s*([0-9A-Z]{15})"),
    "supplier_name": re.compile(r"Supplier:\s*(.+)"),
    "invoice_number": re.compile(r"Invoice No:\s*([A-Za-z0-9\-/]+)"),
    "invoice_date": re.compile(r"Invoice Date:\s*(\d{4}-\d{2}-\d{2})"),
    "place_of_supply_code": re.compile(r"Place of Supply:\s*(\d{2})"),
    "taxable_total": re.compile(r"Taxable Total:\s*([0-9]+\.[0-9]{2})"),
    "cgst_total": re.compile(r"CGST:\s*([0-9]+\.[0-9]{2})"),
    "sgst_utgst_total": re.compile(r"SGST:\s*([0-9]+\.[0-9]{2})"),
    "igst_total": re.compile(r"IGST:\s*([0-9]+\.[0-9]{2})"),
    "grand_total": re.compile(r"Grand Total:\s*([0-9]+\.[0-9]{2})"),
}


def run_regex_baseline(pdf_bytes: bytes) -> dict[str, Any]:
    from app.pipeline.text import extract_pdf_text

    text = "\n".join(p.text for p in extract_pdf_text(pdf_bytes))
    out: dict[str, Any] = {"line_items": []}
    for field, pat in _PATTERNS.items():
        match = pat.search(text)
        out[field] = match.group(1).strip() if match else None
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="Run LedgerLens evaluation.")
    parser.add_argument("--mode", choices=["regex", "claude-haiku", "claude-escalated"], default="regex")
    parser.add_argument("--allow-paid", action="store_true", help="Explicitly confirm paid Claude API spend.")
    parser.add_argument("--manifest", type=Path, default=DATA_DIR / "manifest.json")
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()

    if args.mode.startswith("claude") and not args.allow_paid:
        raise SystemExit("Refusing to call paid Claude API without --allow-paid.")

    if not args.manifest.exists():
        generate_dataset(out_dir=args.manifest.parent)

    records: list[dict[str, Any]] = json.loads(args.manifest.read_text(encoding="utf-8"))
    if args.limit > 0:
        records = records[: args.limit]

    results: list[dict[str, Any]] = []
    for rec in records:
        pdf_bytes = Path(rec["pdf_path"]).read_bytes()
        t0 = time.monotonic()
        if args.mode == "regex":
            pred = run_regex_baseline(pdf_bytes)
            latency_ms = (time.monotonic() - t0) * 1000
            status = "NEEDS_REVIEW"
            cost_usd = 0.0
        else:
            raise SystemExit("Paid Claude runner requires ANTHROPIC_API_KEY and explicit user approval.")
        results.append(
            {
                "id": rec["id"],
                "split": rec["split"],
                "label": rec["label"],
                "prediction": pred,
                "status": status,
                "latency_ms": latency_ms,
                "cost_usd": cost_usd,
            }
        )

    summary = score_predictions(results)
    holdout_summary = score_predictions([r for r in results if r["split"] == "holdout"])
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    report = {
        "mode": args.mode,
        "overall": asdict(summary),
        "holdout": asdict(holdout_summary),
        "disclaimer": (
            "Synthetic results do not prove real-world accuracy. "
            "Add 30 phone-photographed printed synthetic invoices and report separately."
        ),
    }
    json_path = REPORTS_DIR / f"eval_{args.mode}.json"
    md_path = REPORTS_DIR / f"eval_{args.mode}.md"
    json_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    md_path.write_text(
        "\n".join(
            [
                f"# LedgerLens Evaluation Report ({args.mode})",
                "",
                f"> {report['disclaimer']}",
                "",
                "| Metric | Overall | Holdout |",
                "|---|---|---|",
                f"| Documents | {summary.total_docs} | {holdout_summary.total_docs} |",
                f"| Header accuracy | {summary.header_accuracy:.1%} | {holdout_summary.header_accuracy:.1%} |",
                f"| Line item F1 | {summary.line_f1:.1%} | {holdout_summary.line_f1:.1%} |",
                f"| Review rate | {summary.review_rate:.1%} | {holdout_summary.review_rate:.1%} |",
                f"| Wrong READY fields | {summary.wrong_ready_field_rate:.2%} | {holdout_summary.wrong_ready_field_rate:.2%} |",
                f"| Latency p50 / p95 (ms) | {summary.p50_ms:.1f} / {summary.p95_ms:.1f} | {holdout_summary.p50_ms:.1f} / {holdout_summary.p95_ms:.1f} |",
                f"| Total cost (USD) | ${summary.total_cost_usd:.4f} | ${holdout_summary.total_cost_usd:.4f} |",
                "",
            ]
        ),
        encoding="utf-8",
    )
    print(f"Wrote {json_path} and {md_path}")


if __name__ == "__main__":
    main()
