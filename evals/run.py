"""Reproducible evaluation runner. Defaults to regex baseline; blocks paid calls unless opted in."""

import argparse
import json
import re
import sys
import time
from dataclasses import asdict
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from evals.generate import DATA_DIR, generate_dataset  # noqa: E402
from evals.score import score_predictions  # noqa: E402

from app.pipeline.extractor import Extractor  # noqa: E402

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


def run_groq_record(
    record: dict[str, Any],
    *,
    extractor: Extractor,
    model: str,
    escalation_model: str | None = None,
    escalate: bool = False,
) -> dict[str, Any]:
    from evals.generate import BUYER_GSTIN

    from app.pipeline.budget import calculate_cost_usd
    from app.pipeline.confidence import compute_field_meta, has_flagged_required_field
    from app.pipeline.images import render_pages_to_png
    from app.pipeline.normalise import normalise_invoice
    from app.pipeline.schema import REQUIRED_HEADER_FIELDS, PageInput
    from app.pipeline.text import extract_pdf_text
    from app.validation.engine import has_escalation_trigger, validate_invoice
    from app.validation.types import InvoiceData, Issue, ValidationContext

    pdf_bytes = Path(record["pdf_path"]).read_bytes()
    text_pages = extract_pdf_text(pdf_bytes)
    image_pages = render_pages_to_png(pdf_bytes, "application/pdf")
    if len(text_pages) != len(image_pages):
        raise ValueError(f"PDF page count mismatch for {record['id']}.")
    pages = [
        PageInput(page_number=index, png_bytes=image_pages[index - 1], text=page.text)
        for index, page in enumerate(text_pages, start=1)
    ]

    def evaluate_invoice(parsed: Any | None) -> tuple[InvoiceData | None, list[Issue]]:
        if parsed is None:
            return None, []
        invoice = normalise_invoice(parsed)
        context = ValidationContext(
            organisation_gstin=BUYER_GSTIN,
            today_ist=date.fromisoformat(record["label"]["invoice_date"]) + timedelta(days=1),
        )
        return invoice, validate_invoice(invoice, context)

    def missing_required_count(invoice: InvoiceData) -> int:
        missing = sum(
            getattr(invoice, field) is None
            or (isinstance(getattr(invoice, field), str) and not getattr(invoice, field).strip())
            for field in REQUIRED_HEADER_FIELDS
        )
        if not any(
            item.description and item.taxable_value is not None for item in invoice.line_items
        ):
            missing += 1
        return missing

    primary = extractor.extract(pages, None, model)
    attempts = [(primary, model)]
    total_latency_ms = primary.latency_ms
    chosen_invoice, chosen_issues = evaluate_invoice(primary.parsed)
    chosen_result = primary
    other_invoice: InvoiceData | None = None
    if escalate and (primary.parsed is None or has_escalation_trigger(chosen_issues)):
        failure_notes = (
            [
                f"{issue.rule_id}: {issue.message}"
                for issue in chosen_issues
                if issue.severity == "error"
            ]
            if primary.parsed is not None
            else ["Previous output was invalid or incomplete."]
        )
        requested_escalation_model = escalation_model or model
        secondary = extractor.extract(pages, failure_notes, requested_escalation_model)
        attempts.append((secondary, requested_escalation_model))
        total_latency_ms += secondary.latency_ms
        second_invoice, second_issues = evaluate_invoice(secondary.parsed)
        if chosen_invoice is None:
            chosen_invoice, chosen_issues, chosen_result = (
                second_invoice,
                second_issues,
                secondary,
            )
        elif second_invoice is not None:
            score_first = (
                sum(issue.severity == "error" for issue in chosen_issues),
                missing_required_count(chosen_invoice),
            )
            score_second = (
                sum(issue.severity == "error" for issue in second_issues),
                missing_required_count(second_invoice),
            )
            if score_second < score_first:
                other_invoice = chosen_invoice
                chosen_invoice, chosen_issues, chosen_result = (
                    second_invoice,
                    second_issues,
                    secondary,
                )
            else:
                other_invoice = second_invoice

    prediction = (
        chosen_result.parsed.model_dump(mode="json")
        if chosen_invoice is not None and chosen_result.parsed is not None
        else {}
    )
    status = "NEEDS_REVIEW"
    if chosen_invoice is not None:
        source_text = "\n".join(page.text for page in text_pages)
        field_meta = compute_field_meta(
            invoice=chosen_invoice,
            issues=chosen_issues,
            source_text=source_text,
            previous_invoice=other_invoice,
        )
        if not any(issue.severity == "error" for issue in chosen_issues) and not (
            has_flagged_required_field(field_meta)
        ):
            status = "READY"

    total_cost = sum(
        (
            calculate_cost_usd(requested_model, result.input_tokens, result.output_tokens)
            for result, requested_model in attempts
        ),
        start=Decimal("0"),
    )
    return {
        "id": record["id"],
        "split": record["split"],
        "label": record["label"],
        "prediction": prediction,
        "status": status,
        "latency_ms": total_latency_ms,
        "cost_usd": float(total_cost),
        "error_code": chosen_result.error_code,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run LedgerLens evaluation.")
    parser.add_argument(
        "--mode",
        choices=["regex", "claude-haiku", "claude-escalated", "groq", "groq-escalated"],
        default="regex",
    )
    parser.add_argument(
        "--allow-paid", action="store_true", help="Explicitly confirm paid model API spend."
    )
    parser.add_argument("--manifest", type=Path, default=DATA_DIR / "manifest.json")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--split", choices=["all", "train", "holdout"], default="all")
    parser.add_argument("--model", help="Override the configured Groq model.")
    args = parser.parse_args()

    if args.mode.startswith("claude") and not args.allow_paid:
        raise SystemExit("Refusing to call paid Claude API without --allow-paid.")
    groq_mode = args.mode in {"groq", "groq-escalated"}
    if groq_mode and not args.allow_paid:
        raise SystemExit("Refusing to call paid Groq API without --allow-paid.")
    if groq_mode and args.limit <= 0:
        raise SystemExit("Set --limit to a positive number before running a paid Groq evaluation.")

    extractor = None
    model = args.model
    escalation_model = None
    if groq_mode:
        from app.core.config import Settings
        from app.pipeline.budget import load_pricing
        from app.pipeline.extractor import GroqExtractor

        settings = Settings()
        if not settings.groq_api_key.strip():
            raise SystemExit("Set GROQ_API_KEY in the environment or local .env file.")
        model = model or settings.groq_model_primary
        escalation_model = settings.groq_model_escalation
        prices = load_pricing()
        models_to_price = {model}
        if args.mode == "groq-escalated":
            models_to_price.add(escalation_model)
        for requested_model in models_to_price:
            if requested_model not in prices:
                raise SystemExit(f"No pricing configured for Groq model {requested_model!r}.")
        extractor = GroqExtractor(api_key=settings.groq_api_key)

    if not args.manifest.exists():
        generate_dataset(out_dir=args.manifest.parent)

    records: list[dict[str, Any]] = json.loads(args.manifest.read_text(encoding="utf-8"))
    if args.split != "all":
        records = [record for record in records if record["split"] == args.split]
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
            error_code = None
        elif groq_mode:
            assert extractor is not None and model is not None
            results.append(
                run_groq_record(
                    rec,
                    extractor=extractor,
                    model=model,
                    escalation_model=escalation_model,
                    escalate=args.mode == "groq-escalated",
                )
            )
            continue
        else:
            raise SystemExit(
                "Paid Claude runner requires ANTHROPIC_API_KEY and explicit user approval."
            )
        results.append(
            {
                "id": rec["id"],
                "split": rec["split"],
                "label": rec["label"],
                "prediction": pred,
                "status": status,
                "latency_ms": latency_ms,
                "cost_usd": cost_usd,
                "error_code": error_code,
            }
        )

    summary = score_predictions(results)
    holdout_summary = score_predictions([r for r in results if r["split"] == "holdout"])
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    report = {
        "mode": args.mode,
        "model": model,
        "escalation_model": escalation_model if args.mode == "groq-escalated" else None,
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
