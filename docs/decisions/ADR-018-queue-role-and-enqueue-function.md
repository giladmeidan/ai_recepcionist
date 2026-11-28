# ADR-018: The queue role, the enqueue function and the job's business setting

## Status

Accepted, 28 November 2026. Replaces ADR-016's "Worker role" and "Open for T019" bullets, and the "one membership" in ADR-017 Decision 1. No Decision text of either is edited.

## Context

ADR-016 put Procrastinate's tables in their own schema and left open how the API role enqueues and which role runs jobs. The queue table holds every business's jobs, with the `business_id` inside the JSON `args`: it has no `business_id` column and no RLS (product plan 9.1: the library's tables are not application tables). So the protection is that nobody who serves a user can reach it. ADR-017 Decision 4: a function that `postgres` creates is executable by nobody until granted. Procrastinate's functions use unqualified names and do not pin `search_path`.

## Decision

1. **Queue role.** `aibos_queue`: `NOLOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT`, owns nothing, member of nothing. It alone holds rights on the queue schema: USAGE; SELECT, INSERT, UPDATE, DELETE on the tables; USAGE, SELECT on the sequences; EXECUTE on every `procrastinate_*` function. Nothing goes to `anon`, `authenticated`, `service_role`, `authenticator` or PUBLIC. A test checks every ACL entry of the schema against that allowlist, and a later task (T009) repeats the check.
2. **Reach.** `aibos_api` is granted `aibos_queue` with `SET true, INHERIT false, ADMIN false`. The worker's pool logs in as `DATABASE_URL`, runs the API's bypass-role query and decision, then `SET ROLE aibos_queue`, on every new pool connection and on Procrastinate's LISTEN connection (`configure`). A refusal at `open()` raises `UnsafeDatabaseRole`. This replaces ADR-017 Decision 1's "one membership": `aibos_api` has two, `authenticated` and `aibos_queue`. `aibos_queue` is not a bypass role, so the startup guard still passes.
3. **Residual (owner accepted, Q2).** Code running as `aibos_api` can itself `SET ROLE aibos_queue` and read every business's job rows, the same class of residual as ADR-017's `SET LOCAL ROLE authenticated`. It guards against a forgotten context, not arbitrary SQL in the process. Mitigations: a test fails if an API module outside `core.jobs` imports the adapter or names `job_status`, and payloads carry identifiers only.
4. **Enqueue function.** `procrastinate.aibos_enqueue_v1(task_name text, payload jsonb) returns bigint`, `SECURITY DEFINER`, owner `postgres`, `search_path = ''`, every relation, type, cast target and function schema-qualified (type names too: under an empty path the session's temporary schema is searched first for types, so an unqualified `uuid` could be a type a caller planted in `pg_temp`, with a cast that would run as `postgres`; a test plants one and expects it never to run), no dynamic SQL, PUBLIC revoked and EXECUTE granted to `aibos_api` only, in the same migration. It takes no `business_id` argument: it reads the business from the setting in 5, and refuses a missing or non-UUID business, a business without this transaction's marker, a task name that does not match `^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$` (or is over 128 characters) and a payload that is not a JSON object or is over 8,192 bytes. Every refusal is one fixed error (SQLSTATE 22023, "job rejected") that echoes nothing.
5. **The job's business (owner decision 2026-11-28; it replaces the first design, which read `request.jwt.claims`).** `aibos_api.core.jobs.business.apply_job_business(session, business_id)` runs one statement: `set_config('aibos.job_business_id', <uuid>, true)` and `set_config('aibos.job_xact', pg_current_xact_id()::text, true)`, both transaction-local, without changing the role and without touching any `request.jwt` setting (the identity guard keeps those for identity). A caller runs it first, then `enqueue`; the adapter checks that the setting names the same business. Any role can set a custom setting, so two threats are closed in the function, not by convention:
   - **A user transaction** (`authenticated`) can set both settings, and the function still refuses it: `authenticated` has no EXECUTE on it, and no USAGE on the schema. A test sets them as that user and expects `permission denied`.
   - **A stale session-level value** on a pooled `aibos_api` connection (someone ran `set_config('aibos.job_business_id', X, false)` earlier, and a later transaction forgets the helper) is refused: the function trusts the business only if `aibos.job_xact` equals its own transaction's `pg_current_xact_id()`. A session-level value carries an older id, or none. Tests cover the business alone, a copied old marker and a made-up one; dropping the check turns them red. Code that can run SQL in the same transaction can set both, as it can call the helper: that is the same residual as 3.
6. **Pinned library functions.** The migration sets `search_path = <schema>, pg_temp` on every `procrastinate_*` function, because the definer function calls them with an empty path. A library upgrade's `CREATE OR REPLACE FUNCTION` resets this, so a test lists any function left unpinned.
7. **No `CONCURRENTLY`.** The Supabase CLI runs each migration file in one transaction, where that form fails. A test fails if any migration contains the word; an upgrade writes the plain form (a short lock on the queue table, fine until M4).
8. **User-transaction enqueue is undecided.** Inside `user_session_scope` the role is `authenticated`, which has nothing here, so an enqueue fails closed. The first user route that enqueues chooses: switch the transaction-local role back to `session_user` for the one call, or grant EXECUTE to `authenticated` with a membership check inside the function.
9. **Shape T033 builds.** The business scope opens one transaction that starts with `apply_job_business`; the handler receives that session.
10. **NOTIFY.** Procrastinate's triggers send `{"type":"job_inserted","job_id":N}` on database-wide channels, and any role may `LISTEN`. A listener learns job ids and the queue name, never a payload or a business. Accepted.

## Consequences

Good: no user path and no API transaction can read or write a queue row. The API login holds one EXECUTE. A queue migration cannot silently widen a grant (the allowlist test) or drop a pin.

Bad: the residual in 3. A library minor upgrade is a schema task with a runbook. The definer function runs as `postgres`, which has BYPASSRLS, over a table with no RLS, so it stays small. The function reads two custom settings, which any role can set; the marker check and the missing EXECUTE are what make them trustworthy.

## Alternatives considered

- **Grant the queue tables to `aibos_api`.** Simplest; any API transaction could then read every business's jobs (ADR-016 (a) forbids it).
- **`search_path = procrastinate, pg_temp` on the function** (ADR-016 (b)). Contradicts `.claude/rules/database.md`; pinning the library functions is about ten lines and also hardens them.
- **A separate `aibos_jobs` schema for the function.** Two schemas per test, and USAGE alone grants nothing.
- **Function owned by `aibos_queue`.** Needs `postgres` to be able to `SET ROLE` to it. Revisit at M4.
- **A worker login with its own password.** The clean end state; it needs `stack.sh` and `.env` changes (T020).
- **`options=-c role=aibos_queue` in the conninfo.** The bypass check would then test the wrong `current_user`.

## Revisit when

The worker gets its own login role (after T020, before M4); the first user route enqueues (decision 8); T033 changes the scope; a Procrastinate minor upgrade lands; or the database moves to hosted Postgres (M4).
