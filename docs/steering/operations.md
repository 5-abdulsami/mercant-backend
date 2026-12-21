# Operations — mercant-backend

## Environments
| Env | Where | Notes |
|---|---|---|
| local | Docker Compose (Postgres 17, Moto, API, worker) | default for development |
| test | pytest + Postgres | CI service container |
| dev / prod | AWS (one account), created by `mercant-infra` | `prod` only for demos/pilots, destroyed when idle |

## Contract with infrastructure
`mercant-infra` creates every AWS resource and publishes names/ARNs to SSM under
`/mercant/{env}/...`. This repo's pipeline only **builds, pushes and deploys** artifacts:
- container image → ECR (`/mercant/{env}/ecr/backend_repository_url`)
- ECS services: API, worker; one-off migration task (`/mercant/{env}/ecs/*`)
- Lambda zips → artifacts bucket (`/mercant/{env}/lambda/artifacts_bucket`)

Runtime configuration = `MERCANT_*` environment variables (see `app/core/config.py`) injected by
the ECS task definition from SSM; `MERCANT_DB_PASSWORD` from Secrets Manager.

## CI/CD (`.github/workflows/ci.yml`)
Ruff → mypy → tests (real Postgres) → Docker build → Trivy scan → *(main, when enabled)* GitHub OIDC
→ push to ECR → build/upload Lambda zips → run migrations task → update ECS services → wait stable.
No static AWS keys anywhere.

## Deploy / rollback
- Migrations are backward compatible with the previous release (expand → migrate → contract),
  so rolling back = redeploying the previous image tag.
- Runbooks live in `mercant-infra/docs/ops-runbooks/` (rollback, DB restore, DLQ redrive, incidents).

## Observability
- JSON logs to stdout (CloudWatch): `request_id`, `tenant_id`, `user_id`, method, path, status,
  duration. `X-Request-ID` is accepted/propagated and returned; job messages and events carry it.
- `/healthz` (liveness, no dependencies) and `/readyz` (DB check) for ALB/ECS.
- Lambdas: Powertools structured logs, X-Ray traces, EMF metrics (`Mercant` namespace).
- Alarm on: 5xx rate, p95 latency, DLQ depth > 0, Lambda errors, rollup failures.

## Data
- Backups/restores: AWS Backup on RDS (infra). Scheduled cleanup deletes expired idempotency
  records (48 h), expires exports (7 days) and fails jobs stuck > 2 h.
