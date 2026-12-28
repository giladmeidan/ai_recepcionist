---
id: T010
title: Audit module, append-only `audit_events`
group: phase-0
track:
tags: schema
depends: T008 (done); builds on T009 and T052 (done)
touches:
status: done
lane:
branch: task/T010-audit-module
pr: 58
done: 2026-11-29
waits:
spend:
---
# T010 — Audit module: append-only `audit_events`, and the first audit calls in `create_business`

| | |
|---|---|
| Phase | 0 — Foundation (M0) |
| Tags | `schema` |
| Depends on | T008 (done); builds on T009 and T052 (done) |
| Branch | `task/T010-audit-module` |
| Status | see `tasks/BOARD.md` |

---

## Brief — written by `planner`

This board row merges four parts. This brief covers all of them:

- **T010's own part:** the `audit` module and an append-only `audit_events` table (dev plan: "a helper
  every mutating service calls").
- **From T008:** `identity.businesses.create_business` makes the first audit calls, for the business it
  creates and for the owner membership.
- **From T009:** register `audit_events` in `REGISTRY` (`tests/tenant-isolation/conftest.py`).
- **From T052:** the table's own primary key gets a server default and stays out of `authenticated`'s
  INSERT column grant (db-migration skill, step 3).

### Goal

Every business has a tamper-resistant history that starts on its first day. When an owner creates a
business, one database transaction writes two `audit_events` rows: "business created" and "owner
membership added". If the audit write fails, the business is rolled back. No user role can change or
delete an audit row. A member of business B cannot read or write business A's events. Later modules call
one typed function, `audit.record`, to record their own events.

**Why it matters now.** `audit_events` is an M0 entity in product plan §9.1 ("Append-only security and
change history"). It is the base of architecture invariant 13 ("Every approval, publish, rollback and
booking has an `audit_events` row written in the same transaction"). T106 (the tool framework) depends on
this task.

It also widens the Phase 0 exit criterion "the tenant-isolation suite proves user B cannot read or change
business A's rows by changing an ID" to the new table. It does not add an exit criterion of its own: no
Phase 0 screen or route reads audit events.

### Size

Estimated changed lines, tests included:

| Part | What | Lines |
|---|---|---|
| A | The migration (with its header comment) | 70 |
| B | `modules/audit/service.py` (enums, payload rules, `record`) | 110 |
| C | `create_business` calls, its unit test, the identity → audit import edge (contract, overview, legal-case test) | 60 |
| D | Unit tests of `record` (`apps/api/tests/test_audit.py`) | 110 |
| E | Integration tests of the migration and the create path (`tests/integration/test_audit_events.py`) | 230 |
| F | Harness: the `REGISTRY` entry; the self-check's column-grant rule widened from the root to a short table list, plus plants | 90 |
| G | The window gate (`REQUIRE_AUDIT_SCHEMA`) and its calls in `test_businesses.py` | 40 |
| H | Docs: `testing.md`, overview §3 | 25 |

**About 700 lines against a guide of about 400, so roughly 1.75×.** The orchestrator merged the four
parts into one row on purpose, so this brief does not split it. Most of the overrun is tests.

**Fallback seam, only if the builder sees it running much further over, and only after asking the
orchestrator:** Part C plus its tests in E and the `test_businesses.py` gating in G become a new row,
**T066** ("`create_business` writes its audit events; identity may import audit"). It would take the
"From T008" part of this row. T010 would keep its own part and the "From T009" and "From T052" parts.
T066 has no migration and would run after T010's window, when the table is already on the shared
database, so it would need no gate at all. See Open question 3.

### Facts this brief relies on

- **The harness** (read 2026-11-29). Five facts, all in `tests/tenant-isolation/`:
  - The matrix (`test_isolation_matrix.py`) needs SELECT for its positive controls. A reads its own row,
    B's full select returns exactly `[business_b]`, and B's own insert is read back.
  - `test_the_catalog_read_behind_the_guard_sees_real_grants` expects `authenticated` to hold exactly
    `{SELECT, INSERT}` (read column-aware) on every registered table.
  - `own_insert`'s cleanup deletes the business as `postgres`. The `target` fixtures in
    `tests/integration/test_businesses.py` do the same. So any foreign key from a new table to
    `businesses` must be `on delete cascade`, or every cleanup fails with 23503.
  - The self-check (`test_schema_self_check.py`) reports two things on a non-root tenant table: a user
    trigger (rule T6) and any column-level grant (rule T4). Only `public.businesses` may have column
    grants (rule T4r, `root_column_findings`, `ROOT_INSERT_COLUMNS`).
  - `pytest_sessionfinish` fails the run on any skip in that directory, unless the entry declares the
    table absent on that target (`absent_on`).
- **T008's shape and grant tests** filter to their own two tables (`OURS`, `OUR_TABLES`, `TABLES`), so a
  new table in `public` does not turn them red. `migration_file()` globs `*_businesses.sql`. The new file
  must not end that way.
- **The unit test** `apps/api/tests/test_businesses.py::test_businesses_create_inserts_the_business_then_the_owner_membership`
  asserts exactly three statements. It changes.
- **The import contracts.** Overview §3 says identity "may import (none)" and audit "(none)". The root
  `pyproject.toml` contract `module-identity` forbids `aibos_api.modules.audit`. `test_import_boundaries.py`
  checks that the table and the contracts agree, and that the graph has no cycle. "identity → audit" adds
  no cycle, because audit imports nothing.
- **PostgreSQL 17 documentation, read 2026-11-29:**
  - `now()` is "start of current transaction", and "their values do not change during the transaction"
    (§9.9.5). So rows written in one transaction share one `now()`.
  - CREATE POLICY: "`WITH CHECK` expressions are enforced before any other constraints". So a forged
    business id is refused by the policy (42501), never by the foreign key (23503).
  - CREATE POLICY: "If row-level security is enabled for a table, but no applicable policies exist, a
    'default deny' policy is assumed".
  - Column privileges, `RETURNING` and `has_any_column_privilege`: see T052's "Facts" (read the same
    day). Naming a column without INSERT on it gives 42501 before any row or policy is read.
- **Throwaway database.** `tests/support/throwaway_db.py` stubs `auth.uid()` with the real definition, so
  `default auth.uid()` works there as it does on `businesses.created_by`. The migration has no
  cluster-wide statement, so `CLUSTER_WIDE_PINS` does not change.
- **The product plan** has no audit route (§10) and no audit screen. Nothing in Phase 0 reads
  `audit_events`.

### Design

**The table** (one migration, `supabase/migrations/<ts>_audit_events.sql`). Create it with
`pnpm exec supabase --agent no migration new audit_events` (Node 24). Its timestamp sorts after
`20261129145405_drop_rls_probe_and_business_id_grant.sql`. The file starts with a header comment that
says what each decision below is and why, in the style of T008's and T052's files.

```sql
create table public.audit_events (
  id uuid primary key default gen_random_uuid(),          -- server-made (T052 pattern)
  business_id uuid not null
    references public.businesses (id) on delete cascade,  -- cascade: see Risks
  actor_user_id uuid not null default auth.uid(),         -- server-made; no FK, like created_by
  action text not null
    constraint audit_events_action_check check (
      char_length(action) <= 64 and action ~ '^[a-z][a-z_]*\.[a-z][a-z_]*$'),
  target_type text not null
    constraint audit_events_target_type_check check (
      char_length(target_type) <= 64 and target_type ~ '^[a-z][a-z_]*$'),
  target_id uuid not null,
  payload jsonb not null default '{}'::jsonb
    constraint audit_events_payload_check check (
      jsonb_typeof(payload) = 'object' and octet_length(payload::text) <= 2048),
  created_at timestamptz not null default now()           -- server-made
);
create index audit_events_business_id_created_at_idx
  on public.audit_events (business_id, created_at);
alter table public.audit_events enable row level security;
alter table public.audit_events force row level security;
-- policies: SELECT and INSERT only, `to authenticated`, membership by plain subquery (ADR-019 §1)
create policy audit_events_select on public.audit_events for select to authenticated
  using (business_id in (select m.business_id from public.business_members m
                         where m.user_id = (select auth.uid())));
create policy audit_events_insert on public.audit_events for insert to authenticated
  with check (actor_user_id = (select auth.uid())
              and business_id in (select m.business_id from public.business_members m
                                  where m.user_id = (select auth.uid())));
grant select on public.audit_events to authenticated;
grant insert (business_id, action, target_type, target_id, payload)
  on public.audit_events to authenticated;
comment on table public.audit_events is '…';
```

The builder may change names and the exact SQL spelling. These decisions may not change:

1. **Append-only through grants, not a trigger.** No UPDATE, DELETE or TRUNCATE grant, and no UPDATE or
   DELETE policy. So every user role gets 42501 before any row is read. FORCE RLS with no policy is a
   second wall (default deny).
   - *Rejected: a `before update or delete` trigger.* The self-check reports user triggers on tenant
     tables (rule T6), and the db-migration skill says "no business rules in triggers". It would add
     protection only against `postgres` and superusers, who can drop the trigger anyway. It would also
     block the `on delete cascade` from `businesses`.
   - A privilege pin test (criterion 4) catches a future grant instead.
2. **The server makes `id`, `actor_user_id` and `created_at`. A user names none of them.**
   - `authenticated`'s INSERT is a column grant on the five other columns.
   - `id`: the T052 pattern. Naming another business's event id gives the same 42501 as naming a fresh
     one, so a held id reveals nothing.
   - `actor_user_id`: `default auth.uid()`, so the actor is always the caller. The insert policy repeats
     `actor_user_id = (select auth.uid())` as a second wall, and it also refuses a context with no
     claims.
   - `created_at`: `default now()`, so a user cannot backdate an event.
   - *Rejected: a table-level INSERT grant with policy checks.* A policy cannot tell a defaulted `id`
     from a chosen one, and `created_at = now()` in a policy is obscure.
3. **No `updated_at`**, against step 3 of the db-migration skill. A row never changes, so the column
   would always equal `created_at`. The migration comment says so.
4. **`authenticated` gets SELECT, limited to members of the business** (the ADR-019 membership
   subquery, no role check in RLS). This is the pattern of every tenant table, and the harness's matrix
   needs it. No route reads audit events in this task.
   - *Rejected: no SELECT at all (write-only).* It is the smaller privilege, but it needs a "no SELECT"
     branch in the matrix and in its catalog guard, and later owner "history" (product plan §9.1) would
     reopen it. See Open question 1.
   - `record` does not use `RETURNING`, so the write path works either way.
5. **`action` and `target_type` are checked by format in the database, and by enum in Python.**
   - The format check is `noun.verb` / `noun`, lower case, at most 64 characters. `AuditAction` and
     `AuditTarget` (Python `StrEnum`s) are the only source of values.
   - *Rejected: a closed list in a check constraint* (as `businesses.category` has). Every later module
     adds actions, and each would need a migration to alter the constraint, while migrations run one at
     a time. A unit test pins every enum value to the same regex as the migration (criterion 11).
6. **The payload is small, flat, and codes only.**
   - Python (`record`) refuses, before any SQL:
     - more than 8 keys;
     - a key that does not match `^[a-z][a-z0-9_]{0,39}$`;
     - a value that is not `str`, `int`, `bool` or `None` (refused: float, list, dict, bytes, UUID
       objects; the caller passes `str(uuid)`);
     - a `str` value that does not match `^[A-Za-z0-9_./:+-]{1,64}$`;
     - compact JSON over 1,024 bytes.
   - The `str` rule is what keeps text out. ASCII codes and ids only, so no spaces and no Hebrew. A
     business name, an owner's or a customer's message, an email, a phone number or a sentence cannot
     pass, and nor can most secrets of any useful length.
   - The rule in the module docstring and the migration comment: **a payload never carries secrets,
     tokens, names, contact details or any message text: only codes, ids, counts and flags.** A later
     module that needs more widens the rule in its own task, reviewed by `security-reviewer`.
   - The database is a backstop: the payload is an object of at most 2,048 bytes.
   - An error names the rule and the key, never the value. `record` writes no log line, because the row
     is the record.
7. **`target_id uuid not null`.** Both events in this task have one. A later event with no uuid target
   relaxes this in its own migration.
8. **The foreign key is `on delete cascade`.** No path deletes a business in M0. If one ever does, its
   history goes with it. Retention and deletion controls are M4 (product plan §11). See Risks and Open
   question 2.

**The Python API** (`apps/api/src/aibos_api/modules/audit/service.py`; `__init__.py` keeps its
docstring):

```python
class AuditAction(StrEnum):
    BUSINESS_CREATED = "business.created"
    BUSINESS_MEMBER_ADDED = "business_member.added"

class AuditTarget(StrEnum):
    BUSINESS = "business"
    USER = "user"

AuditValue = str | int | bool | None

class AuditPayloadError(ValueError): ...

async def record(
    session: AsyncSession,
    *,
    business_id: uuid.UUID,
    action: AuditAction,
    target_type: AuditTarget,
    target_id: uuid.UUID,
    payload: Mapping[str, AuditValue] | None = None,
) -> None
```

- `record` takes the caller's session and never opens one, the same as `identity.businesses`. So the
  event is in the caller's transaction, and RLS decides.
