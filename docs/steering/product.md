# Product — Mercant · *Run Your Retail.*

> Shared verbatim by all four repositories. Source of truth: [`docs/master-spec.md`](../master-spec.md) §2–5, §10.

## Purpose
A straightforward, multi-tenant retail management platform that helps independent shops manage
sales, products, stock and day-to-day operations from any browser. The POS is the central
daily-use feature. Initial market: Pakistan (PKR, Asia/Karachi), with currency, locale and
timezone configurable per business.

## Users
| Role | Does |
|---|---|
| `business_owner` | Owns a business (tenant): settings, staff, modules, reports. Exactly one per business. |
| `manager` | Runs the shop: products, stock, sales history, reports; manages cashiers only. |
| `cashier` | Sells at the POS; sees only what checkout needs (no cost prices, only own sales). |
| `platform_admin` | Operates the SaaS: tenant status, plans, modules. Sees aggregate usage only, never business records. |

## Core workflows (MVP) — status
| Workflow | Status |
|---|---|
| Sign up → onboarding (business, currency, timezone) → branch + register created | **Built** |
| Products & categories, SKU/barcode, prices, product images (S3 presigned upload) | **Built** |
| Online POS checkout, browser-printed receipts, per-register receipt numbers | **Built** |
| Sales history and sale detail | **Built** |
| Inventory: stock levels, auditable movements, adjustments with reason, no negative stock by default | **Built** |
| Low-stock list + `stock.low` events → email notifications | **Built** |
| CSV product import (async), CSV/Excel exports (async) | **Built** |
| Dashboard and daily sales report backed by nightly rollups | **Built** |
| Plans/entitlements administered manually; platform admin console | **Built** |

## Rules that shape every feature
- **Approved:** money is integer minor units end to end; the backend is authoritative for prices,
  totals, permissions and tenant boundaries; a person can belong to several businesses
  (memberships are many-to-many); the UI shows one active business at a time.
- **Approved:** the POS records a payment method and amount; it never processes payments.
- **Approved:** sale IDs are client-generated UUIDs + `Idempotency-Key`; sale lines snapshot name/price.
- One branch and one register are exposed per business; both are modeled in the domain.

## Later modules (only after core is reliable — **Deferred**)
Customers, suppliers & purchases, expenses, product variants, multi-branch & transfers, customer
credit (Khata), barcode label printing, **offline POS** (re-opened only by ADR — see ADR-008).

## Non-goals (initial release)
Payment processing, delivery, payroll/HR, accounting/ERP, tax filing or FBR certification claims,
restaurant/pharmacy workflows, marketplaces, AI features, workflow builders, microservices,
Kubernetes as a production dependency.
