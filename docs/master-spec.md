# Mercant — Run Your Retail. — Master Project Context

> **Naming:** the platform is **Mercant** (tagline *Run Your Retail.*). Repository and resource names in this
> copy were mapped from the original working names (`retail-*`) to `mercant-*`. Decisions taken during
> implementation that refine this spec are recorded as ADRs in `mercant-backend/docs/adr/`.

> **Purpose:** This document is the source of truth for an AI coding agent working on this project.
> Read it fully before making changes. Follow the decisions and constraints below. Do not expand scope
> or introduce infrastructure that has no stated reason in this document.
>
> **Working style:** Build incrementally, explain important decisions, keep the system understandable,
> and prioritize production-grade fundamentals over feature count.

---

## 1. Project owner and objectives

The owner is a software engineer with production experience in Python backend development, AWS,
Terraform and DevOps (AWS Solutions Architect Associate, Azure AZ-104). The application code will be
largely AI-generated. **The owner's own time goes mainly into infrastructure, Terraform, CI/CD,
observability, security and operations.**

The project has two goals:

1. **Primary goal — Cloud, DevOps and Terraform mastery:**
   - Pass the **HashiCorp Terraform Infrastructure Engineer Professional** certification
     (Terraform 1.15), and later the Terraform Authoring & Operations Advanced lab exam.
   - Gain practical, interview-defensible experience with the AWS services and DevOps practices that
     Cloud/DevOps/Platform job descriptions ask for: architecture, networking, IAM, security, CI/CD,
     containers, serverless/event-driven services, monitoring, reliability, backups, cost management,
     infrastructure testing and operations.
2. **Product goal — A useful SaaS:** Build a real, usable, potentially commercial multi-tenant retail
   management platform for small and medium-sized retailers, initially in Pakistan.

The project is both a serious engineering portfolio and a potential startup. Do not treat it as a
throwaway demo. Do not build an enterprise ERP or a hyperscale architecture before there are customers.

### Priorities

- Infrastructure, Terraform, Cloud and DevOps work is the **main priority**. It must be visible in the
  architecture, repositories, CI/CD, documentation and operational exercises, and it runs **in parallel
  with product work from Phase 1** — it is not postponed until the product is finished.
- The product must remain practical, usable and simple enough for a solo developer to build and maintain.
- Every AWS service must solve a real problem in this product. Asynchronous/event-driven services are
  introduced through concrete product features (Section 7), not added as decoration.
- Cost efficiency matters. AWS credits are available, but credits are not a reason to waste resources.
  Outside AWS, use only free / open-source tooling.
- Prefer a modular monolith over premature microservices.
- Every significant technology/service choice must have a short, defensible reason and a documented trade-off.

---

## 2. Product vision

Build a **modular, multi-tenant Retail Management SaaS**, with a fast web-based Point of Sale (POS) as
its central daily-use feature.

A business registers, creates its shop, configures the modules it needs, adds products and employees,
and starts managing sales and stock. Different businesses can use different combinations of modules
without separate applications.

Examples:

- Electronics retailer: POS, products, inventory, purchases and suppliers.
- Grocery / convenience store: POS, products, inventory, expenses and reports.
- Clothing retailer: POS, products, inventory and product variants (size/colour).
- Wholesaler: products, purchases, sales, suppliers and customer accounts.

The product is configurable, but configuration must not turn into a plugin platform. Modules are known,
versioned capabilities controlled by tenant settings, subscription entitlements and permissions.

### Product positioning

"A straightforward retail management platform that helps independent shops manage sales, products,
stock and day-to-day operations from any browser."

### Initial customer focus

Start with one retail segment, preferably general retail / electronics shops or small distributors.
Validate workflows with real shop owners and cashiers. Initial market is Pakistan (PKR, Asia/Karachi),
but currency, locale, timezone and business settings stay configurable per tenant.

---

## 3. Scope and non-goals

### Core (MVP)

1. Tenant / business registration and setup.
2. One shop / branch and one register per business initially.
3. Employee accounts and basic roles.
4. Product and category management, including product images.
5. Product price, SKU and barcode fields.
6. Online POS checkout and receipt generation (browser print).
7. Sales history and sale details.
8. Inventory quantities and stock movements.
9. Low-stock alerts.
10. CSV product import and CSV/Excel exports.
11. Basic dashboard and sales reports (backed by nightly rollups).
12. Basic subscription plan / feature entitlement model, administered manually.
13. SaaS platform-admin view for tenant status and basic support operations.

### Later optional modules (only after core workflows are reliable)

- Customers and purchase history.
- Suppliers, purchase orders, stock receiving and supplier returns.
- Expenses.
- Product variants (size, colour, etc.).
- Multiple branches and stock transfers.
- Customer credit / ledger (Khata).
- Barcode label printing.
- **Offline POS** (deferred — see Section 5).

### Explicit non-goals for the initial release

