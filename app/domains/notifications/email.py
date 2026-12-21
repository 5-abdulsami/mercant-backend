"""Email sending adapter (SES in AWS; logged locally; captured in tests)."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Protocol

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class EmailMessage:
    to: tuple[str, ...]
    subject: str
    body: str


class EmailSender(Protocol):
    def send(self, message: EmailMessage) -> None: ...


class SesEmailSender:
    def __init__(self, settings: Settings) -> None:
        from app.core.aws import aws_client

        self._from = settings.email_from_address
        self._client: Any = aws_client("sesv2")

    def send(self, message: EmailMessage) -> None:
        self._client.send_email(
            FromEmailAddress=self._from,
            Destination={"ToAddresses": list(message.to)},
            Content={
                "Simple": {
                    "Subject": {"Data": message.subject},
                    "Body": {"Text": {"Data": message.body}},
                }
            },
        )


class LoggingEmailSender:
    def send(self, message: EmailMessage) -> None:
        # Recipient addresses are personal data: log only the count.
        logger.info(
            "email (not sent: log backend)",
            extra={"subject": message.subject, "recipients": len(message.to)},
        )


@dataclass
class InMemoryEmailSender:
    sent: list[EmailMessage] = field(default_factory=list)

    def send(self, message: EmailMessage) -> None:
        self.sent.append(message)


@lru_cache
def get_email_sender() -> EmailSender:
    settings = get_settings()
    if settings.email_backend == "ses":
        return SesEmailSender(settings)
    if settings.email_backend == "memory":
        return InMemoryEmailSender()
    return LoggingEmailSender()
