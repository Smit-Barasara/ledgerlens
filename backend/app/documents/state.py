"""Document state machine per docs/PRD.md section 7."""

from enum import StrEnum

from app.core.errors import AppError, ErrorCode


class DocumentStatus(StrEnum):
    UPLOADED = "UPLOADED"
    QUEUED = "QUEUED"
    PROCESSING = "PROCESSING"
    READY = "READY"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    FAILED = "FAILED"


ALLOWED_TRANSITIONS: dict[DocumentStatus, frozenset[DocumentStatus]] = {
    DocumentStatus.UPLOADED: frozenset({DocumentStatus.QUEUED, DocumentStatus.PROCESSING}),
    DocumentStatus.QUEUED: frozenset({DocumentStatus.PROCESSING}),
    DocumentStatus.PROCESSING: frozenset(
        {
            DocumentStatus.READY,
            DocumentStatus.NEEDS_REVIEW,
            DocumentStatus.QUEUED,
            DocumentStatus.FAILED,
        }
    ),
    DocumentStatus.FAILED: frozenset({DocumentStatus.QUEUED, DocumentStatus.REJECTED}),
    DocumentStatus.READY: frozenset(
        {
            DocumentStatus.READY,
            DocumentStatus.NEEDS_REVIEW,
            DocumentStatus.APPROVED,
            DocumentStatus.REJECTED,
        }
    ),
    DocumentStatus.NEEDS_REVIEW: frozenset(
        {
            DocumentStatus.READY,
            DocumentStatus.NEEDS_REVIEW,
            DocumentStatus.APPROVED,
            DocumentStatus.REJECTED,
        }
    ),
    DocumentStatus.APPROVED: frozenset(),
    DocumentStatus.REJECTED: frozenset(),
}

FINAL_STATUSES: frozenset[DocumentStatus] = frozenset(
    {DocumentStatus.APPROVED, DocumentStatus.REJECTED}
)

RETRYABLE_ERROR_CODES: frozenset[str] = frozenset(
    {"TIMEOUT", "CONNECTION_ERROR", "RATE_LIMIT_429", "UPSTREAM_5XX", "STORAGE_OUTAGE"}
)

PERMANENT_ERROR_CODES: frozenset[str] = frozenset(
    {"CORRUPT_FILE", "UNSUPPORTED_CONTENT", "MODEL_REFUSAL", "INVALID_OUTPUT"}
)

MAX_PROCESSING_ATTEMPTS = 3


def can_transition(current: str, target: str) -> bool:
    try:
        src = DocumentStatus(current)
        dst = DocumentStatus(target)
    except ValueError:
        return False
    return dst in ALLOWED_TRANSITIONS[src]


def assert_transition(current: str, target: str) -> None:
    if not can_transition(current, target):
        raise AppError(
            ErrorCode.INVALID_STATE,
            f"Cannot transition document from {current} to {target}.",
        )


def can_delete(current: str) -> bool:
    return current != DocumentStatus.PROCESSING.value