- Offline POS (deferred, not cancelled).
- Payment gateway, wallet, card processing or handling customer funds.
- Delivery management, payroll/HR, full accounting/ERP.
- Automated tax filing, FBR/POS certification or any claim of tax compliance.
- Restaurant kitchen or pharmacy/prescription workflows.
- Supplier marketplace, AI features, workflow builder.
- Microservices.
- Kubernetes / EKS as a production dependency (EKS is a separate learning exercise only).

The POS records a payment method (cash, card, bank transfer, other) and the amount. It does not
process or settle payments.

---

## 4. User roles and tenancy

### Roles

- `platform_admin`: operates the SaaS, manages tenant status and support settings. Must not casually
  access tenant business data; privileged access is explicit and audited.
- `business_owner`: owns a tenant; manages settings, employees, enabled modules and reports.
- `manager`: manages permitted shop operations and staff.
- `cashier`: performs POS sales with access to only the minimum required data.
- Add roles only when a real permission requirement exists.

### Multi-tenancy rules — mandatory

- A tenant is one customer business.
- Every business-owned record carries `tenant_id`, directly or through a rigorously enforced parent relation.
- Tenant identity comes from the authenticated server-side principal, never from request bodies, query
  parameters or browser state.
- Every backend query and mutation is tenant-scoped in the repository/service layer.
- PostgreSQL Row-Level Security (RLS) is added as defense in depth once the basic tenant model works.
  Set tenant context with `SET LOCAL app.tenant_id = ...` **inside each transaction** so pooled
  connections never retain a previous tenant context.
- Test that Tenant A cannot read, update, delete, export or infer Tenant B's data.
- Authorization is enforced by the backend. Hiding a frontend menu is not security.
- Tenant isolation applies to S3 objects (prefix `tenants/{tenant_id}/...`), exports, logs, queue
  messages, background jobs and future integrations.

### Branch and register model

Model branches and registers in the domain from the start, but expose one branch and one register per
tenant initially.

---

## 5. Offline POS — deferred

Offline POS is valuable in the Pakistani market (load-shedding, unreliable internet), but it is
**deferred** because it is frontend/sync-heavy and does not serve the primary infrastructure goal.

The MVP POS is **online-only**. To keep offline mode addable later without a rewrite, the MVP must:

- Generate sale IDs as UUIDs on the client and send an `Idempotency-Key` with every sale creation.
- Make the sale-creation API idempotent (replaying the same sale never creates a duplicate).
- Store price and product-description snapshots on every sale line.
- Keep POS checkout logic in an isolated frontend module (`features/pos/`) with pure, tested
  calculation functions.

Do not add Dexie, IndexedDB sales storage, service-worker caching of transactional data, outboxes or
sync engines until an approved ADR re-opens this feature.

---

## 6. Technology stack

Web-first architecture. Do not use Flutter for the POS/admin web application.

### Frontend (`mercant-frontend`)

- React, TypeScript, Vite
- Tailwind CSS + shadcn/ui
- TanStack Query for server state; Zustand only for genuinely shared client state
- React Hook Form + Zod
- A maintained table/grid library when needed (no custom data-grid)
- Vitest + React Testing Library; Playwright for end-to-end smoke tests

One application with separate route groups and layouts:
- `/pos/*` — POS (keyboard-friendly, fast, minimal animation)
- `/app/*` — business management
- `/platform/*` — SaaS administration

### Backend (`mercant-backend`)

- Python 3.12 (pin consistently), managed with **uv**
- FastAPI, Pydantic v2, SQLAlchemy 2.x, Alembic
- PostgreSQL
- pytest, Ruff, mypy (strict on domain code)
- AWS Lambda Powertools for Lambda functions (logging, tracing, metrics, idempotency)
- OpenAPI generated from FastAPI

**Modular monolith:** one API service, with domain modules separated in code:
identity/tenants · users/roles · settings/entitlements · catalog · inventory · sales/receipts ·
imports/exports · notifications · reports · platform administration.

Background work (imports, image processing, alerts, rollups, exports) runs as small Lambda functions or
an ECS worker that **reuse the same domain package** — not as separate microservices with their own
databases.

REST under `/api/v1`; request/response schemas, RFC 7807 problem+json errors, cursor pagination,
database transactions, explicit domain validation.

### Money

- Store and transmit money as **integer minor units** (paisa / cents) end to end: database `BIGINT`,
  API integers, frontend integers. Never use floating point for money.
- Each tenant has a currency code; formatting happens only at display time.
- Define one rounding rule for discounts/tax and test it.

### Database

PostgreSQL is the system of record. Core tables (adjust through migrations and ADRs):
`tenants`, `memberships` (user ↔ tenant ↔ role), `branches`, `registers`, `roles`/`permissions`
(simple), `tenant_modules` (entitlements), `plans`/`subscriptions`, `categories`, `products`, `sales`,
`sale_items`, `stock_movements`, `import_jobs`, `export_jobs`, `idempotency_records`, `audit_logs`,
`daily_sales_rollups`.

Use constraints, foreign keys and tenant-aware indexes.

### Authentication

