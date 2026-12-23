import random
import sys
from decimal import Decimal
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from evals.generate import LAYOUTS, generate_invoice_record, render_invoice_pdf
from evals.run import main, run_groq_record
from evals.score import score_line_items, score_predictions

from app.pipeline.schema import ExtractionResult, Invoice, PageInput


def test_score_line_items_f1() -> None:
    truth = [
        {"description": "Cotton fabric", "taxable_value": "1000.00"},
        {"description": "LED Panel", "taxable_value": "500.00"},
    ]
    pred = [
        {"description": "cotton fabric", "taxable_value": "1000.01"},  # matches within ₹0.01
        {"description": "Extra bogus", "taxable_value": "10.00"},
    ]
    tp, fp, fn = score_line_items(pred, truth)
    assert (tp, fp, fn) == (1, 1, 1)


def test_score_predictions_metrics() -> None:
    summary = score_predictions(
        [
            {
                "status": "READY",
                "latency_ms": 120,
                "cost_usd": 0.001,
                "label": {
                    "supplier_name": "ACME",
                    "supplier_gstin": "27AAPFU0939F1ZV",
                    "buyer_gstin": "27AAPFU0939F1ZV",
                    "invoice_number": "INV/1",
                    "invoice_date": "2026-11-05",
                    "place_of_supply_code": "27",
                    "taxable_total": "100.00",
                    "cgst_total": "9.00",
                    "sgst_utgst_total": "9.00",
                    "igst_total": "0.00",
                    "grand_total": "118.00",
                    "line_items": [{"description": "Item A", "taxable_value": "100.00"}],
                },
                "prediction": {
                    "supplier_name": "ACME",
                    "supplier_gstin": "27AAPFU0939F1ZV",
                    "buyer_gstin": "27AAPFU0939F1ZV",
                    "invoice_number": "INV/1",
                    "invoice_date": "2026-11-05",
                    "place_of_supply_code": "27",
                    "taxable_total": "100.00",
                    "cgst_total": "9.00",
                    "sgst_utgst_total": "9.00",
                    "igst_total": "0.00",
                    "grand_total": "118.00",
                    "line_items": [{"description": "Item A", "taxable_value": "100.00"}],
                },
            }
        ]
    )
    assert summary.header_accuracy == 1.0
    assert summary.line_f1 == 1.0
    assert summary.review_rate == 0.0
    assert summary.wrong_ready_field_rate == 0.0


def test_groq_evaluation_uses_validation_and_token_pricing(tmp_path: Path) -> None:
    record = None
    for seed in range(10):
        candidate = generate_invoice_record(random.Random(seed), 0, LAYOUTS[0])
        if not candidate["deliberately_wrong_total"]:
            record = candidate
            break
    assert record is not None
    pdf_path = tmp_path / "invoice.pdf"
    render_invoice_pdf(record, pdf_path)
    record["pdf_path"] = str(pdf_path)

    class StubExtractor:
        def extract(
            self, pages: list[PageInput], failures: list[str] | None, model: str
        ) -> ExtractionResult:
            assert pages
            assert failures is None
            assert model == "qwen/qwen3.8-27b"
            return ExtractionResult(
                parsed=Invoice.model_validate(record["label"]),
                raw_output=record["label"],
                input_tokens=1000,
                output_tokens=1000,
                latency_ms=25,
                provider="groq",
                model=model,
                prompt_version="extract_v1",
            )

    result = run_groq_record(record, extractor=StubExtractor(), model="qwen/qwen3.8-27b")

    assert result["status"] == "READY"
    assert result["prediction"]["supplier_name"] == record["label"]["supplier_name"]
    assert result["cost_usd"] == float(Decimal("0.004800"))


def test_groq_escalation_retries_incomplete_output_but_flags_disagreement(
    tmp_path: Path,
) -> None:
    record = None
    for seed in range(10):
        candidate = generate_invoice_record(random.Random(seed), 0, LAYOUTS[0])
        if not candidate["deliberately_wrong_total"]:
            record = candidate
            break
    assert record is not None
    pdf_path = tmp_path / "invoice.pdf"
    render_invoice_pdf(record, pdf_path)
    record["pdf_path"] = str(pdf_path)
    incomplete_label = dict(record["label"])
    incomplete_label["supplier_name"] = None

    class StubExtractor:
        def __init__(self) -> None:
            self.failures: list[list[str] | None] = []

        def extract(
            self, pages: list[PageInput], failures: list[str] | None, model: str
        ) -> ExtractionResult:
            self.failures.append(failures)
            label = incomplete_label if len(self.failures) == 1 else record["label"]
            return ExtractionResult(
                parsed=Invoice.model_validate(label),
                raw_output=label,
                input_tokens=1000,
                output_tokens=1000,
                latency_ms=25,
                provider="groq",
                model=model,
                prompt_version="extract_v1",
            )

    extractor = StubExtractor()
    result = run_groq_record(
        record,
        extractor=extractor,
        model="qwen/qwen3.8-27b",
        escalation_model="qwen/qwen3.8-27b",
        escalate=True,
    )

    assert len(extractor.failures) == 2
    assert extractor.failures[0] is None
    assert extractor.failures[1]
    assert result["prediction"]["supplier_name"] == record["label"]["supplier_name"]
    assert result["status"] == "NEEDS_REVIEW"
    assert result["latency_ms"] == 50
    assert result["cost_usd"] == float(Decimal("0.009600"))


def test_groq_cli_requires_paid_confirmation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["run.py", "--mode", "groq", "--limit", "1"])

    with pytest.raises(SystemExit, match="--allow-paid"):
        main()


def test_groq_cli_requires_a_positive_document_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["run.py", "--mode", "groq-escalated", "--allow-paid"])

    with pytest.raises(SystemExit, match="--limit"):
        main()
