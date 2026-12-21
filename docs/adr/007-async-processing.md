# ADR-007: Async processing

- **Status:** Approved · **Date:** 2026-12-15

## Decision
- **SQS + DLQ** for durable jobs that must not block HTTP (CSV import, exports). Worker deletes a
  message only after success; maxReceiveCount 5 → DLQ; on the last attempt the job is marked failed.
- **EventBridge bus** for domain events with independent consumers (`sale.completed`,
  `stock.low`, `import.completed`, `export.completed`) → notifications Lambda (SES email).
- **EventBridge Scheduler** → Lambdas for nightly rollups and cleanup.
- **S3 ObjectCreated** → image-resize Lambda.
- Messages/events are emitted **after commit**; every consumer is idempotent (job status checks,
  `processed_events` dedupe, absolute-quantity imports).

## Trade-off
After-commit publishing is at-most-once if the process dies between commit and publish.
Acceptable because events drive notifications only; jobs are recoverable (stuck jobs fail
visibly via cleanup). Upgrade path: transactional outbox table + relay (requires an ADR).
