"""Domain event publishing.

Events are recorded on the session and published only after the transaction commits.
Trade-off (docs/async-processing.md): a process crash between commit and publish loses the
event (at-most-once). Consumers treat events as notifications, never as the source of truth;
a transactional outbox is the documented upgrade path if a consumer ever needs guarantees.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Protocol

from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.database import on_commit
from app.core.request_context import current_request_id
from app.events.envelope import EVENT_SOURCE, DomainEvent

logger = logging.getLogger(__name__)


class EventPublisher(Protocol):
    def publish(self, events: list[DomainEvent]) -> None: ...


class EventBridgePublisher:
    def __init__(self, settings: Settings) -> None:
        from app.core.aws import aws_client

        self._bus = settings.eventbridge_bus_name
        self._client: Any = aws_client("events")

    def publish(self, events: list[DomainEvent]) -> None:
        for start in range(0, len(events), 10):  # PutEvents accepts at most 10 entries
            batch = events[start : start + 10]
            response = self._client.put_events(
                Entries=[
                    {
                        "Source": EVENT_SOURCE,
                        "DetailType": event.type,
                        "Detail": event.model_dump_json(),
                        "EventBusName": self._bus,
                    }
                    for event in batch
                ]
            )
            if response.get("FailedEntryCount"):
                logger.error(
                    "event publish partially failed",
                    extra={"failed": response["FailedEntryCount"]},
                )


class LoggingPublisher:
    def publish(self, events: list[DomainEvent]) -> None:
        for event in events:
            logger.info(
                "domain event",
                extra={"event_type": event.type, "event": json.loads(event.model_dump_json())},
            )


@dataclass
class InMemoryPublisher:
    events: list[DomainEvent] = field(default_factory=list)

    def publish(self, events: list[DomainEvent]) -> None:
        self.events.extend(events)


@lru_cache
def get_publisher() -> EventPublisher:
    settings = get_settings()
    if settings.events_backend == "eventbridge":
        return EventBridgePublisher(settings)
    if settings.events_backend == "memory":
        return InMemoryPublisher()
    return LoggingPublisher()


def record_event(session: Session, event: DomainEvent) -> None:
    """Queue an event for publication once the current transaction commits."""
    if event.correlation_id is None:
        event.correlation_id = current_request_id()
    pending: list[DomainEvent] | None = session.info.get("pending_events")
    if pending is None:
        pending = []
        session.info["pending_events"] = pending

        def _flush() -> None:
            events = session.info.pop("pending_events", [])
            if events:
                get_publisher().publish(events)

        on_commit(session, _flush)
    pending.append(event)
