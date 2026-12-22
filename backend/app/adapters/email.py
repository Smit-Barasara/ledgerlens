from dataclasses import dataclass
from typing import Protocol

from app.core.config import Settings
from app.core.logging import get_logger

logger = get_logger(__name__)


@dataclass(frozen=True)
class EmailMessage:
    to: str
    subject: str
    action_url: str
    kind: str  # "invite" | "password_reset"


class EmailAdapter(Protocol):
    def send(self, message: EmailMessage) -> None: ...


class ConsoleEmailAdapter:
    """Local-only email adapter that prints the action link without logging recipient PII."""

    def send(self, message: EmailMessage) -> None:
        logger.info(
            "email.console_sent",
            kind=message.kind,
            action_url=message.action_url,
        )


class FakeEmailAdapter:
    """In-memory adapter used in tests."""

    def __init__(self) -> None:
        self.sent: list[EmailMessage] = []

    def send(self, message: EmailMessage) -> None:
        self.sent.append(message)


def build_email_adapter(settings: Settings) -> EmailAdapter:
    if settings.email_backend == "console":
        return ConsoleEmailAdapter()
    if settings.email_backend == "fake":
        return FakeEmailAdapter()
    raise NotImplementedError(f"Email backend {settings.email_backend!r} is not implemented yet.")
