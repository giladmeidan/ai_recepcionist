---
id: T101
title: The Brain exists: typed Brain tables, immutable snapshots, publish and roll back, the Hebrew demo salon
group: phase-1
track: full
tags: schema, security
depends: T009 (done). Holds the migration slot until it merges
touches:
status: done
lane:
branch: task/T101-brain-exists
pr: 88
done: 2026-12-03
waits:
spend:
---
# T101 — The Brain exists

| | |
|---|---|
| Phase | 1 — Walking skeleton (old T101 + T103) |
| Track | `full` |
| Tags | `schema` `security` |
| Depends on | T009 (done). Holds the migration slot until it merges |
| Branch | `task/T101-brain-exists` |
| Status | see `tasks/BOARD.md` |

## Brief — written by `planner`

### Goal
One command gives the owner a realistic Hebrew salon in typed Brain tables, published as version 1. A second command changes a price, publishes version 2 and rolls back. This is the data T102 edits, T105 answers from and T108 judges; it serves the exit criteria "`make demo` seeds the demo salon, publishes a snapshot" and "a conversation on v1 keeps v1".

### In scope
**Brain tables** (module `brain`; final names and lengths are the builder's, the meaning is not). Each has `business_id`, `source text` (check: only `'owner'` today), `updated_by uuid default auth.uid()`, `created_at`, `updated_at`. Text is trimmed, non-empty and length-bounded; optional means null = **not known**.

| Table | Key | Holds |
|---|---|---|
| `business_locations` | `business_id` (one location in the MVP) | street, city, public phone, email, website, arrival notes (parking, accessibility); all but city optional. Name, category and time zone stay on `businesses`, never copied here |
| `business_hours` | `(business_id, id)` | one row per day: exactly one of `weekday` (0 = Sunday) or `on_date`; `is_closed`, or `opens_at` < `closes_at`; optional break inside them; note. Unique per weekday and per date. A dated row replaces the weekly one. No row = not known, which is not "closed" |
| `services` | `(business_id, id)` | name (unique in the business), description, `price_kind` `fixed` / `from` / `on_consultation` or null, `price_amount` in shekels exactly when fixed or from, `duration_minutes` |
| `employees` | `(business_id, id)` | name, role, specialties (text), notes such as working days. Nothing private |
| `policies` | `(business_id, id)` | `topic` (code, unique in the business; format check in SQL, list in Python: cancellation, late arrival, no-show, deposit, payment methods, children, walk-ins, refunds), `statement` |
| `faqs` | `(business_id, id)` | question, answer |
| `preferences` | `business_id` | tone, reply length, greeting, languages (Hebrew first), topics to avoid, when to hand off. Nothing about a channel |

**Snapshot tables** (module `snapshots`). `snapshots`: key `(business_id, id)`, `version` (1, 2, 3… unique in the business), `schema_version`, `document jsonb`, `content_hash`, `size_chars`, `published_by`, `created_at`. `active_snapshots`: key `business_id`, `snapshot_id`, with a foreign key `(business_id, snapshot_id)` to `snapshots (business_id, id)`.

**Services, no routes.** `brain`: read the whole Brain as typed models; create an entry; update an entry. `snapshots`: `publish`, `rollback` to a version, get the live one, get one by id, list versions. Every write goes through the user's session and writes its audit event in the same transaction.

**The document** is self-contained and typed (Pydantic in `snapshots`, schema version 1), with its JSON Schema committed in `packages/domain-schemas`. Sections: business, location, hours (named weekdays; dated days apart), services with currency `ILS`, employees, policies, FAQs, preferences. Each entry keeps its row id and source, so T105 can show the facts used. Order is stable and there are no timestamps or user ids, so the same Brain gives the same hash and prompt caching works.

**Demo salon**: `make demo-salon` and `make demo-versions` (criteria 13 to 15), a reviewed Hebrew data file, and a `scripts/` program.

### Decisions this brief makes (approving it approves them; the lasting ones go in a short ADR-022)
1. **A row in a Brain table is approved by definition; there is no `status` column.** `proposed` and `rejected` will live only on `proposals` (T201), so no code can compile an unapproved fact by forgetting a filter. "Source = owner, status = approved" (T102) is therefore `source = 'owner'` plus being in the table. Until T201, `brain` is called directly and the audit event is the history (amends ADR-004 and ADR-010 for the interim).
2. **Keys start with `business_id`.** A primary key on `(business_id, id)` cannot answer "this id exists" for another business, on insert or on update, so these tables need no column grants and do not join `COLUMN_GRANT_TABLES` (the "or record why not" of T052's note). It also makes same-business foreign keys natural. `id` keeps its server default.
3. **Immutability is missing privilege, not a trigger.** `authenticated` gets SELECT and INSERT on `snapshots`, and no API role gets UPDATE, DELETE or TRUNCATE. ADR-005 also asks for a guard trigger; T010 rejected one for `audit_events` (self-check T6 and `database.md` forbid it, and it would block the cascade). The ADR is amended.
4. **No snapshot status column**: live = the pointer, superseded = the rest, history = the audit events. Drafts wait for Phase 3.
5. **Who:** owner and administrator edit the Brain; only the **owner** publishes and rolls back (product plan 12.4), through `require_role`. RLS checks membership, as everywhere (ADR-019). No grant to `aibos_job`.
6. **"We don't take deposits" needs no extra field.** It is a `deposit` policy whose statement says so; no row means "not known". The parked "does not apply" idea adds nothing the receptionist needs today.
7. **Size, not tokens.** An exact token count needs a model provider call, which `snapshots` may not make. Record characters and refuse over 60,000; T105 compares with the real input tokens in `llm_calls` and corrects the number (amends ADR-009).

### Out of scope
- HTTP routes, screens, delete and reset functions: T102. The publish screen and release gates: T307. Draft snapshots, diffs, receptionist workflows and channel settings: Phase 3.
- `proposals`, `knowledge_facts`, sources, confidence, vertical templates: Phase 2 (FAQs carry the long tail until then).
- Several locations, price ranges, staff-to-service links, effective dates: no user yet; the T108 retro decides.
- Conversations and pinning (T105), job access, editing `businesses`, `make demo` (the phase demo will call `make demo-salon`).

### Steps (one branch, one pull request; each ends with its checks green)
1. Migrations (one for the Brain, one for snapshots), ADR-022, and the tenant-isolation work. This is the risky step: the panel may review it when ready.
2. `brain`: models, read, create, update, audit actions.
3. `snapshots`: document, JSON Schema, publish, rollback, reads.
4. Demo data, the two commands, docs.

### Acceptance criteria
Layer in brackets: I = `tests/integration` on a throwaway database, T = `tests/tenant-isolation`, U = unit.
1. Every new table has RLS and FORCE, membership policies and a `REGISTRY` entry, and passes the existing matrix and the job matrix. [T]
2. The matrix has its **granted branch**, per table and per privilege. On A's rows, B's UPDATE and DELETE match 0 rows and A's data is unchanged; moving B's own row to A's business is 42501 from `with check`; A's update and delete of its own row work (control). A privilege that is not granted is still 42501. The seven Brain tables grant UPDATE and DELETE, because T102 has no migration slot; `active_snapshots` grants UPDATE only. [T]
3. B inserting into, or re-keying within, B's own business with an id that exists in A's gets the same result as with a random id. [T]
4. Self-check T5 is positive: a user policy must be the membership shape (the policies of `businesses`, `business_members` and `audit_events` that differ are pinned literally). Plants `using (1 = 1)`, `business_id is not null` and `<membership> or true` each give one finding. [T]
5. Self-check `APPEND_ONLY` holds `audit_events`, `llm_calls` and `snapshots`: a planted UPDATE grant, and a planted UPDATE policy, are findings. Signed in as the business's owner, UPDATE, DELETE and TRUNCATE of a snapshot are 42501. [T, I]
6. A live pointer to another business's snapshot is refused by the database, even as `postgres`. [I]
7. Bad data is refused by the model and, for a direct insert, by the database: a day both closed and open, closing before opening, a break outside the hours, a second row for the same weekday, a fixed price without an amount, an amount with `on_consultation`, a negative price, a zero duration, blank text. Nothing is written, audit included. [U, I]
8. Publish on a complete Brain creates version 1, makes it live and writes `snapshot.published`, all or nothing: a failing audit write leaves no snapshot and no pointer move. The audit payload holds versions and codes, never Brain text. [I]
9. Publishing again with nothing changed returns the live version and writes no row and no event. Two publishes at the same moment never share a version number and never end in an unhandled database error: they run one after the other, so with the same Brain the second returns the first one's version. [I]
10. After a price change, reading the live version and v1 by id still gives the old document with the same hash. Publish creates v2 with the new price; v1 is still identical. [I]
11. Rollback to v1 makes v1 live, changes no snapshot row and writes `snapshot.rolled_back`. Publishing after it creates v3, never reuses a number. Rollback to the live version does nothing; to an unknown version, "not found". [I]
12. Publish is refused with a typed reason and writes nothing when there are no services, no weekly hours, or the document is over the limit. Non-owners: an administrator, operator or viewer gets `forbidden` on publish and rollback, an operator or viewer on Brain writes, and a non-member `not_found` on every function, the same as for a business that does not exist. [I]
13. `publish` validates the document with the typed model; the committed JSON Schema is generated from that model, and a stale file fails `make test`, naming the command that regenerates it (no new dependency). Null price, duration and hours stay "not known" in the document, never 0 or "closed"; compiling twice gives equal bytes. [U]
14. **`make demo-salon`** signs in (or signs up) the demo account, seeds the salon as that user through the services, publishes, and prints the sign-in details, the live version and the salon in Hebrew. A second run changes nothing and prints the same version. It refuses unless `APP_ENV` is `local` and both the Auth and database addresses are loopback, and says "run make up" when the stack is down. [I for the logic with a test user; the verifier runs it]
15. **`make demo-versions`** raises one price, publishes, shows the live price, rolls back, shows the old one, and restores the Brain. It prints each step in plain words, can be repeated, and says "run make demo-salon" when there is no salon. The demo account, opened in the web app, lists the salon. [I for the logic; the verifier runs it]
16. The demo data is a believable Hebrew salon based on "מספרת דנה" in the design canvas: about 15 services (all price kinds, one price not known), a full week with Saturday closed and a short Friday, three dated days in 2027 (holiday dates checked against a calendar), 3 or 4 staff, 6 policies including "no deposit", 8 FAQs, preferences. One policy topic is left out on purpose, so T108 has an unknown. [U: the file loads and compiles; the owner judges the Hebrew]

### Files likely touched
- `supabase/migrations/` (two new), `supabase/seed.sql` (comment only: it runs only on a new volume, so the demo is a command)
- `apps/api/src/aibos_api/modules/{brain,snapshots}/`, `modules/audit/service.py` (new enum values), `apps/api/tests/`
- `packages/domain-schemas/` (schema, demo salon data), `scripts/demo_salon.py`, `Makefile` (two targets, mypy path), `.prettierignore` if needed
- `tests/tenant-isolation/*`, `tests/integration/test_brain.py`, `test_snapshots.py`, `test_demo_salon.py`
- `docs/architecture/overview.md` (§2, §3, §5c), ADR-022 and a dated note in ADR-004, 005, 009 and 010, `docs/process/testing.md`, `.claude/skills/db-migration/SKILL.md` (steps 3, 4), `CLAUDE.md` (commands), `docs/design/README.md` (row 7: the Publish screen is T307)

### Tests
As marked above, each behaviour once at the lowest layer. No browser, contract or model tests: there is no route, screen or prompt.

### Review panel
- `reviewer`: always. `security-reviewer`: nine tenant tables, the first UPDATE and DELETE policies, a wider self-check, a local sign-in with a known password. `qa-reviewer`: `schema`; the granted branch and immutability must have tests that would fail. Then `verifier`. Not `eval-engineer` (no prompt) or `ux-reviewer` (no screen).

### Risks, invariants and what to read first
- Invariants 1, 2, 3, 6 and 13 (`docs/architecture/overview.md` §6). `receptionist` may import `snapshots`, never `brain`, so the document's types live in `snapshots`.
- **Never apply the migrations to the shared database**; build on throwaway ones. New `REGISTRY` entries use `absent_on={"real"}` while building and lose it in the window commit, or CI is red (T104 R10). `make demo-salon` can run for real only in that window, so the verifier checks 14 and 15 there, before the merge.
- A user transaction has 4 s in total and 3 s per statement; do not commit inside `user_session_scope`.
- Read: `.claude/skills/db-migration/SKILL.md`, `.claude/rules/{database,api}.md`, `docs/process/gotchas.md`, ADR-004, 005, 009, 010, 017, 019, 021, the `audit_events` migration, `modules/identity/businesses.py`, `tests/tenant-isolation/`.

### Questions for the owner
1. **Where does the owner press "publish" in Phase 1?** No row has it: T102 edits the salon, T105 answers from a published version, and the Publish screen is Phase 3. Without it an edit on screen never reaches the receptionist. Recommended: a plain publish button and the live version number in T102. T101 can start without the answer. **Answered 2026-12-02: yes, in T102.**

### Owner approval
Needed: yes (`schema`, `security`, and the seven decisions above) · Given on: 2026-12-02, by the owner in chat, for the brief as written

---

## Build log — written by `builder`

What was built · decisions and deviations from the brief · commands run and their result lines · not
done and open questions.

**Step 1 (migrations, ADR-022, tenant-isolation, DB tests).** Two migrations (`..200520_brain_tables`, `..200521_snapshots`): 7 Brain tables keyed `business_id` or `(business_id, id)`, `snapshots` `(business_id, id)` with unique `(business_id, version)`, `active_snapshots` keyed `business_id` with composite FK `(business_id, snapshot_id)`; no column grants; grants to `authenticated` only. Registry entries carry `grants` and `id_insert`; the matrix pins grants to the catalog and has the granted branch (no-WHERE update and delete reach only B's rows, because a WHERE hides A's rows through the SELECT policy and masks a broken UPDATE policy; checked by three mutations). Self-check: T5 positive (`PINNED_POLICIES`), `APPEND_ONLY` (T4a, T5a), 12 exactly-one-finding plants.
**Step 3 note, publish serialisation.** Publish and rollback of one business start with `select pg_advisory_xact_lock(hashtext('snapshots.publish'), hashtext(<business id text>))` (executable by `authenticated`; two-int key space, so it cannot clash with Procrastinate's one-key locks; waits inside the 3 s statement timeout). After it: `max(version)+1`, insert snapshot, `insert ... on conflict (business_id) do update` the pointer (works with SELECT, INSERT, UPDATE; covers the first publish), audit event. Proven in `test_snapshots.py` with two real transactions; the lock of one business does not block another. Do not use `SELECT ... FOR UPDATE` (needs UPDATE, no row on first publish).
**Deviations.** (1) Hours: the break lies strictly inside the hours; closing is 23:59 at the latest (review S3). (2) `published_by`, `updated_by`, `updated_at` are caller-written (no column grants, no trigger), so they are not evidence; `audit_events` is. (3) `snapshots.published_by` is `not null`, so a seed as `postgres` must name it. (4) Grants pin and granted branch replace T009's "needs its granted case" guard (same meaning, now exact). (5) `real` absent via `absent_on`; remove in the window commit.

**Step 2 (`brain`).** `models.py`: a frozen `*Data` model per table (refuses what the checks refuse; times are `"HH:MM"` text 00:00 to 23:59, dates 2020 to 2100, per the review) and `*Entry` for reads; `service.py`: `read_brain`, `create_entry`, `update_entry`, one table spec per kind, no per-table copies. Each write is one savepoint holding the statement and its audit event, so a refusal leaves nothing even if the caller carries on. Audit: `brain_entry.created` `{kind}`, `brain_entry.updated` `{kind, changed, fields}` (field names joined by `+`, cut at a whole name with `+more` over 64 characters).
**Decisions.** `update_entry` replaces all fields (a `None` becomes "not known"); an update that changes nothing writes nothing. `DuplicateEntry(kind, field)` is a plain exception, not an `AppError`: a `conflict` error code would change the OpenAPI contract, so T102 adds the code and maps it to 409. The Brain is read table by table, not as one snapshot of the database. Order is by content in byte order (hours: Sunday to Saturday, then dates).
**Also fixed.** `test_import_boundaries.py` anchored on an overview row step 1 reworded; `test_audit.py` pins the new values.

**Step 3 (`snapshots`).** `document.py` (typed v1 document, no Brain type), `compiler.py` (pure `compile_document`), `service.py` (`publish`, `rollback`, `get_live_snapshot`, `get_snapshot`, `list_snapshots`), `json_schema.py` (regenerate: `uv run --locked --all-packages python -m aibos_api.modules.snapshots.json_schema`; a unit test fails when `packages/domain-schemas/snapshot-v1.schema.json` is stale). Hash = SHA-256 of the compact, key-sorted, non-ASCII-escaped JSON (UTF-8); `size_chars` = its length in characters; reads re-hash the parsed `jsonb` and raise `SnapshotCorrupt` on a mismatch. Prices are text (`"180.00"`), no floats anywhere.
**Decisions.** "Nothing changed" compares with the LIVE hash; all refusals are reported together (`PublishRefused.reasons`, a plain exception like `DuplicateEntry`; T102 maps it). A lock wait over the 3 s statement timeout is a raw 57014 `OperationalError`, which the existing `get_user_session` already answers as 503 `database_unavailable` (proved through a real route); no new error code, so the OpenAPI contract is unchanged.
**Tests.** The races run through the real `publish` (a gate after `read_brain` holds the lock; the second publish is seen waiting in `pg_locks`); they fail with the lock removed. `publish_like` and its two race tests are gone. Also fixed: `HoursData` docstring.

**Step 4 (demo salon).** `packages/domain-schemas/demo-salon.he.json` (15 services, 7 policies, 8 FAQs, 4 staff, 3 dated days) loaded by `scripts/demo_salon.py` (`make demo-salon`, `make demo-versions`; logic in `seed_salon`, `run_versions`). Safety check first, then DB probe (catalog read), then sign-in; sign-up only in `salon`.
**Decisions.** (1) 7 policies, not 6: 8 topics minus `refunds`, so exactly one unknown (6 would leave two). (2) `salon` only adds what is missing and puts back the price of an interrupted `versions`, only in that exact state (file's service, only the price differing, equal to the raise); any other value is the owner's (end fix pass, below). (3) Hebrew is printed as stored (the owner checked the terminal); a Hebrew value sits on its own line or after an English label. (4) The only SQL of the script is the read-only `to_regclass` probe that tells "tables missing" from "stack down" before an account is made.
**Checks.** Unit `apps/api/tests/test_demo_salon.py`, integration `tests/integration/test_demo_salon.py`; both commands run on the shared stack stop with "does not have the Brain tables yet" and create nothing. Holidays checked on Hebcal.

**End fix pass (C1-C5, E1-E3, Q6-Q10).** C1 `snapshot-v1.frozen.json` (a changed shape needs a new `schema_version`); E1 `hide_input_in_errors`; E2 `Text` rules (Cf stripped, Cc refused, U+2028/9 line breaks, a stored row is read with `STORED` context, no migration); Q6 one test ties `Text.limit` to the catalog.
`versions` now starts from the salon as it is, restores that same value, stops without writing on unpublished edits, and puts live and price back on an error or Ctrl-C; a kill after the raise on an edited salon cannot be fully repaired without stored state (docstring). The safety check also refuses `?host=`-like query parts and `PGHOSTADDR`-like variables; the Auth client has `trust_env=False`; the JWKS fetch in `identity/_jwt.py` (urllib, honours `HTTP_PROXY`) is not touched.
Tests: C5/Q8 rollback waits behind a publish, Q7 two-business user, Q9 hash/size mismatch, Q10 both commands end to end (Auth mocked); each fails when the code it protects is broken.

---

## Review — one round

One heading per reviewer. The orchestrator fills Status after the fix pass (`fixed in <commit>`, `not
fixed`, `before pilot` or `dropped`).

The panel read this task in two parts: `security-reviewer` and `qa-reviewer` read step 1 at `5c8020e`; the end review
covers steps 2 to 4, and the whole diff for `reviewer`.

### Security, step 1 — `security-reviewer` (written down by the orchestrator from the report)

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| S1 | minor | `test_isolation_matrix.py`, `conftest.py` `id_insert`, self-check T3 | The "no id oracle" protection is opt-in: a table with a user-chosen `id` and no `id_insert` passes, and no rule says unique keys start with `business_id` | Plant `primary key (id)` on `faqs`: self-check `[]` | fixed in `01b064d`, `1d1a3df` |
| S2 | minor | `test_schema_self_check.py` `PINNED_POLICIES` | Pins hold the clauses, not the command or the set of policies | Re-create `business_members_select` `for all`: self-check `[]` (the matrix catches it) | fixed in `3011e85` |
| S3 | minor | `brain_tables.sql` hours | `closes_at = '24:00'` and `on_date = 'infinity'` are accepted, and the driver cannot read them | Insert one, then select it: `DataError` | fixed in `9cf741a` |
| S4 | minor | `test_isolation_matrix.py`, the attacks with no WHERE | They commit, and will run on the shared database after the window: a broken policy would delete every local business's rows | By reading | fixed in `1d1a3df` |
| N1 | note | `snapshots.sql` | `size_chars` is caller-written: raw SQL stored 20 MB as size 2 | Insert on a throwaway database | fixed in `9cf741a` |
| N2 | note | `BEFORE_PILOT.md` | "Before the Data API is enabled" names only `audit_events` | By reading | before pilot |
| N3 | note | step 3 | A publish waiting over 3 s must give a clean error | — | done in step 3 (503, tested) |
| N4 | note | text checks | A name of only U+200B is accepted | Insert it | covered by T077 in `BEFORE_PILOT.md` |

Verdict: ready, no blocker or major.

### QA, step 1 — `qa-reviewer` (written down by the orchestrator from the report)

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| Q1 | minor | `test_brain.py` | Text length limits are tested for one column only | Raise the FAQ answer limit to 2,000,000: all green | fixed in `2042d70` |
| Q2 | minor | matrix, `active_snapshots` | "Same answer for A's id as for a random id" is not tested for the pointer as a user | Scratch test: equal today, nothing pins it | fixed in `1d1a3df` |
| Q3 | minor | `test_brain.py` | "Same name, topic or weekday in another business is allowed" is caught only by a seeding error | `unique (name)`: `test_brain.py` green | fixed in `2042d70` |
| Q4 | minor | `test_snapshots.py` | The race tests used a copy of the publish steps | — | done in step 3 (`482ca62`) |
| Q5 | minor | `test_schema_self_check.py` T4a, T5a | No plant for a column-level UPDATE grant; T5a never runs for an `aibos_job` policy | By reading | fixed in `3011e85` |

Verdict: ready, no blocker or major.

### Code, whole diff at `e8735a3` — `reviewer` (written down by the orchestrator from the report)

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| C1 | minor | `snapshots/document.py`, `service.py`, `test_snapshot_document.py` | Nothing protects the published v1 shape: a changed model plus the regenerate command passes every test and makes stored snapshots unreadable (ADR-005) | Add a required field to `Employee`, regenerate: all green; a stored v1 then raises `ValidationError` | fixed in `f7bd87d` |
| C2 | minor | `demo_salon.py` `add_missing` | A stopped `demo-versions` is not repaired by `demo-salon`, which can even publish the raised price | Stop after step 2, run `demo-salon`: live is ₪140 | fixed in `1fff0ff` |
| C3 | minor | `demo_salon.py` versions | Any difference from the file counts as a stopped run: the owner's own edit of that service is overwritten and published | Set the price to 135 by hand, run `demo-versions` | fixed in `1fff0ff` |
| C4 | minor | `demo_salon.py` `refusal` | `?host=` or `?hostaddr=` in the database URL gets past the loopback check | `postgresql://u:p@127.0.0.1/x?host=db.example.com`: no refusal | fixed in `cb110c3` |
| C5 | minor | `test_snapshots.py` | The lock in `rollback` has no test | Delete it: all green | fixed in `c57e5a3` |

Verdict: ready, no blocker or major. All 16 criteria met so far; 14 and 15 wait for the real run.

### Security, steps 2 to 4 — `security-reviewer` (written down by the orchestrator from the report)

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| E1 | minor | `model_config` in `brain/models.py`, `snapshots/document.py`, `snapshots/service.py` | An uncaught `ValidationError` puts salon text in the log | A bad `LocationData` in a scratch route: the phone number is in the traceback | fixed in `89c035b` |
| E2 | minor | `brain/models.py` text rules | Invisible and control characters reach the immutable document and later the prompt | Publish a name with tag characters, ESC, U+2028 | fixed in `7c7ddcc`; corrects N4 above (T077 covers only the business name) |
| E3 | minor | `demo_salon.py` `refusal`, httpx client | Besides C4: `PGHOSTADDR`, `PGSERVICE`, `?service=` and proxy variables send the connection elsewhere | `HTTP_PROXY` set: the proxy receives the sign-in | fixed in `cb110c3` |
| E5 | note | `create_entry`, `publish` | No cap on the number of entries | By reading | board note, T102 |
| E7 | note | T105 | Which fields may steer the model; who reads a snapshot for a customer | — | board note, T105 |

Verdict: ready, no blocker or major. S1 to S4 and N1 are confirmed fixed.

### QA, steps 2 to 4 — `qa-reviewer` (written down by the orchestrator from the report)

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| Q6 | minor | `test_brain_models.py`, `LENGTH_LIMITS` | The models' length limits and the database's are not tied together | Raise `EmployeeData.name` to 200: all green | fixed in `7c7ddcc` |
| Q7 | minor | `test_snapshots.py`, `test_brain.py` | The services' own `business_id` filter is untested: a member of two businesses could reach B's row through A's id | Drop the filter: all green | fixed in `c57e5a3` |
| Q8 | minor | `test_snapshots.py` | As C5 | As C5 | fixed in `c57e5a3` |
| Q9 | minor | `snapshots/service.py` `_full` | `SnapshotCorrupt` is untested | Disable the check: all green | fixed in `6d257cd` |
| Q10 | minor | `test_demo_salon.py` | No test runs the printing or either command's success path, nor that `demo-versions` never signs up | Make `show_salon` raise: all green | fixed in `1fff0ff` |

Verdict: ready, no blocker or major; 36 of 43 mutations caught, the rest are Q6 to Q10.

---

## Verification — written by `verifier` (full track only)

Per acceptance criterion: the command or steps, and the output lines that prove it.

Run on the merge window (shared local stack, owner's app untouched), 2026-12-03. Before: 4 users, 2 businesses, 0 snapshots. After: 5 users (the demo account), 3 businesses (the salon); the owner's 4 users and 2 businesses unchanged. The demo password is not written here.

**Criteria 1-5 (tenant isolation), pass.** `uv run --locked --all-packages pytest tests/tenant-isolation -rs -q` on the shared database: `557 passed in 217.61s`, no skips. User, business, snapshot, service and audit counts identical before and after the run (`5|3|12|15|97`).
**Criterion 5 for real, pass.** Demo account (owner) under role `authenticated` with its JWT subject, SQL on the real database: `UPDATE snapshots`, `DELETE FROM snapshots`, `TRUNCATE snapshots` each `ERROR:  42501: permission denied for table snapshots`; snapshot count still 12.
**Criterion 3 (other user), pass for reading.** Another existing user, same method: 0 rows of the salon in `businesses`, `snapshots`, `services`, `active_snapshots`, `audit_events`; `UPDATE services` and `DELETE FROM services` on the salon: `UPDATE 0`, `DELETE 0`; the salon still has 15 services.
**Criteria 6-9, 11, 12 (integration), pass.** `pytest tests/integration/test_brain.py test_snapshots.py test_demo_salon.py -q`: `59 passed in 49.10s` (throwaway databases).
**Criteria 7, 13, 16 (unit), pass.** `pytest apps/api/tests/test_brain_models.py test_snapshot_document.py test_demo_salon.py -q`: `190 passed in 2.30s`.
**Criterion 10 on real data, pass.** v1 before: `1|ad983c3b...|md5(document)=4f022bf2963f692d501df5a5aab7a0eb`; after `make demo-versions` (and after 11 more runs and 2 interrupts) the same hash and md5. Step 3 printed `Published version 2. Live now says: ₪140. (Version 1 is kept, untouched.)`; v2 hash `b661ccef...` differs.
**Criterion 11 on real data, pass.** `4. Rolled back to version 1. Live now says: ₪120.` Second run `Published version 3`, later runs 4 to 12: no number reused. Audit: `snapshot.published` and `snapshot.rolled_back` rows present; no snapshot row changed.
**Criterion 14, pass with one wording note.**
- `make demo-versions` before any salon: `There is no demo salon yet. Run:  make demo-salon   first.`, users still 4.
- First `make demo-salon`: `Done. Added 46 entries (0 were already there). The live version is 1.`, sign-in block, Hebrew as stored.
- Second run: `Everything was already in place. Nothing was changed. The live version is 1.`; body identical (diff empty); counts of snapshots, audit events, services and users equal before and after (`1|53|15|5`).
- Refusals, one command each, counts `5|12|97` before and after:
  - `APP_ENV=production make demo-salon`: `Stopped: ... APP_ENV is not 'local'. Nothing was done.`
  - `DATABASE_URL=<local>?host=db.example.com make demo-versions`: `The database address has extra settings (host) ... Nothing was done.`
  - `PGHOSTADDR=10.0.0.5 make demo-salon`: refused, same ending.
- "Stack down, run make up" not exercised: I may not stop the stack (the integration test covers it, passes).
**Criterion 15, pass.** Steps 1 to 5 as above, repeatable (12 runs). Web app: demo account signed in at http://127.0.0.1:3000/sign-in, `/businesses` lists "מספרת דנה, סלון שיער, בעלים" (`tasks/evidence/T101/businesses-list-he.jpg`); signed out afterwards, back on the sign-in page.
**Stopped half way.**
- Ctrl-C (SIGINT delivered after step 1, and after step 4): `Stopped. Run the same command again: it picks up where it left off.`; live v1, price 120 both times.
- `kill -9` after step 4 (before the restore): live v1, price left at 140. `make demo-salon` then printed `An earlier run of demo-versions stopped half way: put the price of תספורת אישה back.`, price 120, live v1. Matches the docstring.
- Not caught: an interrupt between publishing v2 and the rollback (the window is milliseconds).
**Criterion 16, owner to judge the Hebrew.** 15 services (fixed, from, on consultation, one price not known), Saturday closed, short Friday, 3 dated days in 2027, 4 staff, 7 policies including no deposit, `Refunds: not in the salon`, 8 FAQs.

**Unlisted things tried.** (1) Signed in to the web app with the demo account while the script's own address `127.0.0.1` is used; works. (2) Another user's UPDATE and DELETE on the salon's rows: 0 rows, data intact.

**Definition of done.** Not exercised by me: `make verify` (builder and CI), contract and build stages. Nothing found failing.

**Confusing as a user (for the builder).**
- Hours show `closed` in English next to Hebrew notes, and labels are English with Hebrew values on their own line (as the brief decided).
- `Getting here: ` has a trailing space.
- Ctrl-C says "picks up where it left off", but the script has already put everything back; "nothing needs fixing" would be clearer.
- A rerun of `demo-versions` after a rollback creates v3 with the same content (hash) as v2, because "nothing changed" compares with the live version only; version numbers grow by one per run (12 now).

---

## Outcome — written by the orchestrator

- Pull request: #88. All 16 criteria verified; the owner judges the Hebrew (criterion 16).
- After the verifier: the Ctrl-C message no longer says the run "picks up where it left off" (it puts everything back).
- Accepted: each `make demo-versions` run adds one version, because "nothing changed" compares with the live version.
- Added to `BEFORE_PILOT.md`: the Data API entry also names the Brain and snapshot tables (N2).
- Passed on to T102, T105 and T108 as board notes (E5, E6, E7, C1, N1 to N3 of the code review).
- Docs changed: ADR-022 (and notes in ADR-004, 005, 009, 010), overview, testing, db-migration skill, design README row 7.
