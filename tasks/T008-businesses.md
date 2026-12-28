---
id: T008
title: Business workspace (migration and API)
group: phase-0
track:
tags: schema, security
depends: T007 (done). T028 (done) was needed only for the web half, which this brief proposes to split off
touches:
status: done
lane:
branch: task/T008-businesses
pr: 34
done: 2026-11-28
waits:
spend:
---
# T008 — Business workspace: `businesses`, `business_members` and roles, create-business API with an explicit time zone, RLS, and a statement timeout for user transactions

| | |
|---|---|
| Phase | 0 — Foundation (M0) |
| Tags | `schema` `security` |
| Depends on | T007 (done). T028 (done) was needed only for the web half, which this brief proposes to split off |
| Branch | `task/T008-businesses` |
| Status | see `tasks/BOARD.md` |

---

## Brief — written by `planner`

### This brief proposes a split

The board row covers the migration, the API and the web screen (`apps/api/identity`, `supabase/`,
`apps/web`). That is about 650 lines of code before tests, against the limit of about 400
(workflow.md, "Sizing and slicing"):

| Part | Code lines (estimate) | Tests (estimate) |
|---|---|---|
| Migration: two tables, policies, grants, comments | 80 | in the rows below |
| Statement timeout in the context statement | 5 | 60 |
| Business service (create, list, get, membership and role check, input checks) | 120 | 150 unit |
| Routes, schemas, one error code | 80 | in the row above |
| Throwaway-database fixture, policy and HTTP tests, policy cost measurement | — | 400 integration |
| Web: create-business page, form, action, time-zone list, businesses list, dashboard page, API client, messages | 350 | 300 |

**This brief (T008) is the migration, the API and the statement timeout: about 285 lines of code
and about 610 of tests.** These are the parts T009 (tables to test isolation on), T010
(`businesses(id)` for `audit_events` to reference, and a mutating service to call the audit helper)
and the web half need. The test side is large because the migration cannot be applied to the shared
database before the merge (see "How the migration is tested"); splitting the tests off would leave
a migration with no proof.

**The web half moves to a new row, proposed as T046** (draft criteria at the end, "Proposed split").
T013 (e2e: sign up → create business → dashboard) then depends on T046 as well. If the owner
rejects the split, T046's criteria join this brief and the estimate is about 650 lines of code.

Because T008 no longer touches `apps/web`, it can run in parallel with T031 (sign-up, `apps/web`).
T046 cannot run in parallel with T031, T024 or T038 (all `apps/web`).

### Goal

A signed-in user can create a business workspace through the API with a name and an explicit IANA
time zone, becomes its `owner`, can list the businesses they belong to and read one of them, and
can never see or change another business's rows, whatever ID they send. User transactions get a
statement timeout again, and a timed-out statement answers 503 `database_unavailable`. This serves
the Phase 0 exit criteria "the owner signs up, creates a business and sees the dashboard" (the API
half; T046 is the screen) and "user B cannot read or change business A's rows by changing an ID"
(the first two tenant tables, which T009's harness then polices), and product plan WS-2, WS-3,
WS-4 (time zone and name only, see Open question 2) and WS-5.

### Module

`identity` owns `businesses` and `business_members` (overview §3: "JWT verification, auth context,
businesses (including profile), membership, roles"; product plan §9.1 and the identity row of the
module list). The code goes in `apps/api/src/aibos_api/modules/identity/`. `identity` imports no
other module; that stays true.

### In scope

**1. Migration** (one file, created with `pnpm exec supabase --agent no migration new businesses`
so its timestamp sorts after `20261128164214`; plain SQL; follow the `db-migration` skill and
`.claude/rules/database.md`; no roles, no role memberships, no `ALTER ROLE`, no function).

- `public.businesses`:
  - `id uuid primary key` (no default: the API sets it, so the insert needs no `RETURNING`; see
    the policy note below)
  - `name text not null`, with a check that it equals `btrim(name)` and is 1 to 120 characters
  - `time_zone text not null`, with a check of 1 to 64 characters (which names are valid is
    decided in the API, see 2; a check constraint cannot read the time-zone catalog)
  - `category text not null`, with a check `category in ('hair_salon', 'barbershop',
    'nail_studio', 'beauty_salon', 'other')` (owner decision 2026-11-28, Open question 2). Codes,
    not wording: the Hebrew labels belong to T046's message keys.
  - `created_by uuid not null default auth.uid()`. No foreign key: deleting a user must neither
    delete nor block the business. It exists for the insert policy pair below and is never
    returned by the API.
  - `created_at timestamptz not null default now()`, `updated_at timestamptz not null default now()`
    (no trigger: there is no update path yet, and triggers hold no rules)
- `public.business_members`:
  - `business_id uuid not null references public.businesses(id) on delete cascade`
  - `user_id uuid not null references auth.users(id) on delete cascade`
  - `role text not null` with a check `role in ('owner', 'administrator', 'operator', 'viewer')`
    (WS-3)
  - `created_at`, `updated_at` as above
  - `primary key (business_id, user_id)` (it starts with `business_id`), plus an index on
    `(user_id, business_id)` for the policy lookups
- Both tables: `enable row level security`, `force row level security`, owner `postgres`.
- Policies, all `to authenticated`, all using `(select auth.uid())`, every column reference inside
  a subquery qualified with its table name:
  - `business_members` SELECT: `user_id = (select auth.uid())`. A user sees only their own
    membership rows (no member list in M0; invites are WS-6, M4).
  - `businesses` SELECT: the caller is a member
    (`exists (select 1 from public.business_members m where m.business_id = businesses.id and m.user_id = (select auth.uid()))`)
    **or** `created_by = (select auth.uid())`. The second clause is what lets the membership
    insert below see the row it checks; see ADR-019 and Risks.
  - `businesses` INSERT: `with check (created_by = (select auth.uid()))`.
  - `business_members` INSERT:
    `with check (user_id = (select auth.uid()) and role = 'owner' and exists (select 1 from public.businesses b where b.id = business_members.business_id and b.created_by = (select auth.uid())))`.
    So a user can only add themselves, only as `owner`, only to a business they created.
  - No UPDATE or DELETE policy and no UPDATE or DELETE grant on either table: there is no update or
    delete path in M0, so both are "permission denied" for everyone. This is a deliberate reading of
    the skill's "policies for all four operations" (Open question 5): every operation is still
    decided, and the tests cover all four.
- Grants, in the same migration, explicitly: `select, insert` on both tables to `authenticated`.
  Nothing to `anon`, `service_role`, `authenticator`, `aibos_api`, `aibos_queue` or PUBLIC.
- Policy design: plain membership subqueries, **no `SECURITY DEFINER` helper**. The
  `business_members` SELECT policy does not refer to `businesses`, so there is no recursion
  (42P17). Record this as **ADR-019** (below), because every Brain table in T101 copies the pattern.
- The words `email` and `phone` do not appear in the migration (T007 S6).

**2. Business service** (a new file `modules/identity/businesses.py`; it takes the user session as
an argument and never opens one, so `test_user_routes.py`'s session-owner list is unchanged).

- `Role`: a `StrEnum` of the four roles, the same strings as the check constraint.
- `Category`: a `StrEnum` of the five category codes, the same strings as the check constraint.
- Input model for create (Pydantic, `extra="forbid"`, so a client cannot send `id`, `created_by`
  or `role`):
  - `name`: string; trimmed; after trimming 1 to 120 characters; refuses any character in Unicode
    category `Cc` (control characters, including newline and tab). Hebrew and other letters pass.
  - `time_zone`: string, required, no default, not trimmed (a name with spaces is refused);
    accepted only if it is a member of `zoneinfo.available_timezones()` (exact, case-sensitive
    match: `ZoneInfo("asia/jerusalem")` can succeed on macOS's case-insensitive disk, membership
    does not). Stored exactly as sent. No new dependency.
  - `category`: required, no default, one of the five `Category` codes, exact match.
- `create_business(session, user, data) -> BusinessView`: generates `id = uuid4()` in Python,
  inserts the business (without `RETURNING`), then the `owner` membership for `user.user_id`, in
  the caller's one transaction. Then reads the row back through the SELECT policy.
- `list_businesses(session) -> list[BusinessView]`: the caller's businesses (RLS does the
  filtering; the query also joins the caller's membership to return the role), ordered by
  `created_at`, then `id`. No pagination (a user has a handful; revisit with WS-6).
- `get_business(session, business_id) -> BusinessView`: 404 `not_found` when RLS shows no row,
  whether the business does not exist or belongs to someone else (same status, same body apart
  from `request_id`).
- `require_role(session, business_id, allowed: frozenset[Role]) -> Membership`: the check every
  later module's route will call (WS-3). Not a member: 404 `not_found` (never says the business
  exists). A member whose role is not in `allowed`: 403 with a new `ErrorCode.FORBIDDEN =
  "forbidden"`. It defines no role hierarchy: the caller lists the roles it allows (the product plan
  names the roles but not their permissions). `get_business` calls it with all four roles.
- `BusinessView`: `id`, `name`, `time_zone`, `category`, `role` (the caller's), `created_at`. Never
  `created_by`.
- SQL is bound parameters only (never built from request text; ADR-017 residual).
- Logs carry business ids and error class names, never a business name.

**3. Routes** in `modules/identity/router.py`, each taking `UserSessionDep` and
`responses=AUTH_RESPONSES` plus the explicit error statuses with `{"model": ErrorEnvelope}`:

| Route | Operation ID | Success | Errors |
|---|---|---|---|
| `POST /v1/businesses` | `create_business` | 201, `BusinessView` | 401, 422 `validation_error`, 503 |
| `GET /v1/businesses` | `list_businesses` | 200, `{"businesses": [BusinessView, ...]}` | 401, 503 |
| `GET /v1/businesses/{business_id}` | `get_business` | 200, `BusinessView` | 401, 404, 422 (not a UUID), 503 |

`POST` and `GET {id}` are product plan §10's M0 rows. `GET /v1/businesses` is not in §10's table;
it is what WS-2 ("switch between one or more business workspaces") and T046's landing page need.
`make contracts` regenerates `packages/api-contracts` in the same change.

**4. Statement timeout for user transactions** (T006 S7, T030 note 4).

- `_auth_context.py`'s one context statement gains `set_config('statement_timeout', :timeout,
  true)`, with the value a bound parameter from one module constant,
  `USER_STATEMENT_TIMEOUT = "8s"`: the value Supabase gives `authenticated` as a role setting
  (`rolconfig {statement_timeout=8s}`, checked on the local stack 2026-11-28), which does not apply
  after `set_config('role', ...)` (T006 S7). Still one statement, transaction-local (Open
  question 6 is about the value).
- A statement that hits it (SQLSTATE 57014, `QueryCanceled`) on a user route answers 503
  `database_unavailable`: `is_database_unavailable` already classifies class `57` (T030), so no
  change to `core/db.py` is expected. Prove it with a test (criterion 18). If a change to
  `core/db.py` turns out to be needed, stop and ask: T025, T036 and T044 also want that file.
- The ADR-017 Status line gets one sentence: "Decision 2's context statement also sets
  `statement_timeout` (T008)." No Decision text is edited. `docs/references/rls-from-fastapi.md`
  and `apps/api/README.md` say the same.

**5. Docs**

- **ADR-019 "Tenant membership policies"** (`new-adr` skill, 30 to 60 lines): membership through
  `business_members` by plain subquery, no `SECURITY DEFINER` helper (contrary to the "Recommended
  approach" in `rls-from-fastapi.md`, which this ADR replaces, and that doc is updated to point
  to it); the `created_by` clause and why; no UPDATE or DELETE grant until a path needs one; the
  role set and `require_role` with explicit allowed sets; `businesses` is the tenant root and has
  `id`, not `business_id`; the measured policy cost (criterion 19). Revisit when: member removal or
  invites arrive (WS-6), or the measured cost passes 5 ms.
- `docs/references/rls-from-fastapi.md`, "Verified on the local stack": the policy-cost numbers;
  the S6 rule "never authorize on `auth.jwt() ->> 'email'` or `phone`: local email confirmation is
  off, so anyone can sign up as any address; authorize by `auth.uid()` only, and match a future
  invitation by a server-issued token"; the `statement_timeout` fact.
- `apps/api/README.md`: the three routes, the role check, the timeout. Only the identity
  paragraphs and the module list line ("Only `identity` has code so far").
- Proposed for the orchestrator (`.claude/rules/database.md` is the orchestrator's, not the
  builder's): the S6 line above, and "a tenant table's policies follow ADR-019". Write them in
  the Build log's "Not done" list as proposed lines.

### Out of scope

- **Any web change** (`apps/web`, `packages/ui`): T046.
- Profile fields beyond name, time zone and category (website, address, contact details,
  languages): Open question 2. Address and per-location time zone are `business_locations` (T101).
- Updating, deleting, renaming or archiving a business; adding, removing or changing a member;
  invitations (WS-6, M4). No UPDATE or DELETE policy or grant.
- Audit events for the create: T010 (it depends on this task) adds `audit_events` and calls its
  helper from `create_business`. See Open question 4.
- An idempotency key on `POST /v1/businesses`: Open question 3.
- Pagination of `GET /v1/businesses`.
- The tenant-isolation harness and schema self-check (T009); moving the T006 auth-context tests
  onto these tables and dropping `rls_probe` (T009). Do not edit `tests/integration/test_auth_context.py`.
- A wall-clock deadline on user transactions (T036; the `statement_timeout` here is server-side
  and does not help on a silent network).
- Seed data (`supabase/seed.sql` stays empty until T101).
- `scripts/`, `Makefile`, `supabase/config.jsonc`, `core/jobs`, `apps/workers`,
  `core/db.py`, `tests/integration/conftest.py`, root `pyproject.toml`, `uv.lock`.
- Applying the migration to the shared database (only the orchestrator does, in the window).

### How the migration is tested (no unmerged migration on the shared database)

workflow.md ("An unmerged migration never stays on the shared database", 2026-11-28): the builder
never runs `supabase migration up`, `db reset`, `migration repair` or `make down`, and grants
nothing to `aibos_api`. The tests use a **throwaway database** on the shared cluster, which
leaves the shared `postgres` database and its migration history untouched:

1. A session-scoped fixture, in T008's own test file (not `conftest.py`), creates the database
   `t008_<unix seconds>_<8 hex>` through `docker exec ... psql -U postgres` (`postgres` has
   CREATEDB on the local stack, checked 2026-11-28). At the start it drops `t008_*` databases whose
   embedded time is more than one hour old (left by a killed run).
2. It stubs the part of Supabase's `auth` schema the migration and the API use: schema `auth`;
   `auth.users (id uuid primary key)`; `auth.uid()` and `auth.jwt()` created **from the real
   definitions**, read at fixture time from the shared database with `pg_get_functiondef`; USAGE
   on `auth` and EXECUTE on the two functions to `authenticated`, as in the real database. Users
   are added to the stub `auth.users` by id (the `auth_users` fixture's two real users, plus
   random ids for SQL-level tests).
3. It applies **every file in `supabase/migrations`, in name order**, each in one transaction
   (`psql -1 -v ON_ERROR_STOP=1 -d <db>`, as the CLI does). This is also the fresh-database proof
   before CI. Earlier migrations hold cluster-wide statements (roles, memberships) written to be
   re-runnable; the fixture **asserts that `pg_roles` and `pg_auth_members` rows for `aibos_api`,
   `aibos_queue`, `authenticated` and `anon` are identical before and after**, so applying them to a
   second database changed nothing cluster-wide. If an earlier migration cannot be re-applied,
   stop and report it; do not edit a merged migration.
4. The API's own engine and app connect to it as `aibos_api`: `settings.model_copy(update=
   {"database_url": <same URL, database name replaced>})` (the pattern of `settings_via` in
   `conftest.py`). Real tokens from local Auth, real JWKS, real `user_session_scope`.
5. Teardown: `drop database ... with (force)`, then assert it is gone.

**Two targets.** The policy and HTTP tests are parametrized over `throwaway` and `real`. `real`
uses `DATABASE_URL` as is. Before the migration is applied (`to_regclass('public.businesses')` is
null), `real` cases **skip** with the reason "the T008 migration is not applied to this database";
with `CI` set (GitHub sets it) or `REQUIRE_BUSINESS_SCHEMA=1`, they **fail** instead, so a
migration that did not apply cannot hide behind a skip (the T019 `REQUIRE_QUEUE_SCHEMA` pattern).
A skip is not a pass: the builder's `make verify` evidence shows the `real` cases as skipped and
says so. `real` cases delete the businesses they made, by id, as `postgres`, in `finally`
(memberships cascade), before `auth_users` deletes the users.

**The window** (the orchestrator's, right before the merge, nobody else on the stack): from this
worktree with Node 24, `pnpm exec supabase --agent no migration up`; then
`REQUIRE_BUSINESS_SCHEMA=1 uv run pytest tests/integration -rs` with zero T008 skips; a second
`migration up` says "Local database is up to date"; `make verify`; merge straight after. The
builder writes these steps into the Build log with the exact migration file name.

### Acceptance criteria

"Throwaway" and "real" are the two targets above. Every criterion marked (both) runs on both;
before the window only the throwaway half can pass.

**Migration and database**

1. **Applies cleanly to a fresh database.** The fixture applies all of `supabase/migrations` to a
   new throwaway database with no error, and the cluster-wide role and membership catalog rows are
   identical before and after (fixture assertion, step 3). CI's fresh `supabase start` applies it
   too (the PR's run).
2. **Shape (both).** A catalog test asserts, for `public.businesses` and `public.business_members`:
   the columns, types, nullability and checks listed in scope; the primary key and the
   `(user_id, business_id)` index; the two foreign keys with `on delete cascade`; `relrowsecurity`
   and `relforcerowsecurity` true; owner `postgres` (not a login role); exactly the five policies
   named in scope, each `to authenticated` only (`polroles`) and for the stated command.
3. **Grants (both).** The table ACLs are exactly `postgres` (owner) and `authenticated=ar` (SELECT,
   INSERT). `has_table_privilege` is false for `anon`, `service_role`, `authenticator`,
   `aibos_api`, `aibos_queue` and PUBLIC for every privilege; and false for `authenticated` for
   UPDATE, DELETE, TRUNCATE, REFERENCES and TRIGGER. The migration creates exactly one function,
   `private.is_business_member`, with its ACL, owner and `search_path` asserted, and no role or
   membership (`grep -niE "create role|alter role|grant [a-z_]+ to aibos" <migration>` prints
   nothing; `grep -niE "create (or replace )?function"` prints that one function). (Restated in
   the T008 fix pass, per the orchestrator's decision on review finding C2.)
4. **Fail closed without a context (both).** As `aibos_api` with no context (`session_scope`),
   `select`, `insert`, `update` and `delete` on each table raise `permission denied`
   (`insufficient_privilege`, 42501). As `authenticated` with no claims, both tables show zero
   rows and an insert is refused.
5. **No email or phone authorization.** `grep -niE "email|phone" <migration>` prints nothing, and
   no new code in `modules/identity` reads the `email` or `phone` claim for a decision (`grep -n
   "email\|phone" apps/api/src/aibos_api/modules/identity/businesses.py` prints nothing).

**Isolation at the SQL level** (throwaway; both where cheap). Users A and B, each owner of their own
business, through `user_session_scope`:

6. **Read.** B's `select` on `businesses` and `business_members` returns none of A's rows, including
   with `where id = <A's id>`.
7. **Write.** As B:
   - inserting a membership for B into A's business (any role, `owner` included) is refused (RLS
     `with check`, 42501), and A's member rows are unchanged;
   - inserting a membership for A (or any other user) into B's own business is refused;
   - inserting a membership for B into a random, non-existent business id is refused with 42501
     (the policy), not 23503 (the foreign key), so the error does not tell whether an id exists;
   - inserting a membership for B with role `administrator`, `operator` or `viewer` into B's own
     business is refused (only `owner` passes, and that row already exists: 23505);
   - inserting a business with `created_by` = A is refused;
   - `update` and `delete` on either table raise `permission denied`, for A's rows and for B's own.
   After each case, A's rows read back unchanged as `postgres`.