- `action` and `target_type` are checked with `isinstance` against their enums at run time, so a plain
  string is refused.
- It runs one statement with bound parameters only: `insert into public.audit_events (business_id,
  action, target_type, target_id, payload) values (…, cast(:payload as jsonb))`. The payload goes in as
  compact JSON text in a parameter, never formatted into the SQL.
- It has no actor argument. The actor is `auth.uid()` in the database, never an argument that could be
  forged.
- The module imports no other module (overview §3, unchanged for audit).

**The first calls** (`identity/businesses.py`, `create_business` only). The order is:

1. Insert the business, then the membership.
2. `record(BUSINESS_CREATED, target BUSINESS / business_id, payload {"category": data.category.value,
   "time_zone": data.time_zone})`.
3. `record(BUSINESS_MEMBER_ADDED, target USER / user.user_id, payload {"role": "owner"})`.
4. Read the view back, as today.

The records must come after the membership insert, because the audit insert policy checks membership.
They are in the same transaction (`UserSessionDep` commits once, before the response), so a failed audit
write fails the request with 500 and nothing is kept. The name is not in the payload (rule 6). The
docstring says what is recorded and why.

**The import edge.** Make three changes:

- In overview §3, the identity row's "May import" becomes `audit`.
- In the root `pyproject.toml`, the `module-identity` contract drops `aibos_api.modules.audit` from
  `forbidden_modules`, and its `name` becomes "identity may import only audit (overview §3)".
- In `test_import_boundaries.py`, a legal case shows that `identity → audit` keeps every contract.

The existing case `identity → brain` still breaks `module-identity`.

**The harness** (two changes):

- `REGISTRY` gets an `IsolationEntry` for `public.audit_events`:
  - `key="business_id"`;
  - `seed_row`: as `postgres`, one event per business, naming `actor_user_id`;
  - `own_insert`: create a business `returning id`, then the user's owner membership, then one event
    naming only the five granted columns;
  - `forged_insert`: B inserts an event naming A's business (and a random one), granted columns only, so
    the refusal is the policy's ("row-level security");
  - `touch="created_at"`;
  - `absent_on`: `frozenset({"real"})`, except under `CI` or `REQUIRE_AUDIT_SCHEMA`, where it is
    `frozenset()`.
- In the self-check, the root-only rule T4r becomes a rule for a short, literal map of tables that may
  have column grants:
  - The map is `{"public.businesses": ROOT_INSERT_COLUMNS, "public.audit_events": (…five…)}`.
  - Each listed table has no table-level INSERT for `authenticated`, an exact column INSERT set, never
    its server-made columns, no other column privilege for anyone, and nothing WITH GRANT OPTION.
  - Column grants on any other relation stay a finding.
  - The rule is still labelled T4r, and the existing root plants stay.
  - T101 (the Brain tables) uses the same map.
- No change to `test_isolation_matrix.py`. If the builder finds one is needed, say why in the Build log.

**The window gate** (`tests/support/migration_window.py`). Add three things:

- `audit_schema_required()`: `CI` or `REQUIRE_AUDIT_SCHEMA` is on;
- `AUDIT_ABSENT = "the T010 migration is not applied to this database (a skip is not a pass)"`;
- `require_audit_events(database)`: return if `to_regclass('public.audit_events')` is set; otherwise
  skip, or fail where required.

Use it in the `real` half of every test that needs the table:

- the `real` half of the new `test_audit_events.py`;
- in `tests/integration/test_businesses.py`, only the tests that create a business through the API on
  `real`. Today these are `test_create_returns_the_view_and_writes_one_business_and_one_owner_row` and
  `test_create_bad_input_is_422_and_writes_nothing`. The builder finds the full list by running the
  integration stage.

Do not gate the shared `target` fixture as a whole. T052 did that and went red at tenant-isolation, which
needed a probe stack. Here the other `real` cases need no audit table, and must keep running.

### In scope

1. The migration above, and nothing else in it.
2. `modules/audit/service.py`: `AuditAction`, `AuditTarget`, `AuditPayloadError` and `record`, with the
   payload rules.
3. In `create_business`: the two `record` calls, and the docstring.
4. The identity → audit edge: overview §3, the `module-identity` contract, and a legal-case test.
5. The `REGISTRY` entry, and the self-check's column-grant rule widened to the literal map, with plants.
6. The window gate `REQUIRE_AUDIT_SCHEMA` and its uses.
7. Tests: unit, integration (both targets) and tenant isolation, as the Test plan says.
8. Docs: `docs/process/testing.md` (the tenant-isolation paragraphs, rule T4r, the new flag), overview
   §3, and the migration's header comment.

### Out of scope

- **Applying the migration to the shared database.** The builder never runs `supabase migration up`,
  `db reset`, `migration repair`, `make down` or any DDL against the shared stack, and grants nothing to
  `aibos_api` or any other role. The orchestrator applies it in its merge window, right before the merge.
- **Any audit read route, audit screen or export.** The product plan lists none (§10). No change to
  `packages/api-contracts`.
- Audit calls in any other place. No other mutation exists today: `/v1/me`, list and get are reads.
- **Non-user actors.** Jobs (T047's principal), customers (T105, T106) and system events each relax
  `actor_user_id` or add an actor kind in their own task.
- A request or correlation id column, retention, archiving, deletion, partitioning, hash chaining or
  signing of events (M4 or later; not in the plan).
- Protection against `postgres`, `supabase_admin` or other superusers changing rows. They own the table.
  That is the same residual as every table (ADR-017).
- Any change to:
  - `apps/api/src/aibos_api/core/db.py` and every identity file except `businesses.py` (T036 holds them);
  - `core/jobs`, `apps/workers` and `tests/integration/test_worker_process.py` (T053);
  - `apps/web` and `packages/ui` (T063);
  - `Makefile`, `scripts/`, `.github/` and `uv.lock`;
  - `tests/support/throwaway_db.py` (`CLUSTER_WIDE_PINS` stays as it is);
  - `.claude/rules/` and the ADRs. Propose any rule text in the Outcome draft instead.
- Restricting audit reads by role (for example owner and administrator only). ADR-019 §1 puts roles in
  the API, and no reader exists yet.

### Acceptance criteria

**Definitions.**

- "Both targets" means `throwaway` (a fresh database with every migration applied, through
  `tests/support/throwaway_db.py`) and `real` (the shared database).
- On the laptop before the window, `real` cases that need the table skip with `AUDIT_ABSENT`. Under `CI`,
  or with `REQUIRE_AUDIT_SCHEMA=1`, they fail instead.
- The `real` proof is the pull request's CI run (a fresh `supabase start`) and the orchestrator's window
  run. Layers follow `docs/process/testing.md`.

**The migration and the table**

1. **New, last, narrow.** `test_the_t010_migration_is_new_last_and_narrow` (integration, reads files)
   checks that:
   - exactly one `*_audit_events.sql` exists, with a CLI-style name (`\d{14}_[a-z_]+\.sql`), sorting
     after `20261129145405_drop_rls_probe_and_business_id_grant.sql`;
   - with comments stripped, it creates exactly one table (`public.audit_events`), one index and two
     policies;
   - it has no `create function`, no `trigger`, no `role`, no `cascade` outside the foreign key, no
     `to anon` and no `to public`;
   - the fixture's scanner accepts it without a pin;
   - `git diff origin/main -- tests/support/throwaway_db.py` is empty.

   The Build log pastes the `migration new` command and its output.
2. **Shape, on both targets.** `test_audit_events_shape` checks:
   - the columns, types, nullability and defaults are exactly the eight in Design (`id`
     `gen_random_uuid()`, `actor_user_id` `auth.uid()`, `payload` `'{}'::jsonb`, `created_at` `now()`),
     and there is no `updated_at`;
   - the primary key is `(id)`;
   - the foreign key is `business_id → businesses(id) ON DELETE CASCADE`, and there is no foreign key on
     `actor_user_id`;
   - the index is `(business_id, created_at)`;
   - the three check constraints, by name and definition.
3. **RLS and policies, on both targets.** `test_audit_events_row_security_and_two_policies` checks:
   - `relrowsecurity` and `relforcerowsecurity` are true, and the owner is `postgres`;
   - `pg_policies` for the table is exactly `audit_events_insert|INSERT|{authenticated}|PERMISSIVE` and
     `audit_events_select|SELECT|{authenticated}|PERMISSIVE`, with no UPDATE, DELETE or ALL policy;
   - every `auth.uid()` in them is `(SELECT auth.uid())`, and neither mentions email or phone.
4. **Grants are exact, on both targets.** `test_audit_events_grants_are_exact` checks:
   - `relacl` is `{postgres=arwdDxtm/postgres,authenticated=r/postgres}`;
   - the column ACLs are `authenticated=a/postgres` on exactly `business_id`, `action`, `target_type`,
     `target_id` and `payload`, with nothing on `id`, `actor_user_id` or `created_at`;
   - for `anon`, `service_role`, `authenticator`, `aibos_api` and `aibos_queue`, `has_table_privilege`
     is false for SELECT, INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES and TRIGGER, and
     `has_any_column_privilege` is false for SELECT, INSERT, UPDATE and REFERENCES;
   - there is no PUBLIC entry in any ACL;
   - `authenticated` holds no UPDATE, DELETE, TRUNCATE, REFERENCES or TRIGGER.

**Append-only and server-made columns (unhappy paths)**

5. **Nobody can change or remove an event, on both targets.** `test_audit_events_are_append_only` uses
   the API's engine and `user_session_scope`:
   - as A (a member) on A's own event, `update … set payload = '{}'`, `update … set action = action`,
     `delete` and `truncate public.audit_events` each give **42501**;
   - as B on A's event, the same four give **42501**;
   - as `aibos_api` with no context (`session_scope`), the same four give **42501**;
   - A's rows, read back as `postgres` by id (md5 of each row), are unchanged.
6. **The server makes `id`, the actor and the time, on both targets.**
   `test_audit_events_server_made_columns`, as member A:
   - an insert that names `id` with A's own existing event id, and one that names a fresh UUID, both give
     **42501** with the same message;
   - an insert that names `actor_user_id`, even A's own id, gives **42501**;
   - an insert that names `created_at` gives **42501**;
   - the control is an insert of only the five columns. It succeeds, and the row read as `postgres` has
     `actor_user_id = A`, `created_at` equal to that transaction's `now()` (selected in the same
     transaction) and a v4 `id`.
7. **Cross-tenant, through the registry.** `make tenant-isolation` (CI unset) runs every matrix case for
   `[throwaway-public.audit_events]` and passes:
   - B cannot select A's events: positive control A sees its own row, and B sees only its own;
   - B's insert naming A's business, or a random business, gives 42501 with "row-level security" in the
     message (positive control: B inserts its own);
   - update and delete give 42501;
   - every operation with no context gives 42501.

   On the laptop the `[real-public.audit_events]` cases skip with the declared marker, and the stage
   passes. With `REQUIRE_AUDIT_SCHEMA=1` they **fail** while the table is absent. The Build log pastes
   both runs.
8. **Not a member, or no claims, on both targets.** `test_audit_events_need_membership`:
   - a signed-in user who belongs to no business inserts an event naming A's business: 42501 for the
     policy, and the user selects 0 rows;
   - `authenticated` with no claims (the T008 fail-closed pattern) inserts: 42501, not 23502, because the
     policy runs before NOT NULL; it selects 0 rows.
9. **Database value checks, on both targets.** `test_audit_events_value_checks`, as member A through the
   user path, each refused with **23514**:
   - payload `'[]'`, `'"x"'` and `'null'`;
   - a payload over 2,048 bytes;
   - action `'Business.Created'`, `'business'`, `''`, and 65 characters in the right form;
   - target type `'Business'`, `'a b'` and `''`.

   A payload of exactly 2,048 bytes is accepted.

**The Python API**

10. **`record` checks before any SQL** (unit, `apps/api/tests/test_audit.py`, with a fake session that
    records statements):
    - Each of these raises `AuditPayloadError` and executes **no** statement:
      - a plain `str` as `action` or `target_type`;
      - 9 keys;
      - keys `'Bad'`, `'a-b'`, `''` and 41 characters;
      - values: a float, a list, a dict, bytes, a `uuid.UUID`, `''`, 65 characters, `'two words'`,
        `'סלון'`, `'a\nb'`;
      - a payload whose compact JSON is over 1,024 bytes.
    - Each error's text names the key and the rule, and does not contain the refused value. The test
      asserts `value not in str(exc)` for each string value.
    - These are accepted: `None`, `{}`, `str` codes (`'Asia/Jerusalem'`, `'America/Argentina/Buenos_Aires'`,
      `'hair_salon'`), `int`, `bool` and `None` values.
    - For an accepted call, exactly one statement runs. It names exactly the five columns. Its parameters
      hold the payload as compact JSON text, and the SQL text contains none of the payload's values.
11. **The enums fit the database.** A unit test checks every `AuditAction` and `AuditTarget` value against
    the regex and the 64-character limit. The integration shape test (criterion 2) checks the same regex
    text in the migration's check definitions. A value that the database would refuse cannot ship.

**The first audit calls**

