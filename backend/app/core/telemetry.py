"""Prometheus metrics definitions (no PII labels)."""

from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

HTTP_REQUESTS_TOTAL = Counter(
    "ledgerlens_http_requests_total",
    "Total HTTP requests",
    ["method", "route", "status_code"],
)

HTTP_REQUEST_DURATION_SECONDS = Histogram(
    "ledgerlens_http_request_duration_seconds",
    "HTTP request latency in seconds",
    ["method", "route"],
)

PIPELINE_DOCUMENTS_TOTAL = Counter(
    "ledgerlens_pipeline_documents_total",
    "Processed documents by final status",
    ["status"],
)

PIPELINE_MODEL_COST_USD = Counter(
    "ledgerlens_pipeline_model_cost_usd_total",
    "Cumulative model spend in USD",
    ["model"],
)

PIPELINE_ESCALATIONS_TOTAL = Counter(
    "ledgerlens_pipeline_escalations_total",
    "Documents escalated from primary to escalation model",
)


def render_metrics() -> tuple[bytes, str]:
    return generate_latest(), CONTENT_TYPE_LATEST
