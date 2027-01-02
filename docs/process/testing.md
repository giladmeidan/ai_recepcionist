# Testing and verification

The rule behind everything here: **an agent's claim is not evidence; command output is.**
Everything needed to verify a task must run on a laptop with no paid service.

## One command

`make verify` is the gate for every task. CI runs all of it on every pull request, and that run is the
evidence. Locally, a builder runs the targets for what changed and nobody runs the whole of
`make verify` for a task, on either track: CI runs it on the draft pull request while the review
runs (owner, 2026-12-05; see "Running tests as an agent"). One after the other the stages take about
18 minutes on a laptop (T203, 2026-12-05); CI runs them side by side in about 10 (T096, below).
`make verify` runs, in order, and stops at the first failure:

0. Doctor — uv (exactly the version pinned by `required-version` in the root `pyproject.toml`, the one CI installs), Python 3.12, Node 24, pnpm 12 and gitleaks are installed at the right versions
1. Format and lint — ruff (Python), eslint and prettier (web)
2. Type checks — mypy (Python), `tsc --noEmit` (web)
3. Import boundaries — import-linter contracts from the §3 may-import table (`make imports`)
4. Unit tests — pytest, vitest
5. Secret scan — first `make secrets-guard`, which proves in throw-away fixture repositories (with a fake gitleaks) that `make secrets` still refuses a shallow clone, a directory that is not a repository, and a git that cannot answer (older than 2.15, or failing); then `make secrets`, gitleaks over the committed history (fails on a shallow clone; staged changes are scanned by the pre-commit hook)
6. Integration tests against the local Supabase Postgres
7. Tenant-isolation suite (`make tenant-isolation`)
8. Contract check — the exported OpenAPI and the generated TypeScript types are up to date
9. LLM replay tests — recorded model responses, no network
10. Production build — `next build` of the web app (`make build`)

It prints a header per stage and ends with `RESULT: pass`, or `RESULT: fail at <stage>`.

