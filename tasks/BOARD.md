# Task board

What is open, and what is done. Only the orchestrator edits this file.
Route and exit criteria: [dev plan](../docs/plan/mvp_dev_plan.md) · Rules: [workflow](../docs/process/workflow.md) ·
Work we chose to leave for later: [BEFORE_PILOT](BEFORE_PILOT.md)

States: `todo` → `planned` → `building` → `review` → `verifying` → `done` · `blocked` (say why) · `dropped` (say why)
Track: `fast` or `full` (workflow, "Two tracks") · Tags: `schema` `security` `ai` `ui` `owner` `paid` `spike`

**Current phase: 1 — Walking skeleton.** Phase 0 closed on 2026-12-02: the owner ran its demo and accepted it.
**In progress:** T108 (owner's yes on 2026-12-04). **After it:** the Phase 1 demo, then the approved schema-retro fixes, before any Phase 2 task builds on the data model.

## Waiting on the owner

| What | Needed for | Status |
|---|---|---|
| Anthropic API key in root `.env` as `ANTHROPIC_API_KEY`, and a monthly spend limit | T104 onward (Phase 1) | key done 2026-12-01 (root `.env`; copied by the orchestrator into T104's worktree only); monthly spend limit not confirmed |
| WhatsApp-first (ADR-021, product plan v1.2): keep the public web chat link (T308, RC-6) in the MVP beside WhatsApp, or move it to Later? | Phase 3 scope | open |
| A Meta developer app with a WhatsApp test number, for the M2 demo (free; T314 confirms) | T314, T318, T313 (Phase 3) | not needed yet |
| GitGuardian: mark incidents 42404184, 42549701 to 42549704 and 41732732 as false positives (test values and names, no real secret) | Quiet pull requests; the check is not required | open |
| Look at the screens that have no canvas design: T063 (`tasks/evidence/T063/`), T092 (`tasks/evidence/T092/verifier/shots/`), T075 (`tasks/evidence/T075/`) | Their look; best done in the Phase 0 demo | open |
| Read the draft Hebrew of the salon's details screens: five questions at the end of `tasks/T102-salon-details.md`, first of all one name for the receptionist ("המזכירה" there, "פקידת הקבלה הדיגיטלית" on the home page) | Wording only; nothing waits for it | open |
| Read the receptionist's Hebrew: the page "שיחת ניסיון" and its replies ("Hebrew that sounds odd" in `tasks/T105-receptionist-chat.md`), best while trying it | Wording only; nothing waits for it | open |
| May every team member, a viewer included, try the receptionist and read the others' test chats? Built: yes; one line to change | Before anyone can be invited (WS-6) | open |

## Phase 1 — Walking skeleton

Regrouped on 2026-12-02 (owner): one task is one thing the owner can try. The eight core tasks that were left are four.

| ID | What the owner can do when it is done | Track | Tags | Depends on | Touches | Status |
|---|---|---|---|---|---|---|
| T108 | **Judge it.** A light `make eval` (15 to 20 Hebrew cases, a baseline, $1 cap), `make demo`, and the schema retro as proposals (was T108 + T109). Brief: `tasks/T108-judge-it.md` | full | `ai` `owner` | T102, T105 (done) | `packages/eval-datasets`, `Makefile`, `scripts/`, `docs/runbooks`, `docs/architecture` | building |

The migration slot is free.

### Notes the briefs must take in

The old rows' texts, unchanged.

**T108**

- **From T101:** a schema change after the retro that a stored v1 snapshot does not fit needs `schema_version` 2 with its
  own types, not a regenerated v1 (`snapshot-v1.frozen.json` fails otherwise). The demo salon leaves the refund policy and
  the price of hair extensions unknown on purpose.
- **From T105:** Haiku's first answer to "a person, please" is usually an empty `handed_off` with no tool call; the one
  correction rescued it every time, so measure `held_back`, calls per turn and false claims under `answered`. One
  conversation per case; `run_turn(..., extra_sinks=...)` gives the call records. In notes for the team it often assumes the
  customer is a woman. Real transcripts to start the cases from: `tasks/T105-receptionist-chat.md`. `make demo` opens
  `/businesses/<id>/playground`.
- **Was T108:** Eval harness v0 and about 30 Hebrew salon cases (now 15 to 20; owner, 2026-12-04)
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
| T101 | The Brain exists: typed Brain tables, immutable snapshots, publish and roll back, the Hebrew demo salon | 2026-12-03, pull request #88 |
| T102 | Fill in the salon's details and publish them: the Brain API, the Hebrew edit screens, the publish button with the live version | 2026-12-03, pull request #89 |
| T105 | Chat with the receptionist in a Hebrew playground: answers from the pinned version, takes a message, hands off, shows its facts and actions | 2026-12-03, pull request #90 |
