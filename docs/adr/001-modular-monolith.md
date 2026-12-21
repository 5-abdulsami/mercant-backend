# ADR-001: Modular monolith

- **Status:** Approved · **Date:** 2026-12-15

## Context
Solo developer, no customers yet, a product with tightly related domains (catalog, inventory,
sales) that must change together inside one transaction (a sale writes sales + stock movements).

## Decision
One FastAPI service with domain packages (`app/domains/*`: models, schemas, services,
repositories). Background work (worker, Lambdas) imports the same domain package; there is one
database. Domain boundaries are enforced by convention and review (structure.md).

## Alternatives considered
Microservices (distributed transactions, N pipelines, N databases — unjustified);
a single flat app (no boundaries, hard to extract later).

## Consequences
Simple local dev and atomic transactions. One deployable; a hot domain cannot scale alone (not
needed). Extraction later is possible along existing domain boundaries.
