"""EventBridge Scheduler (nightly) -> recompute daily sales rollups for every active tenant."""

from __future__ import annotations

from typing import Any

from aws_lambda_powertools import Logger, Metrics, Tracer
from aws_lambda_powertools.metrics import MetricUnit

from app.scheduled import run_nightly_rollups

logger = Logger(service="mercant-nightly-rollup")
tracer = Tracer(service="mercant-nightly-rollup")
metrics = Metrics(namespace="Mercant", service="nightly-rollup")


@logger.inject_lambda_context
@tracer.capture_lambda_handler
@metrics.log_metrics
def handler(event: dict[str, Any], context: Any) -> dict[str, int]:
    result = run_nightly_rollups(days=int(event.get("days", 2)))
    metrics.add_metric("TenantsRolledUp", MetricUnit.Count, result["tenants_ok"])
    metrics.add_metric("TenantRollupFailures", MetricUnit.Count, result["tenants_failed"])
    if result["tenants_failed"]:
        logger.error("some tenant rollups failed", extra=result)
    return result
