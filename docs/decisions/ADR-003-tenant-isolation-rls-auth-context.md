# ADR-003: Tenant isolation: `business_id`, Row-Level Security and per-transaction auth context

## Status

Superseded by ADR-017, 28 November 2026

## Context

Each business is a tenant, and a leak between businesses is the worst failure the product can have.
Application-level `WHERE business_id = ...` filters are easy to forget, and agents writing code
will forget them occasionally. v1.0 already required RLS and cross-tenant tests from day one, and
the review keeps both (section "What v1.0 gets right", fix 14).

## Decision

1. Every tenant-owned table has a non-null `business_id`.
2. RLS is enabled on every such table. Policies grant access only to users who have a row in
   `business_members` for that `business_id`. Role-based write rules are added per table.
3. The API verifies the Supabase JWT on every authenticated request. Inside each request's
   database transaction it sets the auth context so RLS evaluates as the caller (for example
   `SET LOCAL ROLE` to a non-bypass role plus setting the JWT claims for the transaction).
   Using `SET LOCAL` keeps the context from leaking across pooled connections.
4. The API never uses the service-role key, or any role that bypasses RLS, to serve a user request.
5. A client-supplied `business_id` is never trusted by itself; RLS decides whether the caller may use it.
6. Principals that are not Supabase users get the same treatment, with a narrow role and
   business-scoped claims: a worker job (scoped to the `business_id` carried by the job) and an
   anonymous customer conversation (scoped by a server-issued conversation token).
7. Migrations and maintenance run as a privileged role outside request handling.
8. `tests/tenant-isolation` runs in CI. It creates two businesses and asserts that every table
   and every API route is unreadable and unwritable across them.

The exact mechanism (role names, claim propagation, behaviour under the chosen pooling, the
worker and anonymous-conversation principals) is confirmed by a spike in Phase 0, before any
tenant table is built on it.

## Consequences

Good:

- A forgotten filter in application code does not leak data; the database refuses.
- The isolation guarantee is testable by black-box tests against real Postgres.

Bad:

- Every transaction pays for setting the context, and membership subqueries in policies can be
  slow; this must be measured.
- Debugging empty results caused by RLS is harder than debugging a missing filter.
- Background and public flows need their own scoped principals, which is extra design work.
- Correctness depends on every new table remembering `business_id` and a policy; CI must check this.

## Alternatives considered

- **Application-layer filtering only.** One missed filter is a breach.
- **Schema or database per tenant.** Heavy migrations and operations for many small tenants.
- **Service-role key plus API checks.** Bypasses the database safety net entirely.

## Revisit when

The Phase 0 spike shows the mechanism cannot meet isolation or latency needs, or the tenant count or
per-request cost makes membership policies a measured bottleneck.
