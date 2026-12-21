# Tech — mercant-backend

## Approved stack (pinned in `pyproject.toml` / `uv.lock`)
| Area | Choice |
|---|---|
| Runtime | Python **3.12** (`.python-version`), managed with **uv** |
| API | FastAPI (0.168+), Pydantic v2, Uvicorn |
| Data | PostgreSQL **17**, SQLAlchemy **2.1** (sync, psycopg 3), Alembic |
| Auth | Cognito ID tokens (RS256/JWKS) in AWS; HS256 mock IdP locally — behind `IdentityProvider` |
| Async | SQS (+DLQ) jobs → ECS worker; EventBridge domain events → Lambda consumers; EventBridge Scheduler → Lambdas |
| Lambdas | AWS Lambda Powertools (Logger, Tracer, Metrics), Pillow for thumbnails |
| Quality | pytest (real Postgres), Ruff, mypy (**strict** on `app.core`, `app.domains`, `app.events`) |
| Local AWS | **Moto server** (S3/SQS/EventBridge/SES) — Provisional, see ADR-009 |

## Decisions and status
- **Approved:** modular monolith (ADR-001); FastAPI + PostgreSQL; integer minor units (ADR-004);
  ECS Fargate for API and worker (ADR-005); SQS/EventBridge/Lambda for the async features (ADR-007).
- **Approved:** synchronous SQLAlchemy. Simpler transactions/locking, same code in API, worker
  and Lambda. FastAPI runs sync endpoints in a thread pool. Revisit only with measured need.
- **Approved:** RLS with a non-owner app DB role as defense in depth (ADR-004, security.md).
- **Provisional:** worker on ECS (vs Lambda) — ECS chosen for long CSV jobs and the later EKS/KEDA
  exercise; exact AWS region (`ap-south-1` placeholder); Moto as local emulator.
- **Deferred:** transactional outbox (events are published after commit; see async-processing.md),
  Redis, microservices, a business-switcher UI (the API already supports switching).

## AWS services used by this repo (created by `mercant-infra`, never here)
S3 (images, imports, exports — tenant prefixes) · SQS jobs queue + DLQ · EventBridge bus ·
SES (email) · Cognito · RDS PostgreSQL · Secrets Manager (DB password) · SSM (config/names) ·
CloudWatch/X-Ray. Names/ARNs reach the app as environment variables injected by ECS from SSM.

## Alternatives rejected
- Async SQLAlchemy/asyncpg: more complexity, no measured need.
- Celery/Redis for jobs: adds a broker to operate; SQS is managed and has a native DLQ.
- DynamoDB for idempotency (Powertools idempotency): a second datastore; Postgres tables suffice.
- LocalStack: free image now requires an account token (ADR-009).