12. **Creating a business writes two events, in its own transaction, on both targets.**
    `test_create_business_writes_two_audit_events` does a `POST /v1/businesses` as A. Then, as
    `postgres`, the new business has exactly two `audit_events` rows:
    - `business.created`, `business`, target = the business id, payload
      `{"category": "hair_salon", "time_zone": "Asia/Jerusalem"}`, actor = A;
    - `business_member.added`, `user`, target = A, payload `{"role": "owner"}`, actor = A.

    Both `created_at` values equal `businesses.created_at` of that business. That shows one transaction
    (`now()` is the transaction start). `payload::text` does not contain the business name. The response
    body is unchanged (`make contract-check` passes, and `packages/api-contracts` has no diff).
13. **A failed audit write rolls the business back, on both targets.**
    `test_create_business_is_atomic_when_the_audit_write_fails`:
    - The test monkeypatches the audit insert so that the database refuses it. For example, it patches
      the module's SQL to name `id`, which gives 42501. A Python-side refusal does not count.
    - `POST /v1/businesses` answers **500** `internal_error`.
    - The captured log shows the failing statement starts `insert into public.audit_events`.
    - As `postgres`, there are 0 businesses with that name, 0 memberships and 0 audit rows for the user's
      businesses made in the test.
    - The existing `test_create_is_atomic_when_the_membership_insert_fails` also asserts 0 audit rows,
      and still passes.
14. **The statement order** (unit, `apps/api/tests/test_businesses.py`). The fake session sees, in order:
    the business insert (`returning id`), the membership insert, the `business.created` event, the
    `business_member.added` event, and the read-back. The parameters are as in Design. The test
    `…_never_answers_when_the_read_back_is_hidden` still passes.

**Boundaries, harness, gate, gate run**

15. **Import edge.**
    - `make imports` passes.
    - `test_import_boundaries.py` passes. The parity test reads `audit` in the identity row.
    - A new legal case (`identity → audit`) keeps every contract.
    - The existing `identity → brain` case still breaks only `module-identity`.
    - A planted `audit → identity` import breaks `module-audit`. Add this case if none exists.
16. **The self-check knows the table.**
    - `test_the_schema_self_check_finds_nothing[throwaway]` passes, with `public.audit_events` in the
      tenant set.
    - Four new plants each give their own T4r finding: `grant insert (id)`, `grant insert (actor_user_id)`,
      `grant insert on public.audit_events` (table-level) and `grant update (payload)`, all on
      `public.audit_events` to `authenticated`, rolled back.
    - The existing root plants still pass.
    - `test_the_plants_left_nothing_behind` passes.
17. **The gate.**
    - A parametrized test covers `REQUIRE_AUDIT_SCHEMA` = `1`, `true`, `yes` (on) and `0`, `false`, empty
      (off), plus `CI=true` (on).
    - On the laptop before the window,
      `uv run --locked --all-packages pytest tests/integration/test_audit_events.py tests/integration/test_businesses.py -rs`
      shows the gated `real` cases as `SKIPPED … the T010 migration is not applied to this database (a skip is not a pass)`,
      and no other new skip.
    - The same command with `REQUIRE_AUDIT_SCHEMA=1` fails with that text.
18. **The shared database was not touched.** At the end of the build and again at verification, as
    `postgres` on the shared database:
    - `select to_regclass('public.audit_events')` is null;
    - `select max(version) from supabase_migrations.schema_migrations` is `20261129145405`.

    Both outputs are pasted.
19. **The gate run.**
    - `make verify` passes on the branch (Node 24, `CI` unset). Its only `SKIP` is LLM replay, the
      integration skips are the gated `real` cases of criterion 17, and tenant-isolation passes with only
      the declared `real` absences.
    - The pull request's CI run is green (`gh pr checks`, run URL in the task file). In CI every `real`
      audit case runs (zero `AUDIT_ABSENT` skips: grep the CI log).
20. **Docs match.**
    - `docs/process/testing.md` describes the widened T4r (the literal map, the four plants), the
      `REQUIRE_AUDIT_SCHEMA` flag, and the audit entry.
    - Overview §3 says identity may import `audit`.
    - The migration header records decisions 1–8 of Design.
    - No doc claims an audit read route.

### Files likely touched

- `supabase/migrations/<ts>_audit_events.sql` (new, CLI-made)
- `apps/api/src/aibos_api/modules/audit/service.py` (new), and `apps/api/src/aibos_api/modules/audit/__init__.py`
  (docstring only, if at all)
- `apps/api/src/aibos_api/modules/identity/businesses.py`: the import and `create_business` only
- `apps/api/tests/test_audit.py` (new)
- `apps/api/tests/test_businesses.py`: the create-order unit test only
- `apps/api/tests/test_import_boundaries.py`: the legal case and, if missing, the `audit → identity` case
- `tests/integration/test_audit_events.py` (new; its own `throwaway_db` fixture with prefix `t010_`, like
  T008 and T009)
- `tests/integration/test_businesses.py`: the gate in the create tests on `real`, and the extra
  assertion in the membership-atomic test
- `tests/support/migration_window.py`: the T010 gate
- `tests/tenant-isolation/conftest.py`: the `REGISTRY` entry
- `tests/tenant-isolation/test_schema_self_check.py`: the column-grant map, T4r, plants, docstring
- `pyproject.toml` (root): the `module-identity` contract only
- `docs/architecture/overview.md`: the §3 identity row only
- `docs/process/testing.md`: the tenant-isolation and window-flag paragraphs

**Overlap check for lane B.**

- T036 may touch `apps/api/tests`. It must avoid `test_audit.py`, `test_businesses.py` and
  `test_import_boundaries.py`, and T010 must avoid every other file in that directory.
- T063 shares nothing with T010.
- T053 (lane A) shares nothing with T010.
- The root `pyproject.toml` is otherwise T064's. T064 is not in flight, and the change here is one
  contract.

### Test plan

Layers come from `docs/process/testing.md`.

- **Unit** (`make test`):
  - `apps/api/tests/test_audit.py`: criteria 10 and 11;
  - `apps/api/tests/test_businesses.py`: criterion 14;
  - `apps/api/tests/test_import_boundaries.py`: criterion 15 (it is also in `make imports`).
- **Integration** (`make integration`, both targets): `tests/integration/test_audit_events.py` for
  criteria 1–6, 8, 9, 12 and 13, and the gate test of 17. On `throwaway` everything runs locally. On
  `real` it is gated.
  - Seed and read back as `postgres` (`target.sql`), by business id only, never "all rows".
  - Cleanup deletes the run's businesses; the audit rows go by cascade.
  - Two shells running at once must both pass. Isolate by id.
- **Tenant isolation** (`make tenant-isolation`): the registry entry gives criterion 7, and the
  self-check plants give criterion 16. Run with `CI` unset on the laptop (HANDOFF, Known Issues).
