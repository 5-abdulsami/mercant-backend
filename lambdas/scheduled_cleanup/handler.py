"""EventBridge Scheduler -> delete expired idempotency records/exports, fail stuck jobs."""

from __future__ import annotations

from typing import Any

from aws_lambda_powertools import Logger, Metrics, Tracer
from aws_lambda_powertools.metrics import MetricUnit

from app.core.storage import get_storage
from app.scheduled import run_cleanup

logger = Logger(service="mercant-scheduled-cleanup")
tracer = Tracer(service="mercant-scheduled-cleanup")
metrics = Metrics(namespace="Mercant", service="scheduled-cleanup")


@logger.inject_lambda_context
@tracer.capture_lambda_handler
@metrics.log_metrics
def handler(event: dict[str, Any], context: Any) -> dict[str, int]:
    result = run_cleanup(get_storage())
    for name, value in result.items():
        metrics.add_metric(name, MetricUnit.Count, value)
    logger.info("cleanup finished", extra=result)
    return result
