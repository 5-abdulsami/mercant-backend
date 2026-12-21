# ADR-002: Frontend stack

- **Status:** Approved · **Date:** 2026-12-15

## Decision
React + TypeScript + Vite SPA; Tailwind CSS v4 + shadcn/ui-style components; TanStack Query for
server state, Zustand only for the POS cart; React Hook Form + Zod; TanStack Table for data
tables; Vitest + Testing Library; Playwright smoke tests. One app with `/pos/*`, `/app/*`,
`/platform/*` route groups. Static files on S3 + CloudFront (no frontend compute).

## Alternatives considered
Next.js (SSR not needed, needs compute or static-export constraints); Flutter web (excluded by spec).

## Consequences
Cheap, CDN-hosted frontend; typed API client generated from the backend OpenAPI.
