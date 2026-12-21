# ADR-003: Four repositories

- **Status:** Approved · **Date:** 2026-12-15

## Decision
`mercant-frontend`, `mercant-backend`, `terraform-aws-mercant-modules`, `mercant-infra`.
`mercant-infra` creates all AWS resources and publishes names/ARNs to SSM `/mercant/{env}/...`;
application pipelines only build/push/deploy artifacts and read targets from SSM. `live/prod`
pins modules by git tag (`<module>-vX.Y.Z`).

## Consequences
Clear ownership and least-privilege CI roles per repo; cross-repo changes need coordination
(SSM parameter names are the contract and must be versioned deliberately).
