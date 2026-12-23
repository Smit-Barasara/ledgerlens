"""Evaluation scorer for the synthetic GST invoice dataset."""

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

AMOUNT_TOLERANCE = Decimal("0.01")
HEADER_TEXT_FIELDS = ("supplier_name", "supplier_gstin", "buyer_gstin", "invoice_number", "invoice_date", "place_of_supply_code")
HEADER_AMOUNT_FIELDS = ("taxable_total", "cgst_total", "sgst_utgst_total", "igst_total", "grand_total")


def _norm_text(value: object) -> str:
    if value is None:
        return ""
    return "".join(str(value).split()).upper()


def _to_dec(value: object) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value).replace(",", "").strip())
    except Exception:
        return None


def _amounts_match(pred: object, truth: object) -> bool:
    pd = _to_dec(pred)
    td = _to_dec(truth)
    if pd is None and td is None:
        return True
    if pd is None or td is None:
        return False
    return abs(pd - td) <= AMOUNT_TOLERANCE


def score_line_items(
    pred_lines: list[dict[str, Any]],
    truth_lines: list[dict[str, Any]],
) -> tuple[int, int, int]:
    """Greedy best pairing on normalised description and taxable value within ₹0.01."""
    matched_truth: set[int] = set()
    tp = 0
    for pl in pred_lines:
        p_desc = _norm_text(pl.get("description"))
        p_val = pl.get("taxable_value")
        for idx, tl in enumerate(truth_lines):
            if idx in matched_truth:
                continue
            if p_desc == _norm_text(tl.get("description")) and _amounts_match(
                p_val, tl.get("taxable_value")
            ):
                matched_truth.add(idx)
                tp += 1
                break
    fp = len(pred_lines) - tp
    fn = len(truth_lines) - tp
    return tp, fp, fn


@dataclass(frozen=True)
class EvalSummary:
    total_docs: int
    header_accuracy: float
    line_precision: float
    line_recall: float
    line_f1: float
    review_rate: float
    wrong_ready_field_rate: float
    p50_ms: float
    p95_ms: float
    total_cost_usd: float


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return ordered[idx]


def score_predictions(results: list[dict[str, Any]]) -> EvalSummary:
    header_correct = 0
    header_total = 0
    tp = fp = fn = 0
    review_count = 0
    ready_wrong = 0
    ready_total_fields = 0
    latencies: list[float] = []
    total_cost = 0.0

    for item in results:
        truth = item["label"]
        pred = item.get("prediction") or {}
        status = item.get("status", "NEEDS_REVIEW")
        latencies.append(float(item.get("latency_ms", 0)))
        total_cost += float(item.get("cost_usd", 0.0))

        if status != "READY":
            review_count += 1

        for field in HEADER_TEXT_FIELDS:
            ok = _norm_text(pred.get(field)) == _norm_text(truth.get(field))
            header_total += 1
            header_correct += int(ok)
            if status == "READY":
                ready_total_fields += 1
                ready_wrong += int(not ok)

        for field in HEADER_AMOUNT_FIELDS:
            ok = _amounts_match(pred.get(field), truth.get(field))
            header_total += 1
            header_correct += int(ok)
            if status == "READY":
                ready_total_fields += 1
                ready_wrong += int(not ok)

        dtp, dfp, dfn = score_line_items(pred.get("line_items") or [], truth.get("line_items") or [])
        tp += dtp
        fp += dfp
        fn += dfn

    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
    n = len(results) or 1

    return EvalSummary(
        total_docs=len(results),
        header_accuracy=header_correct / header_total if header_total else 0.0,
        line_precision=precision,
        line_recall=recall,
        line_f1=f1,
        review_rate=review_count / n,
        wrong_ready_field_rate=(ready_wrong / ready_total_fields) if ready_total_fields else 0.0,
        p50_ms=_percentile(latencies, 50),
        p95_ms=_percentile(latencies, 95),
        total_cost_usd=round(total_cost, 6),
    )
