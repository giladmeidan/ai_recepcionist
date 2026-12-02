# Task board

What is open, and what is done. Only the orchestrator edits this file.
Route and exit criteria: [dev plan](../docs/plan/mvp_dev_plan.md) · Rules: [workflow](../docs/process/workflow.md) ·
Work we chose to leave for later: [BEFORE_PILOT](BEFORE_PILOT.md)

States: `todo` → `planned` → `building` → `review` → `verifying` → `done` · `blocked` (say why) · `dropped` (say why)
Track: `fast` or `full` (workflow, "Two tracks") · Tags: `schema` `security` `ai` `ui` `owner` `paid` `spike`

**Current phase: 1 — Walking skeleton.** Phase 0 closed on 2026-12-02: the owner ran its demo and accepted it.
**In progress:** T101 (verifying). **Next up:** T102 and T105, after T101.

## Waiting on the owner

| What | Needed for | Status |
|---|---|---|
| Anthropic API key in root `.env` as `ANTHROPIC_API_KEY`, and a monthly spend limit | T104 onward (Phase 1) | key done 2026-12-01 (root `.env`; copied by the orchestrator into T104's worktree only); monthly spend limit not confirmed |
| WhatsApp-first (ADR-021, product plan v1.2): keep the public web chat link (T308, RC-6) in the MVP beside WhatsApp, or move it to Later? | Phase 3 scope | open |
| A Meta developer app with a WhatsApp test number, for the M2 demo (free; T314 confirms) | T314, T318, T313 (Phase 3) | not needed yet |
| GitGuardian: mark incidents 42404184, 42549701 to 42549704 and 41732732 as false positives (test values and names, no real secret) | Quiet pull requests; the check is not required | open |
| Look at the screens that have no canvas design: T063 (`tasks/evidence/T063/`), T092 (`tasks/evidence/T092/verifier/shots/`), T075 (`tasks/evidence/T075/`) | Their look; best done in the Phase 0 demo | open |

## Phase 1 — Walking skeleton

Regrouped on 2026-12-02 (owner): one task is one thing the owner can try. The eight core tasks that were left are four.

| ID | What the owner can do when it is done | Track | Tags | Depends on | Touches | Status |
|---|---|---|---|---|---|---|
| T101 | **The Brain exists.** A realistic demo salon is seeded, published as an immutable snapshot, and rolled back (was T101 + T103) | full | `schema` `security` | — | `supabase/migrations`, `modules/brain`, `modules/snapshots`, `packages/domain-schemas`, `tests/tenant-isolation` | verifying |
| T102 | **Fill in the salon's details** (services, prices, hours, staff, policies) on plain edit screens, through the Brain API, and **publish** them: a plain publish button and the live version number (was T102 + T060) | full | `ui` `security` | T101 | `modules/brain`, `apps/web`, `packages/api-contracts`, `tests/tenant-isolation`, `tests/e2e` | todo |
| T105 | **Chat with the receptionist** in a playground, in Hebrew: it answers from the snapshot, says when it does not know, takes a message or hands off, and shows the facts and tools it used (was T105 + T106 + T107 + T082 + T083) | full | `ai` `schema` `security` `ui` | T101 | `modules/receptionist`, `modules/tools`, `modules/llm`, `supabase/migrations`, `apps/web`, `packages/api-contracts` | todo |
| T108 | **Judge it.** `make eval` with about 30 Hebrew salon cases and a baseline, then the demo and the schema retro (was T108 + T109) | full | `ai` `owner` | T102, T105 | `packages/eval-datasets`, `Makefile`, `scripts/`, `docs/runbooks` | todo |

**T101 and T105 both hold the migration slot**, one after the other. T102 may run beside T105 until T105's playground page,
which waits for T102 (both change the sidebar).

### Notes the briefs must take in

The old rows' texts, unchanged.

**T101**

- **Was T101:** Brain schema v0 + RLS + demo-salon seed; **from ADR-021:** channel-neutral, no table or field
  describes one channel; from T009: register each table in the tenant-isolation `REGISTRY`; build the matrix's
  granted UPDATE/DELETE branch with the first table that grants them, including "B's update matches 0 rows";
  widen rule T5 beyond the literal `true` (`using (1 = 1)` and `business_id is not null` pass today, T009
  security S10) **From T052:** a tenant table whose own primary key a user may choose has the `businesses.id`
  oracle (23505 on another business's id): give the key a server default and leave it out of `authenticated`'s
  INSERT column grant (T052's pattern, db-migration skill step 3), or record why not. The first table with
  UPDATE/DELETE grants restores an executable update/delete policy test on the `aibos_api` path (lost with
  `rls_probe`, T052 QA Q9). **From T010 (security S4, optional):** an `APPEND_ONLY = {"public.audit_events"}`
  self-check rule (no UPDATE, DELETE or TRUNCATE grant for a non-owner, no UPDATE, DELETE or ALL policy) with
  one plant; a Brain table with column grants joins `COLUMN_GRANT_TABLES` (rule T4r) on purpose.
- **Was T103:** Snapshots: compile, publish, roll back

**T102**

- **Publish button** (owner, 2026-12-02): a plain button and the live version number, owner role only, over T101's
  `publish`; without it an edit never reaches T105's receptionist. Gates, diffs and the full screen stay in T307.
- **From T101:** `DuplicateEntry` and `PublishRefused` are plain exceptions: add the error codes and map them (409 and a
  typed refusal), or they are a 500. Build the delete function with its audit action. Cap the number of entries per kind
  (security E5). Tell the owner on the employee form that customers may hear the notes. `update_entry` is last write
  wins; `updated_at` is returned if an expected value is wanted (code N1). Policy topics are add-only (code N3).
- **Was T102:** Brain API and plain edit forms. **From T073:** with a second page under `businesses/[id]/`,
  `AppSidebar` computes `aria-current` from the path; a client-side link between two such pages does not run
  the layout again, so the sidebar could keep an old name and a page's error state would show inside it (R2);
  decide how the stacked sidebar collapses on a phone as items are added (351 px tall today, UX-4; **from
  T075:** 395 px in English at 320 px, where the header takes three rows)
- **Was T060:** Tenant-isolation route walk beyond path parameters (T009 security S7): also walk query, body
  and header parameters typed `UUID` or named `*_id`, and list WebSocket and Mount routes instead of dropping
  them; moved from Phase 0 (2026-11-29): it matters once the Brain API adds routes with query and body IDs
- From `BEFORE_PILOT.md`, trigger T102: T093 and T074.

**T105** — build it in steps: conversation core, tools, streaming, playground.

- **From T101:** only `tone`, `greeting`, `topics_to_avoid` and `handoff_rules` may steer the model; the rest of the
  snapshot goes into the prompt as delimited data (security E7). A customer without a member session needs a narrow
  principal pinned to one business and snapshot, never the service role. "Facts used" needs a section name plus an
  optional id: `location`, `preferences` and `business` have no row id. Compare `size_chars` with real input tokens and
  correct the 60,000 limit.
- **Was T105:** Conversation core v0; **from ADR-021:** the turn interface takes a channel kind and an
  optional contact and returns a structured reply (plain-text parts, choice lists, no markup), see the dev
  plan row; from T017: if it adds the first streaming (SSE) route, decide that route's error declaration.
  FastAPI puts the app-level `default` `ErrorEnvelope` under the route's own media type, so
  `apps/api/tests/test_openapi.py` fails it: declare the JSON error body explicitly and update the checker and
  `.claude/rules/api.md` (T017 Code #2)
- **Was T106:** Tool framework v0: `take_message`, `handoff_to_human` (**from ADR-021:** the contract names no
  channel) **From T010 (security S1, S2):** `audit.record`'s payload check is a format guard only (ASCII
  codes, no spaces); phone numbers, transliterated names and many token formats pass. Each new `record` caller
  passes enum values, ids, counts and flags only, and its `security-reviewer` checks what goes in. Any member
  (a `viewer` included) can insert a well-formed event at the database; `record` is the only writer while
  PostgREST is off.
- **Was T107:** Chat playground
- **Was T082:** Wire the real `LLMPort` and the database sink into `app.py` and the worker with the first
  caller (T105). N2: a public customer chat has no member session, so the sink needs its own principal there,
  never the service role. N4: decide whether a non-`LLMError` from a backend is wrapped so its text cannot
  reach a caller. Under an anyio cancel scope the sink's write after a cancel must not itself be cancelled
- **Was T083:** Streaming on the port (with T107): a `stream()` method with its own budget, cost and record
  path; replay coverage for a mid-stream error event, a streamed `tool_use` and a streamed 4xx/5xx (T104 E3)

**T108**

- **Was T108:** Eval harness v0 and about 30 Hebrew salon cases
- **Was T109:** Skeleton demo and schema retro

Dropped: T110, the free-tier voice sanity check (2026-12-01, ADR-021: WhatsApp first, voice moves to Phase 5).

## Later phases

Phases 2 to 5 are sketched in the dev plan and get their rows here when each phase starts (`plan-phase` skill), merged to the
same size as Phase 1's. New IDs outside a phase's own numbers continue from T097.

## Done

How each task went is in its task file and pull request.

| ID | Task | Merged |
|---|---|---|
| T001 | Repo tooling | 2026-11-27, pull request #2 |
| T002 | Local stack | 2026-11-28, pull request #3 |
| T004 | Web skeleton | 2026-11-28, pull request #6 |
| T003 | API skeleton | 2026-11-28, pull request #7 |
| T012 | Contract pipeline | 2026-11-28, pull request #10 |
| T014 | API database session | 2026-11-28, pull request #12 |
| T015 | Web edge cases | 2026-11-28, pull request #14 |
| T005 | CI | 2026-11-28, pull request #13 |
| T018 | Web follow-ups from T015 | 2026-11-28, pull request #16 |
| T011 | Job queue spike | 2026-11-28, pull request #18 |
| T006 | Spike: RLS from FastAPI | 2026-11-28, pull request #19 |
| T016 | API import-boundary check | 2026-11-28, pull request #20 |
| T017 | Truthful error contract | 2026-11-28, pull request #21 |
| T007 | Identity API | 2026-11-28, pull request #23 |
| T021 | Secret scan fails on a shallow clone | 2026-11-28, pull request #25 |
| T022 | Flaky correlation-ID test | 2026-11-28, pull request #26 |
| T030 | Identity API resilience | 2026-11-28, pull request #27 |
| T028 | Identity web | 2026-11-28, pull request #28 |
| T020 | Stack access surface | 2026-11-28, pull request #29 |
| T019 | Job queue in the dev database | 2026-11-28, pull request #30 |
| T033 | Job business scope | 2026-11-28, pull request #33 |
| T039 | Stack hardening as `supabase_admin` | 2026-11-28, pull request #32 |
| T008 | Business workspace (migration and API) | 2026-11-28, pull request #34 |
| T024 | One URL, one page | 2026-11-28, pull request #35 |
| T044 | API engine refuses a login running as another role | 2026-11-28, pull request #37 |
| T034 | Runnable worker | 2026-11-28, pull request #38 |
| T009 | Tenant-isolation harness (part A) | 2026-11-29, pull request #39 |
| T050 | `tzdata` declared as a dependency | 2026-11-29, pull request #36 |
| T035 | Evidence files are unedited command output | 2026-11-29, pull request #43 |
| T023 | Tooling and gate hardening (with T026, T032, T058) | 2026-11-29, pull request #47 |
| T031 | Sign-up (WS-1) | 2026-11-29, pull request #49 |
| T052 | Drop `rls_probe`, throwaway-DB fixture hardening, `businesses.id` oracle (with T057) | 2026-11-29, pull request #51 |
| T053 | Worker shutdown, concurrency and runtime failure | 2026-11-29, pull request #54 |
| T063 | Design tokens and app shell (dark only) | 2026-11-29, pull request #56 |
| T010 | Audit module, append-only `audit_events` | 2026-11-29, pull request #58 |
| T036 | User-transaction deadline | 2026-11-29, pull request #60 |
| T067 | `make start` | 2026-11-29, pull request #62 |
| T049 | Shared-stack test reliability (with T059, T062) | 2026-12-01, pull request #64 |
| T047 | Job tenant security (with T045, T048) | 2026-12-01, pull request #65 |
| T046 | Business workspace web, part A: the businesses list and the read-only dashboard | 2026-12-01, pull request #68 |
| T068 | Server-side bounds behind the user-transaction deadline | 2026-12-01, pull request #69 |
| T070 | Queue retry clock | 2026-12-01, pull request #71 |
| T104 | `LLMPort`: Claude adapter, fake, record and replay, `llm_calls`, cost cap | 2026-12-01, pull request #73 |
| T076 | Job principal everywhere | 2026-12-01, pull request #76 |
| T072 | Create-business page | 2026-12-01, pull request #77 |
| T013 | E2E harness (Playwright), `make e2e` in CI | 2026-12-02, pull request #80 |
| T029 | Password recovery, part A: request and emailed link | 2026-12-02, pull request #81 |
| T092 | Password recovery, part B: link callback, new password, sign-in link, e2e journey | 2026-12-02, pull request #82 |
| T073 | App-shell sidebar, and the way back to the businesses list | 2026-12-02, pull request #83 |
| T075 | Account and sign-out on every signed-in page; the language switch keeps the create form | 2026-12-02, pull request #84 |
| T096 | Faster CI: the gate in five parallel legs, 9 min 25 s down to 3 min 36 s | 2026-12-02, pull requests #86 and #87 |
