# Async processing

| Flow | Trigger | Transport | Consumer | Idempotency |
|---|---|---|---|---|
| CSV product import | `POST /imports/{id}/start` | SQS jobs queue (+DLQ) | ECS worker `workers/import_export_worker` | job status; upsert by SKU → barcode → name; absolute quantities |
| Exports (CSV/XLSX) | `POST /exports` | SQS jobs queue | ECS worker | job status; object key per job |
| Low stock | stock crosses threshold (sale/adjustment) | EventBridge `stock.low` | `lambdas/notifications` (SES) | `processed_events` |
| Job finished | import/export completes | EventBridge `import.completed` / `export.completed` | `lambdas/notifications` | `processed_events` |
| Sale completed | sale committed | EventBridge `sale.completed` | (no consumer yet — future integrations) | — |
| Thumbnails | S3 ObjectCreated `tenants/*/products/*/original/*` | S3 notification | `lambdas/image_resize` | deterministic output key |
| Nightly rollups | EventBridge Scheduler (e.g. 01:00 Asia/Karachi) | — | `lambdas/nightly_rollup` | upsert per (tenant, branch, day) |
| Cleanup | EventBridge Scheduler (hourly) | — | `lambdas/scheduled_cleanup` | deletes by expiry |

## Guarantees and failure handling
- Messages and events are sent **after the DB transaction commits** (`on_commit`).
- Worker: long polling; delete only on success; visibility timeout 120 s; after 5 receives the job
  is marked `failed` and the message moves to the DLQ (alarm: DLQ depth > 0 → runbook `dlq-redrive.md`).
- Malformed messages are dropped and logged (never retried forever).
- Jobs stuck in `queued`/`processing` > 2 h are failed by cleanup, so nothing is silently lost.
- Correlation: job messages carry `correlation_id` (the API request id); events carry it too.

## Event envelope (`detail`)
```json
{"id": "uuid", "type": "stock.low", "version": 1, "tenant_id": "uuid",
 "occurred_at": "2026-12-15T10:00:00Z", "correlation_id": "req-id", "data": {...}}
```
EventBridge `Source = mercant.api`, `DetailType = <type>`.

## Known limitation
After-commit publishing is at-most-once on process crash (ADR-007). Outbox is the upgrade path.
