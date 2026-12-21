# ADR-006: Dev network topology

- **Status:** Provisional — to be decided in `mercant-infra` Phase 1 with a cost estimate · **Date:** 2026-12-15

## Options
1. Public subnets for Fargate tasks with public IPs; security groups allow ingress only from the
   ALB; RDS in private subnets. No NAT cost; tasks have direct egress to AWS APIs.
2. Private subnets + NAT instance (or selected VPC endpoints). Better isolation; adds an instance
   (or per-endpoint hourly cost) to operate.

## Constraint
RDS is never public. NAT Gateway is avoided in dev. Decision and cost go in `mercant-infra`.