Amazon Cognito for authentication and JWTs. The application owns tenant membership, roles and
authorization. Keep authentication behind an adapter so local development and tests use a mock identity
provider without AWS. Never put AWS credentials or privileged secrets in the browser.

### Infrastructure / platform

- AWS, **plain Terraform** (no CDK, no Terragrunt), Terraform 1.15, AWS provider ~> 6.x
- GitHub Actions with **GitHub OIDC** (no long-lived AWS keys)
- Docker for local development and packaging
- Free / open-source tooling only outside AWS: TFLint, Trivy and/or Checkov, OPA/conftest,
  Infracost CLI, terraform-docs, HCP Terraform free tier, Argo CD, Prometheus, Grafana, Loki, KEDA,
  Karpenter. No paid SaaS (no Datadog / New Relic).

---

## 7. AWS architecture and service justification

### Single account, two environments

- One AWS account. `dev` and `prod` are isolated by separate Terraform state, name prefixes
  (`mercant-dev-*`, `mercant-prod-*`), `default_tags`, separate IAM roles and permission boundaries.
- `prod` is created for demos, pilots and exercises, then destroyed until it has real users.
- Domain: a subdomain of the owner's existing domain (registered at name.com) delegated to a Route 53
  hosted zone. Never modify the root domain's existing records.

### Logical architecture

```text
Browser (POS / business app / platform admin)
   |
   v
Route 53 -> CloudFront (+ WAF) -> S3 (React build)
   |
   | HTTPS /api/*
   v
ALB -> ECS Fargate (FastAPI modular monolith) ---> RDS PostgreSQL (private)
            |                                  \--> Secrets Manager / SSM
            |                                  \--> Cognito (JWT verification)
            |
            +--> S3 (product images, imports, exports; per-tenant prefixes)
            +--> SQS  (import jobs, export jobs)  --> worker (Lambda or ECS task) --> RDS / S3
            +--> EventBridge bus (domain events: stock.low, sale.completed, import.completed)
                       |--> SNS / SES (low-stock + job-finished notifications)
                       \--> Lambda consumers

S3 image upload --> Lambda (resize/thumbnail)
EventBridge Scheduler --> Lambda (nightly sales rollups, cleanup of expired idempotency/export records)

Observability: CloudWatch Logs/Metrics/Alarms/Dashboards, ADOT -> X-Ray traces, alarms -> SNS
Backups: AWS Backup (RDS), S3 versioning + lifecycle
```

### Service selection — explain and defend

| Service | Product reason | Why not simpler / more complex |
|---|---|---|
| S3 | Frontend assets, product images, CSV imports, exports | No file server |
| CloudFront | HTTPS + CDN for the SPA, single origin for `/api/*` | No frontend compute |
| WAF | Rate limiting and managed rules on public entry | Added in the edge phase; review cost |
| Route 53 + ACM | Custom subdomain and TLS | Free certificates; small hosted-zone cost |
| Cognito | Managed sign-up/login, JWTs | No custom password storage |
| ALB | Health-checked entry to ECS, path routing, blue/green target groups | Needed for zero-downtime ECS deploys |
| ECS Fargate | Runs the API and workers without managing hosts | EKS is unjustified for one API |
| ECR | Versioned, scanned container images | Native ECS fit |
| RDS PostgreSQL | Relational sales/inventory data, transactions | One database is enough |
| SQS (+ DLQ) | Durable, retryable import/export jobs that must not block HTTP requests | Not a message bus for everything |
| Lambda | Image resize, notification fan-out, nightly rollups, scheduled cleanup | Small, event-driven tasks |
| EventBridge (+ Scheduler) | Route domain events to multiple consumers; cron-style jobs | Only for events with ≥1 independent consumer |
| SNS / SES | Low-stock and job-completion notifications (email) | No paid notification service |
| Secrets Manager / SSM | Secrets (DB credentials with rotation) vs configuration/resource names | Secrets ≠ config |
| KMS | Encryption keys for RDS, S3, secrets | CMKs only where control is justified |
| CloudWatch / X-Ray (ADOT) | Logs, metrics, alarms, traces | No paid observability SaaS |
| AWS Backup | Scheduled backups and tested restores | Restore must be exercised |
| Budgets / Cost Explorer | Cost visibility and alerts | Set before first apply |
| Terraform + GitHub Actions/OIDC | Repeatable, reviewed infrastructure and deployments | Core learning objective |

### Cost-conscious topology decisions

- Local Docker Compose is the default for development; AWS environments are created for the phase being
  tested and destroyed afterwards.
- Avoid NAT Gateway in dev. Evaluate public-subnet Fargate tasks with public IPs and strict security
  groups (only the ALB can reach tasks; RDS stays private) versus private subnets with a NAT instance
  and selected VPC endpoints. Document the security/cost trade-off in an ADR; do not choose silently.
