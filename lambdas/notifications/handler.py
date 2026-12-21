"""EventBridge (stock.low, import.completed, export.completed) -> email notifications."""

from __future__ import annotations

from typing import Any

from aws_lambda_powertools import Logger, Metrics, Tracer
from aws_lambda_powertools.metrics import MetricUnit

from app.core.database import session_scope
from app.domains.notifications.email import get_email_sender
from app.domains.notifications.services import handle_event
from app.events.envelope import DomainEvent

logger = Logger(service="mercant-notifications")
tracer = Tracer(service="mercant-notifications")
metrics = Metrics(namespace="Mercant", service="notifications")


@logger.inject_lambda_context
@tracer.capture_lambda_handler
@metrics.log_metrics
def handler(event: dict[str, Any], context: Any) -> dict[str, bool]:
    domain_event = DomainEvent.model_validate(event["detail"])
    logger.append_keys(
        event_type=domain_event.type,
        tenant_id=str(domain_event.tenant_id),
        correlation_id=domain_event.correlation_id,
    )
    with session_scope() as session:
        sent = handle_event(session, domain_event, get_email_sender())
    metrics.add_metric("NotificationsSent" if sent else "NotificationsSkipped", MetricUnit.Count, 1)
    return {"sent": sent}
