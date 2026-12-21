# ADR-009: Local AWS emulator — Moto server instead of LocalStack

- **Status:** Provisional · **Date:** 2026-12-15

## Context
The spec names LocalStack for local S3/SQS/EventBridge. Since March 2026 the LocalStack image
requires an account auth token, which conflicts with "free / open-source tooling only".

## Decision
Use **Moto server** (`motoserver/moto`, Apache-2.0) in Docker Compose for S3 (incl. presigned
POST), SQS (incl. redrive policy) and EventBridge/SES APIs. Resources are created by
`scripts/local_aws_init.py` (local only; refuses to run without an emulator endpoint).

## Consequences
No account needed; good API fidelity for the calls we use. EventBridge rules/targets are not
executed locally (events backend `log`); consumers are tested by calling handlers directly.
Revisit if a needed API is missing.