- Never expose RDS publicly.
- Do not add VPC endpoints indiscriminately; compare endpoint hourly cost with NAT/data-transfer cost.
- Smallest practical RDS class, single-AZ in dev, short log retention (14 days), Fargate Spot where safe.
- Configure AWS Budgets and alerts before deploying billable infrastructure.
- Mandatory tags: `project`, `environment`, `owner`, `managed-by=terraform`, `cost-center`.
- Record estimated monthly cost before apply and actual cost after deployment in `docs/cost-estimates.md`.

### Later evolution (when justified or as a planned learning exercise)

- Private application subnets with controlled egress; Transit Gateway with a shared-services VPC.
- Multi-AZ RDS and point-in-time-recovery drills; cross-region backup copy.
- GuardDuty, Security Hub, AWS Config, CloudTrail organization-level practices.
- Prometheus/Grafana/Loki.
- **EKS + Helm + Karpenter + KEDA + Argo CD** as a separate platform exercise: run the import/export
  worker on EKS, scaling on SQS depth, delivered through GitOps. Not a production dependency.
- Redis/ElastiCache only after measuring a caching or rate-limit need.

---

## 8. Terraform and DevOps learning objectives

Infrastructure is a first-class deliverable. Application feature work must not consume the project.

### Terraform practices to exercise (mapped to the Professional exam)

- Translating requirements into configuration; typed variables, `validation`, `optional()` attributes.
- Locals, outputs, data sources, `for_each`, `count`, dynamic blocks, functions, complex types.
- Preconditions, postconditions and `check` blocks.
- Provider configuration, aliases and version constraints.
- Reusable modules with clear contracts, examples, README and **semantic versioning**.
- Remote state in S3 with versioning, encryption and **S3 native lockfile** (`use_lockfile`).
- Separate state per environment and logical layer; sharing outputs via `terraform_remote_state` / SSM.
- `moved`, `removed` and `import` blocks; `-generate-config-out`.
- Drift detection (`-refresh-only`), lifecycle rules (`create_before_destroy`, `prevent_destroy`,
  `ignore_changes`, `replace_triggered_by`), `-replace`.
- Upgrading Terraform and provider versions across environments; tracing dependency chains first.
- `.tfvars` / `.auto.tfvars` overrides for multiple environments.
- `terraform test` with mock providers.
- `fmt`, `validate`, TFLint, security scanning and **policy as code (OPA/conftest or Sentinel)** in CI.
- Identifying and blocking risky changes (unexpected destroy/replace).
- Secrets best practices: no secrets in state where avoidable (ephemeral resources / write-only
  arguments), rotation through Secrets Manager.
- **HCP Terraform** for at least one environment: workspaces, projects, variable sets, run workflow,
  **dynamic provider credentials**, cost visibility.
- Using the **Terraform MCP server** with an AI coding agent.
- Documented state recovery and failed-apply procedures.

Keep `docs/ops-drills.md` in `mercant-infra` as a log of deliberate break/fix exercises (drift, import,
module refactor with `moved`, provider major upgrade, failed apply recovery, state surgery, DB restore,
DLQ redrive). Each entry: what was done, what broke, how it was fixed, what was learned.

### CI/CD

**Infrastructure pipeline (`mercant-infra`):** fmt → validate → TFLint → Trivy/Checkov → conftest
policies → Infracost → plan on PR (posted as comment) → human-approved apply after merge (GitHub
environment protection).

**Modules pipeline (`terraform-aws-mercant-modules`):** fmt → validate → TFLint → `terraform test` →
terraform-docs check → semver tag release.

**Backend pipeline:** Ruff → mypy → unit tests → integration tests (Postgres service) → Docker build →
Trivy image scan → push to ECR via OIDC → deploy to ECS → verify health/deployment status. Lambda
packages are built and published in the same pipeline.

**Frontend pipeline:** lint + type check → unit tests → build → Playwright smoke tests → deploy to S3
via OIDC → CloudFront invalidation when required.

Never store static AWS access keys in GitHub. Use repository/environment-scoped OIDC roles with least
privilege (e.g. the frontend role can only write to its bucket and invalidate its distribution).

---

## 9. Repository strategy — four repositories

| Repo | Contents | Role |
|---|---|---|
| `mercant-frontend` | React app: POS, business dashboard, platform admin | Application |
| `mercant-backend` | FastAPI modular monolith, workers/Lambdas, migrations | Application |
| `terraform-aws-mercant-modules` | Reusable Terraform modules | Shared library |
| `mercant-infra` | Bootstrap, live environments, policies, infra CI, runbooks | Deployment |

**Contract between repos:** `mercant-infra` creates all AWS resources and publishes names/ARNs to SSM
Parameter Store (`/mercant/{env}/...`). Application pipelines only build, push and deploy artifacts
(images, Lambda packages, static files) and read target names from SSM. **Application repos never
create infrastructure.**

### 9.1 `mercant-frontend`

```text
src/
  app/            # providers, router, query client
  routes/         # route definitions per area
  layouts/        # PosLayout, AppLayout, PlatformLayout
  features/
    auth/  onboarding/  pos/  products/  inventory/  sales/
    imports-exports/  reports/  settings/  platform-admin/
  components/     # shared UI (shadcn/ui based)
  lib/            # api client, money utils (integer minor units), formatting
  styles/
tests/
```

