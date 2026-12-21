# Architecture — application view

```text
Browser (POS /pos · business app /app · platform admin /platform)
   │  HTTPS (CloudFront → S3 for the SPA; /api/* → ALB)
   ▼
ALB ─▶ ECS Fargate: mercant-api (FastAPI modular monolith) ──▶ RDS PostgreSQL (RLS, app role)
          │  presigned POST/GET                 ├─▶ Cognito JWKS (token verification)
          ├─▶ S3 uploads bucket  tenants/{id}/…  └─▶ Secrets Manager / SSM (via ECS env)
          ├─▶ SQS jobs (+DLQ) ─▶ ECS Fargate: mercant-worker ─▶ RDS / S3
          └─▶ EventBridge bus ─▶ Lambda notifications ─▶ SES
S3 ObjectCreated ─▶ Lambda image_resize          Scheduler ─▶ Lambda nightly_rollup / scheduled_cleanup
```

Request lifecycle: `RequestContextMiddleware` (request id, access log) → body limit → CORS →
route → `get_db` (one transaction) → `get_identity` (token) → `get_resolved` (user, membership,
tenant; sets RLS context) → `authorize(permission, module)` → domain service → commit →
after-commit side effects (events, job messages) → response.

Infrastructure details, AWS service justifications and cost live in `mercant-infra/docs/architecture.md`.
See also: [data-model.md](data-model.md) · [async-processing.md](async-processing.md) · [adr/](adr/).
