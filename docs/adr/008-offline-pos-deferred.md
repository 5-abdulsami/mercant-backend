# ADR-008: Offline POS deferred

- **Status:** Deferred · **Date:** 2026-12-15

## Decision
The MVP POS is online-only. Offline-readiness is preserved: client-generated sale UUIDs,
mandatory `Idempotency-Key`, idempotent sale API, price/description snapshots on sale lines,
and checkout logic isolated in `mercant-frontend/src/features/pos` with pure tested calculations.
No IndexedDB/Dexie sales storage, service-worker transactional caching or sync engine until an
approved ADR re-opens the feature.