### 9.2 `mercant-backend`

```text
app/
  api/v1/                 # thin route handlers
  core/                   # config, security, database (tenant context), logging, tracing
  domains/
    tenants/  users/  entitlements/  catalog/  inventory/  sales/
    imports_exports/  notifications/  reports/  subscriptions/  platform_admin/
      (each: models, schemas, services, repositories)
  events/                 # domain event envelope + publisher (EventBridge adapter + local fake)
workers/
  import_export_worker/   # SQS consumer (runs as ECS task; later on EKS)
lambdas/
  image_resize/  notifications/  nightly_rollup/  scheduled_cleanup/
migrations/
tests/
docker-compose.yml        # Postgres, API, worker, LocalStack (S3/SQS/EventBridge) for local dev
Dockerfile
pyproject.toml
```

Business rules live in domain services, not route handlers. Sale creation and stock movements run in
one database transaction.

### 9.3 `mercant-infra`

```text
bootstrap/
  state/          # state bucket (versioned, encrypted, use_lockfile)
  github-oidc/    # OIDC provider + per-repo/per-env CI roles
live/
  dev/
    network/  security/  data/  application/  async/  edge/  observability/
  prod/
    (same layers)
policies/         # OPA/conftest policies
docs/
  architecture.md  cost-estimates.md  ops-drills.md  ops-runbooks/  adr/
.github/workflows/
```

- One state file per environment per layer.
- `live/dev` may reference modules by local checkout path for fast iteration;
  `live/prod` references them **by git tag** from `terraform-aws-mercant-modules`
  (`source = "git::https://github.com/<owner>/terraform-aws-mercant-modules.git//modules/vpc?ref=vpc-v1.0.0"`).
  Promoting a module version from dev to prod is a deliberate, reviewed change.

### 9.4 `terraform-aws-mercant-modules`

Start small, and add a module only when it represents a meaningful, reusable component with a clear
contract:

- Initial: `network`, `ecs-service`, `rds-postgres`, `static-site` (S3 + CloudFront).
- Later as needed: `cognito`, `sqs-with-dlq`, `lambda-function`, `eventbridge`, `monitoring`, `budgets`,
  `eks-cluster`.

Each module: `main.tf`, `variables.tf` (typed + validated), `outputs.tf`, `versions.tf`, `README.md`
(terraform-docs), `examples/basic`, `tests/*.tftest.hcl` (mock providers), CHANGELOG, semver tags
(`<module>-vX.Y.Z`). Do not create a module per AWS resource.

---

## 10. Core business workflows

### Tenant onboarding
1. Owner signs up through Cognito.
2. Backend creates the tenant and owner membership.
3. Owner sets business name, currency, timezone and basic settings.
4. System creates the initial branch and register.
5. Owner adds products manually or imports a CSV (async job, Section 7).
6. Owner adds manager/cashier accounts.
7. Owner opens the POS.

### Online sale
1. Cashier searches/scans products.
2. Cashier adds items and quantities; POS calculates totals in integer minor units.
3. Cashier selects a recorded payment method.
4. POS sends the sale with a client-generated UUID and `Idempotency-Key`.
5. Backend recalculates and validates prices/totals (client totals are not authoritative), then records
   the sale, sale items (with price/description snapshots) and stock movements in **one transaction**.
6. Backend assigns a human-readable, per-register sequential **receipt number** (e.g. `R1-000123`).
7. Backend emits `sale.completed`; if stock falls below threshold, emits `stock.low`.
8. Receipt is available for browser printing.

### CSV import (async)
1. Owner uploads a CSV to S3 via a presigned URL.
2. API creates an `import_job` and enqueues a message to SQS.
3. Worker validates and imports rows idempotently, records per-row errors, updates job status.
4. Failed messages land in the DLQ after retries; `import.completed` triggers a notification.

### Exports (async)
Same pattern as imports; result is written to S3 under the tenant prefix and served via a short-lived
presigned URL.

### Inventory
- Stock changes only through auditable stock movements.
- A sale creates a decrement; adjustments require a reason and actor.
- Negative stock is not allowed by default.

### Feature/module configuration
- Enabled modules are tenant entitlements; backend checks entitlements and permissions on every
  protected operation; frontend uses them only for navigation.
- Module dependencies are explicit. No plugin marketplace.

### Subscription model
Manually assigned plans, status, renewal date and limits. Platform admin activates/suspends/changes
plans. No payment-gateway integration initially.

---

## 11. Data integrity and engineering requirements

