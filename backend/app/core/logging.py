import logging
from collections.abc import MutableMapping
from contextvars import ContextVar
from typing import Any

import structlog

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)
org_id_log_var: ContextVar[str | None] = ContextVar("org_id_log", default=None)
document_id_log_var: ContextVar[str | None] = ContextVar("document_id_log", default=None)
task_id_log_var: ContextVar[str | None] = ContextVar("task_id_log", default=None)


def _inject_context(
    logger: Any, method_name: str, event_dict: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    for key, var in (
        ("request_id", request_id_var),
        ("org_id", org_id_log_var),
        ("document_id", document_id_log_var),
        ("task_id", task_id_log_var),
    ):
        value = var.get()
        if value is not None:
            event_dict[key] = value
    return event_dict


def configure_logging(level: int = logging.INFO) -> None:
    """Configure JSON structured logging without PII."""
    logging.basicConfig(level=level, format="%(message)s")
    structlog.configure(
        processors=[
            structlog.stdlib.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            _inject_context,
            structlog.processors.JSONRenderer(),
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )


def get_logger(name: str) -> Any:
    return structlog.get_logger(name)
