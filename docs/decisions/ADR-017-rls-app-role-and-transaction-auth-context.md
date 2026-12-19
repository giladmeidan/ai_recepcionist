# ADR-017: The API's database role and the per-transaction auth context

## Status

Accepted, 28 November 2026; Decision 1's 'one membership' superseded by ADR-018. Supersedes ADR-003: it keeps ADR-003's rules (tenant `business_id`, RLS, no bypass role on a user path) and replaces its unconfirmed "for example" mechanism with the one below, confirmed by the T006 spike on Postgres 17.12 with psycopg 3 and SQLAlchemy 2. Decision 2's context statement also sets `statement_timeout` (T008) and `idle_in_transaction_session_timeout` (T068), both transaction-local.

T039, 28 November 2026: the defaults owned by `supabase_admin` in `public` (Decision 4) are now revoked for `anon`, `authenticated` and `service_role` by `make up` (`docs/references/supabase-local.md`, T039).

T052, 29 November 2026: `rls_probe` was dropped by T052 (migration `20261129145405_drop_rls_probe_and_business_id_grant`). The auth-context tests now run on `public.businesses`.

T047, 1 December 2026: Decision 8 is confirmed for jobs by ADR-020. The job principal is the NOLOGIN role `aibos_job`, reached by the same transaction-local `set_config` pattern with a marker-checked business setting; the customer-chat principal stays proposed.

T043, 18 December 2026 (ADR-044), Decision 1's membership list is back to one: ADR-044 revokes the job and queue memberships from `aibos_api` (which ADR-018 and ADR-020 had added), so `aibos_api` is a member of `authenticated` only, SET true, INHERIT false, ADMIN false, and the API refuses at startup a `DATABASE_URL` login that may SET ROLE any other role (`pg_has_role(current_user, role, 'SET')`, decided from the catalog, not from names). Decision 8's worker role was confirmed by ADR-020; the worker now has the login of its own that this decision proposed (`aibos_worker`, ADR-044 D1). The first residual of the Consequences (code running as `aibos_api` can switch role) is narrowed to `authenticated` and the API's own settings; it can no longer become the job or the queue role. Nothing in Decisions 1 to 8 is edited.

## Context

ADR-003 required RLS to apply to API requests and left the mechanism to a Phase 0 spike. Facts found on the local stack: `postgres` has BYPASSRLS; `authenticator` can `SET ROLE service_role`, so it is not a safe login; `auth.uid()` reads the legacy `request.jwt.claim.sub` setting before `request.jwt.claims`; objects created in `public` were auto-granted to `anon`, `authenticated` and `service_role`, and a new function is executable by PUBLIC unless a global default says otherwise.

## Decision

1. **Login role `aibos_api`:** `LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION NOINHERIT`, owns nothing, one membership (`authenticated`, SET true, INHERIT false, ADMIN false). `DATABASE_URL` is this role; `make up` writes it and never falls back to `postgres`. Its password is a fixed local test value set by `scripts/stack.sh`, never by a migration.
2. **Context:** `identity.user_session_scope` opens one transaction and runs, as its first statement and with bound parameters, `select set_config('role','authenticated',true), set_config('request.jwt.claims',:claims,true), set_config('request.jwt.claim.sub',:sub,true), set_config('request.jwt.claim','',true), set_config('request.jwt.claim.role','',true), set_config('request.jwt.claim.email','',true)`. `true` makes every setting transaction-local. `claim.sub` is set because `auth.uid()` reads it first; the other three legacy settings are blanked because the `auth.*` helpers read them first too, so a stale session-level value can never beat the context. `sub` and `role` in the JSON are always the caller's id and `authenticated`, whatever the extra claims say. `UserContext` claims must be JSON, at most 8 KB and are read-only.
3. **Fail closed:** without the context `aibos_api` has no privilege on any tenant table (permission denied). With the role but no claims, `auth.uid()` is NULL and policies match no row.
4. **Policies and grants:** policies are `to authenticated` and use `(select auth.uid())`; `FORCE ROW LEVEL SECURITY` is the default. Objects that `postgres` (the migration role) creates are not granted to `anon`, `authenticated` or `service_role` (migration 1, per schema), and a function it creates is not executable by PUBLIC (migration 3, the global `alter default privileges ... revoke execute on functions from public`; a per-schema revoke cannot remove PUBLIC's built-in grant). So every table, sequence and function grants explicitly, to the role that needs it, never to `anon`: each new function needs an explicit `GRANT EXECUTE`, an extension that `postgres` creates later (M4) needs its function grants checked, and T019's queue functions need an explicit grant. Defaults owned by `supabase_admin` stay as they are until T020.
5. **Pooling:** direct connection and SQLAlchemy's `QueuePool` for M0-M3. Proved on a pool of one: committed, rolled back, cancelled by a timeout and a second user all leave the next transaction as `aibos_api` with no claims. A cancelled statement drops its connection. A transaction-mode pooler stays possible at M4 with `prepare_threshold=None`; that is unverified.
6. **Measured cost** (macOS arm64, Docker Desktop, three runs of 2 or 3 rounds, 2,500 to 3,000 sequential transactions per variant per round, pool of one): the one-statement context adds about 0.3 to 0.6 ms median over a bare `select 1` (about 1.2 ms), across three runs. The two-statement form (`SET LOCAL ROLE`, then `set_config`) cost 0.6 to 0.7 ms and had the higher median in all three runs, so the one-statement form is kept. Policy cost is not included; T008 measures it.
7. **Rules for code in the user context:** temporary tables only `ON COMMIT DROP`, because every user runs as the one role `authenticated` and a session-lived object made in user A's scope is visible to user B's later scope on the same connection; no large objects; no tenant data in `NOTIFY` payloads (channels are database-wide).
8. **Proposed, not built:** a worker and an anonymous customer each get their own NOLOGIN role, reached by the same `set_config` pattern, with claims carrying `business_id` (job) or a server-issued conversation id (customer), and policies adding a clause `to <role>`. The first task that runs a job on tenant data, and the task that adds the public customer chat, confirm them.

## Consequences

Good:

- A forgotten context is a permission error, never a leak. No later transaction inherits another user's identity.
- Unit tests and the tenant-isolation suite run through the same path the API uses.

Bad:

- Residual: code running as `aibos_api` can itself `SET LOCAL ROLE authenticated` with any claims, and can make persistent changes to its own role (`alter role aibos_api set role = ...`, or a new password). This guards against a forgotten context, not against arbitrary SQL in the API process, so SQL must never be built from request text. T009 should assert that `pg_db_role_setting` has no row for `aibos_api`.
- Residual: PUBLIC's TEMP privilege on the database lets `aibos_api` and `authenticated` create temporary tables and large objects that outlive a transaction on a pooled connection. Not revoked here; Decision 7 is the rule.
- `rls_probe` (a test-only schema) exists until T009 drops it; it must not reach hosted Postgres.
- Every transaction pays one statement. A mid-scope `commit()` succeeds and commits, but the next statement raises "closed transaction", so code never commits inside the scope; one that commits as its last line gets no error.

## Alternatives considered

- **Log in as `authenticator`.** It can reach `service_role`, which bypasses RLS.
- **A custom role per request.** Supabase's `auth.*` helpers and policy conventions expect `authenticated`.
- **A transaction-mode pooler now.** It gains nothing on one laptop and needs a stack restart.

## Revisit when

A hosted deployment (M4) puts a pooler in front of the API, a membership policy costs more than 5 ms in T008's measurement, or the first worker job or public customer chat needs its principal.