- Money as integer minor units; never floating point.
- Timestamps in UTC; tenant timezone for display and business-day reporting.
- Database constraints, foreign keys and indexes; schema changes only through migrations.
- Transactions for sale creation and stock movements.
- Idempotency for sale creation, job creation and every queue/event consumer (dedupe on message/event id).
- Server-side validation of state transitions.
- Audit records for sensitive business and administrative actions.
- Never log passwords, tokens, payment credentials or unnecessary personal data.
- Structured JSON logs with correlation IDs and tenant identifiers where safe.
- `/healthz` and `/readyz`; graceful shutdown; bounded request timeouts.
- Pagination and query limits on list endpoints.
- Protection against mass assignment and insecure direct object references.
- File type/size validation for uploads (images, CSV).
- Least-privilege IAM and security groups; encryption in transit and at rest.
- Database backups with **tested restores**.
- Documented retention and deletion expectations for tenant data.

---

## 12. Observability, reliability and operations

Start AWS-native:

- Structured application logs in CloudWatch.
- Metrics: request count, latency, errors, CPU/memory, DB connections, **SQS queue depth/age, DLQ
  depth**, Lambda errors/throttles, job durations.
- Traces via ADOT → X-Ray across API, queue and worker (propagate correlation IDs through messages).
- Alarms → SNS for API errors/latency, ECS task health, DB capacity, DLQ messages, budget thresholds.
- An operational dashboard per environment.
- Runbooks: deployment rollback, database restore, failed migration, high error rate, DLQ redrive,
  stuck import/export job, incident response.

Initial service objectives (measured, not promised):
- API availability and p95 latency targets based on observed data.
- Repeated sale submissions never create duplicates.
- Import/export jobs complete or fail visibly; none are silently lost.
- Database restore procedure is exercised.

Prometheus/Grafana/Loki are added in the EKS learning phase.

---

## 13. Security baseline

- HTTPS for all public traffic; WAF on the public entry point once deployed publicly.
- No public database access; private subnets for data.
- Least-privilege IAM roles; GitHub OIDC; no long-lived cloud credentials.
- Secrets in Secrets Manager (with rotation where supported); configuration in SSM; never in source control,
  frontend bundles, logs or Terraform outputs.
- Cognito JWT verification on the backend; backend-enforced tenant and role authorization; RLS as defense in depth.
- Minimal security group ingress/egress.
- S3 Block Public Access, encryption, lifecycle policies; tenant-prefixed object keys.
- Input validation, request size limits, rate limiting.
- Dependency, IaC and container scanning in CI.
- Audit logs for administrative and sensitive actions.
- Explicit tests for tenant isolation and authorization boundaries.

---

## 14. Cost management

- Local Docker Compose for most development and tests.
- Create AWS resources only for the phase being tested; destroy temporary environments afterwards
  (especially NAT, ALB, EKS, RDS in dev).
- AWS Budgets and alerts before the first apply; check credit expiry and excluded services.
- Tag every resource; estimate cost before `terraform apply` (Infracost); record actual cost afterwards.
- Never claim a service is "free" without checking pricing and usage conditions.

For every AWS service, document in `docs/architecture.md` or an ADR:
1. What problem it solves here.
2. Why it was chosen over the simplest alternative.
3. Security/reliability implications.
4. Cost drivers.
5. When it would be removed, replaced or introduced.

---

## 15. Build order

