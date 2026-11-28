# ADR-017: The API's database role and the per-transaction auth context

## Status

Accepted, 28 November 2026. Supersedes ADR-003: it keeps ADR-003's rules (tenant `business_id`, RLS, no bypass role on a user path) and replaces its unconfirmed "for example" mechanism with the one below, confirmed by the T006 spike on Postgres 17.12 with psycopg 3 and SQLAlchemy 2.

## Context

ADR-003 required RLS to apply to API requests and left the mechanism to a Phase 0 spike. Facts found on the local stack: `postgres` has BYPASSRLS; `authenticator` can `SET ROLE service_role`, so it is not a safe login; `auth.uid()` reads the legacy `request.jwt.claim.sub` setting before `request.jwt.claims`; objects created in `public` were auto-granted to `anon`, `authenticated` and `service_role`.

## Decision

1. **Login role `aibos_api`:** `LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION NOINHERIT`, owns nothing, one membership (`authenticated`, SET true, INHERIT false, ADMIN false). `DATABASE_URL` is this role; `make up` writes it and never falls back to `postgres`. Its password is a fixed local test value set by `scripts/stack.sh`, never by a migration.
2. **Context:** `identity.user_session_scope` opens one transaction and runs, as its first statement and with bound parameters, `select set_config('role','authenticated',true), set_config('request.jwt.claims',:claims,true), set_config('request.jwt.claim.sub',:sub,true)`. `true` makes all three transaction-local. `claim.sub` is set because `auth.uid()` reads it first. `sub` and `role` in the JSON are always the caller's id and `authenticated`, whatever the extra claims say.
3. **Fail closed:** without the context `aibos_api` has no privilege on any tenant table (permission denied). With the role but no claims, `auth.uid()` is NULL and policies match no row.
4. **Policies and grants:** policies are `to authenticated` and use `(select auth.uid())`; `FORCE ROW LEVEL SECURITY` is the default. Default privileges of the migration role in `public` no longer grant to `anon`, `authenticated` or `service_role`; each table grants explicitly, to `authenticated` only. Functions are not covered: PUBLIC keeps EXECUTE by default, so a function in `public` needs its own `revoke execute ... from public`.
5. **Pooling:** direct connection and SQLAlchemy's `QueuePool` for M0-M3. Proved on a pool of one: committed, rolled back, cancelled by a timeout and a second user all leave the next transaction as `aibos_api` with no claims. A cancelled statement drops its connection. A transaction-mode pooler stays possible at M4 with `prepare_threshold=None`; that is unverified.
6. **Measured cost** (macOS arm64, Docker Desktop, 2,500 to 3,000 sequential transactions per variant, pool of one): the one-statement context adds about 0.3 to 0.6 ms median over a bare `select 1` (about 1.2 ms), across three runs. The two-statement form (`SET LOCAL ROLE`, then `set_config`) cost 0.6 to 0.7 ms and had the higher median in all three runs, so the one-statement form is kept. Policy cost is not included; T008 measures it.
7. **Proposed, not built:** a worker and an anonymous customer each get their own NOLOGIN role, reached by the same `set_config` pattern, with claims carrying `business_id` (job) or a server-issued conversation id (customer), and policies adding a clause `to <role>`. The first task that runs a job on tenant data, and the task that adds the public customer chat, confirm them.

## Consequences

Good:

- A forgotten context is a permission error, never a leak. No later transaction inherits another user's identity.
- Unit tests and the tenant-isolation suite run through the same path the API uses.

Bad:

- Residual: code running as `aibos_api` can itself `SET LOCAL ROLE authenticated` with any claims. This guards against a forgotten context, not against arbitrary SQL in the API process, so SQL must never be built from request text.
- Residual: PUBLIC's TEMP privilege on the database lets `aibos_api` create temporary tables, which live as long as the pooled session. Not revoked here.
- `rls_probe` (a test-only schema) exists until T009 drops it; it must not reach hosted Postgres.
- Every transaction pays one statement; a mid-scope `commit()` is refused by SQLAlchemy, so code never commits inside the scope.

## Alternatives considered

- **Log in as `authenticator`.** It can reach `service_role`, which bypasses RLS.
- **A custom role per request.** Supabase's `auth.*` helpers and policy conventions expect `authenticated`.
- **A transaction-mode pooler now.** It gains nothing on one laptop and needs a stack restart.

## Revisit when

A hosted deployment (M4) puts a pooler in front of the API, a membership policy costs more than 5 ms in T008's measurement, or the first worker job or public customer chat needs its principal.