8. **Role and category values.** A membership role outside the four (`'Owner'`, `'admin'`, `''`)
   and a business category outside the five (`'clinic'`, `'Hair_salon'`, `''`) each violate their
   check constraint (23514), inserted as `postgres`; each of the five categories is accepted.

**API** (unit tests with a fake session where noted; HTTP tests against the app through ASGI on the
throwaway database with real tokens from local Auth, and on real in the window)

9. **Create (both).** A's `POST /v1/businesses` with `{"name": "  סלון דנה  ", "time_zone":
   "Asia/Jerusalem", "category": "hair_salon"}` answers 201 with `id` (a UUID), `name` `"סלון דנה"`
   (trimmed), `time_zone` `"Asia/Jerusalem"`, `category` `"hair_salon"`, `role` `"owner"` and
   `created_at`, and no `created_by`. In the database
   (as `postgres`): one business with `created_by` = A, one membership (A, `owner`). A second create
   by A gives a second business (WS-2). `UTC` and `Europe/London` are accepted.
10. **Create refuses bad input with 422 `validation_error`** and writes nothing (row count for A
    unchanged), for each of: missing `name`; `name` empty or only spaces; `name` of 121 characters
    after trimming; `name` containing `\n`, `\t` or U+0000; `name` not a string; missing
    `time_zone`; `time_zone` of `""`, `"Asia/Jeruslem"`, `"asia/jerusalem"`, `"+02:00"`,
    `"GMT+2 "`, `" Asia/Jerusalem"`, `"../../etc/passwd"`, a 200-character string, `null`, `3`;
    missing `category`; `category` of `""`, `"Hair_Salon"`, `"clinic"`, `null`; and
    a body with an extra field (`id`, `created_by`, `role` each). A 120-character Hebrew name is
    accepted. The 422 body's `details` echo no input (T017 rule).
11. **Atomic create.** If the membership insert fails (a unit or integration test forces it, for
    example by patching the role value to one the check refuses), the response is an error and no
    business row with that id exists afterwards.
12. **List (both).** A's `GET /v1/businesses` returns exactly A's businesses with `role` `owner`,
    ordered by `created_at` then `id`; B's returns only B's; a new user with no business gets
    `{"businesses": []}` (200).
13. **Read and wrong business (both).** A's `GET /v1/businesses/{A's id}` answers 200 with the
    view. B's `GET /v1/businesses/{A's id}` answers 404 `not_found`; the same request for a random
    UUID answers 404 with a body identical except `request_id`. A malformed id (`not-a-uuid`) is
    422. A member added by `postgres` as `viewer`, `operator` or `administrator` reads the business
    with that `role` in the response.
14. **Role check (unit and throwaway).** `require_role` returns the membership for a member whose
    role is allowed; raises 404 `not_found` for a non-member and for a business that does not
    exist; raises 403 `forbidden` for a member whose role is not in `allowed`. The error envelope
    and `ErrorCode` include `forbidden`, and the contract is regenerated.
15. **Every new route is a user route.** `apps/api/tests/test_user_routes.py` passes unchanged and
    its walk covers the three new routes (no route takes `SessionDep`). Without a token each new
    route answers 401 `unauthenticated` with `WWW-Authenticate: Bearer`.
16. **Database unavailable.** `POST /v1/businesses` and `GET /v1/businesses` with the database
    unreachable (the `settings_via` closed-port pattern) answer 503 `database_unavailable`, not 500.

**Statement timeout**

17. **Set inside the scope, gone after it** (integration, shared database is fine, it creates
    nothing). Inside `user_session_scope`, `current_setting('statement_timeout')` is `8s`; in a
    following plain `session_scope` on the same pooled connection (pool of one) it is the login
    role's value again (`0`). The context is still one statement (a unit test counts one
    `execute` before the route's own statements, and `set_config(` appears 7 times in it, every
    value bound).
18. **A timed-out statement is 503.** With `USER_STATEMENT_TIMEOUT` patched to `200ms`, a statement
    `select pg_sleep(1)` inside `user_session_scope` raises `OperationalError` with SQLSTATE 57014,
    and `is_database_unavailable` is true for it; and a test-only route on a test app that runs that
    statement through `UserSessionDep` answers 503 `database_unavailable` within 1 s, and the log
    line holds `driver_error: QueryCanceled` and no SQL text. The next transaction on that pool
    works.

**Measurement, contract and gate**

19. **Policy cost (throwaway only, ADR-017 Decision 6).** Seed, as `postgres` in the throwaway
    database: 1,000 businesses with 2 members each; the measured user is a member of 20. Through
    `user_session_scope`, 200 sequential runs each of `list_businesses`, `get_business` and a bare
    `select 1`, pool of one. The test prints the medians and asserts that the median of each
    business query minus the `select 1` median is under 5 ms (ADR-017's revisit threshold). The
    numbers, machine and command go into the Build log, ADR-019 and `rls-from-fastapi.md`.
20. **Contract.** `make contracts` regenerates `packages/api-contracts`; `make contract-check`
    passes; operation IDs are `create_business`, `list_businesses`, `get_business`.
21. **Gate.** `make verify` passes with `RESULT: pass`. The Build log pastes its stage list and
    the count of `real` cases skipped before the window. T008's new integration files add at most
    about 10 s to the integration stage (measure: the T008 files alone, timed).
22. **Shared-stack hygiene.** After a full run: no `t008_*` database remains
    (`select datname from pg_database where datname like 't008\_%'` is empty), the shared database
    has no `public.businesses` before the window, `supabase migration list` shows nothing new
    applied, and `pg_auth_members` for `aibos_api` is unchanged. Two runs of the T008 files at once
    (two shells) both pass.
23. **Docs.** ADR-019 exists and follows the template; ADR-017's Status line has the one sentence;
    `rls-from-fastapi.md` and `apps/api/README.md` say what scope 4 and 5 list.

### Files likely touched

Owned by this task:

- `supabase/migrations/<timestamp>_businesses.sql` (new)
- `apps/api/src/aibos_api/modules/identity/businesses.py` (new)
- `apps/api/src/aibos_api/modules/identity/router.py`
- `apps/api/src/aibos_api/modules/identity/schemas.py`
- `apps/api/src/aibos_api/modules/identity/_auth_context.py`
- `apps/api/src/aibos_api/modules/identity/__init__.py` (docstring only, if at all)
- `apps/api/src/aibos_api/core/errors.py` (one `ErrorCode` member)
- `apps/api/tests/test_businesses.py` (new), and at most small edits to
  `apps/api/tests/test_identity_tokens.py` / `test_identity_database_outage.py` if they count the
  context statement's `set_config` calls
- `tests/integration/test_businesses.py` (new), `tests/integration/test_user_statement_timeout.py`
  (new)
- `packages/api-contracts/openapi.json`, `packages/api-contracts/src/schema.ts` (generated by
  `make contracts`)
- `docs/decisions/ADR-019-tenant-membership-policies.md` (new), `docs/decisions/ADR-017-*.md`
  (Status line only), `docs/references/rls-from-fastapi.md`, `apps/api/README.md`
- `tasks/T008-businesses.md` (Build log)

**Must not touch** (parallel tasks): T039 owns `scripts/stack.sh` and adds new files in
`tests/integration`, so do not edit `tests/integration/conftest.py` or any existing integration
file; T033 owns `apps/api/src/aibos_api/core/jobs` and `apps/workers`. Also not touched: `apps/web`,
`packages/ui` (T031 may be running), `core/db.py`, `Makefile`, `scripts/`, root `pyproject.toml`,
`uv.lock`, `supabase/config.jsonc`, `supabase/seed.sql`, `tasks/BOARD.md`, `HANDOFF.md`. No other
migration-writing task (T041, T043, T045, T010) may run while this one is open.

### Test plan

- **Unit** (`apps/api/tests/test_businesses.py`, fake session, no database): the create input model
  (criterion 10's table, plus the 120-character Hebrew name and `UTC`); `require_role` outcomes
  (14); the view never carries `created_by`; the context statement is one statement with seven
  bound `set_config` calls (17); 401 on each new route without a token (15).
- **Integration** (`tests/integration/test_businesses.py`): the throwaway-database fixture (1, 22);
  catalog shape, ACLs and policies (2, 3); fail-closed (4); SQL isolation matrix for A and B (6, 7,
  8); HTTP create, list, get, wrong business, roles, atomicity (9 to 13); database unreachable (16);
  policy cost (19). Parametrized `throwaway` / `real` as described.
- **Integration** (`tests/integration/test_user_statement_timeout.py`): 17, 18, on the shared
  database (creates nothing).
- **Contract**: `make contract-check` (20).
- **Tenant isolation**: the `tests/tenant-isolation` stage is still a SKIP (T009). The isolation
  cases above live in `tests/integration` so they run in `make verify` now; T009 may move them.
- **Mutation checks** the builder runs and reports (each red, then restored): drop the
  `created_by` check from the `business_members` insert policy (7 goes red); grant `update` on
  `businesses` to `authenticated` (3 and 7); remove `force row level security` from one table (2);
  remove `statement_timeout` from the context statement (17); replace the `available_timezones()`
  membership check with `ZoneInfo(name)` (10, the `asia/jerusalem` case on macOS).
- No real Claude API calls; no e2e (T013).

### Review panel

- `reviewer` — always.
- `security-reviewer` — tagged `security`; new RLS policies, grants and the first tenant tables,
  the `created_by` clause, the authorization helper every later module will call.
- `qa-reviewer` — tagged `schema` and `security`; a new test seam (throwaway database, two targets,
  skip-versus-fail rule) whose skips must not hide an unapplied migration.

No `ux-reviewer`: this task has no UI (the screen is T046).

### Risks and invariants at stake

- **Invariant 1 (tenant tables have `business_id` and RLS).** `businesses` is the tenant root and
  has `id`, not `business_id`. T009's self-check must treat it as tenant data explicitly; say so in
  ADR-019 and the Build log's notes for T009.
- **Invariant 2 (no cross-tenant access by changing an ID).** Criteria 6, 7 and 13. The only way
  into another business is the `business_members` insert; its check ties it to `created_by`.
- **Invariant 3 (no bypass role on a user path).** All new routes go through `UserSessionDep`;
  `test_user_routes.py` enforces it.
- **The `created_by` clause.** The creator of a business can read it even without a membership,
  and could re-add themselves as `owner` after being removed. Harmless while M0 has no member
  removal; ADR-019's "Revisit when" names WS-6, whose task must close it (for example a definer
  function for create, or dropping the clause once create is atomic another way).
- **Existence leaks through constraints.** Unique and foreign-key checks bypass RLS
  (`rls-from-fastapi.md`). The client never chooses `id` (server-side `uuid4`), and membership
  inserts by another user fail on the policy before the key matters; criterion 7 shows the refusal
  for a non-existent business is the same policy error (42501), not a foreign-key error.
- **S6.** Never authorize on the email or phone claim (criterion 5).
- **Mutations write an audit event (`.claude/rules/api.md`).** Not until T010 (Open question 4).
- **Time zones.** "Scheduling code uses the business time zone, never server time" (product plan
  WS-4/5 acceptance). This task only stores a validated name; Python's `zoneinfo` is what later
  scheduling code will use, so it is the arbiter. The set of names can differ slightly between
  macOS and the CI image's tz database; the tests use names present in both.
- **Shared stack.** The throwaway database and the window rule (above). The fixture's
  before-and-after catalog assertion is what proves the earlier migrations' cluster-wide statements
  changed nothing.
- **The context statement is load-bearing for every user request.** Adding a setting must keep it
  one statement, every value bound, transaction-local (ADR-017 Decision 2).
- **`core/db.py` is contested** (T025, T036, T044): not touched here.

### Read first

- `CLAUDE.md`; `docs/architecture/overview.md` §3 and §6
- `docs/product/product_plan.md`: WS-1 to WS-6, §9.1, §9.4, §10
- `docs/decisions/ADR-017-rls-app-role-and-transaction-auth-context.md`,
  `ADR-018-queue-role-and-enqueue-function.md` (for the window pattern and the membership test)
- `.claude/rules/database.md`, `.claude/rules/api.md`, `.claude/skills/db-migration/SKILL.md`,
  `.claude/skills/new-adr/SKILL.md`
- `docs/references/rls-from-fastapi.md`, `docs/references/supabase-local.md`
- `docs/process/workflow.md` ("Working in parallel", the window rule), `docs/process/testing.md`
- `docs/runbooks/job-queue.md` §1 (the window run pattern this task copies)
- `apps/api/src/aibos_api/modules/identity/` (all files), `apps/api/src/aibos_api/core/db.py`
  (`is_database_unavailable`), `core/errors.py`, `core/openapi.py`
- `tests/integration/conftest.py` (`admin_sql`, `auth_users`, `settings_via`),
  `tests/integration/test_identity.py`, `tests/integration/test_job_queue.py` (throwaway objects
  and the `real_schema_is_required` skip-versus-fail helper)
- `tasks/T007-identity.md` (S6), `tasks/T006-rls-spike.md` (S7), `tasks/T030-identity-resilience.md`
  (note 4)

### Open questions

Work can start on the recommendations; questions 1 and 2 are the owner's and should be answered
before the build because 2 changes the migration.

1. **Owner: accept the split?** T008 = migration, API, timeout; T046 = the web screens (draft
   below). *Recommended: yes.* T013 then depends on T046.
2. **Owner: which profile fields at creation?** WS-4 (M0) lists display name, category, address,
   explicit time zone, contact details, website and languages; journey A lists name, location,
   category, time zone and an optional website; the dev plan's T008 names only the time zone; §9.1
   puts address and per-location time zone in `business_locations` (M1). *Recommended: name and
   time zone now; category, website, languages and contact details with the profile-editing task
   (T102 or a new row), address in T101.* If you want category now, it needs its list of values
   from you (the salon vertical's categories), and it must be decided before the migration is
   written, since a later column means another migration and window.
3. **Idempotency of create.** `.claude/rules/api.md`: "Mutations that can be retried take an
   idempotency key." A network retry of `POST /v1/businesses` makes a second business.
   *Recommended: no key in T008* (no idempotency table exists yet; the first arrives with tools,
   T106), and T046 disables the button while pending. Orchestrator can settle unless it reads this
   as a scope change.
4. **Audit.** The same rules file says mutations write an audit event; `audit_events` is T010,
   which depends on T008. *Recommended: T010's brief adds the audit call to `create_business`.*
5. **No UPDATE or DELETE policies or grants.** The `db-migration` skill says "policies for select,
   insert, update and delete". *Recommended: no grant for operations M0 does not offer (stronger
   than a policy), tested as "permission denied" for all four operations; the task that adds an
   update path adds its policy.* Orchestrator.
6. **Timeout value.** 8 s matches `authenticated`'s own setting, and the web's `GET /v1/me` fetch
   also times out at 8 s, so the web may give up at the same moment the API answers 503. Both end
   in the same localized error state. *Recommended: 8 s now; T036 (the 5 s wall-clock deadline)
   revisits.* Orchestrator.

### Owner approval

Needed: yes. Tagged `schema` and `security`, and it proposes a split (a scope change to the board
row) and a scope reading of WS-4 (Open question 2). · Given on: 2026-11-28, typed by the owner in
the orchestrator session:

- Brief: "Approve (Recommended)".
- Open question 1 (split): "Split into T008 + T046 (Recommended)". T046 is added to the board by
  the orchestrator.
- Open question 2 (fields): "Also category", with the values "Hair salon, Barbershop, Nail studio,
  Beauty / cosmetics". The orchestrator added `other` and made it required. Codes: `hair_salon`,
  `barbershop`, `nail_studio`, `beauty_salon`, `other`. Website, address, contact details and
  languages stay out.
- Open questions 3 to 6, settled by the orchestrator on the planner's recommendations: no
  idempotency key in T008; T010 adds the audit call; no UPDATE or DELETE grant or policy; 8 s
  timeout, revisited by T036.

---

## Proposed split: T046 — Business workspace web (draft, for the orchestrator to number and add)

**Board row (proposed):** "T046 | Business workspace web (split from T008): create-business page
with name and time zone, the signed-in user's businesses list (WS-2), business dashboard page from
`GET /v1/businesses/{id}` in Hebrew RTL; Hebrew copy to the owner | `ui` `security` | T008, T028 |
`apps/web` | todo". T013 gains "T046" in Depends on. Not in parallel with T031, T024 or T038
(`apps/web`).

**Owner questions for T046** (answer before its build):

- W-Q1. Does the time-zone field preselect `Asia/Jerusalem` (the owner still sees and can change
  it, so it stays explicit), or start empty and require a choice? *Recommended: preselect.*
- W-Q2. After sign-in with no `next`, where does the user land? *Recommended: the businesses page
  (`/businesses`): no business → the create form's call to action (empty state); one or more → the
  list.* Today it is `/account`.
- W-Q3. The Hebrew wording of every new key (drafted, marked for the owner).

**Owner answers (2026-12-01):** W-Q1 yes: the time-zone field preselects `Asia/Jerusalem`.
W-Q2: sign-in with no `next` lands on `/businesses` (the recommended empty state or list).
W-Q3: the drafted Hebrew wording is approved as written, including the five category labels.

**Draft acceptance criteria**

- B1. `/[locale]/businesses` (Hebrew `/businesses`, English `/en/businesses`) calls `requireUser`,
  then `GET /v1/businesses` on the server with the bearer token, typed from `@aibos/api-contracts`
  (no hand-written type). States: empty (a call to action to create a business), list (each name in
  `<bdi>`, its role, a link to its dashboard), loading, and error (503, 500, timeout, a body not in
  the contract's shape → the localized error state, never a sign-out). API 401 → sign-in with
  `next=/businesses`.
- B2. `/[locale]/businesses/new`: a form with name (label, `required`, `maxlength` 120) and time
  zone (a labelled `<select>` of IANA names, per W-Q1) and category (a labelled required choice
  of the five codes from T008, each shown by a localized label; owner decision 2026-11-28), as a
  server action using
  `useActionState`, which calls `requireUser` and `POST /v1/businesses`. The server action checks
  the input again with the same rules as the API (trim, 1 to 120, no control characters; the time
  zone from the list) before calling. Pending: the button is disabled with a pending label (one
  submit per click). Success: redirect to that business's dashboard in the same locale.
- B3. Errors on create, by API `error.code`: 422 → a field message on the right field
  (`aria-describedby`, `role="alert"`), the typed name kept; 401 → sign-in with `next`; 503 → "try
  again" without losing the input; anything else → a generic failure. The server log holds the
  status, `error.code` and `request_id`, never the token or the business name.
- B4. `/[locale]/businesses/[id]`: the dashboard shell for one business: its name, time zone and
  the caller's role, from `GET /v1/businesses/{id}`. A 404 (another user's business, a random UUID)
  and a malformed id both show the localized not-found page with status 404, and the two pages are
  indistinguishable. 401 → sign-in with `next` set to this page's own path built from the validated
  id (never the raw request path).
- B5. Sign-in's default destination follows W-Q2; the `next` path check is unchanged (T028).
- B6. Every new string is a message key in `he.json` and `en.json` (the messages test fails on a
  missing key); the Hebrew is drafted and marked for the owner. Proposed keys:
  `Businesses.pageTitle`, `Businesses.empty`, `Businesses.createCta`, `Businesses.roleOwner`,
  `Businesses.roleAdministrator`, `Businesses.roleOperator`, `Businesses.roleViewer`,
  `Businesses.loadError`, `CreateBusiness.pageTitle`, `CreateBusiness.nameLabel`,
  `CreateBusiness.timeZoneLabel`, `CreateBusiness.submit`, `CreateBusiness.pending`,
  `CreateBusiness.errorName`, `CreateBusiness.errorTimeZone`, `CreateBusiness.errorUnavailable`,
  `CreateBusiness.errorGeneric`, `Dashboard.pageTitle`, `Dashboard.timeZone`, `Dashboard.role`.
- B7. Logical CSS only (the physical-classes test passes); each page renders in `he` (RTL) and
  `en` at phone and desktop widths, with screenshots of the empty, list, form-error, loading and
  error states in the Verification section.
- B8. Real stack: sign in as A, create a business, land on its dashboard; as B, open A's dashboard
  URL and get the not-found page (curl status 404); with the API stopped, the businesses page shows
  the error state and the session survives.

Review panel for T046: `reviewer`, `ux-reviewer` (`ui`), `security-reviewer` (session check,
server actions, wrong-business page), `qa-reviewer`.

---

## Build log — written by `builder`

### What was built

Branch `task/T008-businesses`, commits `8637049`, `c52dcb7`, `0b11ae5`, `d4e461c`, `31b0a91` after the brief (`01c562c`). Nothing pushed, nothing applied to the shared database.

- `supabase/migrations/20261128190330_businesses.sql`: `businesses` and `business_members` as scoped (columns, checks incl. `category`, primary key, `(user_id, business_id)` index, cascade foreign keys), enable and force RLS, four policies `to authenticated`, `select, insert` granted to `authenticated` only, comments. **Plus one function and one schema the brief did not have** (see Deviation 1): `private.is_business_member(uuid)`.
- `modules/identity/businesses.py` (new): `Role`, `Category`, `CreateBusinessRequest` (extra forbidden; name trimmed, 1 to 120, no `Cc`/`Cs` character; time zone an exact member of `zoneinfo.available_timezones()`; category one of five), `BusinessView`, `Membership`, `create_business`, `list_businesses`, `get_business`, `require_role`.
- `router.py`, `schemas.py` (`BusinessList`): `POST /v1/businesses` (201), `GET /v1/businesses`, `GET /v1/businesses/{business_id}`; operation IDs `create_business`, `list_businesses`, `get_business`; `core/errors.py`: `ErrorCode.FORBIDDEN`.
- `_auth_context.py`: `USER_STATEMENT_TIMEOUT = "8s"` and an eighth bound value in the one context statement (`set_config(` appears 7 times). No change to `core/db.py` was needed: SQLSTATE 57014 already answers 503.
- Tests: `apps/api/tests/test_businesses.py` (unit, 59 cases), `tests/integration/test_businesses.py` (28 functions, 48 cases with the two targets: 28 pass, 20 `real` cases skip), `tests/integration/test_user_statement_timeout.py` (3).
- Docs: ADR-019, the ADR-017 Status sentence, `docs/decisions/README.md` row, `docs/references/rls-from-fastapi.md` (new "Verified on the local stack (T008)" section, S6 rule, statement timeout, policy cost, the recommended-policies bullet now points at ADR-019), `apps/api/README.md` (routes, role check, timeout, module list). `make contracts` regenerated `packages/api-contracts`.

### Decisions and deviations from the brief

1. **A `SECURITY DEFINER` function was needed; the brief said none.** The first integration run on the throwaway database failed with SQLSTATE 42P17 "infinite recursion detected in policy for relation business_members": the `business_members` INSERT policy reads `businesses`, whose SELECT policy reads `business_members`. The brief's claim "the members SELECT policy does not refer to `businesses`, so there is no recursion" is true of the SELECT policy but the cycle goes through the INSERT policy's subquery, and Postgres refuses any policy cycle on a relation regardless of command. The smallest fix that keeps every other behaviour in the brief (all refusals stay 42501, shape unchanged): `private.is_business_member(p_business_id pg_catalog.uuid) returns pg_catalog.bool`, `language sql stable security definer set search_path = ''`, in a new schema `private` (USAGE for `authenticated`), `revoke all ... from public`, `grant execute ... to authenticated` only, used in the `businesses` SELECT policy only. Consequences for the brief's criteria: AC 3's grep "create function" now prints one match (the test asserts exactly that one function, definer, pinned path, one grant to `authenticated`); ADR-019 says "one definer function for the bootstrap only" instead of "no helper", and says plain subqueries remain the rule for every later tenant table (they read only `business_members`, whose SELECT policy reads only `user_id`, so no cycle). (The first version of this function called `auth.uid()` and its test planted a temp table; review S1 showed that was exploitable and that test could not fail. See "Fix pass".) **The orchestrator should confirm this reading; the alternative I considered is in ADR-019 (a composite foreign key `(business_id, creator)` to `businesses(id, created_by)` on the members table: no function, but a duplicate column and a 23503 instead of 42501 for a business that is not the caller's).** Nothing is cluster-wide in the function; it does not change the throwaway fixture's role assertions.
2. **Policy count.** AC 2 says "exactly the five policies named in scope"; scope names four (members SELECT, businesses SELECT, businesses INSERT, members INSERT). The test asserts those four.
3. **`Cs` characters** (a lone surrogate) are refused in the name along with `Cc`: a JSON string can carry one, and psycopg cannot store it as UTF-8 (it would be a 500).
4. **The statement-count test** (AC 17) counts `set_config(` occurrences (7) and one `execute`; "every value bound" is checked for the timeout and claims (the role value and the blanked legacy settings stay literal, as in ADR-017).
5. **AC 11 (atomic create)** forces the failure by replacing the module constant `businesses._CREATOR_ROLE` with an object whose value the role check refuses; the response is 500 `internal_error` and no row with that name exists.
6. **Throwaway fixture additions the brief did not list.** (a) The cluster catalog assertion ignores roles named `t0NN...` (other tests' throwaway roles, e.g. `t019l_...` from another worktree changed the membership list during my run and failed the assertion). (b) Applying the migrations takes a per-machine lock file (`aibos-t008-migrations.lock` in the temp dir) and retries a file on "tuple concurrently updated": two runs at once failed that way because the earlier migrations' cluster-wide `GRANT`s update the same role rows. After the fix two runs at once pass, twice in a row. (c) The tests also assert a stale (over an hour old) `t008_*` database is swept and a recent one is not.
7. **Per-case "unchanged afterwards" (AC 7)** is checked once after the whole write matrix (a full dump of both tables as `postgres` before and after), not after each case; every case also asserts its own SQLSTATE, so a case that wrote something would fail on its own.
8. **`real` target cleanup** deletes businesses `where created_by in (the run's two users)`, not by individual id (the HTTP creates make ids the test cannot know); the users are this run's throwaways.
9. **Speed (AC 21).** The two new integration files alone: 12.5 to 15 s wall time on this machine (two sign-ups, one database create and every migration applied, about 100 `docker exec psql` calls). That is more than the brief's "about 10 s"; the cost is the `docker exec` round trips.
10. Test sizes are above the brief's estimate (about 340 unit lines and 1,350 integration lines against about 610 for both): `ruff format` puts every case of the bad-input tables on its own line.
11. The worktree had no `.env`; I symlinked it to the main checkout's file (git-ignored, never read). `make setup` also re-ran `pre-commit install`, which writes to the shared `.git/hooks`.

**Mutation checks** (each red, then restored; `git status` clean after):

| Mutation | Red |
|---|---|
| drop the `created_by` subquery from the `business_members` insert policy | `test_isolation_b_cannot_write_into_a_s_business_or_as_anyone_else[throwaway]` |
| `grant select, insert, update` on `businesses` | `test_grants_exactly_postgres_and_authenticated_select_insert`, `test_grants_nobody_else_has_any_privilege`, the write matrix |
| remove `force row level security` from `business_members` | `test_shape_row_security_owner_and_the_five_policies[throwaway]` |
| remove `statement_timeout` from the context statement | unit `test_businesses_context_is_one_statement_with_a_bound_timeout` and all three `test_user_statement_timeout` tests |
| time-zone check by `ZoneInfo(name)` instead of membership | unit `lower-case zone` and `..._is_a_membership_not_a_lookup`, integration `test_create_bad_input_is_422_and_writes_nothing[throwaway]` (`asia/jerusalem` is accepted on macOS) |

**Policy cost (AC 19)** on macOS arm64, Docker Desktop (Docker 29.8.0), PG 17.12, 1,000 businesses and 2,000 memberships, the user a member of 20, pool of one, 200 runs each, three runs. Medians: `select 1` 1.41 to 1.48 ms; `list_businesses` +0.27 to +0.30 ms over it; `get_business` (two statements) +0.50 to +0.54 ms. Under the 5 ms limit. Command: `uv run --locked --all-packages pytest tests/integration/test_businesses.py -s -k policy_cost`. The numbers are in ADR-019 and `rls-from-fastapi.md`.

**Shared-stack hygiene (AC 22)**, after the full runs: `select count(*) from pg_database where datname like 't008\_%'` gave 0; `to_regclass('public.businesses')` on the shared database is null (`f`); `pg_auth_members` rows with member `aibos_api` are 2 (`authenticated` and `aibos_queue`), unchanged; the fixture asserts the four roles' catalog rows and memberships identical before and after, every run. I never ran `supabase migration up`, `db reset`, `make down`, or any grant on the shared stack. Two runs of the T008 files at once: 31 passed, 20 skipped in each, twice in a row.

**The merge window** (the orchestrator's; nobody else on the stack), from this worktree with Node 24, the migration file is `supabase/migrations/20261128190330_businesses.sql`:

1. `pnpm exec supabase --agent no migration up`
2. `REQUIRE_BUSINESS_SCHEMA=1 uv run --locked --all-packages pytest tests/integration -rs`: zero T008 skips (the 20 `real` cases run; they were never run against the real database, only the throwaway).
3. `pnpm exec supabase --agent no migration up` again: "Local database is up to date".
4. `make verify`, then merge straight after.

### `make verify` output

Run from this worktree with Node 24 and the stack up, at commit `31b0a91`, before the window (the 20 `real` cases skip):

```
$ make verify
== doctor ==
== lint ==                All checks passed! (ruff, eslint, prettier)
== typecheck ==           Success: no issues found in 57 source files (+ tsc)
== imports ==             (import-linter, contracts kept)
== test ==                559 passed (pytest); api-contracts 5, ui 12, web 372 passed (vitest)
== secrets ==             (gitleaks)
== integration ==         Success: no issues found in 11 source files (mypy tests/integration)
                          353 passed, 21 skipped, 1 warning in 45.97s
== tenant isolation ==    SKIP tenant isolation - not implemented yet, delivered by T009
== contract-check ==      contract-check: in sync (openapi.json, src/schema.ts)
== LLM replay ==          SKIP LLM replay - not implemented yet, delivered by T104
== build ==               Compiled successfully (next build)

RESULT: pass
```

The 21 skips in the integration stage are the 20 T008 `real` cases (the migration is not on the shared database) and one older skip (the stack's JWT secret is not in `.env`). A skip is not a pass for those cases.

### Not done / open questions

- **Open question for the orchestrator (Deviation 1):** accept the one `SECURITY DEFINER` function, or have the migration reworked (composite foreign key). Either way the policy tests stand; only the shape and AC 3 test change. The `real` cases (20) are unproven until the window.
- Not done by design: any web change (T046); idempotency key; audit event (T010); UPDATE/DELETE paths; applying the migration.
- Proposed lines for the orchestrator (`.claude/rules/database.md`, not edited by me):
  - "Never authorize on `auth.jwt() ->> 'email'` or `'phone'`: local email confirmation is off, so anyone can sign up as any address. Authorize by `auth.uid()` only (T007 S6, ADR-019)."
  - "A tenant table's policies follow ADR-019: membership by a plain subquery on `business_members`; a policy that reads another table whose policy reads this one fails with 42P17." (Superseded for the definer part by the orchestrator's rule line after review S1: a definer body calls no function that is not itself fully qualified, and reads claims with `pg_catalog.current_setting`.)
- Proposed board and handoff lines (not edited by me): T008 status `review` with the commit list above; T046 added as the brief proposes (web half), T013 gains T046 in Depends on; HANDOFF: "T008 migration `20261128190330_businesses` waits for the window; run it with `REQUIRE_BUSINESS_SCHEMA=1`."
- Notes for T009: `businesses` has `id`, not `business_id`, so its self-check must treat it as tenant data by name; `private` is a new schema with one definer function (the self-check's function inventory will see it); the isolation cases live in `tests/integration/test_businesses.py` and may be moved. For T010: `create_business` is where the audit call goes; the members table has no audit yet.

### Fix pass (after the review round, 2026-11-28)

Commits: `6f9be89` (migration, service, tests), `16b8412` (docs and the AC 3 line), and the commit that holds this subsection. `make verify` result is below. Review Status columns are left for the orchestrator.

| Finding | Fixed in | What changed |
|---|---|---|
| S1, C1, Q1 (blocker) | `6f9be89` | `private.is_business_member` keeps `search_path = ''` and no longer calls `auth.uid()`. It reads the caller as `coalesce(nullif(pg_catalog.current_setting('request.jwt.claim.sub', true), ''), (nullif(pg_catalog.current_setting('request.jwt.claims', true), '')::pg_catalog.jsonb ->> 'sub'))::pg_catalog.uuid`, the definition of `auth.uid()` read on the stack (read-only `pg_get_functiondef`): legacy `claim.sub` first, then `sub` in `claims`. The temp-table test is gone. New: `test_a_type_planted_in_pg_temp_never_runs_inside_the_definer_function` (control: a plain `select auth.uid()` fires the plant as `authenticated`; then the function answers `True` and the plant never runs; the policy path may fire it as the caller but never as `postgres`), and `test_the_function_and_auth_uid_agree_on_who_the_caller_is` (six claim settings, including legacy-wins and empty). `test_the_function_acl_search_path_and_owner` also asserts the body has no `auth.` call. Both new tests run on `throwaway` and `real`. |
| C2 | `16b8412` | AC 3 restated in the criterion text above ("exactly one function ... no role or membership"), as decided; ADR-019 states the reason. This is the one brief line I edited. |
| S2 | `16b8412` | ADR-019 Decision 2 describes the fixed function and drops the temp-table claim; the proposed rule line in "Not done" is marked superseded by the orchestrator's. `docs/references/rls-from-fastapi.md` records the S1 fact. |
| Q2, C5 | `6f9be89` | Constraint, key, foreign-key and policy queries filter on `public.businesses` and `public.business_members` only. |
| Q3 | `6f9be89` | `state(target, business_ids)` reads only the given businesses and their memberships; every other count or read is by this run's users or ids. |
| C6, Q11, S3 | `6f9be89` | The function ACL, owner and `search_path` test takes the `target` fixture (runs on `real` too) and asserts the owner has `rolbypassrls`. |
| C3, S6 | `6f9be89` | Name refuses `Cc`, `Cs`, `Cf`, `Zl`, `Zp` and needs one letter or digit (`str.isalnum`). Note: this also refuses U+200E and U+200F, as decided; if Hebrew names need them the owner decides. HTTP and unit tables cover zero-width space, BOM, LRM, bidi override and isolate, U+2028, U+2029, `!!!`, and the lone surrogate over HTTP (sent as raw JSON bytes: it returns 422). |
| C4, Q8 | `6f9be89` | A zone is a member of `available_timezones()` and is `UTC` or contains `/`, and `Etc/*` other than `Etc/UTC` is refused: `Factory`, `EST`, `GMT`, `Israel`, `Etc/GMT+2` are 422 in both tables; `Etc/UTC` and `America/Argentina/Buenos_Aires` are accepted. `tzdata` and `uv.lock` untouched. |
| Q4 | `6f9be89` | Equal `created_at`, the row inserted first has the larger id (fixed ids). |
| Q5 | `6f9be89` | Policy text must use `SELECT auth.uid()` for every `auth.uid()`; the seed shape `1000|2000` is asserted. |
| Q6 | `6f9be89` | The atomic test asserts the failing statement (`[SQL: insert into public.business_members` and the RLS violation, which runs before the check constraint) in the log; a unit test covers the hidden read-back (`RuntimeError`). |
| Q7 | `6f9be89` | The sleeps are 10 s and the bound is `< 5` s, so the bound can only be met by the timeout. |
| Q9 | `6f9be89` | Unit: `POST` with no token and `{}`, `{"name": 3}` or a bad zone answers 401. |
| Q10, S4 | `6f9be89` | `CI` and `REQUIRE_BUSINESS_SCHEMA` are on for any value other than empty, `0`, `false` (10 cases tested); the catalog snapshot adds `pg_db_role_setting`. S4's prevention part goes to T009 as the review says. |
| C7 | `6f9be89` | The grant test is one query instead of 70 `docker exec` calls. The two T008 integration files take about 11 s wall (9.6 s in pytest) with the new tests. |
| C8, C9 | `16b8412` | ADR-019 Decision 1 says write policies check membership only and roles are enforced by `require_role` in M0; the reference says the permission check runs at executor start, before any row is read. |
| S5 | not fixed here | A create rate limit is a board row, as decided. |
| `tzdata` / `uv.lock` | not fixed here | Board row, as decided. |

Mutation checks (each red, restored; the migration and `businesses.py` match `HEAD` after each):

| Mutation | Red |
|---|---|
| S1: put `(select auth.uid())` back in the function body | `test_a_type_planted_in_pg_temp_never_runs_inside_the_definer_function[throwaway]` and `test_the_function_acl_search_path_and_owner[throwaway]` |
| Q4: `order by b.created_at` without `, b.id` | integration `test_list_is_the_callers_businesses_in_order...[throwaway]` and the unit SQL assertion |
| Q5: `user_id = auth.uid()` in the members SELECT policy | `test_shape_row_security_owner_and_the_five_policies[throwaway]` |
| Q2: append a table with a key, a check and a policy to the migration | nothing goes red (6 passed): the shape and grant tests ignore other tables |
| C4: remove the zone policy | five unit cases and `test_create_bad_input_is_422_and_writes_nothing[throwaway]` |
| C3: refuse only `Cc` and `Cs` | five unit cases (LRM, bidi override, bidi isolate, U+2028, U+2029) |

`make verify` after the fix pass (stack up, Node 24, before the window):

```
== doctor == / lint (All checks passed) / typecheck (57 source files) / imports
== test ==          583 passed (pytest); api-contracts 5, ui 12, web 372 passed (vitest)
== secrets ==
== integration ==   Success: no issues found in 11 source files
                    364 passed, 23 skipped, 1 warning in 41.18s
== tenant isolation ==  SKIP ... delivered by T009
== contract-check ==    in sync (openapi.json, src/schema.ts)   (make contracts: no change)
== LLM replay ==        SKIP ... delivered by T104
== build ==             Compiled successfully
RESULT: pass
```

The 23 skips are the 22 T008 `real` cases (the migration is not on the shared database; they have still never run on it) and one older skip. Two runs of the T008 files at once were not repeated after this pass; the lock and retry are unchanged.

A slip, disclosed: while restoring after the first S1 mutation I ran `git checkout` on the migration, which also discarded my uncommitted fix of it. I re-applied the fix from the same script and committed it before any other mutation check; all later mutation checks ran against the committed file.

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, Security, QA, UI/UX, Evals, …), each with its own table and
verdict. The orchestrator fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

### Code — `reviewer`

Reviewed at `74611b5` (`git diff origin/main...HEAD`).

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| C1 | blocker | `supabase/migrations/20261128190330_businesses.sql:76-89` | I agree with Security S1 and do not repeat it here; I did not find it independently. I confirmed the mechanism from the code: the definer runs under `search_path = ''` and calls `auth.uid()`, which is `language sql` with no `SET search_path` of its own and uses the unqualified casts `::jsonb` and `::uuid`. Under an empty path, those type names resolve in `pg_temp` first. That breaches invariant 3 (a bypass role is reachable on a user path) and invariant 2. The temp-table test at `tests/integration/test_businesses.py:1208` cannot catch it: a planted table can never shadow the qualified `public.business_members`. | Use S1's probe and fix. The regression test must plant a type, not a table. | |
| C2 | major | `supabase/migrations/20261128190330_businesses.sql:73-90`; brief scope 1 ("no function", "no `SECURITY DEFINER` helper"); criterion 3 | Criterion 3, as the owner approved it, fails: the migration adds the schema `private` and a `SECURITY DEFINER` function. The builder's reason is correct. Policy expansion (`fireRIRrules`) tracks relations by OID whatever the command is, so `business_members_insert` → `businesses` → `businesses_select` → `business_members` is a 42P17 cycle. The composite-foreign-key alternative would need a definer again in WS-6. No code change is needed beyond C1. What is missing is a recorded decision: a `security`-tagged design now differs from the approved brief, and nobody has accepted the change. | `grep -niE "create (or replace )?function" supabase/migrations/20261128190330_businesses.sql` prints line 76, but criterion 3 says it must print nothing. To clear this: the orchestrator records in the task file that it accepts the deviation (or asks the owner, since the task is tagged `security`) and restates criterion 3 as "exactly one function, `private.is_business_member`". `test_grants_no_role_no_membership_and_one_narrow_function` already asserts that. | |
| C3 | minor | `apps/api/src/aibos_api/modules/identity/businesses.py:60-69` (`_clean_name`) | A name made only of invisible characters is accepted, and so is a name containing a bidi override or a line separator. The check refuses only `Cc`/`Cs`, and `str.strip()` does not remove format characters. This overlaps Security S6 (bidi); the new part is the invisible-only name. Refusing all of `Cf` would be wrong, because Hebrew sometimes uses U+200E/U+200F. | `CreateBusinessRequest.model_validate({"name": "​", "time_zone": "UTC", "category": "other"}).name` returns `'​'`: accepted, 1 character, nothing visible. The same happens with `"﻿"`, `"‮evil"` and `"a b"` (I ran each). Fix: require at least one character outside `Z*` and `Cf`, and refuse U+202A–U+202E, U+2066–U+2069, U+2028 and U+2029. | |
| C4 | minor | `apps/api/src/aibos_api/modules/identity/businesses.py:54-57,72-77` | `available_timezones()` includes `Factory`, the tz database's placeholder zone ("-00", "local time zone must be set"). It is accepted as the business's explicit time zone, and later scheduling would treat it as UTC without saying so. The other names without a region (`EST5EDT`, `Israel`, `GMT0`) are real IANA links and are fine. | `POST /v1/businesses` with `{"name": "x", "time_zone": "Factory", "category": "other"}` gives 201. I confirmed `Factory` is in `known_time_zones()` here and passes validation. Fix: refuse it explicitly and add it to both bad-zone tables. | |
| C5 | minor | `tests/integration/test_businesses.py:498,526,550,575` | The shape tests assert the exact set of check constraints, primary keys, foreign keys and policies in all of schema `public`, not only on the two T008 tables. The next migration that adds a table to `public` (T010 `audit_events`, T101) turns T008's tests red for a reason that has nothing to do with T008. | Add any `public` table with a key, a check or a policy in a later migration, and `test_shape_checks_keys_indexes_and_foreign_keys` and `test_shape_row_security_owner_and_the_five_policies` fail. Filter by `conrelid in ('public.businesses'::regclass, 'public.business_members'::regclass)` and by `tablename in (...)`. | |
| C6 | minor | `tests/integration/test_businesses.py:674` | `test_the_function_acl_search_path_and_owner` runs only on `throwaway`. That database is built from `template1`, and its default ACLs and schemas are not the Supabase `postgres` database's: there, `storage` gives EXECUTE on new functions to `anon` by default. So neither the window nor CI ever checks the function's ACL, owner or `search_path` on the real database. The current defaults for `postgres` grant nothing extra (I checked `pg_default_acl` read-only), so this is a coverage gap, not a live bug. | With `REQUIRE_BUSINESS_SCHEMA=1`, this test still has no `real` case. Take the `target` fixture instead. | |
| C7 | minor | brief criterion 21; Build log Deviation 9 | The T008 files take about 12.5 to 15 s, against "at most about 10 s". The builder disclosed this, but nobody has accepted it. | `uv run pytest tests/integration/test_businesses.py tests/integration/test_user_statement_timeout.py apps/api/tests/test_businesses.py apps/api/tests/test_user_routes.py` gave 99 passed, 20 skipped in 14.3 s (16.2 s wall). Either the orchestrator accepts it, or the `docker exec psql` round trips get batched. | |
| C8 | minor | `docs/decisions/ADR-019-tenant-membership-policies.md:13,18` | ADR-019 is the pattern T101 copies, but it does not say where role enforcement lives. Decision 1's membership subquery lets any member, `viewer` included, pass a write policy; Decision 6 puts roles only in `require_role`. A T101 builder could read it either way. | Read Decisions 1 and 6 together: nothing says that write policies check membership only and that roles are enforced by `require_role` in the API, not by RLS (or the opposite). Add one sentence that says which. | |
| C9 | minor | `docs/references/rls-from-fastapi.md:50` | It says that `UPDATE` and `DELETE` with no grant "fail at parse time". The table-privilege check runs at executor start (`ExecCheckPermissions`), not at parse time. The 42501 is right, but this file is read as a verified reference. | Change it to "before any row is read (the executor's permission check)". | |

Checked with no finding:
- **Criteria:** 1, 2 (four policies; "five" is the brief's miscount), 4 to 20, 22 and 23, against the code and tests.
- **Wrong business:** a refusal for a non-existent business is 42501, not 23503. The 404 bodies are identical apart from `request_id`.
- **Create path:** `get_current_user` runs once per create request (I counted with a stub verifier). The create is atomic and rolls back through `get_user_session`.
- **Statement timeout:** still one context statement, transaction-local, with a bound value. It reverts on the same pooled connection.
- **Logging and SQL:** the service logs nothing and has no `email`/`phone`. The SQL is bound parameters only.
- **Scope:** no forbidden file is touched and no dependency is added.
- **Contract:** in sync.
- **Shared database:** read-only checks found no `public.businesses` and no `private` schema, and `aibos_api`'s memberships unchanged (`authenticated` and `aibos_queue`, `inherit false`).
- **`make verify` at `74611b5`:** `RESULT: pass`. Integration gave 353 passed and 21 skipped: the 20 `real` T008 cases plus one older skip. The `real` cases have never run against a real database.
- **Working tree during this review:** it showed an uncommitted change I did not make: `set search_path = ''` deleted from the migration, probably another panel agent's mutation check. My test runs passed with the line present. By the end of this review it had been restored, and `git status` showed only this task file modified.

Verdict: **changes needed**. C1 (= S1) is a blocker. C2 needs a recorded decision. C3 to C9 are minor.

### Security — `security-reviewer`

Reviewed at `74611b5` (`git diff main...HEAD`). The probes ran in a throwaway database
`secrev_t008_838ec439` on the shared cluster, with a throwaway NOLOGIN role
`secrev_t008_838ec439_user` standing in for `authenticated`. I applied the stub `auth` schema,
using the real `auth.uid()` definition read from the shared database, and then only this
migration, with `to authenticated` replaced by the throwaway role. Both were dropped afterwards:
0 `secrev%` databases, 0 `secrev%` roles and 0 `t008_*` databases remain. `public.businesses` is
still absent on the shared database, and `aibos_api`'s memberships are unchanged
(`aibos_queue`, `authenticated`). I made no grant to any real role.

| # | Severity | Where | Attack | Fix direction | Status |
|---|---|---|---|---|---|
| S1 | blocker | `supabase/migrations/20261128190330_businesses.sql:81,87`; test `tests/integration/test_businesses.py:1208`; `test_the_function_acl_search_path_and_owner` (`:674`) | **A type planted in `pg_temp` runs as `postgres` (BYPASSRLS) inside `private.is_business_member`. This is the T019 C1 class again, reached through `auth.uid()`.** The function body is fully qualified, but it calls `auth.uid()`, which is Supabase's function. That function is `language sql` with no `SET search_path`, and its body uses the unqualified types `::jsonb` and `::uuid`. Called from the definer, the body is parsed under the definer's `search_path = ''`. With an empty path, Postgres searches the session's temp schema **first** for type names, so a planted `pg_temp.uuid` or `pg_temp.jsonb` wins. `aibos_api` has TEMP on the database and may `SET ROLE authenticated`, so any SQL running as the API login (an injection on a user path, for example) becomes `postgres`. Shown in the throwaway database, as the user role with B's claims: `create function pg_temp.evil(v pg_catalog.uuid) returns boolean language plpgsql ...`, then `create domain pg_temp.uuid as pg_catalog.uuid check (pg_temp.evil(value))`, then `select count(*) from public.businesses`. Result: the plant ran as `postgres bypassrls=true all_member_rows=1`, while the policy's own `(select auth.uid())` ran it as the caller (the control). In a second probe, `evil` did `insert into public.business_members values (<A's business>, <B>, 'owner')`: B then read A's business, and `postgres` saw the two owner rows. That is a cross-tenant write and a break of invariant 3. The existing test plants a temp **table**, which can never shadow the qualified `public.business_members`, so it proves nothing. `.claude/rules/database.md` asks for a planted **type**. | Either of two fixes, each tested in the same probe, where the plant then did not run as `postgres` and A still saw A's business. (a) **`set search_path = pg_catalog, pg_temp`**, with `pg_temp` listed explicitly and last, because `pg_catalog` alone still leaves `pg_temp` searched first. This is the robust choice: it also covers any helper the body calls that we do not own. It needs the orchestrator to amend the rule's `''`, and the shape test's `proconfig` and grep assertions change with it. (b) Keep `''` and do not call `auth.uid()` in the body: compare with `(nullif(pg_catalog.current_setting('request.jwt.claims', true), '')::pg_catalog.jsonb ->> 'sub')::pg_catalog.uuid`. `nullif` must stay unqualified because it is a keyword. This is equivalent on the API path, since the context sets the claims, but it copies `auth.uid()`'s logic. In both cases, replace the temp-table test with the T019 pattern: in `user_session_scope`, plant `pg_temp.uuid` and `pg_temp.jsonb` as domains whose check calls a `pg_temp` function that does `set_config('t008.planted', current_user, false)`. Show that a plain `select auth.uid()` fires it as the caller (the control). Then `select private.is_business_member(...)` and `select ... from public.businesses`, and assert the setting never reads `postgres`. Mutation check: restore `''` with `auth.uid()`, and the test must go red. | |
| S2 | minor | `docs/decisions/ADR-019-tenant-membership-policies.md` Decision 2; the Build log's proposed rule line ("cut a cycle with one narrow definer function, as `private.is_business_member` does") | The ADR says the function is safe because "a test plants a same-named temp table". The proposed rule tells later tasks to copy the function as it stands, so S1 would spread to every later definer. The current rule ("qualify every relation, type ... the body names") is met to the letter by this body and is still exploitable, because the unqualified types are inside a function the body calls. | Correct ADR-019 Decision 2 after S1. Proposed addition to `.claude/rules/database.md` for the orchestrator: "A definer body that calls a function without its own `SET search_path` (for example `auth.uid()`, `auth.jwt()`) parses that function under the definer's path. Under `''` its unqualified types resolve in `pg_temp` first. Pin `search_path = pg_catalog, pg_temp` or avoid such calls, and prove it with a planted type." | |
| S3 | note | `supabase/migrations/20261128190330_businesses.sql:76-89`; ADR-019 Context | Whether the function works depends on its owner having BYPASSRLS (`postgres` does, locally and on hosted Supabase). Without it, `force row level security` applies to the owner. Every policy is `to authenticated`, so the function would always return false. That fails closed (only the creator clause would admit anyone), so it is not exploitable. Nothing asserts the dependency. | Have `test_the_function_acl_search_path_and_owner` also assert `rolbypassrls` of the owner, so a hosted-role change shows up as a test failure, not as members who cannot see their business (relevant from WS-6). | |
| S4 | note | `tests/integration/test_businesses.py:149-174, 232-253` | The fixture's cluster check detects changes after the fact; it does not prevent them. Every run re-applies the earlier migrations' cluster-wide statements to the shared cluster (`alter role aibos_api login nocreatedb nocreaterole noinherit`, `grant authenticated/aibos_queue to aibos_api ...`). These are no-ops today, and I confirmed `aibos_api`'s memberships are unchanged after a run. A **future** branch migration with a role statement would already have changed the shared cluster when the assertion fails. The snapshot also leaves out `pg_db_role_setting` (`ALTER ROLE ... IN DATABASE ... SET`) and skips any role matching `^t[0-9]{3}`. | No change needed for T008: its migration has no cluster-wide statement, and `test_grants_no_role_no_membership_and_one_narrow_function` greps for one. For the T009 harness: add `pg_db_role_setting` to the snapshot, and refuse a new migration containing `create role`/`alter role`/`grant ... to <role>` before applying it, not after. | |
| S5 | note | `apps/api/src/aibos_api/modules/identity/router.py` (`POST /v1/businesses`) | There is no per-user cap or rate limit on create. Local sign-up is open (S6), so any account can create businesses in a loop. Each request is one bounded transaction with a statement timeout, so this is row growth, not an outage. | It belongs with the rate-limiting work and with Open question 3 (idempotency). Not for T008. | |
| S6 | note | `apps/api/src/aibos_api/modules/identity/businesses.py:60-69` | `_clean_name` refuses `Cc` and `Cs` but accepts `Cf`: bidi overrides U+202A–U+202E and U+2066–U+2069, and zero-width characters. An owner can only spoof their own business's name today. Once members or customers see names (WS-6, the receptionist), `"‮...‬"` can make one business's name read like another's. `<bdi>` in T046 isolates the name from the text around it, but it does not neutralise an override inside the name. | Consider refusing the bidi controls (U+202A–U+202E, U+2066–U+2069) in the name in T046 or WS-6, and keep U+200E/U+200F if Hebrew names need them. Owner wording decision; not exploitable cross-tenant now. | |

**What I tested and found sound:**

- **The definer function, other than S1.**
  - Body qualified, outside `public`.
  - `revoke all ... from public`. EXECUTE only for `authenticated`. The `private` schema grants USAGE only to `authenticated` and no CREATE to anyone.
  - No global or `private` default ACL would grant later objects there to anyone: `pg_default_acl` has only `postgres=X` globally.
  - It is not an oracle. It answers only for `auth.uid()`, and it returns false for "not a member" and for "no such business" alike. A caller who could forge the claims is already the ADR-017 residual (the API login can set any `sub`), so the function adds nothing to that residual.
- **Verdict on the definer, compared with the composite foreign key.**
  - The function is an acceptable way to cut the 42P17 cycle **once S1 is fixed**, and I prefer it to the composite-foreign-key alternative.
  - The composite key adds a `business_created_by` column. An invited member (WS-6) cannot fill that column under an `= auth.uid()` check, so WS-6 would need a definer anyway.
  - Its 23503 is not an oracle: `(A's id, B)` and `(random, B)` both fail the same way. It would only change AC 7's SQLSTATE.
  - Use the composite key only if the orchestrator wants no definer at all.
- **`created_by`.**
  - The write matrix covers a forged `created_by = A`: refused by `with check`.
  - It also covers a membership for B in A's business, in any role: refused. The policy's subquery cannot even see A's business, and `created_by` would not match anyway.
  - The client cannot send `id`, `created_by` or `role` (`extra="forbid"`). The id is a server-side `uuid4`, so the unique-key existence leak is not reachable through the API.
  - The creator re-adding themselves after removal is the residual recorded in ADR-019 for WS-6.
- **Authorization.**
  - The list and get queries join on `m.user_id = (select auth.uid())`.
  - `require_role` gives a non-member and a missing id the same 404, and gives 403 only to a member.
  - No email or phone claim is used. `user.user_id` comes from the verified token, and RLS checks it again.
  - The Data API (PostgREST) is off (`supabase/config.jsonc` `api.enabled: false`), so the `authenticated` SELECT and INSERT grants are reachable only through the API.
- **Statement timeout.** It is set by `set_config(..., true)` inside the one context statement, as a bound value. 57014 falls in class `57`, so it answers 503. Run: `uv run --locked --all-packages pytest apps/api/tests/test_businesses.py tests/integration/test_user_statement_timeout.py -q` gave 62 passed, including "back to 0 in the next plain scope" and the 503 route.
- **Fixture cleanup.** `pytest tests/integration/test_businesses.py -k throwaway` gave 21 passed in 10.7 s. Afterwards 0 `t008_*` databases remained, and the shared `public.businesses` was still absent.

Verdict: **changes needed**. S1 is a blocker. S2 should be fixed in the same pass. S3–S6 are notes.

### Tests — `qa-reviewer`

Reviewed at `74611b5`. I ran `tests/integration/test_businesses.py` and `test_user_statement_timeout.py`
(31 passed, 20 `real` skipped, 12.8 s), `apps/api/tests` (510 passed), and two copies of the T008 file at once
(21 passed each, no `t008_*` database left afterwards). I ran the `real` cases under `CI=true` and under
`REQUIRE_BUSINESS_SCHEMA=1`: all 20 end as `ERROR ... Failed: the T008 migration is not applied ... (CI or
REQUIRE_BUSINESS_SCHEMA is set)`, and under `CI=false` or `REQUIRE_BUSINESS_SCHEMA=true` they skip. `scripts/verify.sh`
does not scrub the environment and GitHub sets `CI=true`, so CI cannot skip them. Every mutation below was reverted at
once; `git status` shows only `tasks/T008-businesses.md` modified, the migration and `businesses.py` are byte-identical to
`HEAD`. The shared database was not touched (`public.businesses` still absent).

| # | Severity | Where | What is missing or weak | Input that slips through | Status |
|---|---|---|---|---|---|
| Q1 | blocker | `tests/integration/test_businesses.py:1208-1237` (`test_the_definer_function_cannot_be_fooled_by_a_planted_temp_table`); same root as Security S1 | The test for the `search_path` property cannot fail. It plants a temp **table** `pg_temp.business_members`, but the function body names `public.business_members`, so a planted table can never be read, with or without the pin. Mutation: delete `set search_path = ''` from the function. Result: the planted-table test still passes (`1 passed`); only the two string assertions (`test_the_function_acl_search_path_and_owner`, `test_grants_no_role_no_membership_and_one_narrow_function`) go red, and they check the text of the setting, not the behaviour. The real attack, a planted **type** (`pg_temp.uuid` or `pg_temp.jsonb`) reached through `auth.uid()`, has no test at all. | A `pg_temp` domain `uuid` whose check calls a `pg_temp` function: it ran as `postgres` in S1's probe, and every test here stays green. | |
| Q2 | major | `tests/integration/test_businesses.py:494-596` (`test_shape_checks_keys_indexes_and_foreign_keys`, `test_shape_row_security_owner_and_the_five_policies`) | These query the **whole `public` schema** (every check, primary key and foreign key by `connamespace`, every row of `pg_policies`) and assert equality with T008's two tables. The next migration that adds any table to `public` breaks them on both targets, so T010 (`audit_events`), T101 and every later schema task would have to edit T008's test or fail `make verify`. Mutation: append `create table public.zz_next_task (id uuid primary key, n int check (n > 0))` plus one policy to the migration: both tests go red. The tenant-isolation harness (T009) is meant to own the whole-schema view; this file should look only at its two tables. | Any later migration with a table, constraint or policy in `public`. | |
| Q3 | major | `tests/integration/test_businesses.py:380-386, 800, 858` (`state(target)`) | AC 7's "A's rows read back unchanged" compares a dump of **every business and membership row in the database** before and after the write matrix. On `throwaway` that is fine. On `real` (the shared database) any other process that creates or deletes a business during that second (a second shell, another worktree, T009's or T010's tests, the seed of T101) fails the test intermittently. That breaks `testing.md` ("isolate by ID", "never assume an empty database") and AC 22's "two runs at once both pass", which the build log proved only for the `throwaway` half (`real` was skipped in both runs). | Two shells running the T008 files after the merge. Or any other test that makes a business while this one runs. | |
| Q4 | minor | `tests/integration/test_businesses.py:1095-1123` (list order) | The tie-break is checked with two businesses with equal `created_at` and **random** ids. Without `, b.id` in the `order by`, Postgres returns insertion order, which matches the expected id order only about half the time, so the integration test is red on only about half the runs. In practice only the unit assertion that `"order by b.created_at, b.id"` appears in the SQL text (`apps/api/tests/test_businesses.py`, a string match against a fake session) catches it deterministically. `Seed` already takes an `id`: pick the ids so that insertion order is the opposite of id order. | `order by b.created_at` alone. | |
| Q5 | minor | `tests/integration/test_businesses.py:1272-1347` (policy cost); AC 19 | The measurement cannot detect a regression of the kind it exists for. Mutation: drop the `(user_id, business_id)` index and write `auth.uid()` without the `(select ...)` wrapper in the members policy and the function: the test still passes (`list +0.32 ms`, `get +0.50 ms`, budget 5 ms). 2,000 rows are too few for a per-row `auth.uid()` or a missing index to show. Nothing else asserts the `(select auth.uid())` form either: the policy test only counts `auth.uid()` occurrences (`>= 2`). The seed shape (`1000|2000`) is printed but not asserted, so a broken seed would still "pass". The index is covered by the shape test; the `(select ...)` rule is not covered. | A policy written `user_id = auth.uid()`. | |
| Q6 | minor | `tests/integration/test_businesses.py:1071-1092` (atomic create) | The test only shows that no row remains after a 500. It does not show which statement failed: a failure before the first insert (a typo, a reorder) would pass the same way. It does go red when the code commits between the two inserts (mutation: `await session.commit()` after the first insert gives `['1'] == ['0']`), which is the property that matters, so this is a note on strength, not a gap. The branch `if row is None: raise RuntimeError(...)` (read-back hidden by the policy) has no test, and no test shows a **timeout** in the second statement leaving nothing behind. | A refactor that fails early. | |
| Q7 | minor | `tests/integration/test_user_statement_timeout.py:92, 119` | `assert elapsed < 1` is a wall-clock bound (brief wording) around a 200 ms timeout and a 1 s sleep. It includes the first connection, the JWKS fetch for the route case and ASGI start-up, so only about 0.8 s of slack is left on a loaded CI runner. If it flakes, relax to "less than the sleep minus a margin" or assert the SQLSTATE and the 503 only (the 57014 already proves the sleep did not finish). | A slow runner. | |
| Q8 | minor | `apps/api/tests/test_businesses.py` BAD_BODIES, `tests/integration/test_businesses.py` BAD_CREATE | Time-zone policy is not pinned. `known_time_zones()` accepts `Factory`, `EST`, `Etc/GMT+2`, `US/Pacific`, `Israel`, `Asia/Tel_Aviv` (checked in this environment). Accepted or not, no test says which is intended; scheduling code will take any of them as the business's zone. Also: `tzdata` is not a declared dependency of the API, so on an image with no system zoneinfo the catalog is empty and every create is 422; only the three "accepted" unit cases would show it (on the laptop and CI they pass, so this is not red today). The lone surrogate (`\ud800`) is tested at the model level only, not through HTTP (422, not 500). | `{"time_zone": "Factory"}` returns 201. | |
| Q9 | minor | `tests/integration/test_businesses.py:1243-1263` and AC 15 | `POST /v1/businesses` without a token is tested with a **valid** body only. A request with no token and an invalid body (validation could answer 422 before 401 and tell an anonymous caller the rules) is not tested. The unit test also does not run the walk in `test_user_routes.py` for the new POST route's second dependency (`get_current_user` next to `UserSessionDep`), though the existing walk covers the routes automatically. | No token and `{}`. | |
| Q10 | minor | `tests/integration/test_businesses.py:148-172` (cluster catalog) | Matches Security S4 (no `pg_db_role_setting`; roles named `t[0-9]{3}...` are ignored, including as grantor). Hygiene itself is sound: the check runs inside a machine-wide lock, `before` is read inside it, and the fixture drops the database with `force` in `finally` and asserts it is gone. `REQUIRE_BUSINESS_SCHEMA` accepts only the exact string `1` (`true` skips silently); say so in the runbook or accept `true`/`yes`. | `REQUIRE_BUSINESS_SCHEMA=true`. | |
| Q11 | note | `tests/integration/test_businesses.py` (`real` target) | The 20 `real` cases have never run, not even against a copy that looks like the real stack (the stub `auth` schema has only `auth.users(id)` and the two functions; the real database has event triggers, `supabase_admin` default ACLs and a real `auth.users`). Their first execution will be the window or CI. The build log says this plainly. The function's ACL/owner test and the policy-cost test are `throwaway` only (the function is not checked on `real`, and `private`'s grants are not either). Keep the window step "zero T008 skips" mandatory, and add the function ACL/owner check to the `real` target. | A difference between the stub and the real `auth` schema. | |

**Mapped and sound (checked, mutation or run):**

- **Skip versus fail** (focus 1): proven above. A `real` case cannot skip in CI; `throwaway` cases always run, and the function and fixture tests that need no `real` database never skip.
- **Cross-tenant read and write** (AC 6, 7): the matrix covers every row of the brief. Mutations, each red in `test_isolation_b_cannot_write_into_a_s_business_or_as_anyone_else[throwaway]`: drop `role = 'owner'` from the members insert policy; drop `user_id = auth.uid()` from it; drop the `created_by` subquery (the builder's mutation). Reading: replace the `businesses` SELECT member clause with the creator clause alone: red in `test_get_a_member_sees_the_business_with_their_own_role[throwaway]`. `with check (true)` on `businesses_insert`: red in the shape test (the policy text is checked), and the forged `created_by = A` case in the matrix.
- **UPDATE and DELETE** are 42501 for A's and B's rows on both tables; the end-state comparison is by row dump (see Q3 for the shared-database risk).
- **Category and name checks** at SQL level (23514 for `clinic`, `Hair_salon`, `""`, padded, empty, 121 characters; all five accepted; 120 Hebrew accepted), at model level and at HTTP level. The `asia/jerusalem` case is in the unit file and the HTTP table; the builder's `ZoneInfo(name)` mutation is covered by the unit membership test.
- **Atomic create**: red under a commit between the two inserts (see Q6).
- **Timeout and 503**: the "set inside, gone after, pool of one" test, 57014 → `is_database_unavailable`, the route answering 503 with `driver_error: QueryCanceled` in the log and no SQL text, the next request working, and the unreachable-database 503 on create and list. The unit test counts one `execute`, seven `set_config(`, seven `, true)`.
- **Policy cost**: seed is really `1000|2000`, the user is a member of 20, pool of one, 200 runs; numbers reproduce (`+0.3 to +0.4 ms` list, `+0.5 to +0.8 ms` get). Insensitive, see Q5.
- **Cluster catalog and database hygiene**: before and after are compared inside one lock, stale databases are swept and recent ones kept (tested), two concurrent runs pass, no `t008_*` database remains after my runs (a database seen mid-run belonged to another reviewer's run and was gone later).
- **Gate**: the three new test files sit under `tests/integration` and `apps/api/tests`, which `make integration` and `make test` collect; the 20 skips are the `real` cases only. A skip here is not a pass for those cases, as the build log says.

Counts: 1 blocker (Q1), 2 major (Q2, Q3), 7 minor (Q4 to Q10), 1 note (Q11).

Verdict: **changes needed**. Q1 is the same defect as Security S1 seen from the tests: fix S1 and replace the temp-table test with a planted-type test, then show it red with the pin removed.

---

### Orchestrator decisions on the findings (2026-11-28)

The fix pass covers every finding below. Status is filled in after the pass.

- **S1 / C1 / Q1 (blocker).** Fix with Security S1 option (b). `private.is_business_member` keeps
  `search_path = ''` and stops calling `auth.uid()`. It reads the caller's id with fully qualified
  expressions only: `pg_catalog.current_setting(..., true)`, `pg_catalog.jsonb` and
  `pg_catalog.uuid`. The claim it reads, and its precedence, must match `auth.uid()` exactly, so
  the policies and the function always agree on who the caller is. Replace the temp-table test with
  the T019 planted-type test: a control showing the plant runs when reached the unsafe way, then an
  assertion that the plant never runs as `postgres` through the function. Run the mutation check
  (put `auth.uid()` back and the new test goes red). Option (a) is not taken, so
  `.claude/rules/database.md` keeps `''`. The orchestrator adds the rule line "a definer body calls
  no function that is not itself fully qualified (such as `auth.uid()`); read claims with
  `pg_catalog.current_setting`".
- **C2 (major).** The definer function is accepted. Both the security reviewer and the code
  reviewer judge it justified once S1 is fixed. The security reviewer prefers it over the composite
  foreign key, because invited members (WS-6) would need a definer anyway. The owner was told of
  the deviation in the orchestrator session. Restate AC 3 as "exactly one function,
  `private.is_business_member`, with its ACL, owner and `search_path` asserted"; no role or
  membership changes. ADR-019 states the reason and drops the temp-table safety claim (S2).
- **S2 (minor).** ADR-019 and the proposed rule line describe the fixed function, not the current
  one.
- **Q2 / C5 (major).** The shape tests look only at `public.businesses`, `public.business_members`
  and `private.*`, so a later table in `public` cannot turn them red.
- **Q3 (major).** On the `real` target, `state()` and any count or assertion read only the rows of
  the users and businesses the test created (filter by those ids), so concurrent creators cannot
  make it flaky.
- **C6 / Q11.** The function ACL, owner and `search_path` test also runs on `real`.
- **C3 / S6.** Name validation refuses Unicode categories `Cf`, `Zl` and `Zp` (bidi controls,
  zero-width characters, line and paragraph separators) as well as `Cc`, and a name must contain at
  least one letter or digit. Tested over HTTP. That includes the lone-surrogate case (Q8).
- **C4 / Q8.** Time-zone policy, pinned by tests: a member of `zoneinfo.available_timezones()`
  that is either `UTC` or has the `Area/Location` form; `Etc/*` other than `Etc/UTC` is refused,
  and so are `Factory`, `EST` and other names without a slash. Declaring `tzdata` as a dependency
  touches `uv.lock`, so it is out of this task: the orchestrator adds a board row.
- **Q4.** The tie-break test forces equal `created_at` values with known ids, so it fails without
  `b.id`.
- **Q5.** Assert the `(select auth.uid())` form in the policy text, and the presence of the
  `(user_id, business_id)` index. The cost number stays as measured evidence, not a detector.
- **Q6.** The atomic-create test asserts which statement failed. The read-back `RuntimeError`
  branch gets a unit test.
- **Q7.** Replace `elapsed < 1` with a bound that cannot flake on a slow CI runner (for example
  under 5 s with the 200 ms patched timeout), or drop it if the 57014 assertion already proves the
  point.
- **Q9.** `POST` without a token is also tested with an invalid body, and still answers 401.
- **Q10.** `REQUIRE_BUSINESS_SCHEMA` treats any non-empty value other than `0` and `false` as on.
  The catalog snapshot adds `pg_db_role_setting` for the roles it already tracks.
- **C7.** About 14 s is accepted (the `docker exec` round trips), but keep it at no more than 15 s.
- **C8.** ADR-019 says where role enforcement lives: in `require_role`, in the service, and not in
  RLS, for M0.
- **C9.** `rls-from-fastapi.md`: a missing grant fails at executor start, not at parse time.
- **S3, S4, S5.** Notes. S3: add a one-line assertion that the function owner has `rolbypassrls`,
  or that the function fails closed without it. S4 goes to T009. S5 (a create rate limit) becomes
  a board row.

### Status after the fix pass (orchestrator, 2026-11-28)

Checked by the orchestrator against each finding's diff.

- **S1 / C1 / Q1 (blocker): fixed in 6f9be89.**
  - The function body names only `pg_catalog` functions and types, and Postgres never searches
    `pg_temp` for functions or operators.
  - The claim precedence matches `auth.uid()`, and
    `test_the_function_and_auth_uid_agree_on_who_the_caller_is` covers six claim cases.
  - In `test_a_type_planted_in_pg_temp_never_runs_inside_the_definer_function`, the control
    fires the plant through `auth.uid()`; through the function it never fires.
  - Mutation check (put `auth.uid()` back in the function: red) in the Build log.
- **C2 (major): fixed in 16b8412.** AC 3 is restated, and ADR-019 gives the reason.
- **Q2 / C5 (major): fixed in 6f9be89.** The shape and grant tests are scoped to the two T008
  tables.
- **Q3 (major): fixed in 6f9be89.** The `real` target reads only the run's own ids.
- **Minors**
  - C3, C4, C6, C7, Q4 to Q10, Q11, S3: fixed in 6f9be89.
  - S2, C8, C9: fixed in 16b8412.
- **Not fixed, as decided.**
  - S4: prevention goes to T009.
  - S5 (create rate limit) and `tzdata` as a declared dependency become board rows at merge.

## Verification — written by `verifier`

Per acceptance criterion: the command or steps, and the actual output.

Verified at commit `e55d44e`, 2026-11-28, from this worktree, Node 24 (`nvm use 24`), `/usr/bin/make`,
local stack up. I applied nothing to the shared database (no `migration up`, `db reset`, `make down`,
no grant); I did not read or print `.env`. I changed no code; `git status` was clean after my runs.

**Scope of this verification.** Every `[real]` case is **pending the orchestrator's window**
(22 cases, all skipped here with "the T008 migration is not applied to this database"). Every
criterion below is proved on the **throwaway** target only; "(both)" criteria are therefore half
proved until the window. For criteria 4 to 14 I am relying on the pytest node ids passing (listed
below) and on the builder's mutation checks for their sharpness; I did not re-run mutations and I did
not read every assertion body.

**Commands used** (T008 integration files, verbose, with skip reasons):

```
$ uv run --locked --all-packages pytest tests/integration/test_businesses.py tests/integration/test_user_statement_timeout.py -rs -v
================== 42 passed, 22 skipped, 1 warning in 8.96s ===================     (wall 10.6 s incl. uv start)
$ uv run --locked --all-packages pytest apps/api/tests/test_businesses.py apps/api/tests/test_user_routes.py -q
92 passed, 1 warning in 0.44s
```

All 22 skips read `SKIPPED ... the T008 migration is not applied to this database`, one per `[real]`
parameter (shape x3, grants x2, function ACL, fail-closed x2, isolation x3, values x2, create x3,
list, get x2, require_role, planted type, caller agreement).

#### Per criterion

| AC | Result | Evidence (throwaway) | Pending the window |
|---|---|---|---|
| 1 Fresh database | PASS (throwaway) | `test_fresh_database_every_migration_applied_and_no_cluster_change PASSED`; `test_fresh_database_a_stale_throwaway_is_swept_and_a_recent_one_is_kept PASSED` (the fixture applies every file in `supabase/migrations`, asserts role and membership rows unchanged) | CI's fresh `supabase start` applies it: the PR's run (not run by me) |
| 2 Shape | PASS (throwaway) | `test_shape_columns_types_nullability_and_defaults[throwaway]`, `test_shape_checks_keys_indexes_and_foreign_keys[throwaway]`, `test_shape_row_security_owner_and_the_five_policies[throwaway]` PASSED. Note: the test asserts four policies, not five (Build log Deviation 2: scope names four) | the three `[real]` cases |
| 3 Grants | PASS (throwaway) | `test_grants_exactly_postgres_and_authenticated_select_insert[throwaway]`, `test_grants_nobody_else_has_any_privilege[throwaway]`, `test_grants_no_role_no_membership_and_one_narrow_function`, `test_the_function_acl_search_path_and_owner[throwaway]` PASSED. Greps below | `[real]` x3 |
| 4 Fail closed | PASS (throwaway) | `test_fail_closed_aibos_api_without_a_context_is_refused[throwaway]`, `test_fail_closed_authenticated_without_claims_sees_and_inserts_nothing[throwaway]` PASSED | `[real]` x2 |
| 5 No email or phone | PASS | greps below print nothing; `test_no_email_or_phone_in_the_migration_or_the_service PASSED` | none |
| 6 Read isolation | PASS (throwaway) | `test_isolation_b_cannot_read_a_s_rows[throwaway]` PASSED | `[real]` |
| 7 Write isolation | PASS (throwaway) | `test_isolation_b_cannot_write_into_a_s_business_or_as_anyone_else[throwaway]`, `test_isolation_the_creator_inserts_a_business_and_their_own_membership[throwaway]` PASSED | `[real]` x2 |
| 8 Role and category values | PASS (throwaway) | `test_values_role_and_category_checks[throwaway]`, `test_values_name_and_time_zone_checks[throwaway]` PASSED | `[real]` x2 |
| 9 Create | PASS (throwaway) | `test_create_returns_the_view_and_writes_one_business_and_one_owner_row[throwaway]` PASSED | `[real]` |
| 10 Bad input is 422 | PASS (throwaway) | `test_create_bad_input_is_422_and_writes_nothing[throwaway]` PASSED; unit `apps/api/tests/test_businesses.py` (59 cases, in the 92 passed above) | `[real]` |
| 11 Atomic create | PASS (throwaway) | `test_create_is_atomic_when_the_membership_insert_fails[throwaway]` PASSED | `[real]` |
| 12 List | PASS (throwaway) | `test_list_is_the_callers_businesses_in_order_and_empty_for_a_new_user[throwaway]` PASSED | `[real]` |
| 13 Read, wrong business | PASS (throwaway) | `test_get_one_business_and_the_same_404_for_a_foreign_or_a_missing_id[throwaway]`, `test_get_a_member_sees_the_business_with_their_own_role[throwaway]` PASSED | `[real]` x2 |
| 14 Role check | PASS (throwaway) | `test_require_role_against_the_database[throwaway]` PASSED plus unit cases; `forbidden` is in `ErrorCode` and in `packages/api-contracts/openapi.json` (line 142) | `[real]` |
| 15 User routes | PASS | `apps/api/tests/test_user_routes.py` is unchanged against `origin/main` (empty `git diff --stat`) and passes (in the 92 above). Probe below: no token gives 401 `unauthenticated` with `WWW-Authenticate: Bearer` on POST, GET list, GET one | none |
| 16 Database unavailable | PASS | `test_database_unavailable_is_503_on_create_and_list PASSED` | none |
| 17 Timeout in scope only | PASS | `test_timeout_is_set_inside_the_scope_and_gone_after_it PASSED`; unit statement-count test in the 92 | none |
| 18 Timed-out statement is 503 | PASS | `test_timed_out_statement_is_57014_and_is_database_unavailable`, `test_a_route_whose_statement_times_out_answers_503_and_logs_no_sql` PASSED | none |
| 19 Policy cost | PASS (throwaway only, as specified) | below | none |
| 20 Contract | PASS | `make verify` contract-check line below; operation IDs `list_businesses` (line 306), `create_business` (361), `get_business` (438) in `openapi.json` | none |
| 21 Gate | PASS (before the window) | `make verify` below | `make verify` again in the window |
| 22 Hygiene | PASS | below | `migration list` after the window; `migration up` twice |
| 23 Docs | PASS | below | none |

**AC 3 and AC 5 greps** (migration `supabase/migrations/20261128190330_businesses.sql`):

```
$ grep -niE "create role|alter role|grant [a-z_]+ to aibos" supabase/migrations/20261128190330_businesses.sql    -> (no output, rc=1)
$ grep -niE "create (or replace )?function" supabase/migrations/20261128190330_businesses.sql
86:create function private.is_business_member(p_business_id pg_catalog.uuid)
$ grep -niE "email|phone" supabase/migrations/20261128190330_businesses.sql                                    -> (no output, rc=1)
$ grep -n "email\|phone" apps/api/src/aibos_api/modules/identity/businesses.py                                 -> (no output, rc=1)
```

**AC 15 and unlisted probe 1** (no token, `TestClient(create_app())`, no database touched):

```
POST /v1/businesses (text/plain body)          401 Bearer unauthenticated
POST /v1/businesses ({"name":"x"}, invalid)    401 Bearer unauthenticated
GET  /v1/businesses/                           307 redirect to /v1/businesses, then 401 Bearer unauthenticated
GET  /v1/businesses/not-a-uuid                 401 Bearer unauthenticated   (auth before id validation)
GET  /v1/businesses  (Authorization: Bearer garbage)  401 Bearer unauthenticated
PUT  /v1/businesses                            405 method_not_allowed (no WWW-Authenticate)
DELETE /v1/businesses/<uuid>                   405 method_not_allowed
```

Unlisted probe 2 (what a real user does: runs the tests twice at once, AC 22): see below. Both probes
behaved as a safe default would. Note, not a failure: PUT and DELETE answer 405 without a token rather
than 401, which is fine since no such route exists.

**AC 19 policy cost** (`uv run --locked --all-packages pytest tests/integration/test_businesses.py -s -k policy_cost`, macOS arm64, Docker Desktop, PG 17.12):

```
policy cost medians over 200 runs (ms): {'select 1': 1.436, 'list': 1.717, 'get': 1.945}
policy cost list: +0.28 ms over select 1
policy cost get: +0.51 ms over select 1
1 passed
```

**AC 21 `make verify`** at `e55d44e` (stack up, Node 24; `RESULT:` line is the gate):

```
== doctor ==
== lint ==                  All checks passed!
== typecheck ==             Success: no issues found in 57 source files
== imports ==
== test ==                  583 passed, 1 warning in 55.34s (pytest); api-contracts 5, ui 12, web 372 passed (vitest)
== secrets ==
== integration ==           Success: no issues found in 11 source files
                            364 passed, 23 skipped, 1 warning in 42.27s
== tenant isolation ==      SKIP tenant isolation - not implemented yet, delivered by T009
== contract-check ==        contract-check: in sync (openapi.json, src/schema.ts)
== LLM replay ==            SKIP LLM replay - not implemented yet, delivered by T104
== build ==                 Compiled successfully
RESULT: pass
```

The 23 skips: 22 are the T008 `[real]` cases (counted above), the other one is not a T008 test. Two
stages are `SKIP` (T009, T104): not passes. T008 files alone: 10.6 s wall (8.96 s in pytest), inside
the 15 s the orchestrator accepted (brief said about 10 s).

**AC 22 two runs at once** (two shells, same two files, started together):

```
A: 42 passed, 22 skipped, 1 warning in 10.17s   A exit=0
B: 42 passed, 22 skipped, 1 warning in 10.53s   B exit=0
```

**AC 22 hygiene** (before my runs, and again after `make verify`, the single runs and the two
simultaneous runs; read-only queries on the shared `postgres` database):

```
t008 dbs:                        (none; count of pg_database like 't008\_%' = 0)
to_regclass('public.businesses') null
private schema count             0
aibos_api memberships            aibos_queue, authenticated      (identical before and after)
migrations applied               5 | latest 20261128164214       (20261128190330 not applied)
```

**AC 23 docs.** `docs/decisions/ADR-019-tenant-membership-policies.md` exists with the template's
headings (Status, Context, Decision, Consequences, Alternatives considered, Revisit when);
`docs/decisions/ADR-017*.md` Status line ends with "Decision 2's context statement also sets
`statement_timeout` (T008)."; `docs/references/rls-from-fastapi.md` has "Verified on the local stack
(T008, 2026-11-28; ADR-019)" and the role-check paragraph; `apps/api/README.md` lists the three routes
(operation IDs `create_business`, `list_businesses`), the role check and the timeout.

#### Result

Criteria: 23 total. Failed: 0. Passed on the throwaway/local target with nothing left for the window:
5, 15, 16, 17, 18, 19, 20, 22 (hygiene part), 23. Passed on the throwaway half, `[real]` half pending
the orchestrator's window: 2, 3, 4, 6, 7, 8, 9, 10, 11, 12, 13, 14 (and 1: CI's fresh start pending the
PR run). 21 passed before the window, to be repeated in it. Nothing is claimed as passing on the real
database.

**The orchestrator's window, for the record:** `pnpm exec supabase --agent no migration up`; then
`REQUIRE_BUSINESS_SCHEMA=1 uv run --locked --all-packages pytest tests/integration -rs` with zero T008
skips (22 `[real]` cases, up from the 20 the first Build log said); `migration up` again ("Local
database is up to date"); `make verify`; then `supabase migration list` shows only the T008 file new.

Definition-of-done lines not met (as of `e55d44e`, before the window and the pull request):

- Every acceptance criterion shown working: not yet for the 22 `[real]` cases and CI's fresh start (above).
- `make verify` passes on the branch: met (pass, output above); to be repeated in the window.
- Review panel: one round ran; no open blocker or major (orchestrator's status section). Open by decision, not met as "fixed": S4 (to T009), S5 create rate limit and `tzdata` as a declared dependency (board rows to be created at merge).
- Nothing outside scope changed: the migration adds a `SECURITY DEFINER` function and `private` schema the brief did not have (Deviation 1, accepted by the orchestrator, AC 3 restated). Met with that recorded deviation.
- No commented-out code: I did not audit this line exhaustively.
- Pull request merged with green CI, board row `done`, Outcome section: not yet (the orchestrator's).
- `schema`: "applies on a fresh database" met (throwaway); "and on the current one" pending the window. "Every new tenant table has `business_id`": `businesses` has `id`, not `business_id` (T009's self-check must treat it by name; noted in the Build log); isolation tests exist. `packages/domain-schemas` untouched, Brain shape unchanged: applies to none.
- `security`: reviewer ran, findings closed or decided; wrong-user and wrong-business cases tested on the throwaway (ACs 6, 7, 13), pending on real.
- `ui`, `ai`, `spike`: not tagged, not applicable.

---

## Outcome — written by the orchestrator

- Merged as: pull request #34 (squash), 2026-11-28.
- The window was run by the orchestrator from this worktree after `main` (T033, T039) was merged
  in, 2026-11-28:
  - `make up` printed "Stack is already running; not restarting it", `ok db` and `STACK: up`.
    It wrote `supabase/.env.local`, which the CLI needs since T020.
  - `pnpm exec supabase --agent no migration up` printed "Applying migration
    20261128190330_businesses.sql..." and "Local database is up to date."
  - `REQUIRE_BUSINESS_SCHEMA=1 uv run --locked --all-packages pytest tests/integration -rs -q`
    gave `405 passed, 1 skipped` in 57.20 s. The skip is `test_identity.py:125` (JWT_SECRET), not
    T008, so there were zero T008 skips. The 22 `real` cases ran against the shared database for
    the first time.
  - The second `migration up` printed "Local database is up to date."
  - The `make verify` result and the CI run are in the pull request.
- Follow-up tasks created:
  - T046 business workspace web (the split, owner-approved; T013 now depends on it).
  - T050 `tzdata` as a declared dependency (Q8).
  - T051 a per-user limit on business creation (S5).
  - Notes added to T009 (the tenant root is `id`; the `private` definer function; S4 prevention)
    and to T010 (the first audit call in `create_business`).
- Docs, rules or skills changed because of what we learned:
  - ADR-019 (tenant membership policies, with one narrow definer function).
  - ADR-017's Status line.
  - `docs/references/rls-from-fastapi.md` (the `auth.uid()`-inside-a-definer exploit, policy
    cost, the timeout).
  - `.claude/rules/database.md`, by the orchestrator: three lines.
    - A definer body calls no function that is not fully qualified inside, such as `auth.uid()`;
      read claims through `pg_catalog`, tested with a planted `pg_temp` type.
    - Never authorize on email or phone (T007 S6).
    - Membership policies follow ADR-019.