Two tracks run **in parallel from Phase 1**: the product track (mostly AI-generated application code)
and the infrastructure track (the owner's main focus). Each product phase ships through Terraform and CI.

### Phase 0 — Steering and foundations (no AWS resources)

1. Reconcile this specification and draft concise steering documents (Section 21) in `mercant-backend`
   first; copy only the relevant parts to other repos when they start.
2. Owner reviews and approves steering documents and initial ADRs.
3. Create the four repositories with README, license, `.gitignore`, pre-commit, formatting/linting,
   minimal CI and `CLAUDE.md` / `AGENTS.md` entry points.
4. Local Docker Compose for PostgreSQL, API and LocalStack.
5. Environment configuration and migration workflow.
6. Basic React app shell with the three route groups.

**Exit:** steering approved; local frontend, API and DB run; migrations and tests work; CI passes.

### Phase 1 — Tenant foundation + infrastructure foundation

Product: tenant/membership model, auth adapter (mock locally, Cognito in AWS), tenant-scoped
dependencies, onboarding, role enforcement, tenant isolation tests.

Infrastructure: AWS account hardening (MFA, IAM Identity Center, Budgets), Terraform bootstrap (state,
OIDC roles), `network` module + dev network layer (topology ADR + cost estimate), ECR, a **walking
skeleton** deployed through CI: API container on ECS Fargate behind ALB, RDS, frontend on S3 +
CloudFront, Route 53 subdomain + ACM, Cognito.

**Exit:** two test tenants cannot access each other's data; the skeleton deploys from CI without static
keys and can be destroyed and recreated.

### Phase 2 — Retail core + delivery pipelines

Product: products/categories, SKU/barcode, image upload, inventory and stock movements, online POS
checkout, sales and receipts, dashboard.

Infrastructure: full backend and frontend CD pipelines, image-resize Lambda, Secrets Manager rotation
for DB credentials, CloudWatch logs/alarms/dashboard, ECS blue/green or rolling deployment strategy,
AWS Backup + first restore drill, modules extracted/versioned in `terraform-aws-mercant-modules` and
referenced by tag in prod.

**Exit:** a business can create products, complete a sale and see correct sales and stock records in
the deployed dev environment; a DB restore has been performed.

### Phase 3 — Async workflows + observability

Product: CSV import, exports, low-stock alerts, nightly report rollups.

Infrastructure: SQS + DLQ, worker on ECS, EventBridge bus and rules, EventBridge Scheduler, SNS/SES,
ADOT/X-Ray tracing across API → queue → worker, DLQ alarms and redrive runbook, WAF on CloudFront.

**Exit:** imports/exports/alerts work end to end with retries and visible failures; traces span the
async path.

### Phase 4 — Terraform professional practices

HCP Terraform workspace for one environment (dynamic provider credentials, variable sets, run workflow),
policy as code in CI, `terraform test` coverage for every module, import/`moved`/`removed` drills, drift
detection, Terraform and AWS provider version upgrades across environments, Terraform MCP server with
an AI agent, `docs/ops-drills.md` filled in. Book the certification exam.

### Phase 5 — Advanced platform engineering (learning exercises)

- EKS + Helm + Karpenter + KEDA + Argo CD running the import/export worker; Prometheus/Grafana/Loki.
- GuardDuty, Security Hub, AWS Config, CloudTrail review.
- Multi-AZ RDS / DR exercise, cross-region backup copy.
- Optional: Atlantis on EC2 (ASG + SSM) for PR-driven applies; Transit Gateway with a shared-services VPC.

### Phase 6 — Optional business modules (based on pilot feedback)

Customers, suppliers/purchases, expenses, variants, multi-branch, credit ledger (Khata), offline POS
(via ADR).

---

## 16. Testing strategy

**Backend:** unit tests for domain logic and money calculations; integration tests against PostgreSQL;
API tests for tenant isolation and roles; transaction rollback and constraint tests; idempotency/replay
tests for sales and consumers; migration tests; worker/Lambda handler tests with LocalStack or fakes.

**Frontend:** unit tests for POS calculations (integer money); component tests for checkout; Playwright
end-to-end smoke tests for onboarding and checkout.

**Infrastructure:** fmt/validate, TFLint, `terraform test` for modules, security scanning, policy
checks, plan review, cost review, post-deploy smoke tests, restore and rollback drills.

Never rely only on mocked tests for transaction correctness or idempotency.

---

## 17. Documentation and decision records

```text
docs/
  architecture.md
  product-scope.md
  data-model.md
  async-processing.md
  security.md
  cost-estimates.md
  deployment.md
  ops-drills.md            # mercant-infra
  ops-runbooks/
    deployment-rollback.md
    database-restore.md
    dlq-redrive.md
    incident-response.md
  adr/
    001-modular-monolith.md
    002-frontend-stack.md
    003-repository-structure.md
    004-database-and-money-representation.md
    005-aws-compute-choice.md
    006-dev-network-topology.md
    007-async-processing.md
    008-offline-pos-deferred.md
```

Create an ADR when a decision has meaningful long-term impact. No paperwork for trivial details.

---

## 18. Working instructions for the AI coding agent

1. Read this document fully before coding.
2. Work in small, reviewable steps. Do not generate the entire system in one pass.
3. Start with Phase 0. Draft the steering documents and get approval before implementation. Report
   planned file/repository changes before broad changes.
4. **Never run `terraform apply`, `terraform destroy`, or any command that creates, modifies or destroys
   billable AWS resources without explicit approval from the owner.**
5. Formatting, validation, tests and plans are allowed when they do not create resources.
6. Never assume AWS credentials, account IDs, domains, regions, secrets or resource names. Ask only when
   required for the current phase.
7. Never put secrets in code, logs, frontend bundles or Terraform outputs.
8. Prefer official documentation for AWS, Terraform and frameworks. Check current versions and pricing
   before locking version- or cost-sensitive decisions.
9. Explain non-obvious decisions briefly, including alternatives rejected.
10. If a simpler solution meets the requirement, choose it. No abstractions for hypothetical scale.
11. Do not introduce microservices, Kubernetes, Redis or additional queues/buses beyond those planned in
    Sections 7 and 15 without an approved ADR.
12. Do not silently change product scope or technology stack. Propose an ADR first.
13. After each phase, report: what was built; files/repos changed; how to run and verify; tests and
    results; security/reliability considerations; estimated AWS cost if deployed; known limitations;
    recommended next step.
14. Keep code typed, readable, tested, secure and maintainable. Use SOLID where useful, without
    unnecessary abstraction.
15. Never claim a feature is production-ready because it works in a happy-path demo.

### First task

Begin with **Phase 0**. First propose the steering documents, exact repository skeletons, initial ADRs,
local development setup and minimal CI workflows. Keep it small. Do not deploy AWS resources.

---

## 19. Architecture principles

- Product simplicity is a feature.
- Infrastructure learning is the primary goal; every service still needs a real product reason.
- PostgreSQL is the system of record; the backend is authoritative for permissions, prices, tenant
  boundaries and persisted transactions.
- A modular monolith is the starting point; async work reuses the same domain code.
- Every async path is idempotent, retryable and observable, with a DLQ.
- Terraform manages all AWS infrastructure; application repos never create infrastructure.
- Every cloud service has a reason, a cost profile and an owner.
- Build something a real shop can use, not an architecture diagram that happens to compile.

---

## 20. References

- AWS Well-Architected Framework: https://docs.aws.amazon.com/wellarchitected/
- Terraform documentation: https://developer.hashicorp.com/terraform/docs
- Terraform Infrastructure Engineer Professional exam:
  https://developer.hashicorp.com/certifications/terraform-infrastructure-engineer-professional
- React: https://react.dev/ · Vite: https://vite.dev/
- FastAPI: https://fastapi.tiangolo.com/
- AWS Lambda Powertools (Python): https://docs.powertools.aws.dev/lambda/python/

---

## 21. AI steering documents — required before implementation

Before writing application or infrastructure code, create a small set of concise steering documents
that translate this specification into day-to-day rules.

### 21.1 Location and entry points

```text
docs/steering/
  product.md
  tech.md
  structure.md
  coding-standards.md
  security.md
  testing.md
  operations.md
CLAUDE.md     # Claude Code entry point; must explicitly tell the agent to read docs/steering/*
AGENTS.md     # portable entry point for other agents
```

- Create them in `mercant-backend` first. When another repository starts, copy `product.md` unchanged and
  write repo-specific `tech.md`, `structure.md`, `security.md`, `testing.md` and `operations.md`.
- Keep each file to about one page of decisions and rules; link to detailed docs instead of duplicating.
- Keep a copy of this master specification in each repository (`docs/master-spec.md`) or reference an
  accessible copy from `CLAUDE.md`.

### 21.2 Required contents

| File | Contents |
|---|---|
| `product.md` | Purpose, users, problems solved, core workflows, MVP, later modules, non-goals |
| `tech.md` | Approved stack and versions, AWS services and their reasons, constraints, alternatives rejected |
| `structure.md` | Repository tree, module boundaries, dependency direction, where business logic belongs |
| `coding-standards.md` | Formatting, typing, naming, errors, validation, API conventions, money handling |
| `security.md` | Tenant isolation, identity, authorization, RLS, IAM, secrets, uploads, audit |
| `testing.md` | Test layers, tools, fixtures, tenant-isolation, transaction and idempotency tests, infra validation |
| `operations.md` | Environments, Terraform workflow, CI/CD, deploy/rollback, observability, backups, cost controls |

### 21.3 Decision status

Mark every significant choice as **Approved**, **Provisional** or **Deferred**:

- Approved: modular monolith; React + TypeScript; FastAPI + PostgreSQL; integer minor units for money;
  plain Terraform; GitHub Actions + OIDC; ECS Fargate for the API; four-repository structure;
  SQS/EventBridge/Lambda for the async features listed in Section 7.
- Provisional: dev network topology (public-subnet tasks vs NAT instance); worker on Lambda vs ECS task;
  WAF rule set; exact AWS region.
- Deferred: offline POS; multi-register coordination; microservices; EKS as production dependency;
  Redis; multi-branch.

The agent must not silently change an Approved decision. Changes require a short ADR (context, decision
and status, alternatives, consequences including security/reliability/learning/cost, migration impact)
and owner approval.

### 21.4 Before every meaningful task

1. Read relevant steering files and inspect current code.
2. Restate the task and applicable constraints.
3. Check it fits the current phase and scope.
4. Identify dependencies, security implications and AWS cost impact.
5. Propose a small plan with acceptance criteria.
6. Flag conflicts with steering instead of choosing silently.
7. Wait for approval for material architecture changes, new paid services, destructive actions or scope expansion.

Small routine changes that fit existing patterns may proceed directly, still following steering and
reporting test results.

### 21.5 Keeping steering accurate

- Update steering only when an approved decision or established pattern changes; not as a progress diary.
- Durable decisions go in ADRs; progress goes in issues/status notes.
- When code and steering disagree, identify the mismatch and ask rather than assuming either is correct.
- Review steering at phase boundaries. Never put secrets or sensitive values in steering files.

### 21.6 Initial prompt for the agent

```text
Read the complete Master Project Context.

We are not starting implementation yet. First establish the steering documentation in docs/steering/
(product, tech, structure, coding-standards, security, testing, operations) plus CLAUDE.md and AGENTS.md
for this repository.

Before creating files:
1. Extract the decisions already made and classify each as Approved, Provisional or Deferred.
2. Identify contradictions, missing information and decisions that should wait.
3. Verify version-sensitive claims and cost-sensitive AWS choices against official sources.
4. Propose concise file contents (about one page each).

Do not invent requirements, add technologies, expand the MVP or redesign the architecture.
Make CLAUDE.md explicitly point to the steering files.
Do not implement features or deploy infrastructure. Present the proposed documents for review and
wait for approval.
```
