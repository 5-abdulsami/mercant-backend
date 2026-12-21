"""Job queue adapter for durable background jobs (imports/exports).

Messages are dispatched only after the creating transaction commits (``on_commit``), so a
rolled-back job never produces a message. Consumers must be idempotent (job status checks).
"""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Protocol

from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.database import on_commit
from app.core.request_context import current_request_id

logger = logging.getLogger(__name__)

JobMessage = dict[str, Any]


class JobQueue(Protocol):
    def send(self, message: JobMessage) -> None: ...


class SqsQueue:
    def __init__(self, settings: Settings) -> None:
        from app.core.aws import aws_client

        if not settings.sqs_jobs_queue_url:
            raise RuntimeError("MERCANT_SQS_JOBS_QUEUE_URL is required for the sqs backend")
        self._url = settings.sqs_jobs_queue_url
        self._client: Any = aws_client("sqs")

    def send(self, message: JobMessage) -> None:
        self._client.send_message(QueueUrl=self._url, MessageBody=json.dumps(message))


@dataclass
class InMemoryQueue:
    """Test double: messages are collected and processed explicitly by the test."""

    messages: list[JobMessage] = field(default_factory=list)

    def send(self, message: JobMessage) -> None:
        self.messages.append(message)


class InlineQueue:
    """Local convenience without an emulator/worker: runs the job handler in a thread."""

    def send(self, message: JobMessage) -> None:
        from workers.import_export_worker.handler import handle_message

        threading.Thread(target=handle_message, args=(message,), daemon=True).start()


@lru_cache
def get_queue() -> JobQueue:
    settings = get_settings()
    if settings.queue_backend == "memory":
        return InMemoryQueue()
    if settings.queue_backend == "inline":
        return InlineQueue()
    return SqsQueue(settings)


def enqueue_after_commit(
    session: Session, message: JobMessage, queue_factory: Callable[[], JobQueue] = get_queue
) -> None:
    message = {**message, "correlation_id": current_request_id()}
    on_commit(session, lambda: queue_factory().send(message))
