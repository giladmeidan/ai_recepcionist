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
   UPDATE, DELETE, TRUNCATE, REFERENCES and TRIGGER. The migration creates no function, role or
   membership (`grep -niE "create (or replace )?function|create role|alter role|grant [a-z_]+ to aibos" <migration>`
   prints nothing).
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

1. **A `SECURITY DEFINER` function was needed; the brief said none.** The first integration run on the throwaway database failed with SQLSTATE 42P17 "infinite recursion detected in policy for relation business_members": the `business_members` INSERT policy reads `businesses`, whose SELECT policy reads `business_members`. The brief's claim "the members SELECT policy does not refer to `businesses`, so there is no recursion" is true of the SELECT policy but the cycle goes through the INSERT policy's subquery, and Postgres refuses any policy cycle on a relation regardless of command. The smallest fix that keeps every other behaviour in the brief (all refusals stay 42501, shape unchanged): `private.is_business_member(p_business_id pg_catalog.uuid) returns pg_catalog.bool`, `language sql stable security definer set search_path = ''`, in a new schema `private` (USAGE for `authenticated`), `revoke all ... from public`, `grant execute ... to authenticated` only, used in the `businesses` SELECT policy only. Consequences for the brief's criteria: AC 3's grep "create function" now prints one match (the test asserts exactly that one function, definer, pinned path, one grant to `authenticated`); ADR-019 says "one definer function for the bootstrap only" instead of "no helper", and says plain subqueries remain the rule for every later tenant table (they read only `business_members`, whose SELECT policy reads only `user_id`, so no cycle). A test plants a `pg_temp.business_members` and shows the function does not read it. **The orchestrator should confirm this reading; the alternative I considered is in ADR-019 (a composite foreign key `(business_id, creator)` to `businesses(id, created_by)` on the members table: no function, but a duplicate column and a 23503 instead of 42501 for a business that is not the caller's).** Nothing is cluster-wide in the function; it does not change the throwaway fixture's role assertions.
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
  - "A tenant table's policies follow ADR-019: membership by a plain subquery on `business_members`; a policy that reads another table whose policy reads this one fails with 42P17, so cut a cycle with one narrow definer function, as `private.is_business_member` does."
- Proposed board and handoff lines (not edited by me): T008 status `review` with the commit list above; T046 added as the brief proposes (web half), T013 gains T046 in Depends on; HANDOFF: "T008 migration `20261128190330_businesses` waits for the window; run it with `REQUIRE_BUSINESS_SCHEMA=1`."
- Notes for T009: `businesses` has `id`, not `business_id`, so its self-check must treat it as tenant data by name; `private` is a new schema with one definer function (the self-check's function inventory will see it); the isolation cases live in `tests/integration/test_businesses.py` and may be moved. For T010: `create_business` is where the audit call goes; the members table has no audit yet.

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, Security, QA, UI/UX, Evals, …), each with its own table and
verdict. The orchestrator fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

---

## Verification — written by `verifier`

Per acceptance criterion: the command or steps, and the actual output.

Definition-of-done lines not met:

---

## Outcome — written by the orchestrator

- Merged as:
- Follow-up tasks created:
- Docs, rules or skills changed because of what we learned:
