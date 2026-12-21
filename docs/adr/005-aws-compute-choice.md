# ADR-005: AWS compute — ECS Fargate for API and worker, Lambda for small event tasks

- **Status:** Approved (worker placement Provisional) · **Date:** 2026-12-15

## Decision
API and import/export worker run on ECS Fargate behind an ALB (rolling or blue/green deploys).
Small event-driven tasks (thumbnails, notifications, nightly rollups, cleanup) run on Lambda,
packaged from the same repository and domain code.

## Alternatives considered
EKS (unjustified for one API — kept as a Phase 5 learning exercise running the worker);
App Runner (less control over networking/deployments for the learning goals); all-Lambda API
(connection management to RDS, cold starts on POS checkout).

## Consequences
Always-on Fargate tasks cost money in dev → environments are destroyed when idle; Fargate Spot
for the worker where safe.