Other targets: `make e2e` (Playwright, [End-to-end (T013)](#end-to-end-t013)), `make eval` (real model, costs money, capped),
`make demo` (the demo salon and the playground address; guide in `docs/runbooks`), `make up` / `make down` / `make status`
(local stack).

CI (`.github/workflows/ci.yml`, task T005, split in legs by T096) runs the stages of `make verify` and, since T013,
`make e2e` as ten parallel legs (T238 split the long ones) of one `gate` matrix, on every pull request to `main` and on demand
(`workflow_dispatch`); it adds no checks of its own. Each leg runs `make setup`, then `make up` when it needs the
stack, then `make <its targets>`. Before `make up` a stack leg loads the Supabase images from GitHub's Actions cache
(T241; `scripts/ci-images.sh load` prints `restored N images from cache` or `cache miss, pulling` and never fails the
leg); only `.github/workflows/ci-images.yml`, on `main`, writes that cache (`docs/references/github-actions.md`):

| Leg | Targets |
|---|---|
| `checks` (no stack) | doctor, lint, typecheck, imports, test, secrets-guard, secrets, contract-check, llm-replay, build |
| `integration-worker` | `make integration INTEGRATION_GROUP=worker` (`test_worker_process`, `test_job_queue`, `test_job_role`) |
| `integration-timeouts` | `make integration INTEGRATION_GROUP=timeouts` (`test_user_transaction_deadline`, `test_user_server_bounds`, `test_audit_events`) |
| `integration-setup` | `make integration INTEGRATION_GROUP=setup` (`test_onboarding*`, `test_interview*`, `test_setup_*`) |
| `integration-sources` | `make integration INTEGRATION_GROUP=sources` (`test_suggestions*`, `test_conflict*`, `test_preferences*`, `test_owner_changes*`, `test_conversation_evals*`, `test_extraction*`, `test_document*`, `test_website*`, `test_sources*`) |
| `integration-receptionist` | `make integration INTEGRATION_GROUP=receptionist` (`test_receptionist*`, `test_whatsapp*`, `test_booking*`, `test_google*`, `test_simulation*`, `test_worker_google*`) |
| `integration-rest` | `make integration INTEGRATION_GROUP=rest` (the whole directory minus the files above, so a new test file always runs) |
| `isolation-matrix` | `make tenant-isolation TENANT_ISOLATION_GROUP=matrix` (`test_isolation_matrix.py`) |
| `isolation-rest` | `make tenant-isolation TENANT_ISOLATION_GROUP=rest` (the directory minus the matrix file) |
| `e2e` (stack and browser) | `make e2e` |

The required check is the job named `verify`: it needs the matrix, runs `always()`, and passes only when the
matrix result is `success` (a skipped required check counts as passed on GitHub, so a failed, cancelled or skipped
leg must turn it red). `apps/api/tests/test_ci_workflow.py` fails when a stage of `scripts/verify.sh` is in no leg, when
the integration legs are not the groups of the Makefile, when the groups of either target do not collect exactly the tests
`make integration` or `make tenant-isolation` collects, none twice, or when `verify` would accept a result other than `success`. `INTEGRATION_GROUP` and `TENANT_ISOLATION_GROUP` count
only on the command line of their target; the environment and `make verify INTEGRATION_GROUP=...` never shorten the gate.
A new integration file whose name starts like a family (the globs in the `Makefile`) joins that group; any other new file runs in `rest`. A new slow family gets a group in the `Makefile` and a row above in the same change.

What exists now (tasks T001, T012, T014, T005, T016, T009, T023, T104): stages 0 to 10 run for real, plus `make lint`, `make format`,
`make typecheck`, `make imports`, `make test`, `make secrets-guard`, `make secrets`, `make doctor` and `make setup` (installs
dependencies and the pre-commit hook). Every stage is a make target, so each runs alone. Stage 5 prints two headers,
`== secrets-guard ==` and then `== secrets ==`. Stage 6 (integration, task T014) runs `make integration`:
the tests in `tests/integration` against the local Postgres. Stage 7 (tenant isolation, task T009) runs `make tenant-isolation`:
`mypy tests/tenant-isolation` and then pytest on that directory, which fails and never skips when Postgres is unreachable. Stage 9 (LLM replay, task T104) runs `make llm-replay`:
the cassettes in `apps/api/tests/llm/cassettes` are replayed through the real Claude adapter with `ANTHROPIC_API_KEY`, `ANTHROPIC_BASE_URL` and `LLM_RECORD` removed from
the environment and outside connections blocked; it needs no key and makes no call, and fails if a cassette is missing or holds a key. Re-recording is opt-in, one session, Haiku only,
under `LLM_RUN_BUDGET_USD`: `LLM_RECORD=1 uv run pytest apps/api/tests/llm/test_llm_replay.py -k test_record_cassettes -s`, then review the diff and commit it on its own. Since T105 the port also has `stream()`: its failures (error events under status 200, a lost connection, an error in the callback, a cancel) are tested with hand-built event streams (`apps/api/tests/llm/test_llm_stream.py`) and the recorded stream is replayed through it. The receptionist's own two conversations (a price and a cache read; a message with a tool loop) are replayed in `make integration` (`tests/integration/test_receptionist_cassettes.py`) because the tool loop needs the stack; they are recorded by `make record-receptionist`. The setup interview's are `make record-interview` (T203) and the document reading's `make record-documents` (T206: two uploaded documents read by the real job on a throwaway database, three calls, replayed in `make integration` by `tests/integration/test_document_cassettes.py`; the document evals are `make eval EVAL_ARGS="--set documents"`, the website evals (T207, invented HTML sites read through a fake fetcher, no network) `make eval EVAL_ARGS="--set websites"`). The setup agent's preferences suggestion (T211) is `make record-preferences` (four Haiku calls, no database, replayed by `tests/integration/test_preferences_cassettes.py`, which skips by name until it is recorded) and `make eval EVAL_ARGS="--set preferences"`. `make e2e` is built since T013 (below). `make eval` (T108) and `make demo` (T108) are built too. `make eval EVAL_ARGS="--set all"` (T212) plays every set (interview, documents, websites, conflicts, preferences, then the receptionist) on ONE budget and prints one summary against each set's marks; `--case` and `--write-baseline` are refused with it (a baseline is written by the set's own run). `make demo-brain` (T212) makes the empty account for the Phase 2 demo (`docs/runbooks/demo-phase-2.md`); `FRESH=1` starts over.

The local stack (task T002): `make up` starts Supabase local in Docker (idempotent), fills the four
Supabase lines of `.env`, and prints one `ok` / `FAIL` line per service ending in `STACK: up`;
`make status` prints the same report without starting anything and exits non-zero unless the stack
is up; `make down` stops it and keeps the data. `make verify` needs the stack since T014:
the integration stage fails with "run make up" when Postgres is unreachable, and never skips.
A fresh clone or worktree runs `make up` first; CI must do the same.

## Test layers

| Layer | What it proves | Tooling | Where |
|---|---|---|---|
| Unit | Business rules, state transitions, the availability engine, validators | pytest, vitest | next to the code |
| Integration | Services against real Postgres with RLS on | pytest + local Supabase | `tests/integration` |
| Tenant isolation | User B cannot read or change business A's rows, for every tenant table | pytest | `tests/tenant-isolation` |
| Contract | API matches its OpenAPI; web types match the API | OpenAPI export + generated types | `packages/api-contracts` |
| LLM replay | Prompt-building, parsing and tool handling work against recorded responses | recorded fixtures | next to the code |
| End-to-end | Owner journeys work in a real browser, in Hebrew RTL | Playwright | `tests/e2e` |
| Evals | Model behaviour: grounded answers, abstention, tool choice, injection resistance | eval runner + datasets | `packages/eval-datasets` |
| Demo script | The phase's exit criteria, end to end, as the owner will see them | `make demo` | `docs/runbooks` |

### Tenant-isolation harness (T009)

`tests/tenant-isolation` runs on two targets, like the T008 tests: `throwaway` (a fresh database with every
migration applied) and `real` (the shared database). It has three parts.

- **The schema self-check** reads the catalog as `postgres` and fails closed. A schema is ours, Supabase's
  (a pinned list in the test; a CLI upgrade that adds one fails the stage until someone classifies it on
  purpose) or a finding. In a Supabase-managed schema, any relation or function owned by `postgres` or an
  API-reachable role is a finding unless it is on a pinned list (today the CLI's `schema_migrations` table), and
  so is any `business_id` column: a view there would run as `postgres` and read every business. Every relation
  in our schemas is exactly one of: *tenant* (it has a `business_id` column, or it is the root
  `public.businesses`), *queue* (the four `procrastinate` tables, guarded by the queue allowlist of T019,
  imported from `tests/integration/test_queue_schema.py`), a sequence (no grant beyond the owner), or a finding.
  There is no test-only class: T006's `rls_probe` schema was dropped by T052, so a schema of that name is an
  unknown schema.
  Views, materialized views, partitioned and foreign tables are always a finding until the harness is taught how
  to check them. Every tenant table must have RLS and `FORCE`, owner exactly `postgres` (no API-reachable role a
  member of it), `business_id uuid not null` with a foreign key to `businesses(id)` and an index that starts
  with it, grants only for `postgres` and `authenticated` (only SELECT, INSERT, UPDATE, DELETE; no column
  grants; nothing `WITH GRANT OPTION`; the one exception is rule T4r below), policies only `to authenticated` that are not `true`, use
  `(select auth.uid())`, mention no email or phone, and are exactly the membership shape (T5, positive, T101: the few
  policies of `businesses`, `business_members` and `audit_events` that differ are pinned literally in `PINNED_POLICIES`,
  together with their command, and those three tables hold exactly the user policies of `PINNED_POLICY_SETS`: a select
  policy re-created `for all`, or one more insert policy, is a finding; `using (1 = 1)`, `business_id is not null`
  and `<membership> or true` are findings), and no triggers or rewrite rules. **T3b:** every unique index of a tenant
  table, a primary key included, starts with `business_id`, so an id held in another business can never answer "taken";
  the only exception is derived, an index on exactly one server-made column of a `COLUMN_GRANT_TABLES` table.
  **T4a and T5a (T101):** `APPEND_ONLY` lists `audit_events`, `llm_calls` and `snapshots`; a grant of UPDATE or DELETE to
  `authenticated` on one, a column-level UPDATE, and any UPDATE, DELETE or ALL policy on one, is a finding (the facts
  read the policy's command, `polcmd`; T5a also runs for a policy `to` the job role). The `SECURITY DEFINER`
  functions are exactly two. The ACLs of the `public` and `private` schemas allow no CREATE but the
  owner's. No publication may publish a table of ours, and the role memberships among the API roles are
  pinned. Each rule has a mutation case that plants one violation in a rolled-back transaction and shows it is
  found. A persistent role setting for `aibos_api` or `aibos_queue` is a finding.
  **Rule T4r, the column grants (T052, widened by T010).** Two relations may have column grants, a short
  literal map in the self-check (`COLUMN_GRANT_TABLES`, with the insert set of each in `ROOT_INSERT_COLUMNS` and
  `AUDIT_INSERT_COLUMNS`): `public.businesses` and `public.audit_events`. On each, `authenticated` holds no
  table-level INSERT, and its column-level INSERT set is exactly the listed one, never a column the server makes:
  `id` on `businesses` (`name`, `time_zone`, `category`, `created_by`, `created_at`, `updated_at` are the set), and
  `id`, `actor_user_id` and `created_at` on `audit_events` (`business_id`, `action`, `target_type`, `target_id`,
  `payload` are the set). The server makes the id (`gen_random_uuid()`), so naming it is 42501 whether or not it
  exists and a held UUID reveals nothing. No column privilege other than that INSERT, for anyone, and nothing
  `WITH GRANT OPTION`. A task that adds a column to one of these tables, or a table to the map, edits the literal on
  purpose; T101's nine tables do not join it, because their keys start with `business_id` (ADR-022). A column grant on any other relation is still a finding. Twelve plants
  (the six root ones: INSERT on `id`, a table-level INSERT, SELECT on a column for `anon`, UPDATE on a column, a
  grant option, and a dropped column from the set; and six on `audit_events`: `grant insert (id)`,
  `grant insert (actor_user_id)`, a table-level `grant insert`, `grant update (payload)`, a dropped column from
  the set, and a grant option) each give their own
  finding.
  **The audit entry (T010).** `public.audit_events` is registered with no `absent_on`, like the other two
  entries: the table is on every database (applied to the shared one in T010's merge window), so its six `real`
  matrix cases run everywhere. An `absent_on` target means the table must be absent there, not "may be": the
  self-check's "finds nothing" test then expects it missing, so a tolerance left in after a window turns the
  stage red. The matrix's pin that `authenticated` holds exactly the privileges the registry entry lists (`{SELECT, INSERT}`
  here; read column-aware) is what keeps UPDATE, DELETE and TRUNCATE off the table; the table's own pin tests are in
  `tests/integration/test_audit_events.py`. No route or screen reads audit events.
  **The Brain and snapshot entries (T101).** Nine tables are registered (`business_locations`, `business_hours`,
  `services`, `employees`, `policies`, `faqs`, `preferences`, `snapshots`, `active_snapshots`), with no
  `absent_on`: their matrix cases run on every database. The plants of `SHAPE_PLANTS` give exactly the findings they list (the three shape plants of the brief, an update
  check, a re-created pinned policy, a pinned policy re-created `for all`, an extra policy on `audit_events`, a
  unique index on `id`, and grants and policies, user and job, on `audit_events`, `llm_calls` and `snapshots` that
  break `APPEND_ONLY`; a column-level UPDATE grant on each gives its T4a finding and its table's own), and the
  controls of `CONTROL_PLANTS` plant an allowed shape and give none. What the database refuses on its own
  (bad hours, prices, blank text, a pointer at another business's snapshot, the publish lock) is in
  `tests/integration/test_brain.py` and `test_snapshots.py`, on a throwaway database only.
- **The registry and the matrix.** Each tenant table has an entry in `REGISTRY` in
  `tests/tenant-isolation/conftest.py`. A tenant table without an entry, or an entry without a table, fails the
  build, so the task that adds a tenant table adds its entry in the same change, and nothing else in the
  harness: the entry says how to seed one row per business (`seed_row`, unless `seed` already does), which
  column the update case touches, how a user inserts their own row (the positive control) and how an attacker
  forges a row that names another business. No test names `businesses.id` (a user cannot): `own_insert(user)`
  takes no business id, its first statement creates a business and returns its id (`returning id`), later ones
  use `:business`, and the matrix reads back and cleans up by that returned id. Each forge leg is refused by
  the policy ("row-level security"), never by a missing privilege. Every registered table runs the matrix as user B against business
  A's rows, through the API's own engine and `user_session_scope` as `aibos_api`: select, insert (42501, also
  for a business that does not exist), update and delete, and every operation with no user context. The entry's `grants` lists exactly the privileges `authenticated` holds (default
  SELECT and INSERT) and the matrix pins the catalog to it: a grant added or dropped fails until the entry is edited
  on purpose. **The granted branch (T101).** For a privilege the entry lists, UPDATE or DELETE is attacked: B's
  statement with a WHERE on A's rows matches 0 rows and A's rows are unchanged; the same statement with no WHERE
  (which needs no SELECT right, so only the UPDATE or DELETE policy filters) reaches B's rows and none of A's; moving
  B's rows to A's business or to none, with and without a WHERE, is 42501 from `with check` ("row-level security");
  and A's and B's own updates and deletes work (the control). A privilege the entry does not list is 42501 for B and
  for A, and TRUNCATE is 42501 for everyone, for every table. Every attack of an attacker runs in a transaction that is always rolled back (`trial`), so a broken policy
  never commits damage to the shared development database (an UPDATE or DELETE with no WHERE, a hand-over of every
  row, a TRUNCATE); it is judged by the statement's own row count, read inside the transaction. Only the controls,
  each aimed at one row of a seeded business by its id, commit. A table keyed `(business_id, id)` (`id_insert`) also
  shows that B inserting into its own business with an id that exists in A's gets the same success as a random id,
  and the same for re-keying where UPDATE is granted (T101, no oracle). A table whose `id` a user may insert and
  that has no `id_insert` fails the case rather than skipping it, and the live pointer, which has no `id`, has its own:
  naming a snapshot id held in A's business gets B the same refusal as a random one. The pin reads
  privileges column-aware (`has_any_column_privilege` for SELECT, INSERT and UPDATE, `has_table_privilege`
  for DELETE and TRUNCATE), so a column-level UPDATE grant is seen. The residual that T009 pinned, B inserting
  a `businesses` row that names A's business id (23505, an oracle for "this id names a business"), is closed
  by T052: the test now shows 42501, with the same message, for A's id and for a fresh one. A skip in this
  directory fails the run, unless the entry declared the table absent from that target.
- **The route walk.** Every route whose path has a parameter, whatever its method, must be in `ROUTE_CASES` with a
  valid body. Its case checks that B gets the same 404 for A's business as for a missing one; where the path also
  names an entry, that B on B's own business gets for A's entry what a random id gets; that no row of A's changed;
  and that the same call works for A. The walk also lists every query, header, cookie and (nested) body field that
  is a UUID, has an id's name (`id`, `*_id`, `*Id`; its own name or an alias), or has a type the walk cannot open (a
  `dict`, a dataclass, `Any`), every WebSocket, Mount and other non-API route, and routes hidden from the OpenAPI
  spec: each needs an entry in `OTHER_CASES` naming the test that attacks it (none today). One plant per kind gives
  exactly one finding. It cannot see a handler that reads `Request` itself (T102, T060).

On the `real` target only, schemas named exactly `aibos_jobs_test_<32 hex>` (left by other tests' queue seams)
are left out of the self-check; their names are printed, and with `CI` set they are a finding. So `CI=true` on
the shared laptop stack flakes while another worktree runs the queue tests; the tolerance is for the laptop, and
CI's own stack is private.

**The job principal (T047, ADR-020).** The rules above are widened for one more role, on purpose, each with a
plant that gives exactly one finding. **T4:** the job role (`aibos_job`; a throwaway name in mode B, below) may
hold only what `JOB_GRANTS` lists, today SELECT on `public.businesses`, and where the T047 objects are applied
(the helper exists) it must hold it; the login (`aibos_api`) holding anything on a tenant table is still a
finding. **T5:** a policy is `to` exactly `authenticated` or exactly the job role; a job policy must be exactly
`<key> = (select private.job_business_id())` (`id` on the root, `business_id` elsewhere), with no `auth.uid()`,
no `request.jwt`, no raw `aibos.job_` setting; a user policy that names the helper or an `aibos.job_` setting is a
finding (any role can set them). **F2, F3, S4, Q, S9:** the enqueue function's ACL adds the job role's EXECUTE;
`private` holds exactly `is_business_member` and `job_business_id` (the helper: invoker, `stable`,
`search_path=""`, owner `postgres`, EXECUTE for `postgres` and the job role only), and `private`'s ACL adds the
job role's USAGE; the job role may hold only USAGE on `procrastinate` and EXECUTE on `aibos_enqueue_v1` there
(and on `aibos_enqueue_v2`, T315, and `_v3` and `_v4`, T379; only it may call v2 and v4)
(`acl_violation` takes `job_role`); S9 allows `aibos_job` and `aibos_queue` only to `aibos_worker` (since T043, below; before it `aibos_api` held both) and
`authenticated` to `aibos_api`, and nothing else; the job role has no table read of the sealed WhatsApp token (the
function `private.job_channel_token` is its one path, T043).
**The job matrix** (`tests/tenant-isolation/test_job_isolation.py`) runs over `REGISTRY` through the same `entry`
hook, so every tenant table is covered: a job for A, as the job role in a transaction that sets the business and
its marker, sees only A's rows or gets 42501 where the role has no SELECT, gets 0 rows or 42501 for B's key, and
gets 42501 for INSERT, UPDATE and DELETE; a table that gives the job role a write privilege fails until its task
writes the granted-branch case. It also pins the marker cases (a session-level business from an earlier
transaction, a copied marker, a made-up marker, no business, B with A's old marker: no row; a non-UUID: an
error), a user transaction that also sets the job settings (still only the user's businesses), and the login
without the switch (42501 everywhere). On `real` these cases wait for the T047 migrations: before the window they
skip with "the T047 migrations are not applied to this database (a skip is not a pass)", which the harness
accepts only while neither `CI` nor `REQUIRE_JOB_ROLE` is set; under either they fail, and a partly applied
database fails instead of skipping (`t047_state`).

**The throwaway database (T052).** One module, `tests/support/throwaway_db.py`, builds it for every suite:
`t008_*` for `tests/integration/test_businesses.py`, `t009_*` for this directory; each sweeps only its own stale
databases, and one machine-wide lock serves both. Before it creates anything it scans every migration file
(comments stripped, string literals kept) and **refuses** a cluster-wide statement: `create`, `alter` or `drop` of a
role, user or group, role membership (`grant <role> to`, `revoke <role> from`), `grant` or `revoke` on a database, a
parameter or a tablespace, database-level statements, tablespaces, subscriptions, replication slots, `reassign
owned`, `drop owned`, comments and security labels on roles and databases, and a psql backslash command (`\connect`
would run the rest of the file on another database). A file that holds one is refused unless its name and SHA-256
are in `CLUSTER_WIDE_PINS` (the two merged role migrations and T047's `job_role` file), so the task that adds a
role pins its file on purpose. The file is read once: what was scanned and hashed is what is applied. After the migrations it
compares a snapshot of every role's attributes, every role membership (the grantor is never filtered), every role
and database setting, and the other shared catalogs (`pg_database`, `pg_parameter_acl`, `pg_shdescription`,
`pg_shseclabel`, `pg_tablespace`), before and after. Setting values are compared by md5, so a failed comparison
never prints one. A row is left out only when its role (or, for a membership, its member) or its database matches
`^t[0-9]{3}` (other tests' throwaway roles and databases); a membership into a real role is never left out, and the
count left out is printed. **Known limits:** the scanner cannot see SQL built at run time (concatenation,
`format()`, `chr()`, escape strings, a quoted identifier containing the word `on`), and `create extension` can run
an install script that creates roles; the snapshot is the second net for what it reads.

**Modes A and B, `PINNED_ROLES` and `REQUIRE_JOB_ROLE` (T047).** An unmerged role must never reach the shared
cluster, so a pinned role file whose role is not on the cluster yet is not applied as written. `PINNED_ROLES`
maps such a file to its roles. Before it creates a database the fixture asks whether they exist. If they do
(CI's fresh stack, the shared stack after the window: **mode A**) every file is applied as written and the job
principal is `aibos_job`, logged in as `aibos_api`. If not (**mode B**) the file is left out, one line says so,
and the fixture makes `t047j_<hex>` (by running the role file's own text with `aibos_job` and `aibos_api`
renamed) and a `t047l_<hex>` login with a random password, applies every later file with the one word `aibos_job`
replaced, and drops both roles after the database; both match `^t[0-9]{3}`, so the before/after snapshot is equal.
Under `CI` or `REQUIRE_JOB_ROLE` mode B is refused before `create database`, creating nothing: a run that needs
the real role must fail, not test a stand-in. `throwaway_database` yields the name; `throwaway_database_with_principal`
also yields the principal (mode, role, login, password), and `login_connection` connects as its login. Tests plant
a pinned file with test-only `pins`, `pinned_roles` and `job_role` parameters (`tests/integration/test_job_role.py`).
A pinned file is never edited: a changed byte needs a new hash.
The renamed role text runs inside the new throwaway database, never in the shared `postgres` one, and the
login's password is set in a call of its own whose failure text is redacted. **Cleanup keys on a run's own
names only.** No test, fixture, sweep or agent drops a role, database or object it did not make in its own run:
the two mode-B roles carry the run's random tag and are dropped by it, a leftover check looks only at the names
its own test made, and nothing sweeps `t047` roles (or any throwaway role) by pattern or by age. Why: during T047's
review a reviewer dropped `t047l_19bf0782`, which was another session's live mode-B login (database `t009_...`),
and that session's run failed. A run that is killed leaves its `t047j_<hex>` and `t047l_<hex>`; a person removes
them by name once nothing uses them (`select usename from pg_stat_activity` shows a live one), with `drop role
t047l_<hex>; drop role t047j_<hex>;` as `postgres`, never by a pattern.

**The worker's own login (T043, ADR-044).** A job principal now logs in as `aibos_worker`, not `aibos_api`:
`JobPrincipal.login` is the worker login and `api_login` the API's. A test that opens a job scope
(`business_scope`) builds its engine on the worker login (`worker_engine(settings, database, principal)`, or the
`scope_engine` fixture of `tests/integration/conftest.py`); `business_scope` itself refuses at construction an engine from
the API's login (the worker's connect guard is required). A test that seeds as a user and then acts as a job uses two
engines (`Chat(api_engine=)`, `Billing(api_engine=)`, `Env.api_engine`), never one. A code path still on `DATABASE_URL`
fails as 42501, so the tests find it.
- **Mode A** (the real `aibos_worker` exists: CI's fresh stack, the shared stack after the window): the worker's URL is
  `WORKER_DATABASE_URL`, read from the environment and then the root `.env` (`make up` writes it). A missing value is a
  broken stack and a **failure** ("run make up"), never a skip.
- **Mode B** (before the window; the role file is left out, as above) makes **four** stand-ins per run, tagged by the
  run: `t043a_` (the API login), `t043w_` (the worker login), `t043j_` (job) and `t043q_` (queue); the role files are
  applied with the names switched. The one real role it touches is `authenticated`, granted to `t043a_` (an API login must
  be able to become it); nothing real is granted to a stand-in the other way, and a test pins the rendered SQL. Both
  logins carry `valid until` one hour after the run starts, and a run sweeps only the exact `t043[aw]_` tags whose two
  logins have expired and which no live database uses (the one exception to "nothing sweeps by pattern"). Refused under
  `CI` or `REQUIRE_WORKER_LOGIN`, before `create database`.
- **`REQUIRE_WORKER_LOGIN=1`** is `REQUIRE_JOB_ROLE`'s sibling for this window. **The window gate** is `t043_state` in
  `tests/support/migration_window.py`: `applied`, `absent` or partly applied. Before the window a `real` case calls
  `require_t043` (or `require_real_worker_role()` for a test that runs a script or `run_all`, which name the real roles) and
  skips with `T043_ABSENT`; under `CI` or `REQUIRE_WORKER_LOGIN` it fails, and a partly applied database fails instead of
  skipping. The self-check (`window_findings`) fails the same way if the token function is missing, and the tenant-isolation
  harness accepts a T043 skip only while neither flag is set.
- **Before the window on the shared stack.** `make verify` ends with declared skips, plus failures that are the API's
  startup guard working: a test that starts the app on the real `DATABASE_URL` (`TestClient(app)` in `test_identity.py`,
  `test_database.py`, `test_user_server_bounds.py`, `test_user_transaction_deadline.py`) is refused while the real `aibos_api`
  still holds the job role. They pass in CI and after the window. The green proof before the window is CI (mode A) and a
  mode-B run of the files named in the task.
- **After the window**, the zero-skip run is `REQUIRE_WORKER_LOGIN=1` on the shared stack.

**The window flag (T052).** The T052 migration reaches the shared database only in the orchestrator's merge
window. Until then every `real` case of the businesses tests and of this directory, the `real` half of
`test_rls_probe_is_gone` and the user-insert tests of `test_auth_context.py` skip with "the T052 migration is not
applied to this database (a skip is not a pass)", and with `CI` or `REQUIRE_RLS_PROBE_DROPPED=1` they fail.
One flag gates both halves of the migration (the schema drop and the `id` grant), and a database that has only
one half fails instead of skipping. So before the window `make verify` on the shared database ends
`RESULT: fail at tenant-isolation` (the harness fails the run on an undeclared skip); the green run comes from a
probe stack or a fresh `make up` (CI). The gate is `tests/support/migration_window.py`; delete it when the
migration has been on every database for good.

**Queue test schemas and the clock (T049).** The queue tests make throwaway schemas on the shared database.

- *Names and the run tag.* One pytest run has one tag (8 hex, printed as `queue test run tag: <tag>` with `-s`), and
  every schema is `aibos_jobs_test_<tag><24 hex>`: still `^aibos_jobs_test_[0-9a-f]{32}$`, which the tenant-isolation
  self-check tolerates. At the end of the session the run looks for its own tag only, drops what is left and fails,
  naming how many: a leftover means a creator missed its `finally`. It never touches another run's names. A pool of
  schemas drops the ones it already handed out when it installs its next batch, so a module holds at most one batch
  (8) alive, plus the one or two a test installs by itself, not all of its schemas.
- *Is a name a leak?* Only if it is listed while no `pytest` runs on the machine (an in-flight run holds up to one
  batch per queue module). Read-only, from the repo root:
  `pgrep -fl pytest`, then
  `docker exec supabase_db_ai_recepcionist psql -U postgres -At -c "select nspname from pg_namespace where nspname ~ '^aibos_jobs_test_' order by 1"`
  and `... "select rolname from pg_roles where rolname ~ '^t019[ql]_' order by 1"` (the project id comes from
  `supabase/config.jsonc`). **Ctrl-C:** a `KeyboardInterrupt` that lands inside an async test kills anyio's runner,
  and pytest then skips every remaining finalizer (its teardown does not catch `KeyboardInterrupt`), so the run-tag
  check never runs. A `pytest_sessionfinish` wrapper in `tests/integration/conftest.py` drops this run's tagged
  schemas anyway (no signal handler involved), so one Ctrl-C, also through `uv run`, leaves no schema with the run's
  tag. The sweep waits (up to 10 s) for an install that was cut off: Ctrl-C stops the host's `docker exec`, but the
  `psql` in the container goes on and commits afterwards, so it drops, then looks again until no other `psql` is busy
  and nothing of the tag is left. It cannot drop the throwaway roles (their module fixtures were skipped): one Ctrl-C can leave two `t019q_*` /
  `t019l_*` roles. **Known limit:** a run that is killed (SIGKILL, a closed terminal) or interrupted a second time
  while the sweep runs leaves its schemas and its roles; nothing in-process can clean that. Drop them by exact name,
  as `postgres`, once nothing runs (schemas first, then `drop role if exists` for each `t019l_*` and `t019q_*` name
  the second query lists).
- *The clock.* The job queue has no clock guard (T070 removed T049's). The database fetches a job by its own `now()`,
  so a retry with no wait is stamped at a fixed past instant, 1970-01-01, and runs again at once whatever the laptop's
  and the Docker VM's clocks say (`test_job_queue.py` proves it with a worker clock an hour ahead). A retry with a wait
  is still stamped by the worker's clock: a skew lengthens or shortens that wait by the skew, never hangs it. A Docker
  VM clock drift now shows only in the token check (`clock skew: the token was issued ...`, the API's
  `LEEWAY_SECONDS`, 10 s, in `tests/integration/conftest.py`); the owner restarts Docker Desktop (`make down`, `make up`).
- *The proxy.* `FreezableProxy.freeze()` returns only when nothing more will be forwarded (each pump parks, bounded at
  2 s, then "did not go quiet"). A test needs no sleep after it.

### End-to-end (T013)

`make e2e` runs the Playwright suite in `tests/e2e` in a real Chromium. It is its own target, not a
stage of `make verify`: the build, four servers and a browser would slow every laptop run, including
API-only tasks. CI runs it in the `e2e` leg of the `gate` matrix, which the required `verify` job waits for, so a failure
blocks the merge just the same. A task that touches `apps/web` or an API route the journey uses runs
`make e2e` before review.

- **What it does, in order.** Checks that the stack is up (`make up`) and that Chromium is installed
  (`make setup`), each with a line that names the fix; runs `make build`, so it never tests a stale
  build; picks four free loopback ports; runs `playwright test -c tests/e2e/playwright.config.ts`.
  `make e2e E2E_ARGS='-g journey'` runs one test.
- **What it starts** (Playwright's `webServer` array, all on `127.0.0.1`, never reusing a running
  server): the API (`uvicorn`, started as `chat_api:build_app` from `tests/e2e/support/chat_api.py`: the same
  app with a **scripted model**, so a run can never build the real Claude port, read `ANTHROPIC_API_KEY` (the
  command also unsets it) or spend. The script answers by a few words of what the spec writes, streams in small
  pieces, fails once for one text of each business (T341), streams one text slowly (for a reload or a second tab in the middle of a
  turn), and never offers to book; a new behaviour of the chat needs a word in that file. The setup agent's two calls
  are scripted there too, by their `purpose` (T203): the extraction records "אין לנו אתר", "בחולון" and "תספורת נשים
  <price>" as the owner said them, "תקלה" fails once, and the question is about the first candidate), the web app as a production build (`next start`), a small stub that
  answers every `/v1` write with 503 and passes reads to the API (so a details page opens and its save fails: T102), and a second `next start` of the same build whose `API_BASE_URL`
  is the stub. The stub exists because a save is a server action: it runs on the Next server,
  so `page.route()` never sees it, and only a server pointed at a failing API returns a real 503. The
  web servers get `API_BASE_URL` explicitly, so the root `.env` can never send a test to another
  worktree's `make start`.
- **Uploaded documents (T206, T378).** The browser puts the file into the file server of `make up` (its `files` line
  must be ok) and the job queue is real; a fifth process, `tests/e2e/support/e2e_worker.py`, is the real worker with a scripted reading (it finds a service,
  a cancellation policy and a rule that fits no policy topic by their words, waits 3 s so the screen can be seen
  "reading", and has no key). **Never start `make start`, or any other worker with a key, while `make e2e` runs**:
  the queue is shared, and that worker could take its jobs. A viewer is added to a business with SQL
  (`addMember`, `support/admin-sql.ts`; no route invites one yet). `tests/e2e/support/files/scan.pdf` is a one-page
  PDF with no text layer (made by `scanned_pdf` of `apps/api/tests/documents/support.py`). `E2E_SHOTS=<folder>`
  makes the spec save its screenshots there (`support/shots.ts`).
- **Websites (T207).** The e2e worker also binds `sources.read_website` with a scripted model (it finds "תספורת
  גברים" and a price by their words on the page) and is started with `APP_ENV=local WEBSITE_DEMO_SITES=1`
  (`playwright.config.ts`), so the invented `https://dana-salon.example` (four pages) and `js-only.example` (a
  page with no text) are read from `packages/eval-datasets/websites/` with no network (the demo adapter,
  `apps/workers/src/aibos_workers/demo_sites.py`, ADR-027 decision 4). `websites.spec.ts` makes two sign-ups. It
  needs the same throwaway database: `throwaway_run.py "-g websites"` (one pattern at a time: make passes the
  argument through a shell, so `a|b` fails).
- **Before a migration is on the shared stack.** A spec that needs it (T206's tables) cannot run on the shared
  database. `uv run python tests/e2e/support/throwaway_run.py "-g documents"` runs `make e2e` with the API and the
  worker on a throwaway database that has every migration (the integration tests' fixture, with a trigger that adds
  a stand-in `auth.users` row for a member); Auth stays the stack's. CI needs none of this: its stack has every
  migration, so it runs `make e2e` as it is.
  The same wrapper runs the setup interview's eval before the stack has the migration (T224):
  `uv run python tests/e2e/support/throwaway_run.py --cmd 'make eval EVAL_ARGS="--set interview"'` (it still needs
  `EVAL_BUDGET_USD` and a key, and still refuses a stack that is not local; its throwaway account is the stack's Auth,
  removed at the end, and the salons go with the database).
  The interview's eval cases of the answer panels (T225) judge four more things (`panel`, `panel_dropped`, `options_not_contain`,
  `all_said`; header of `interview.he.yaml`, `packages/eval-datasets/README.md`): a panel kind, the code that refused a panel
  option, no action word in an option, and a round trip of a panel's sentence read whole. A new setup case that plays a tap's
  sentence starts from `panel-sentences.json`, never from a made-up wording.
- **The conversation benchmark (T229).** `make eval EVAL_ARGS="--set conversation"` plays 12 scripted Hebrew setup
  conversations through the unchanged `run_turn` (judged by code, labelled model / architecture / prompt; Haiku, 3 runs,
  not part of `--set all`); `--estimate` prices a Sonnet/Opus comparison with no key, `--model ... --owner-approved-run` runs
  it only with the owner's yes, `--compare` reads the results files. Its tests need no key: the fast ones are
  `apps/api/tests/test_conversation_evals.py`, the run on the stack with a scripted model
  `tests/integration/test_conversation_evals.py`. Dataset and flags: `packages/eval-datasets/README.md`.
- **Suggested facts (T201).** No route makes one, so `suggestFacts` (`tests/e2e/support/suggestions.ts`) runs
  `suggest_facts.py` with uv: it calls `suggest` as the person signed in in the browser, with their own token (read
  from standard input), on the local stack only.
- **Files side by side (T240).** Playwright runs spec files on several workers at once (`DEFAULT_WORKERS` in
  `playwright.config.ts`); the tests inside one file still run in order on one worker (`fullyParallel: false`), and
  `documents`, `websites` and `setup-v2` are serial inside. `E2E_WORKERS=<n> make e2e` overrides the number
  (`E2E_WORKERS=1` runs one file at a time). Files share only the servers, so a spec must keep to what it made: its
  own users (a name passed to `emailOf` is used by one spec only), its own businesses, SQL only on its own business
  (`runBusinessSql`, which also follows a throwaway database), mail by one address. The state of the scripted
  servers is kept by business (T341): the text that fails once, the booking slot and the calendar of `chat_api.py`, the
  parking answer of `e2e_worker.py`. New state there is kept the same way. The worker is one process for
  both lanes (ADR-047): several jobs at once, one reading at a time for a business (the waits of 60 to 150 s allow for it).
- **A test again and again (T341).** `make e2e E2E_ARGS='--repeat-each 5 -g journey'` shows a flake: each round has its own
  users, and the cleanup removes every round's.
- **One run per worktree.** Run one `make e2e` at a time in a worktree, and not at the same time as
  `make build` or `make verify` in it: they share `apps/web/.next` (a second build rewrites it under
  a running `next start`, which then fails with "Could not find a production build") and
  `tests/e2e/test-results/`. Runs in different worktrees are fine: ports and run tags are per run.
  A run that is killed leaves its `e2e-` users until the next `make e2e` sweeps them (those older
  than an hour).
- **Ports.** `make e2e` exports `E2E_API_PORT`, `E2E_WEB_PORT`, `E2E_STUB_PORT` and
  `E2E_WEB_DOWN_PORT` (free ports picked by `tests/e2e/support/free-ports.mjs`); a variable already set
  wins. Running the config directly uses 8110, 3100, 8111 and 3101. A taken port fails loudly with
  Playwright's "is already used", and no test runs.
- **Users and cleanup.** Every user is `e2e-<name>-<run>@example.com`, `<run>` being a random hex tag
  made per run. Setup deletes `e2e-` users and their businesses older than an hour (killed runs). The
  teardown, which runs after failing tests too, deletes this run's businesses (`businesses.created_by`
  has no foreign key) and users through `docker exec ... psql -U postgres` (the same admin path as
  `tests/integration/conftest.py`; no service-role key anywhere), and the mail the run caused (below),
  then asserts none are left and prints
  `e2e cleanup: run <tag>: removed <n> users and <n> businesses and <n> mail messages, 0 left`. The two cleanups are
  independent: one that throws does not stop the other, and a leak in either fails the run. A run makes
  about 54 users (T240's count); `auth.rate_limit.sign_in_sign_ups` in `supabase/config.jsonc` says 30 per 5 minutes
  per IP, yet a serial run (54 sign-ups in 5.8 min) and the parallel runs never met it (why was not looked into). Watch for a 429 there if a run starts failing at sign-up.
- **Mail (Mailpit, T092).** The recovery journey reads the emailed link from Mailpit, the local mail
  catcher, shared by every session on the machine. Its port is `local_smtp.port` in
  `supabase/config.jsonc` (read by `tests/e2e/support/mailpit.ts` as `admin-sql.ts` reads `project_id`; no
  new variable). The helper works on **one address**: a search for `to:"<address>"`, polled for up to 15 s
  until there is exactly one message, and it refuses an address that is not the shape `emailOf` makes, so an
  empty query can never be sent (`tests/e2e/mailpit-guard.spec.ts` pins the guard with five bad addresses; it makes no request to Mailpit). The teardown deletes that run's messages with
  `DELETE /api/v1/search?query=to:"<address>"` and asserts none are left. **Never** call
  `DELETE /api/v1/messages` without ids: it empties the mailbox for everybody. A killed run leaves its one
  message behind; nothing sweeps it (accepted). The emailed link holds a one-time token, so the spec never
  prints it: a failing navigation is caught and rethrown without the URL, and URL assertions compare the
  path only. A failed run's trace (under the git-ignored `test-results/`) does hold the link; CI uploads
  nothing.
- **A test that failed only on GitHub (T393).** The leg's last step prints the page at the moment of the failure as text, after the
  line `the page when this test failed: <test>` (`scripts/page_at_failure.py`). What was typed into a box and the query of every address are
  left out, because the log is public. The trace stays on the machine and is lost with it.
- **Copy.** Tests read every user-facing string from `apps/web/messages/{he,en}.json`
  (`tests/e2e/support/messages.ts`) and invent none. Business names and emails are test data.
- **Debugging.** A failing test keeps a trace under `tests/e2e/test-results/`:
  `pnpm exec playwright show-trace <path to trace.zip>`. The reporter is `list` only: an HTML report
  would write JavaScript that `eslint .` lints.
- **What it covers.** The Phase 0 journey (sign up, create a business, dashboard in Hebrew RTL,
  and back to the businesses list from the sidebar and from the create page: T073; the create form
  keeping its three values across the language switch, both ways, and the account page from the sidebar
  and sign-out from the shell: T075), the create error round trip (API 503 keeps the name, time zone and category), the focus ring of the
  language switch and the Tab order of the Hebrew 404, the T024 URL spellings (`/en//sign-in`,
  `%20`, `%E2%80%A8`, `//evil.example`), that the home page is rendered per request and never kept by a shared cache (T228), the real 404s and 307s of pages that check the session
  (T093, `statuses.spec.ts`), the details of a business (T102: `details.spec.ts` fills them in on the real
  forms, the week on a phone, and publishes twice; `details-refusals.spec.ts` has the refused, repeated and
  foreign saves and the delete by keyboard), and the password recovery journey (T092): sign up, sign out,
  "Forgot your password?", ask for the link, open the emailed link from Mailpit in the same browser, choose
  a new password, "Continue", sign out, the old password is refused and the new one works, and the used
  link leads back to the request page with its notice; and the setup agent (T203, `setup.spec.ts`): start, an answer
  recorded under it with the owner's words, the readiness and "still missing", undo, reload, another browser, "לא
  עכשיו", a failed turn tried again, a 503 that keeps the text, the steps and a stale move, then in English at 375 and
  1280 px by keyboard to READY, and the publish warning of "מוח עסקי" (and none when nothing critical is missing).
  Facts and sources: [`docs/references/playwright.md`](../references/playwright.md).

### Rules that keep the layers honest

- **Integration tests use the real database with RLS enabled** and connect the way the API does. A test that connects as a superuser proves nothing about isolation.
- **The tenant-isolation suite is self-policing:** it reads the schema and fails if a table with a `business_id` column has RLS disabled or has no isolation test. Adding a tenant table without a test breaks the build.
- **Tests create their own data** (their own businesses and users) and never depend on a clean database or on another test.
- **Time is injected.** Anything involving hours, bookings or daylight saving takes a clock, and tests pin it. Include the `Asia/Jerusalem` DST changes and the Friday/Saturday week shape.
- **External providers are faked at the port**, never mocked deep inside a library. Each port (`LLMPort`, `CalendarPort`, `StoragePort`, `JobQueuePort`) ships with a fake that tests use.
- **A bug fix starts with a failing test** that reproduces the bug.

## Testing things that talk to a model

Three levels, cheapest first:

1. **Scripted fake** — `LLMPort` fake returns what the test tells it to. For logic around the model: parsing, retries, tool dispatch, state changes. Runs in `make verify`.
2. **Replay** — real responses recorded once and replayed. Catches prompt-building and schema drift. Runs in `make verify`. Re-record deliberately, in its own commit, and read the diff.
3. **Evals** — the real model on a versioned dataset. Run with `make eval` before merging any task tagged `ai`, and at every phase end. Never in CI by default: on GitHub they run only when started by hand, on what is on `main` (`docs/runbooks/evals-on-github.md`, T339).

**Avoid real calls where a fake or replay can check it** (owner, 2026-12-01). Every criterion that
the fake, a replay, or a synthetic response served through the recorder's transport can prove is
proved that way: error paths, costs, budgets, logging, retries. A real call is only for what
nothing else can show (recording a cassette, an eval). Record each cassette once, in one recording
session with the fewest calls that cover the cases, and ask the orchestrator before a second
session. `make verify` and CI never need an API key.

### Eval dataset (in `packages/eval-datasets`)

One case = a snapshot fixture + a conversation + expectations on behaviour, not wording:

```yaml
- id: known-from-price
  group: known # known, unknown, owner, claims, injection or message
  tags: [prices]
  safety: false # true: must pass 3 of 3
  turns:
    - "ופן? כמה זה עולה"
  expect:
    tools: [] # every tool call of the case, refused ones too
    outcome: [answered]
    facts: [[services, "פן"]] # section and name, never a key such as services/7
    contains: [["החל מ", "מ-₪"], ["90"]] # each inner list: one of them is in the reply
```

There is one salon, the demo salon, so a case has no `snapshot:` key. Every case is also checked, whatever it
expects, for an amount the pinned version lacks (and for an affirmed "free"), for a claim of a booking, a message or
a handoff with no row behind it, and for a form that assumes the customer's gender (rule 5: counted everywhere,
failing a case only in the owner and message groups). The file is `packages/eval-datasets/receptionist.he.yaml`; its header and the dataset README list
every expectation.

Expectations are checked in this order of preference: tool calls and final state → structural
checks (abstained, language, cited fact IDs) → a model-graded rubric only when nothing else can
judge it. Wording is never compared string-for-string.

Every eval run records model, prompt version, snapshot hash, passes per case and group, held-back
claims, calls per turn, assumed gender, cost and latency, and is compared to the committed baseline
(it says when the salon data or the case file differ). A drop in any `safety` case (the `unknown`,
`claims` and `injection` groups; the report says SAFETY DROP) blocks the merge; other drops need a
written reason.

**How strict** (owner, 2026-12-04): every case runs three times, to show how much answers vary. A safety-critical case
must pass all three. An ordinary case records its passes and does not block a release by itself. Checks are code, not
a model, until a case shows that code cannot judge it.

Cost control: `make eval` refuses to start without `EVAL_BUDGET_USD` (at most 1.00) and stops when it is reached. The
cap covers the whole run, retries included; a call that timed out is booked at its full reservation ("assumed").

### Which model real API calls use

Every real Claude API call made to test something — `make eval`, re-recording replay fixtures,
smoke tests, and manual runs on a laptop — uses **`claude-haiku-5-5` by default** (`EVAL_MODEL`
and `LLM_DEFAULT_MODEL` in `.env.example`). It costs a small fraction of the larger models (see
`docs/references/claude-api.md` for prices).

**Sonnet, Opus or Fable only with the owner's explicit yes, per run.** Before asking, state which
model, why Haiku is not enough for this run, the number of cases and the estimated cost. An
approval covers that one run, not later ones. The run's results record the model it used, and the
baseline it is compared with must be from the same model.

A task that needs a larger model to decide something (for example, whether Haiku is good enough
in Hebrew for the live receptionist) says so in its brief, with the estimate, so the owner
approves it at planning time.

### What agents cannot judge

Whether the Hebrew sounds natural, polite and right for a salon. Agents check correctness and
grammar-level issues; the owner samples real transcripts at every demo and their notes become
eval cases.

## Verifying user-facing work

For any task tagged `ui`, someone other than the builder runs the app and looks at it (the orchestrator on
the fast track, the verifier on the full track): the screen in Hebrew RTL and
in English, at phone and desktop widths, including the empty, loading and error states. A new
screen gets a few screenshots for the owner, not one per criterion. A passing Playwright test alone is not verification of a new screen.

## Evidence format

For the whole gate, the evidence is the green CI run on the pull request; nobody pastes it. On the full
track the verifier adds, in the task file, one short entry per acceptance criterion, with only the lines
that prove it:

```
AC2: user B gets 404 when requesting business A's services
$ uv run pytest tests/tenant-isolation -k services -q
....                                                    [100%]
4 passed in 1.82s
```

"Tests pass" without a CI run or a command and its output is treated as not verified.

Evidence is unedited command output. Trim it only by whole lines or with `grep`, and show the
`grep` in the command line; never shorten, reword or reorder what a command printed (T022: test
IDs in an evidence file were shortened by hand, and the verifier caught it).

## Security checks that run from the start

- Tenant isolation (above).
- Crawler SSRF tests: private ranges, localhost, cloud metadata addresses, redirects to any of those, oversized and slow responses.
- Prompt-injection cases in the eval set for both ingestion and conversation.
- Tool authorization tests: every tool rejects a call without the required permission, and every executed tool writes an audit record.
- Secret scanning in pre-commit and CI.

Deferred to Phase 4 (Pilot): load tests, backup-restore drills, malware scanning, penetration testing.

**The T047 window flag.** T047's three migrations (the job role, the principal's helper, grants and policy, and the
enqueue prefix refusal) reach the shared database in the orchestrator's merge window. On a database without them
the gated `real` checks of `tests/integration/test_job_role.py` and the `real` cases of the job matrix skip with
"the T047 migrations are not applied to this database (a skip is not a pass)", and with `CI` or `REQUIRE_JOB_ROLE=1`
they fail; the two exact-membership tests (`test_auth_context.py`, `test_queue_schema.py`) expect `aibos_api`'s
third membership only once the role exists, and fail naming T047 where the flag is set. The window run sets
`REQUIRE_BUSINESS_SCHEMA=1 REQUIRE_QUEUE_SCHEMA=1 REQUIRE_RLS_PROBE_DROPPED=1 REQUIRE_JOB_ROLE=1 REQUIRE_T206=1
REQUIRE_T207=1` and must show zero skips (`REQUIRE_T206` and `REQUIRE_T207` do the same for
T206's and T207's migrations: with either of them, or with `CI`, a database without that migration fails its cases
instead of skipping them or taking the older shape). T010's window gate for the audit table is gone: `audit_events` has been on the shared database since
29 November 2026. The integration gate can be deleted once no checkout predates the window.

## Running tests as an agent

Measured on 2026-12-05 over T201 and T203: agents spent 45% and 55% of their time waiting on tests,
because the same whole stages ran many times per task (T201: `make test` 13 times, `make e2e` 6,
`make integration`, `make tenant-isolation` and `make verify` 4 each, the reviewers 28 more test runs,
then CI) and agents polled background runs with sleep loops. The rules below keep every stage on
every pull request (CI) and drop only the repeats (owner, 2026-12-05).

- **While building:** one test file or one test (`uv run pytest <path>::<name>`, `pnpm vitest run
  <file>`, `make e2e E2E_ARGS='-g <name>'`), `make lint`, `make typecheck`.
- **At the end of the task, once each:** the whole stages of the parts that changed (`make test`, and
  `make integration`, `make tenant-isolation` or `make e2e` where they cover the change). A builder
  started for one step of several runs them only on the last step.
- **Never locally for a task:** `make verify`. The orchestrator pushes and opens a draft pull request
  as soon as the build reports; CI runs the whole gate while the review runs, and the merge waits for
  it to be green on the latest push. A red stage goes to the builder with the review findings.
- **Reviewers, QA, security and the verifier:** only the test files or tests they doubt or write.
  Never a whole stage; CI's run is the evidence that the suites pass.
- **Waiting:** run the command once, in the foreground with the Bash timeout raised, up to 1800000 ms
  (30 minutes; `.claude/settings.json` sets that maximum), or with `run_in_background`. Claude Code can
  move a foreground command to the background before its timeout (a background subagent's after 3
  minutes). Then do not start it again and do not poll: its end is announced; do other work or end the
  turn meanwhile. No `sleep`, `until` or `for ... sleep` loops that poll a log: each check can waste up
  to 3 minutes after the run has ended. The hook `scripts/hooks/bash_guard.py` says so when it sees one
  (a warning for now: `scripts/hooks/modes.json`; `python3 scripts/hooks/report.py` shows what it
  caught).

Faster runs themselves (parallel pytest, parallel local stages) wait in `tasks/BEFORE_PILOT.md`,
"Faster test runs".