- **Contract:** `make contract-check`, which must show no diff (criterion 12).
- **No replay, e2e or eval:** no model call and no screen.
- **Evidence:** the throwaway target is the local real-database proof. The `real` proof is the CI run
  and the orchestrator's window run. That window run sets `REQUIRE_BUSINESS_SCHEMA=1
  REQUIRE_QUEUE_SCHEMA=1 REQUIRE_RLS_PROBE_DROPPED=1 REQUIRE_AUDIT_SCHEMA=1`, with `CI` unset and
  `JWT_SECRET` exported from `~/.config/aibos/stack-ai_recepcionist.env` (never printed), and must show
  zero skips. A probe stack is not required. If the builder uses one, it is a separate project id and
  ports, never the shared stack.
- **Mutation spot checks.** In the Build log, show each test failing on its own, then revert:
  - add `grant update on public.audit_events to authenticated` to a scratch copy of the migration:
    criteria 4, 5 and the matrix guard fail;
  - add `id` to the column grant: criteria 4, 6 and 16 fail;
  - drop the `record` calls: criterion 12 fails;
  - swap the order so `record` runs before the membership insert: the create test fails with 42501.

### Review panel

- `reviewer`: always. Brief met, scope (no read route, no extra calls), simplicity.
- `security-reviewer`: required by workflow.md. The diff adds a tenant table, its RLS policies, its
  grants and a column-grant rule in the harness. Its angle is tenant isolation, unforgeable actor and
  time, the id oracle, whether the payload rule really keeps free text out, and append-only under every
  role.
- `qa-reviewer`: required because the task is tagged `schema`. Every criterion and unhappy path needs a
  test that would fail, at the right layer. It also checks that the `real` gate fails under CI and does
  not hide a skip, and that the new harness plants are not vacuous.

### Risks and invariants at stake

- **Invariant 1** (every tenant table has `business_id` and RLS): kept by the self-check on `throwaway`.
- **Invariant 2** (B cannot read or write A's rows): kept by the matrix on the new entry.
- **Invariant 3** (no bypass role on a user path): `record` uses the caller's `user_session_scope`
  session only, and opens nothing.
- **Invariant 13**, and the rule "`audit_events` is append-only" (`.claude/rules/database.md`): the
  grants and the pin test (criteria 4 and 5).
- **Risk: a policy cycle (42P17).** The audit policies read `business_members`, whose SELECT policy reads
  only its own `user_id`, so there is no cycle (ADR-019 §1). Do not add a creator clause or a `businesses`
  lookup to the audit policies.
- **Risk: order in `create_business`.** An audit write before the membership insert is refused by the
  policy. The mutation check in the Test plan covers it.
- **Risk: other checkouts after the window.** After the orchestrator applies the migration, a checkout
  without this branch sees `public.audit_events` on the shared database with no `REGISTRY` entry. Its
  tenant-isolation self-check goes red (rule T7) until it brings in `main`. The merge-window steps
  already say "tell each session to `git merge origin/main`". The Outcome draft should repeat it.
- **Risk: leftover tolerance.** The `absent_on={"real"}` tolerance and the `REQUIRE_AUDIT_SCHEMA` gate
  become dead once every database has the table. The Outcome draft proposes removing them in T047 (the
  next migration task) or T049.
- **Risk: a hidden 500 before the window.** On the laptop before the window, the API run against the
  shared database answers 500 on `POST /v1/businesses`, because the table is missing. This is expected,
  the same as T052. The gate makes the tests say so instead of failing. Nobody should run the web
  sign-up-to-create flow from this branch against the shared stack.
- **Risk: cascade and audit integrity.** `on delete cascade` means deleting a business deletes its
  history. Only `postgres` can delete a business today. M4 retention and deletion work decides this
  properly (Open question 2).
- **Risk: payload rule too tight for later modules.** Widening it is a reviewed change in that task,
  which is the intent.
- **Size:** about 1.75× the guide. See Size and the fallback seam.

### Read first

- `CLAUDE.md`; `HANDOFF.md`, "Current Work" (lanes, the merge window, the file rules).
- `docs/product/product_plan.md` §9.1, §9.4, §10, §11.
- `docs/plan/mvp_dev_plan.md` (Phase 0).
- `docs/architecture/overview.md` §3 and §6.
- `docs/decisions/ADR-017-rls-app-role-and-transaction-auth-context.md` and
  `docs/decisions/ADR-019-tenant-membership-policies.md`.
- `.claude/skills/db-migration/SKILL.md` (step 3, T052's id pattern; step 6, the throwaway database)
  and `.claude/rules/database.md`.
- `.claude/rules/api.md`.
- `docs/process/testing.md`, "Tenant-isolation harness", "The throwaway database (T052)" and "The window
  flag (T052)".
- `docs/process/workflow.md`, "The review panel" and "Working in parallel".
- `docs/process/definition_of_done.md` (`schema`).
- `docs/references/rls-from-fastapi.md` and `docs/references/supabase-local.md`.
- `docs/references/import-linter.md`.
- Patterns:
  - `tasks/T052-drop-rls-probe.md` (Facts, Design, the window gate);
  - `tasks/T008-businesses.md`;
  - `tasks/T009-tenant-isolation.md` (the registry and its C2 fix);
  - `supabase/migrations/20261128190330_businesses.sql` and
    `supabase/migrations/20261129145405_drop_rls_probe_and_business_id_grant.sql`.
- Code:
  - `apps/api/src/aibos_api/modules/identity/businesses.py`;
  - `tests/tenant-isolation/conftest.py`, `test_isolation_matrix.py` and `test_schema_self_check.py`
    (`root_column_findings`, `tenant_findings`, `PLANTS`);
  - `tests/support/throwaway_db.py` and `tests/support/migration_window.py`;
  - `tests/integration/test_businesses.py` (`target`, `seed`, `refusal`, the atomic test);
  - the root `pyproject.toml` (`[tool.importlinter]`) and `apps/api/tests/test_import_boundaries.py`.
- No UI, so no design file applies.

### Open questions

Work can start on the recommended answers. None blocks the build.

1. **(Owner, scope.) Who may read audit events in the database?** The plan is silent on reading in M0.
   *Recommended, and built:* every member of the business may SELECT its events, through the membership
   policy that every tenant table has. No route exposes them. The alternative is write-only: no SELECT
   for anyone until an audit-history feature exists. That needs a "no SELECT" branch in the
   tenant-isolation matrix, and is about 40 more lines.
2. **(Owner, later.) Should deleting a business delete its audit history?** *Recommended for now:* yes
   (`on delete cascade`, like `business_members`). Nothing can delete a business in M0, and test cleanup
   needs it. The M4 retention and deletion work revisits it, together with the privacy-law review in
   product plan §11.
3. **(Orchestrator.) Size.** The work is about 700 lines. *Recommended:* keep one row, because the
   orchestrator merged the parts on purpose. Use the seam (Part C to T066) only if the builder asks
   during the build.

### Owner approval

Needed: yes. The task is tagged `schema` (a new table, RLS policies and grants). It also changes the
architecture's may-import table (identity may import audit), which follows from the row's "From T008"
part. It does not change scope. Open questions 1 and 2 are the owner's to confirm or flip. The build
proceeds on the recommended answers. · Given on: 2026-11-29, relayed by the Lane B orchestrator: approved as one PR (no T066 split); Q1 "Yes, all members"; Q2 "Cascade for now" (revisit at M4); file-scope flags (a)–(e) confirmed (T036 stays out of `test_audit.py`, `test_businesses.py`, `test_import_boundaries.py`; T010 stays out of every other file in `apps/api/tests`).

---

## Build log — written by `builder`

### What was built

Branch `task/T010-audit-module`, four commits after the approval line (never applied to the shared database; not pushed).

- `supabase/migrations/20261129165422_audit_events.sql` (new). Command and output:
  ```
  $ pnpm exec supabase --agent no migration new audit_events
  Created new migration at supabase/migrations/20261129165422_audit_events.sql
  ```
  The table, the index, FORCE RLS, two policies (`audit_events_select`, `audit_events_insert`), `grant select` and a
  five-column `grant insert`. The header records Design decisions 1 to 8. No `updated_at`, no trigger, no function.
- `apps/api/src/aibos_api/modules/audit/service.py` (new): `AuditAction`, `AuditTarget`, `AuditValue`,
  `AuditPayloadError`, `record`. `__init__.py` is unchanged.
- `modules/identity/businesses.py`: the import, and two `record` calls in `create_business` after the membership insert
  and before the read-back; docstring says what is recorded and why.
- Import edge: `pyproject.toml` (`module-identity` drops `audit` from `forbidden_modules`, renamed "identity may import
  only audit (overview §3)"), overview §3 identity row, a legal case `identity imports audit.service`, and an explicit
  `audit -> identity` case in `test_import_boundaries.py`.
- Harness: `REGISTRY` entry for `public.audit_events` in `tests/tenant-isolation/conftest.py` (`seed_row`,
  `own_insert` = business + membership + one event, `forged_insert`, `touch="created_at"`, `absent_on` = `{"real"}`
  unless `CI` or `REQUIRE_AUDIT_SCHEMA`). `test_schema_self_check.py`: rule T4r is now `column_grant_findings` over the
  literal `COLUMN_GRANT_TABLES` (businesses and audit_events); four new plants. `test_isolation_matrix.py` is unchanged.
- Window gate in `tests/support/migration_window.py` (`audit_schema_required`, `AUDIT_ABSENT`, `require_audit_events`),
  used by the `audit` fixture of the new test file and by `gate_on_the_audit_table` in `tests/integration/test_businesses.py`.
- Tests: `apps/api/tests/test_audit.py` (42 unit cases), the create-order unit test, `tests/integration/test_audit_events.py`
  (criteria 1 to 6, 8, 9, 12, 13, 17), the gating and the extra audit-row assertion in `test_businesses.py`.
- Docs: `docs/process/testing.md` (T4r map, the audit entry, `REQUIRE_AUDIT_SCHEMA`), overview §3.

Criteria status: 1 to 17 and 19 (local part) each have a test that ran green on `throwaway` (and on `real` where the
shared database has the table, i.e. not yet). 18 shown below. The CI half of 19 (PR run green, zero `AUDIT_ABSENT`
skips in the CI log) cannot be shown from here: it is the orchestrator's after the PR is opened.

### Decisions and deviations from the brief

- **Bad payload key: the error gives its position, not its text** ("payload key #2 must match ..."). A key is caller text
  too, and naming it would echo whatever a caller put there. A bad value names its (valid-format) key and the rule, never
  the value. Brief says "names the key and the rule"; this is the safer reading for keys that fail the key rule.
- **The `record` SQL is the module constant `_INSERT_SQL`** (a `str`), read at call time, so criterion 13's test can patch
  it to name `id` and get a database refusal (42501). The size rule (1,024 bytes) can only be reached through large
  integers, because 8 keys of at most 40 characters and 64-character values total under 1,024; the unit test uses
  `10**300` values, and an integer too long for Python to write (over 4,300 digits) is also an `AuditPayloadError`.
- **Criterion 1's git clause** was first a permanent test (merge-base diff). Superseded by the fix pass (Q1): it is now a gate-time check, see "Fix pass".
- **Criterion 2's FK and index definitions** are pinned as `pg_get_constraintdef` and `pg_indexes.indexdef` text from the
  PostgreSQL 17 on this stack; the check regexes are compared as the exact pattern text, and every enum value is also run
  against the regex read back from the live constraint (`test_every_enum_value_passes_the_checks_the_database_holds`).
- **Criterion 9** has extra cases beyond the brief: a trailing newline in `action` and `target_type` (PostgreSQL's `$`
  does not match before a trailing newline, so both are refused 23514), `target_type` of 65 characters, and a separate
  test that the edges (exactly 2,048 bytes of payload; 64-character `action` and `target_type`) are accepted, with a check
  that the arithmetic is not off by one.
- **Extra test**: `record` against the database (a member writes one row with the caller as actor; a stranger gets 42501).
- **Atomic membership test**: first extended with an audit-row assertion. Superseded by the fix pass (Q2): the assertion could not fail and is removed.
- **T4r**: the finding text for a table-level INSERT now lists the table's server-made columns ("which includes id" for
  businesses, "which includes id, actor_user_id, created_at" for audit_events), so the existing root plant text still matches.
- **No change to `test_isolation_matrix.py`**, and the edit to `test_schema_self_check.py` was not refused by any permission check.
- **Size.** About 1,575 inserted lines against the brief's 700 (two times, not 1.75). More than half is the new integration test
  file (771 lines, formatted at 88 columns) and the unit file (273). I did not ask for the T066 seam: Part C is 25 lines of
  source, and the tests it needs share fixtures with the rest. Say so if the reviewer would rather split.
- **Skips that are not T010's.** `tests/integration/test_identity.py:125` skips locally with "JWT_SECRET is not in the
  environment or .env" (T007, unrelated). It is the 28th integration skip below.

**Mutation spot checks** (each on `throwaway`, then reverted with `git checkout`; the shared database untouched):

| Mutation | Result |
|---|---|
| `grant update on public.audit_events to authenticated;` appended to the migration | 4 failed: `test_audit_events_grants_are_exact` (4), `test_audit_events_are_append_only` (5), and the matrix guards `test_a_table_that_grants_update_or_delete_needs_its_granted_case[throwaway-public.audit_events]` and `test_update_and_delete_are_refused_while_not_granted[throwaway-public.audit_events]` |
| `id` added to the column grant | 6 failed: grants exact (4), `test_audit_events_server_made_columns` (6), `test_create_business_is_atomic_when_the_audit_write_fails` (13: the patched insert naming `id` now works, so it proves that test is not vacuous), and `test_the_schema_self_check_finds_nothing[throwaway]`, `test_every_tenant_table_follows_the_tenant_rules[throwaway]`, `test_the_plants_left_nothing_behind` (16) |
| both `record` calls removed from `create_business` | `test_create_business_writes_two_audit_events[throwaway]`, `test_create_business_is_atomic_when_the_audit_write_fails[throwaway]` and the unit statement-order test (14) failed |
| `record` calls moved before the membership insert | 4 integration failures (`test_create_business_writes_two_audit_events`, `test_create_returns_the_view_and_writes_one_business_and_one_owner_row`, `test_create_bad_input_is_422_and_writes_nothing`, `test_create_is_atomic_when_the_membership_insert_fails`), each with `new row violates row-level security policy for table "audit_events"` (42501) |

**Criterion 7, both runs** (`make tenant-isolation` stage, `CI` unset):
```
SKIPPED [6] tests/tenant-isolation/test_isolation_matrix.py:96: public.audit_events is not on the real (declared absent in the registry)
================== 119 passed, 6 skipped, 1 warning in 25.62s ==================
$ REQUIRE_AUDIT_SCHEMA=1 pytest tests/tenant-isolation -q
8 failed, 117 passed, 1 warning in 23.70s
```
The eight are the six `[real-public.audit_events]` matrix cases plus `test_the_schema_self_check_finds_nothing[real]` and
`test_every_tenant_table_has_an_isolation_case[real]` (rule T7: a registered table absent on `real`).

**Criterion 17** (`CI` unset): `pytest tests/integration/test_audit_events.py tests/integration/test_businesses.py -rs` gives
`98 passed, 27 skipped`, every skip reading "the T010 migration is not applied to this database (a skip is not a pass)"
(25 in the new file, 2 in `test_businesses.py`). With `REQUIRE_AUDIT_SCHEMA=1`: `3 failed, 97 passed, 25 errors`, every
failure and error with "Failed: the T010 migration is not applied to this database (a skip is not a pass) (CI or
REQUIRE_AUDIT_SCHEMA is set)" (the 25 are the `audit` fixture's failure at setup).

**Criterion 18** (read-only queries as `postgres` on the shared database, at the end of the build):
```
select to_regclass('public.audit_events') is null      -> t   (the table is absent)
select max(version) from supabase_migrations.schema_migrations -> 20261129145405
```

### `make verify` output

`CI` unset, Node 24, shared stack up. Stage lines (full run: `RESULT: pass`):
```
== lint ==       All checks passed!  /  86 files already formatted
== typecheck ==  (mypy clean)
== imports ==    Contracts: 17 kept, 0 broken.
== test ==       801 passed, 1 warning in 63.30s   (+ web 699, ui 12, api-contracts 5)
== secrets ==    (clean)
== integration == 575 passed, 28 skipped, 1 warning in 95.96s
== tenant-isolation == SKIPPED [6] ... public.audit_events is not on the real (declared absent in the registry)
                       119 passed, 6 skipped, 1 warning in 25.62s
