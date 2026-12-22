import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from evals.score import score_line_items, score_predictions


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