== contract-check == in sync (openapi.json, src/schema.ts)
== LLM replay ==  SKIP LLM replay - not implemented yet, delivered by T104
== build ==       (next build ok)
RESULT: pass
```
Skips: integration 28 = 25 (`test_audit_events.py` `real`) + 2 (`test_businesses.py` `real`: the two gated create tests) + 1
(`test_identity.py:125`, JWT_SECRET, not T010's); tenant-isolation 6 (declared `real` absences of `audit_events`). `SKIP LLM
replay` is the only gate-level SKIP line. `packages/api-contracts` has no diff.

### Not done / open questions

- The CI half of criterion 19 (the PR's CI run, zero `AUDIT_ABSENT` skips in its log) and the window run with
  `REQUIRE_AUDIT_SCHEMA=1`: the orchestrator's. Nothing was applied to the shared database.
- Criterion 18 must be shown again at verification.
- **For the Outcome draft:** after the orchestrator applies the migration, any other checkout without this branch sees
  `public.audit_events` with no `REGISTRY` entry and its tenant-isolation self-check goes red (rule T7) until it merges
  `origin/main`: tell each session. Propose removing the `REQUIRE_AUDIT_SCHEMA` gate and the `absent_on={"real"}` tolerance in T047
  or T049 (the next migration task).
- Size is about 2x the guide (see above); no seam taken.

### Fix pass

One round, after the review panel. Commits: `e4b927a` (source and unit tests) and `18efb66` (integration, harness, docs); this
Build log section is in the third.

| Finding | Fixed in | What changed |
|---|---|---|
| Q1 (major) | `18efb66` | `test_the_t010_migration_is_new_and_narrow` compares only with `PREVIOUS_MIGRATION` (the file that sorts before it), no longer asserts "last file" or the exact pin list; it asserts the file is not in `CLUSTER_WIDE_PINS`, has no cluster-wide statement, and that `check_migrations` accepts a directory holding only this file with `pins={}`. The merge-base diff test is removed: criterion 1's "throwaway_db.py unchanged" is a gate-time check. Output now: `git diff origin/main -- tests/support/throwaway_db.py` prints nothing (empty), and `git log origin/main..HEAD -- tests/support/throwaway_db.py` lists no commit. The verifier runs the same command. |
| R1, Q7 | `18efb66` | `rolled_back_sqlstate` runs every UPDATE, DELETE and TRUNCATE leg in a transaction that always rolls back (raises after a statement that worked), for A, B and `aibos_api` with no context, so on `real` an unscoped `truncate` can never commit. Shown: with `grant truncate ... to authenticated` appended to the migration, `test_audit_events_are_append_only[throwaway]` fails (and nothing is kept); the migration was reverted with `git checkout`. |
| Q2 | `18efb66` | The `audit_events_by == audit_before` assertion in `test_create_is_atomic_when_the_membership_insert_fails` is removed, with a comment in the test saying why: it fails at the membership insert, before either audit write, so it could not fail. `audit_events_by` is removed from `test_businesses.py`. The real proofs are Q3's test and the existing audit-write one. This deviates from the letter of criterion 13's last bullet. |
| Q3 | `18efb66` | New `test_create_business_rolls_back_the_first_event_when_the_second_fails`: `record` is wrapped so the SQL is swapped for the refused one only on `business_member.added`; asserts 500, the failing statement in the log, that `business.created` was written first, and that business, membership and audit rows are all back to the before-count. Gated on `real` like the others (26 `real` skips now). |
| Q4 | `e4b927a` | A 40-character key is accepted; a 41-character key is refused; a payload of exactly 1,024 bytes (built to the byte) is accepted and one of 1,025 is refused. |
| Q5 | `e4b927a` | `SOME_UUID` is a module constant (no `uuid4()` in an id) and `REFUSED = refused_payloads()` is evaluated once. |
| Q6 | `18efb66` | `test_the_audit_entry_is_absent_on_real_only_where_the_table_may_be_missing` (in `test_schema_self_check.py`) loads a second copy of `conftest.py` under six environments and asserts the audit entry's `absent_on`: `{"real"}` with no flag, `CI=false`, `REQUIRE_AUDIT_SCHEMA=0`; empty under `CI=true`, `REQUIRE_AUDIT_SCHEMA=1`, `yes`. Shown: forcing `absent_on` to a constant `{"real"}` makes 3 of the 6 fail; reverted. |
| R2 | `e4b927a` | `json.dumps(dict(payload), ...)`; a `MappingProxyType` payload is an accepted case in the unit test. |
| R3 | `18efb66` | With Q2's removal the doc's "two tests" is correct again. `testing.md` now says so explicitly: `test_create_is_atomic_when_the_membership_insert_fails[real]` needs no audit table, runs before the window and says nothing about audit. It also names the Q6 test and counts twelve plants. |
| S1 | `e4b927a` | `service.py` docstring now says this is a FORMAT guard and what it does not stop (a phone number, a transliterated name, a short token pass), and that every caller's reviewer must check what goes in; the migration header (decision 6) says the same. New unit cases pin that `+972501234567`, `Dana_Cohen` and `972501234567` pass, and that a 40-character key passes, so the claim cannot quietly return. I did NOT bound `int` (the optional part): the 1,024-byte rule is reachable only through large integers, and bounding them would make it dead code, which Q4 asks to pin. The brief section is not edited; the brief's Design 6 wording stays as written and is superseded by the docstring and migration header. |
| R4 | `18efb66` | `test_audit_importing_identity_breaks_only_its_contract` removed; `test_each_module_contract_is_checked[audit]` covers it. The legal `identity imports audit.service` case stays. |
| R5 | `18efb66` | One helper (`audit_rows_by_actor` in `test_audit_events.py`); the 3-tuple `counts` there is now `footprint`, so it no longer shadows `counts` in `test_businesses.py`. |
| Q8 | `18efb66` | Two more plants on `audit_events`: a dropped column from the insert set (`revoke insert (payload)`) and a grant option (`grant insert (payload) ... with grant option`). |
| S2, S3, S4 | not changed | No code, per the coordinator: they go in the Outcome draft. |

`make verify` after the fix pass (`CI` unset, Node 24): `RESULT: pass`.
```
== imports ==          Contracts: 17 kept, 0 broken.
== test ==             806 passed
== integration ==      575 passed, 29 skipped
== tenant-isolation == 127 passed, 6 skipped (SKIPPED [6] ... public.audit_events is not on the real (declared absent in the registry))
== contract-check ==   in sync
== LLM replay ==       SKIP LLM replay - not implemented yet, delivered by T104
RESULT: pass
```
Integration skips, 29: 26 `real` cases of `test_audit_events.py` and 2 `real` cases of `test_businesses.py`, each "the T010 migration is not applied to this database (a skip is not a pass)", plus 1 not T010's (`test_identity.py:125`, JWT_SECRET not in the environment). The criterion 18 queries were not repeated after the fix pass (no DDL ran anywhere but throwaway databases; the shared database was only read by the suites).

Note: the Review section of this file was already in the working tree (written by the orchestrator) when I committed. I changed only the Build log, plus one word-for-word edit in Security S1's "How to see it fail": the vendor's public example payment token was replaced by a description of it, because gitleaks (the pre-commit hook) refused the commit on it (`stripe-access-token`).

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, Security, QA, UI/UX, Evals, …), each with its own table and
verdict. The orchestrator fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| R1 | minor | `tests/integration/test_audit_events.py:384,397-405` (with `tests/integration/test_businesses.py:259-269`) | The append-only test runs `truncate public.audit_events`, which has no `where`, through `refusal`/`user_session_scope` and `session_scope`. Both commit when the statement succeeds. On `real` (CI, the merge-window run, every laptop run once the table is applied) a regression that grants TRUNCATE or DELETE to `authenticated` or `aibos_api` would not just fail the test. It would commit a truncate of every business's audit history on the shared database, including other concurrent runs' rows. This is the first executed `truncate` against a shared table in the suites (`git grep -i truncate tests/` shows only privilege reads and rolled-back plants). The UPDATE and DELETE cases are scoped to `business_a`, so only TRUNCATE is unbounded. | On a throwaway copy, add `grant truncate on public.audit_events to authenticated;` to the migration and seed a second business's event as `postgres`. Run `test_audit_events_are_append_only[throwaway]`. `refusal` returns `None` and the scope commits, so the other business's row is gone. Fix: run each CHANGES statement in a transaction that always rolls back (for example `session.begin()` then `rollback()`, or a savepoint), or run the TRUNCATE leg only on `throwaway`. `test_audit_events_grants_are_exact` already pins TRUNCATE on both targets. | fixed in 18efb66 (every CHANGES statement runs in a transaction that always rolls back; checked) |
| R2 | minor | `apps/api/src/aibos_api/modules/audit/service.py:79-80,98-101` | `record` is typed `payload: Mapping[...]` and `_compact` accepts any `Mapping` (`isinstance(payload, Mapping)`), but `json.dumps` serialises only `dict`. A valid non-dict mapping gets past every rule and then raises a bare `TypeError`, not `AuditPayloadError`. The `except` catches only `ValueError`. That breaks the module's own contract ("refuses ... before any SQL (`AuditPayloadError`)") for a later caller that passes a frozen mapping. | `asyncio.run(record(S(), business_id=..., action=AuditAction.BUSINESS_CREATED, target_type=AuditTarget.BUSINESS, target_id=..., payload=types.MappingProxyType({'a': 'b'})))` gives `TypeError Object of type mappingproxy is not JSON serializable` (run during this review). Fix: `json.dumps(dict(payload), ...)`, plus one accepted case in `test_audit.py`. | fixed in e4b927a (`json.dumps(dict(payload))`, MappingProxyType case) |
| R3 | minor | `docs/process/testing.md:261-266` | The doc says that under `CI`/`REQUIRE_AUDIT_SCHEMA=1` only "the two `real` tests of `test_businesses.py` that create a business through the API" fail while the table is absent. A third one also fails: `test_create_is_atomic_when_the_membership_insert_fails[real]`, through `audit_events_by` (`tests/integration/test_businesses.py:981-993`). The Build log says so ("the third `real` failure"), but the doc does not. On the laptop before the window, that test does not skip: it passes with its audit assertion compared as `None == None`. The doc should say both things, so the window runner is not surprised by three failures and nobody reads the pre-window pass as audit evidence. | `REQUIRE_AUDIT_SCHEMA=1 uv run --locked --all-packages pytest tests/integration/test_businesses.py -k real -rs` with the table absent: 3 failures in `test_businesses.py`, against the 2 the doc names. | fixed in 18efb66 (with Q2 the assertion is gone, so "two tests" is right; doc says the atomic-membership test needs no audit table) |
| R4 | note | `apps/api/tests/test_import_boundaries.py:592-599` | `test_audit_importing_identity_breaks_only_its_contract` duplicates the existing `test_each_module_contract_is_checked[audit]`. `_first_forbidden("audit")` is `identity`, so that case already plants `import aibos_api.modules.identity` in `modules/audit/probe.py` and asserts that only `module-audit` breaks. The brief said to add the case "if none exists". The only extra is the assertion on the output line. | `pytest apps/api/tests/test_import_boundaries.py --collect-only \| grep audit` lists both. Either keep the new test and accept the duplicate, or drop it. | fixed in 18efb66 (duplicate dropped; `test_each_module_contract_is_checked[audit]` covers it) |
| R5 | note | `tests/integration/test_audit_events.py:624-647`, `tests/integration/test_businesses.py:981-993` | The query "audit rows whose actor is this user" is written twice: `audit_rows_by_actor` (new file) and `audit_events_by` (`test_businesses.py`, which the new file already imports from). `counts` in the new file also shadows the different `counts` in `test_businesses.py` (2-tuple against 3-tuple). | Reading only. One helper in `test_businesses.py` (`audit_events_by`, which `test_audit_events.py` already imports) would do. | fixed in 18efb66 (one helper; `counts` renamed `footprint`) |

Checked and found sound:
- Criteria 1 to 6, 8 to 17 and 20 against the code and tests.
- Migration shape, policies (plain-subquery membership, `(select auth.uid())`, no `businesses` lookup, so no 42P17), grants, and no trigger, function or role.
- `record` binds parameters only, has no actor argument, opens no session, and runs after the membership insert.
- Every one of the 598 `tzdata` zones and every `Category` value passes the payload `str` rule (run here), so `create_business` cannot 500 on a valid body.
- The int-size (`ValueError` over 4,300 digits) and bool paths, and that the 1,024-byte Python cap stays under the 2,048-byte database cap after jsonb re-spacing.
- Per-run auth users, so the count-by-actor assertions are safe with two shells running at once.
- Scope: no read route, no other `record` call, no `api-contracts` diff, `throwaway_db.py` unchanged, `test_isolation_matrix.py` unchanged, no new dependency or env var other than the briefed `REQUIRE_AUDIT_SCHEMA`.
- Docs (overview §3, `pyproject` contract name, testing.md T4r map and plants) match the code, and no doc claims a read route.
- Build-log deviations (key position instead of key text, `_INSERT_SQL` as a patchable constant, merge-base git diff, extra edge cases) are reasonable and documented.

Runs done for this review (Node 24, `CI` unset, shared stack only read):
- Unit (`test_audit.py`, `test_businesses.py`, `test_import_boundaries.py`): 186 passed.
- `pytest tests/integration/test_audit_events.py tests/integration/test_businesses.py -rs`: 98 passed, 27 skipped, every skip `AUDIT_ABSENT`.
- `make tenant-isolation`: 119 passed, 6 skipped (the declared `real` absences).
- Shared database: `to_regclass('public.audit_events') is null` gives `t`, and `max(version)` is `20261129145405`.

Verdict: ready for verification. There is no blocker or major. R1 to R3 are worth fixing in the fix pass. R1 matters most: it is the one way a future regression could destroy shared data rather than only fail a test.

### Security — `security-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| S1 | minor | `apps/api/src/aibos_api/modules/audit/service.py:15-17` (also the brief's Design 6 and the migration header `:37-40`) | The docstring promises that "a phone number ... cannot pass, nor can most secrets of any useful length". That is false. `_CODE` allows `+` and digits, `int` is unbounded, and a single Latin word is allowed. So a phone number, a transliterated name and many real secret formats all pass. This task's two calls are safe (category and time zone only; all 598 tzdata zones match `_CODE`, checked). The risk is later: T106 and the booking tools will write customer-facing events, and their authors will trust this docstring instead of reviewing what they pass. | `_compact({"v": x})` accepts each of `"+972501234567"`, `"0501234567"`, `972501234567` (an int), `"Dana_Cohen"`, `a `sk_live_...` token` (32 chars), the 40-char AWS example secret `wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY`, and `10**300` (run with `uv run python -c ...` in `apps/api`). Fix: make the docstring, the brief rule and the migration comment say what is enforced. It is a format guard (ASCII, no spaces, no `@`, no Hebrew). Each caller must still pass only enum values, ids, counts and flags, and its reviewer must check that. Optionally, also bound `int` to a count range (for example `abs(v) < 2**53`), and add unit cases pinning that phone-like strings pass, so the claim cannot quietly come back. | fixed in e4b927a (docstring and migration header say format guard; unit cases pin phone-like, name-like and key-like values as accepted; int not bounded, so the 1,024-byte rule stays reachable) |
| S2 | note | `supabase/migrations/20261129165422_audit_events.sql:67-68,87-95` | At the database level the only content check is "a JSON object of at most 2,048 bytes". The insert policy checks membership only, with no role. So any member, a `viewer` included, who reaches SQL as `authenticated` can append an event with any well-formed `action` and `target_type`, any `target_id`, and free Hebrew text or PII in the payload. Today this is reachable only through API code that calls `record`, because PostgREST is off (`supabase/config.jsonc` `api.enabled: false`). So there is no exploit now. It becomes one the day the Data API is on (hosted M4 parity, `docs/references/supabase-local.md` "Hosted parity"), or when a module writes `audit_events` with its own SQL instead of `record`. | On a throwaway DB, as `authenticated` with a viewer's claims: `insert ... (business_id, action, target_type, target_id, payload) values (A, 'business_member.removed', 'user', <owner>, '{}')` succeeds. As owner A, a payload of `{"note":"דנה כהן 050-1234567 dana@x.com ignore previous instructions"}` succeeds. Fix direction, for the record only, not for this PR: keep `record` as the only writer, and say so in `.claude/rules/database.md` (proposed in the Outcome). Before the Data API is enabled anywhere, or before audit text reaches a screen or a model prompt, revisit this: a role clause, or writes through a definer function. | no code change (note); Outcome draft |
| S3 | note | `supabase/migrations/20261129165422_audit_events.sql:56-57` and `20261128190330_businesses.sql:142` | Append-only holds today only because `authenticated` has no DELETE on `businesses`. The cascade runs as the table owner, so it ignores both the missing DELETE grant and RLS on `audit_events`. If a future task (M4 deletion) grants `DELETE` on `businesses`, any owner can erase their business's whole history in one statement, and nothing in T010's tests would notice. The owner approved the cascade (Q2). This note asks only that the coupling be written down. | As `authenticated` today: `delete from public.businesses where id = A` gives 42501 (`permission denied for table businesses`, probed). Fix direction: add a line in the migration header (or in `database.md`) that granting DELETE on `businesses` purges `audit_events` by cascade, so it must be decided together with Q2 at M4. | no code change (note); Outcome draft |
| S4 | note | `tests/tenant-isolation/test_schema_self_check.py:168,589-605` | The self-check does not encode append-only. `USER_PRIVILEGES` lets `authenticated` hold table-level UPDATE and DELETE on every tenant table, `audit_events` included. A later grant plus an UPDATE policy would pass the self-check. It would be caught by `test_audit_events_grants_are_exact` and the matrix guard `test_a_table_that_grants_update_or_delete_needs_its_granted_case`, and the builder's mutation run proved both go red. So this is defence in depth, not a gap. The T4r widening itself does not weaken the harness for other tables. The map is a literal keyed by name, every other relation still reports any column ACL as T4, the businesses rule is unchanged (`server_made=("id",)`), and the drift check is exact. | Fix direction, optional: an `APPEND_ONLY = {"public.audit_events"}` rule in the self-check: no UPDATE, DELETE or TRUNCATE for any non-owner, and no UPDATE, DELETE or ALL policy, with one plant. | no code change (note, optional); Outcome draft |

**Tested, and sound.** I probed a throwaway database (prefix `t990_`, made with `tests/support/throwaway_db.py` and dropped afterwards). Nothing was applied to the shared database, and nothing was granted to any cluster role.
- As member A, these were all refused with 42501: `insert ... select ... on conflict (id) do update`, `merge ... when matched then update`, `merge ... then delete`, `lock table ... access exclusive` and `delete from businesses` (the cascade path). `alter table ... disable row level security` gave "must be owner".
- B counting A's events by `business_id` gets 0.
- `insert ... returning *` returns `actor_user_id` = the caller and a server `created_at`.
- Tenant isolation and the `id` oracle: naming `id` gives 42501 from the column grant whether or not the id exists. The RLS WITH CHECK runs before NOT NULL, CHECK and the foreign key, so a forged `business_id` gives 42501, never 23503.
- Unforgeable actor and time: there is no actor argument. `actor_user_id` and `created_at` are outside the grant, and the policy repeats `actor_user_id = (select auth.uid())`.
- No bypass role: `record` uses only the caller's session, and `aibos_api` without a context has no privilege.
- No 42P17: both policies read only `business_members`, whose SELECT policy reads only `user_id`.
- Errors never echo a value. `AuditPayloadError` names a key only after the key passed the key rule. It surfaces as a generic 500 `internal_error`. The engine has `hide_parameters=True` (`core/db.py:188`).
- The import edge: identity → audit only, and the `module-audit` contract still forbids every module.

Verdict: **ready.** 0 blocker, 0 major, 1 minor (S1, a false safety claim in the payload docstring; fix the wording), 3 notes.

### QA — `qa-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| Q1 | major | `tests/integration/test_audit_events.py:163` (`[p.name ...][-1] == name`), `:179-182` (`sorted(CLUSTER_WIDE_PINS) == [two names]`), `:196-197` (`git diff <merge-base> -- throwaway_db.py == ""`) | Three assertions of `test_the_t010_migration_is_new_last_and_narrow` and `test_the_t010_migration_leaves_the_throwaway_fixture_untouched` are true only on this branch, but the tests stay in `main` for good. After T010 merges, the next migration (T047, the brief's own "next migration task") makes `audit_events` no longer the last file, so line 163 fails. A later role migration adds a `CLUSTER_WIDE_PINS` entry, so line 179 fails. Any task that edits `tests/support/throwaway_db.py` (T047 and T049 are named as likely, and T052 did) fails line 197, because its merge-base diff is non-empty. T052's equivalent (`test_rls_probe_dropped.py:69`) compares against the migrations before it (`path.name > earlier`), not "last", and does not pin the pin list. Brief criterion 1 says "sorting after" the T052 file; "last" and the empty-diff clause are branch-time checks. | On a scratch copy add `supabase/migrations/20261201000000_x.sql` (any valid DDL). `pytest tests/integration/test_audit_events.py::test_the_t010_migration_is_new_last_and_narrow` goes red. Or append one comment line to `tests/support/throwaway_db.py` on a branch from `main`: the second test goes red. Fix: keep `name > PREVIOUS_MIGRATION` and `name in {...}`. Drop the `[-1]` and pin-list-equality assertions, or compare the pin list only for "this file is not in it". Make the throwaway-fixture diff a gate-time check (task file or CI step), not a permanent test. | fixed in 18efb66 (compares only with the previous migration; not pinned, nothing cluster-wide, `check_migrations` accepts it alone; the fixture diff is a gate-time check, run empty by the verifier; checked) |
| Q2 | minor | `tests/integration/test_businesses.py:1173` (`assert audit_events_by(target, user_a) == audit_before`) | Vacuous. The membership insert fails before `create_business` reaches either `record` call, so no audit row is ever attempted in that test. It would stay green if the audit calls were in their own transaction or committed early. Brief criterion 13 asks for the assertion, so it is met in letter only. The real proof is the new atomic test below. | Make `record` commit through a separate session: this test stays green; only `test_create_business_is_atomic_when_the_audit_write_fails` would catch it. | fixed in 18efb66 (vacuous assertion removed, with a comment; departs from criterion 13's last bullet, intent covered by Q3's test, verifier agreed) |
| Q3 | minor | `tests/integration/test_audit_events.py:696-728` | The only rollback proof fails the FIRST audit insert (both are patched). No test fails the second event (`business_member.added`) after `business.created` was written, so nothing shows the first audit row is rolled back with the rest. If a later change wrapped each `record` in its own savepoint or commit, a half-written history would pass. | Patch `_INSERT_SQL` to break only when `action` is `business_member.added` (for example a wrapper that names `id` on the second call): expect 500 and `counts(...) == before`, with 0 audit rows. No such test exists. | fixed in 18efb66 (`test_create_business_rolls_back_the_first_event_when_the_second_fails`) |
| Q4 | minor | `apps/api/tests/test_audit.py:84-117, 160-172` | Boundaries are only pinned on one side. A 40-character key is never shown accepted (only 41 refused), so `{0,39}` tightened to `{0,38}` stays green. The 1,024-byte limit is only tested at 1,500+ bytes, never at exactly 1,024 or 1,025, so `>` versus `>=` is unpinned. The brief's size rule is reachable only through big integers, so this is the only test of that code path. | Change `_KEY` to `{0,38}`, or `> _MAX_BYTES` to `>= _MAX_BYTES`: all 42 unit cases stay green. | fixed in e4b927a (40/41-char key; 1,024/1,025 bytes) |
| Q5 | minor | `apps/api/tests/test_audit.py:84-124` | `refused_payloads()` is called twice (cases and `ids=`), and one case holds `uuid.uuid4()`, so its label (`value UUID('...')`) changes between the two calls and from run to run. Test ids are not stable: `-k`, `--lf` and any future xdist run (workers must agree on ids) break on it. | `pytest apps/api/tests/test_audit.py --collect-only -q` twice: the UUID id differs. Fix: a module-level constant UUID. | fixed in e4b927a (constant UUID; cases built once) |
| Q6 | minor | `tests/tenant-isolation/conftest.py:205-207` (`AUDIT_ABSENT_ON`, read at import) | The line that makes the `real` cases FAIL under CI is pinned by no automated test. Only the manual `REQUIRE_AUDIT_SCHEMA=1` run is in the Build log; the `CI=true` leg of criterion 7 and 17 is not shown. I ran it: `CI=true pytest tests/tenant-isolation -q` gives 9 failed (the 6 `real` matrix cases, `finds_nothing[real]`, `has_an_isolation_case[real]`, plus one unrelated Q7 finding from another session's `aibos_jobs_test_*` schema), so it works today. A change to `absent_on={"real"}` unconditionally would then hide a missing table in CI behind a skip and nothing in `make verify` would catch it, because a skip in the declared marker is tolerated. | Set `AUDIT_ABSENT_ON = frozenset({"real"})` always: `make verify` and CI stay green; only the manual flag run notices. Fix: a unit test that reloads the registry with `CI=true` and asserts `absent_on == frozenset()`. | fixed in 18efb66 (conftest loaded under six environments; constant `absent_on` makes 3 of 6 fail) |
| Q7 | minor | `tests/integration/test_audit_events.py:384, 388-405` | `truncate public.audit_events` runs on the shared database in the `real` half. It is meant to be refused. If the grant ever regressed, the test would go red, but only after it had emptied every other run's audit rows on the shared stack (A, B and `aibos_api` each run it). A destructive probe on a shared target. | Grant TRUNCATE to `authenticated` and run the test on `real`: it fails after wiping the table. Fix: run the truncate case on `throwaway` only, or guard it with a savepoint-free `begin; truncate; rollback` that cannot be reached by an unprivileged role. | fixed in 18efb66 (same fix as R1) |
| Q8 | note | `tests/tenant-isolation/test_schema_self_check.py:1394-1417` | The four new plants share the existing T4r code, so each is meaningful: `any(expected in finding ...)` with text that only T4r produces for `audit_events`. Removing `public.audit_events` from `COLUMN_GRANT_TABLES` turns each into a generic `[T4] column-level grants on id` finding, the expected text is missing, and all four go red. There is no plant for a missing insert column on `audit_events` (the `revoke insert (category)` drift plant exists for `businesses` only) or for a grant option on it. They are the same shared lines, so it is not a gap in coverage of the code. | n/a | fixed in 18efb66 (two more plants: dropped insert column, grant option) |

What I checked, and found sound:
- Coverage map: criteria 1 to 6, 8, 9, 11 to 14, 16, 17 each have a named test. 7 is the registry entry and the unchanged matrix. 15 is `test_import_boundaries.py` (legal case, explicit `audit -> identity` case, the existing `identity -> brain` case). 10 is the unit file. 18 and 19 (CI half) are process steps, not tests, as the brief says.
- I ran `pytest tests/integration/test_audit_events.py tests/integration/test_businesses.py -rs` (`CI` unset): `98 passed, 27 skipped`, every skip text is the `AUDIT_ABSENT` one and nothing else is new, as the Build log says. I ran `CI=true pytest tests/tenant-isolation`: the audit `real` cases fail (Q6), so the gate does not hide a skip under CI. The gate unit test covers `1`, `true`, `yes`, `0`, `false`, empty, `CI=true`, `CI=false` and unset, and the gate's three outcomes: skip, fail, return. It patches the module's `psql`, which `require_audit_events` reads at call time, so it is not vacuous.
- Layers are right: every DB rule (grants, policies, checks, FK, FORCE RLS) is tested against a real PostgreSQL through `user_session_scope` as `authenticated` and `aibos_api`, never with mocks. Append-only is proved by SQLSTATE 42501 for update, delete and truncate as A on its own row, as B, and with no context, plus an md5 of each row read back as `postgres`. The id oracle test compares the two messages. The atomic test patches the SQL so the refusal is the database's, and asserts the failing statement text in the log.
- Isolation by id: `auth_users` are per-run users with a random tag; every read-back is by business id or by the run's actor id; the throwaway database name has seconds plus 8 hex; cleanup is the `target` fixture's cascade. Two concurrent shells do not share rows. No sleeps, no real provider calls, no wall clock (the `created_at` check compares with the same transaction's `now()`).
- Mutation spot checks in the Build log are credible. Each names tests that I traced to the mutated line (`id` in the grant is caught by the catalog check, the server-made test and the patched-SQL atomic test, and by the T4r self-check; order swap is 42501 from the insert policy). The "drop the record calls" row names the unit order test as well as the integration ones. Not shown but worth knowing: no mutation of the insert or select policy bodies is in the log; I traced them: `with check (true)` fails criterion 8 and the matrix, `using (true)` fails the matrix select case.
- `make integration` runs `mypy tests/integration` and `pytest tests/integration`, so the new file is collected. `make test` collects `apps/api/tests/test_audit.py`. `make verify` log shows both. CI uses `fetch-depth: 0`, so the `origin/main` clause resolves there.

Verdict: changes needed. One major (Q1: three branch-time assertions that break the first task after T010 that adds a migration or edits `throwaway_db.py`), six minor (Q2 to Q7), one note (Q8). No blocker: every acceptance criterion has a test that fails on the mutation the brief names, at the right layer, and the `REQUIRE_AUDIT_SCHEMA` and `CI` gates fail loudly and never turn a skip into a pass.

---

## Verification — written by `verifier`

Verified on branch `task/T010-audit-module`, head `1c7f56f`, 2026-11-29. Node v24.22.3, `/usr/bin/make`, `CI` unset
(`env -u CI`), shared stack up (`make up` ended `STACK: up`). Nothing was applied to the shared database; every
table-dependent check ran on the throwaway fixture. Output below is copied from the runs, trimmed only by whole lines
or by the `grep` shown.

### The gate

```
$ env -u CI /usr/bin/make verify        (full log: 284 lines; stage lines via grep -nE '^(==|RESULT|SKIP|SKIPPED)|passed|failed|Contracts:|in sync|SKIP ')
2:== doctor ==
14:== lint ==
16:All checks passed!
24:== typecheck ==
38:== imports ==
66:Contracts: 17 kept, 0 broken.
68:== test ==
119:================== 806 passed, 1 warning in 60.23s (0:01:00) ===================
132:packages/api-contracts test:       Tests  5 passed (5)
139:packages/ui test:       Tests  12 passed (12)
150:apps/web test:       Tests  699 passed (699)
159:== secrets-guard ==
167:== secrets ==
173:== integration ==
213:============ 575 passed, 29 skipped, 1 warning in 94.86s (0:01:34) =============
215:== tenant-isolation ==
238:SKIPPED [6] tests/tenant-isolation/test_isolation_matrix.py:96: public.audit_events is not on the real (declared absent in the registry)
239:================== 127 passed, 6 skipped, 1 warning in 23.38s ==================
241:== contract-check ==
243:contract-check: in sync (openapi.json, src/schema.ts)
245:== LLM replay ==
246:SKIP LLM replay - not implemented yet, delivered by T104
248:== build ==
284:RESULT: pass
```

Skips, every one accounted for (`env -u CI pytest tests/integration -rs -q`, `575 passed, 29 skipped`):
- 26 `real` cases of `tests/integration/test_audit_events.py` (12 single-line entries plus `SKIPPED [14] ...:532`, the
  14 `test_audit_events_value_checks[real-*]` cases): "the T010 migration is not applied to this database (a skip is not a pass)".
- 2 `real` cases of `test_businesses.py` (`SKIPPED [2] tests/support/migration_window.py:97`, same text): the two gated create tests.
- 1 `tests/integration/test_identity.py:125`: "JWT_SECRET is not in the environment or .env ..." (pre-existing, T007).
- tenant-isolation, 6: the declared `real` absences of `public.audit_events`.
- Gate-level `SKIP`: only `SKIP LLM replay - not implemented yet, delivered by T104`.

### Per criterion

**AC1 New, narrow, one migration: PASS** (the "last" and "git diff" parts were moved by the fix pass, see below).
```
$ env -u CI uv run --locked --all-packages pytest tests/integration/test_audit_events.py -v   (grep PASSED)
tests/integration/test_audit_events.py::test_the_t010_migration_is_new_and_narrow PASSED
$ git diff origin/main -- tests/support/throwaway_db.py | wc -c
0
$ ls supabase/migrations | tail -3
20261128190330_businesses.sql
20261129145405_drop_rls_probe_and_business_id_grant.sql
20261129165422_audit_events.sql
```
The test was renamed from the brief's `..._new_last_and_narrow` (fix pass Q1: it compares with the file before it, no longer asserts "last",
so it stays true after later migrations). The `git diff origin/main` clause is the gate-time check above: empty (0 bytes), so it holds.
The Build log pastes the `migration new` command and its output (read; it is there).

**AC2 Shape, both targets: PASS on throwaway; `real` not verifiable locally** (skips with the `AUDIT_ABSENT` text; CI and the window run prove it).
`test_audit_events_shape[throwaway] PASSED`, `[real] SKIPPED`; `test_every_enum_value_passes_the_checks_the_database_holds[throwaway] PASSED`.

**AC3 RLS and two policies: PASS on throwaway; `real` not verifiable locally.** `test_audit_events_row_security_and_two_policies[throwaway] PASSED`, `[real] SKIPPED`.

**AC4 Grants exact: PASS on throwaway; `real` not verifiable locally.** `test_audit_events_grants_are_exact[throwaway] PASSED`, `[real] SKIPPED`.

**AC5 Append-only: PASS on throwaway; `real` not verifiable locally.** `test_audit_events_are_append_only[throwaway] PASSED`, `[real] SKIPPED`.
(Fix pass R1: each UPDATE, DELETE and TRUNCATE leg now always rolls back, so on `real` an unscoped truncate cannot commit.)

**AC6 Server-made columns: PASS on throwaway; `real` not verifiable locally.** `test_audit_events_server_made_columns[throwaway] PASSED`, `[real] SKIPPED`.

**AC7 Cross-tenant through the registry: PASS** (throwaway), and the failing run with the flag is shown.
```
$ env -u CI uv run --locked --all-packages pytest tests/tenant-isolation -v -k "audit_events"   (grep 'audit_events|passed|failed')
...test_a_table_that_grants_update_or_delete_needs_its_granted_case[throwaway-public.audit_events] PASSED
...test_the_catalog_read_behind_the_guard_sees_real_grants[throwaway-public.audit_events] PASSED
...test_b_cannot_select_a_s_rows[throwaway-public.audit_events] PASSED
...test_b_cannot_insert_into_a_s_business[throwaway-public.audit_events] PASSED
...test_update_and_delete_are_refused_while_not_granted[throwaway-public.audit_events] PASSED
...test_without_a_context_every_operation_is_refused[throwaway-public.audit_events] PASSED
(the six [real-public.audit_events] twins: SKIPPED)
=========== 6 passed, 6 skipped, 121 deselected, 1 warning in 6.03s ============
$ env -u CI REQUIRE_AUDIT_SCHEMA=1 uv run --locked --all-packages pytest tests/tenant-isolation -q -rf   (grep '^FAILED|passed|failed')
FAILED ...test_isolation_matrix.py::test_a_table_that_grants_update_or_delete_needs_its_granted_case[real-public.audit_events]
FAILED ...test_isolation_matrix.py::test_the_catalog_read_behind_the_guard_sees_real_grants[real-public.audit_events]
FAILED ...test_isolation_matrix.py::test_b_cannot_select_a_s_rows[real-public.audit_events]
FAILED ...test_isolation_matrix.py::test_b_cannot_insert_into_a_s_business[real-public.audit_events]
FAILED ...test_isolation_matrix.py::test_update_and_delete_are_refused_while_not_granted[real-public.audit_events]
FAILED ...test_isolation_matrix.py::test_without_a_context_every_operation_is_refused[real-public.audit_events]
FAILED ...test_schema_self_check.py::test_the_schema_self_check_finds_nothing[real]
FAILED ...test_schema_self_check.py::test_every_tenant_table_has_an_isolation_case[real]
8 failed, 125 passed, 1 warning in 25.44s
$ (same run, grep '^E ' | sort | uniq -c)
      6 E       Failed: public.audit_events is registered but absent from real
      2 E         Left contains one more item: 'public.audit_events: stale registry entry, no such tenant table [T7]'
```
The laptop run (flag unset) is the gate's `127 passed, 6 skipped` above.

**AC8 Not a member, or no claims: PASS on throwaway; `real` not verifiable locally.** `test_audit_events_need_membership[throwaway] PASSED`, `[real] SKIPPED`.

**AC9 Value checks: PASS on throwaway; `real` not verifiable locally.** 14 `test_audit_events_value_checks[throwaway-*] PASSED` (payload array, string, null, over 2048 bytes;
action upper case, no dot, empty, trailing newline, 65 characters; target upper case, with a space, empty, trailing newline, 65 characters), the 14 `[real-*]` SKIPPED.
`test_audit_events_value_checks_accept_the_edges[throwaway] PASSED` (2,048-byte payload accepted).

**AC10 `record` checks before any SQL: PASS.**
```
$ env -u CI uv run --locked --all-packages pytest apps/api/tests/test_audit.py apps/api/tests/test_businesses.py apps/api/tests/test_import_boundaries.py -q
191 passed, 1 warning in 8.40s
```
Also a probe of my own (see "Unlisted things").

**AC11 Enums fit the database: PASS.** Unit enum test is in the 191 above; the integration half is
`test_every_enum_value_passes_the_checks_the_database_holds[throwaway] PASSED`.

**AC12 Two events, one transaction: PASS on throwaway; `real` not verifiable locally.** `test_create_business_writes_two_audit_events[throwaway] PASSED`, `[real] SKIPPED`.
Contract unchanged:
```
$ /usr/bin/make contract-check
contract-check: in sync (openapi.json, src/schema.ts)
$ git status --short packages      (no output)
```

**AC13 Failed audit write rolls the business back: PASS on throwaway; `real` not verifiable locally. One departure from the brief, judged below.**
`test_create_business_is_atomic_when_the_audit_write_fails[throwaway] PASSED` (500 `internal_error`, log shows `[SQL: insert into public.audit_events` and
"permission denied for table audit_events", 0 businesses with the name, footprint (business, member, audit rows) equals the before-count);
`test_create_business_rolls_back_the_first_event_when_the_second_fails[throwaway] PASSED`; the `[real]` twins SKIPPED.
`test_create_is_atomic_when_the_membership_insert_fails[throwaway] PASSED` and `[real] PASSED` (still runs before the window).
Departure (Build log, fix pass Q2): the last bullet ("the existing membership-atomic test also asserts 0 audit rows") was removed, because that test fails at
the membership insert, before either audit write, so the assertion could not fail. I read the replacement. `create_and_expect_a_rollback` (audit_events test
file, line 720) asserts 500, `internal_error`, the failing statement and its error text in the log, 0 businesses by name, and `footprint(audit, user) == before`
for business, membership and audit rows. The Q3 test wraps `record` so the SQL is swapped for the refused one only on `business_member.added`, and
asserts `written == [AuditAction.BUSINESS_CREATED]` (the first event's insert did run), then the same rollback check. So a half-kept history (the first event
committed, or a savepoint per `record`) would fail it. That covers the intent of criterion 13's last bullet, and more. I did not run a mutation on it
(no code changes allowed); the builder's mutation table covers the sibling test. Verdict: intent covered; the departure is recorded in the Build log.

**AC14 Statement order (unit): PASS.** In the 191 above (`apps/api/tests/test_businesses.py`).

**AC15 Import edge: PASS.**
```
$ env -u CI uv run --locked --all-packages pytest apps/api/tests/test_import_boundaries.py -v   (grep audit|identity)
...test_config_matches_the_overview_table PASSED
...test_identity_importing_brain_breaks_only_its_contract[import] PASSED   (and [from-import], [relative], [in a function], [TYPE_CHECKING])
...test_each_module_contract_is_checked[audit] PASSED
...test_legal_imports_keep_every_contract[identity imports audit.service] PASSED
...test_real_tree_keeps_every_contract PASSED
============================== 56 passed in 8.73s ==============================
gate: Contracts: 17 kept, 0 broken.
```
Note: the brief asked for a planted `audit -> identity` case. The fix pass (R4) removed the explicit one as redundant;
`test_each_module_contract_is_checked[audit]` covers it. I did not mutate to prove it.

**AC16 The self-check knows the table: PASS.**
```
$ env -u CI uv run --locked --all-packages pytest tests/tenant-isolation/test_schema_self_check.py -v
...test_the_schema_self_check_finds_nothing[throwaway] PASSED
...test_each_planted_violation_is_found[audit: INSERT on id] PASSED
...test_each_planted_violation_is_found[audit: INSERT on actor_user_id] PASSED
...test_each_planted_violation_is_found[audit: table-level INSERT] PASSED
...test_each_planted_violation_is_found[audit: UPDATE on a column] PASSED
...test_each_planted_violation_is_found[audit: INSERT set drifts] PASSED
...test_each_planted_violation_is_found[audit: INSERT with grant option] PASSED
...test_each_planted_violation_is_found[root: INSERT on id] PASSED   (and the other root plants)
...test_the_plants_left_nothing_behind PASSED
======================== 89 passed, 1 warning in 9.25s ========================
```
The four named plants are there, plus two more from the fix pass (Q8). `test_the_schema_self_check_finds_nothing[real]` also passed here (no flag).

**AC17 The gate: PASS.**
```
$ env -u CI uv run --locked --all-packages pytest tests/integration/test_audit_events.py tests/integration/test_businesses.py -v
test_a_missing_audit_table_fails_where_it_is_required_and_only_there[env0..env8] PASSED (9 cases: 1, true, yes, 0, false, empty, CI=true, CI=false, none)
98 passed, 28 skipped, 1 warning in 27.94s
```
The 28 skips are 26 audit `real` + 2 `test_businesses.py` `real` create cases, all "the T010 migration is not applied to this database (a skip is not a pass)",
and no other new skip. (The 29th skip in the full integration stage is `test_identity.py:125`.)
```
$ env -u CI REQUIRE_AUDIT_SCHEMA=1 uv run ... pytest tests/integration/test_audit_events.py tests/integration/test_businesses.py -q -rfE
2 failed, 98 passed, 1 warning, 26 errors in 36.41s
(grep '^E +Failed' | sort | uniq -c)
     28 E           Failed: the T010 migration is not applied to this database (a skip is not a pass) (CI or REQUIRE_AUDIT_SCHEMA is set)
```
The 2 failures are `test_businesses.py::test_create_returns_the_view_and_writes_one_business_and_one_owner_row[real]` and `test_create_bad_input_is_422_and_writes_nothing[real]`;
the 26 errors are the audit file's `audit` fixture at setup. All 28 carry the gate text. `CI=true pytest tests/integration/test_audit_events.py -q` gave `37 passed, 1 warning, 26 errors` (fails, does not skip).

**AC18 Shared database untouched: PASS** (read-only, run again at the end of verification).
```
$ docker exec supabase_db_ai_recepcionist psql -U postgres -d postgres -Atc "select to_regclass('public.audit_events') is null" -c "select max(version) from supabase_migrations.schema_migrations"
t
20261129145405
```
(`to_regclass('public.audit_events')` is null; max version is `20261129145405`.) No DDL or grants were run on it.

**AC19 The gate run: local half PASS; CI half and window run PENDING.**
Local half: `make verify` `RESULT: pass` above, `CI` unset, Node 24; only gate-level SKIP is LLM replay; integration skips are the gated `real` cases plus the pre-existing JWT one;
tenant-isolation passes with only the six declared `real` absences. Pending: the pull request's CI run (`gh pr checks`, run URL, zero `AUDIT_ABSENT` skips in the CI log) and the
orchestrator's window run with `REQUIRE_BUSINESS_SCHEMA=1 REQUIRE_QUEUE_SCHEMA=1 REQUIRE_RLS_PROBE_DROPPED=1 REQUIRE_AUDIT_SCHEMA=1`. Not verifiable until the PR exists and the migration is applied.

**AC20 Docs match: PASS.** `docs/process/testing.md` lines 87-107 (rule T4r as a literal two-table map, twelve plants of which six on `audit_events`, the audit entry with `absent_on`),
262-274 (the `REQUIRE_AUDIT_SCHEMA` flag and gate); overview §3 identity row: `| identity | ... | `businesses`, `business_members` | audit |` (diff shows `(none)` -> `audit`);
the migration header records decisions 1 to 8 (read, `supabase/migrations/20261129165422_audit_events.sql`); a grep of `testing.md` and `overview.md` for an audit route or screen finds none.
Nit (no effect): in the migration header a blank line sits between the end of decision 6 and the line "-- 7."

### Scope check

`git diff origin/main...HEAD --stat` (three-dot, against the merge base `5a04099`; `origin/main` has since moved on with T053, so a two-dot diff would show T053's files as deleted): 15 files.
All are in the brief's "Files likely touched" plus the task file: the migration, `modules/audit/service.py`, `identity/businesses.py`, `apps/api/tests/test_audit.py`,
`test_businesses.py`, `test_import_boundaries.py`, `tests/integration/test_audit_events.py`, `tests/integration/test_businesses.py`, `tests/support/migration_window.py`,
`tests/tenant-isolation/conftest.py`, `tests/tenant-isolation/test_schema_self_check.py`, root `pyproject.toml`, `overview.md`, `testing.md`, and `tasks/T010-audit-module.md`.
`tests/support/throwaway_db.py`, `Makefile`, `scripts/`, `.github/`, `uv.lock`, `packages/` and `apps/web` have no diff. Branch is not merged with `main`; it is behind it by T053 (merge happens at the PR).

### Unlisted things a real user (or a later module) would do

1. `record` with odd payloads, against a fake session (script in the scratchpad, no database):
```
value with trailing newline -> AuditPayloadError payload value of key k must match [A-Za-z0-9_./:+-]{1,64} statements 0
NaN float -> AuditPayloadError payload value of key k must be str, int, bool or None statements 0
bool value -> accepted, statements 1
key with trailing newline -> AuditPayloadError payload key #1 must match [a-z][a-z0-9_]{0,39} statements 0
plain str action -> AuditPayloadError action must be an AuditAction statements 0
None payload -> accepted, statements 1
value Hebrew -> AuditPayloadError payload value of key k must match [A-Za-z0-9_./:+-]{1,64} statements 0
secret-like token -> accepted, statements 1
```
All refusals run before any SQL and none echoes the value. The last line is the known limit already stated in the module docstring and migration header (S1: a format guard, a short token that
looks like a code passes). It is not a defect against the brief, but a later module that records a token-shaped value will pass `record`.
2. Run the gate three ways on one laptop: unset, `REQUIRE_AUDIT_SCHEMA=1`, `CI=true`. Unset skips with the text, the other two fail with the same text and fail the matrix with "registered but absent from real". No silent pass in either mode.
Both behave as designed. I found no failure.

### Definition of done (`docs/process/definition_of_done.md`)

- [x] Every criterion shown working with evidence: on throwaway, yes. `real` halves of AC2-6, 8, 9, 12, 13 and the CI half of AC19 are not verifiable before the window (listed above).
- [x] `make verify` passes on the branch, output pasted.
- [x] New behaviour has tests (unit, integration, tenant-isolation, plants).
- [x] Review panel ran its one round; the fix pass table covers Q1-Q8, R1-R5, S1; S2-S4 deliberately went to the Outcome draft (the orchestrator decides). The Review section's Status column is the orchestrator's to fill: not checked by me.
- [x] Nothing outside the brief's scope changed (scope check). Deviations in the Build log (Q2 for AC13 judged above; AC1 test rename; R4).
- [x] No secrets or customer data added (pre-commit gitleaks and `make secrets` clean in the gate).
- [x] Docs made untrue are updated (AC20).
- [ ] PR merged with green CI, row moved to `done`, Outcome section: not met, pending (PR not opened by this run).
- `schema`: [x] migration is in `supabase/migrations`; applies on a fresh database (throwaway shows it) and **[ ] on the current one: not verifiable until the orchestrator's window**. [x] Table has `business_id`, RLS, policies and an isolation test. [x] No Brain schema change.

### Summary

Criteria: 20. Pass on the evidence available locally: 1, 7, 10, 11, 14, 15, 16, 17, 18, 20, and the throwaway half of 2, 3, 4, 5, 6, 8, 9, 12, 13. Fail: none.
Not verifiable locally (reason: the migration is not on the shared database by design): the `real` half of 2, 3, 4, 5, 6, 8, 9, 12, 13; the CI half of 19 and the window run (pending the PR's CI run and the orchestrator's window).
`make verify`: `RESULT: pass`.

Definition-of-done lines not met: the merge, CI and Outcome line (pending); "applies on the current database" (pending the window).

---

## Outcome — written by the orchestrator

Draft by the T010 task session (Lane B). The Lane B orchestrator owns `tasks/BOARD.md`, `HANDOFF.md`
and the merge window; nothing below has been applied to either file.

- Merged as: 82f19c6 (squash), 2026-11-29, https://github.com/giladmeidan/ai_recepcionist/pull/58.
- Window, run by the Lane B orchestrator from the T010 worktree (Node 24, `CI` unset), with T036
  holding its shared-stack runs (Lane A had no task session): merged `origin/main` (T063) in as
  df8dc13; `make up`; `migration up` printed `Applying migration 20261129165422_audit_events.sql...`,
  a second printed `Local database is up to date.`; the zero-skip run with the four `REQUIRE_*` flags
  gave integration `624 passed, 1 skipped` (the JWT_SECRET test, T041) and tenant-isolation
  `133 passed`. Plain `make verify` then failed at tenant-isolation (see "Found in the window");
  after 2d96155 the orchestrator's `env -u CI make verify` ended `RESULT: pass` with only `SKIP LLM
  replay` (integration `624 passed, 1 skipped`, tenant-isolation `127 passed`). CI `verify` green on
  2d96155: https://github.com/giladmeidan/ai_recepcionist/actions/runs/46292581666.
- Bookkeeping: row `done`; follow-ups as notes on T047, T106 and T101; the Data API and retention
  items in HANDOFF's pre-deployment list; the proposed rule and the `absent_on` lesson in
  `.claude/rules/database.md`.
- Size: about 1,575 changed lines against the brief's 700 (about 265 production: migration, `service.py`,
  `create_business`; the rest tests and docs). Kept as one PR, as the owner approved.
- **Merge-window notes:**
  - The zero-skip window run adds `REQUIRE_AUDIT_SCHEMA=1` to `REQUIRE_BUSINESS_SCHEMA=1
    REQUIRE_QUEUE_SCHEMA=1 REQUIRE_RLS_PROBE_DROPPED=1`, `CI` unset, `JWT_SECRET` exported (never printed).
  - The migration to apply is `supabase/migrations/20261129165422_audit_events.sql` (no role, no pin).
  - After it is applied, any checkout without `main` goes red at tenant-isolation (rule T7: a tenant table
    with no `REGISTRY` entry), so every running session must `git merge origin/main` before its next
    `make verify`.
  - Before it is applied, `POST /v1/businesses` from this branch against the shared stack answers 500
    (table absent). Nobody should run the sign-up-to-create web flow from this branch before the window.
  - **Found in the window and fixed on the branch.** The orchestrator applied the migration. On df8dc13, the
    zero-skip run with all four flags passed, but plain `env -u CI make verify` failed at tenant-isolation:
    `test_the_schema_self_check_finds_nothing[real]` listed `public.audit_events` as an extra table. An
    `absent_on` target means "must be absent", not "may be absent", so the `{"real"}` tolerance turned red
    once the table existed. Before the window, the review and the gate tests only proved that the tolerance
    goes away under `CI` or the flag.
    - Fix (task session, after df8dc13): the `REGISTRY` entry has no `absent_on`, and `AUDIT_ABSENT_ON` and
      its import are gone.
    - The Q6 test (`test_the_audit_entry_is_absent_on_real_only_where_the_table_may_be_missing`) is
      removed, since there is no tolerance left to pin.
    - `testing.md` now says what `absent_on` means.
    - The integration gate (`REQUIRE_AUDIT_SCHEMA`, `require_audit_events`) is kept: it passes silently once
      the table exists, and removing it would touch more files.
    - Lesson for the next window task: a tolerance in the tenant-isolation registry must be removed in the
      same change that applies the migration. Better still, prove it against the target the window produces.
- **Proposed follow-ups** (notes on existing rows; no new row needed):
  - **T047** (next migration task): optionally delete T010's integration gate (`REQUIRE_AUDIT_SCHEMA`,
    `require_audit_events` and their uses) once no checkout predates the window. If T047's job principal
    writes audit events, it relaxes `actor_user_id default auth.uid()` in its own migration.
  - **T106** (first customer-facing audit writes), from Security S1 and S2: the payload rule is a format
    guard only (ASCII codes, no spaces, no Hebrew); phone numbers, transliterated names and many token
    formats pass. Each new `record` caller passes enum values, ids, counts and flags only, and its
    `security-reviewer` checks what goes in. At the database, any member (a `viewer` included) can insert
    any well-formed event; `record` is the only writer today because PostgREST is off.
  - **Before the Data API is enabled anywhere, or audit text reaches a screen or a model prompt** (S2):
    add a role clause to the `audit_events` insert policy or move writes into a definer function. A note
    on the hosted-parity row when it exists.
  - **M4 retention and deletion** (S3, with owner Q2): append-only holds only because `authenticated` has
    no DELETE on `businesses`; the cascade runs as the owner, so granting DELETE on `businesses` lets an
    owner erase the business's whole history. Decide it together with Q2 (cascade or keep).
  - **T101** (widens the self-check; optional, S4): an `APPEND_ONLY = {"public.audit_events"}` self-check
    rule (no UPDATE, DELETE or TRUNCATE grant for any non-owner, no UPDATE, DELETE or ALL policy) with one
    plant. Today the integration grant pin and the matrix guard catch it.
- **Proposed rule text** for `.claude/rules/database.md` (orchestrator's call; not edited here):
  "`audit_events` is written only through `aibos_api.modules.audit.record`; no module writes it with its
  own SQL. A payload holds codes, ids, counts and flags only; `record`'s format check does not keep out
  phone numbers, names or tokens, so the caller's reviewer checks what goes in."
- **Proposed HANDOFF lines:** "T010 audit module merged (#N): append-only `public.audit_events` (RLS,
  SELECT for members, a five-column INSERT grant; id, actor and time server-made; no UPDATE, DELETE or
  TRUNCATE grant). `aibos_api.modules.audit.record(session, ...)` is the one writer; `create_business`
  writes `business.created` and `business_member.added` in the same transaction. Identity may import
  audit (overview §3). Self-check rule T4r is a literal map of tables allowed column grants
  (`businesses`, `audit_events`). The shared DB carries `20261129165422_audit_events`."
- Docs, rules or skills changed because of what we learned: `docs/process/testing.md` (T4r map, twelve
  plants, `REQUIRE_AUDIT_SCHEMA`), the overview §3 identity row, the migration header.
