# Task board

What is open, and what is done. Only the orchestrator edits this file.
Route and exit criteria: [dev plan](../docs/plan/mvp_dev_plan.md) · Rules: [workflow](../docs/process/workflow.md) ·
Work we chose to leave for later: [BEFORE_PILOT](BEFORE_PILOT.md)

States: `todo` → `planned` → `building` → `review` → `verifying` → `done` · `blocked` (say why) · `dropped` (say why)
Track: `fast` or `full` (workflow, "Two tracks") · Tags: `schema` `security` `ai` `ui` `owner` `paid` `spike`

**Current phase: 2 — Setup agent and knowledge.** Phase 0 closed on 2026-12-02. Phase 1 (Walking skeleton) closed on 2026-12-04: the owner said it is done.
**In progress:** nothing is being built. The migration slot is free. **Next up:** T203 (full track: its brief needs the owner's yes).

## Waiting on the owner

| What | Needed for | Status |
|---|---|---|
| Anthropic API key in root `.env` as `ANTHROPIC_API_KEY`, and a monthly spend limit | T104 onward (Phase 1) | key done 2026-12-01 (root `.env`; copied by the orchestrator into T104's worktree only); monthly spend limit not confirmed |
| WhatsApp-first (ADR-021, product plan v1.2): keep the public web chat link (T308, RC-6) in the MVP beside WhatsApp, or move it to Later? | Phase 3 scope | open |
| A Meta developer app with a WhatsApp test number, for the M2 demo (free; T314 confirms) | T314, T318, T313 (Phase 3) | not needed yet |
| GitGuardian: mark incidents 42404184, 42549701 to 42549704 and 41732732 as false positives (test values and names, no real secret) | Quiet pull requests; the check is not required | open |
| Look at the screens that have no canvas design: T063 (`tasks/evidence/T063/`), T092 (`tasks/evidence/T092/verifier/shots/`), T075 (`tasks/evidence/T075/`) | Their look; best done in the Phase 0 demo | open |
| Read the draft Hebrew of the salon's details screens: the questions at the end of `tasks/T102-salon-details.md` (the receptionist's name is decided, T097), and the four new policy labels of T098 (בדיקת רגישות, שוברי מתנה, החזרת מוצרים, בעלי חיים) | Wording only; nothing waits for it | open |
| Read the receptionist's Hebrew: the page "שיחת ניסיון" and its replies ("Hebrew that sounds odd" in `tasks/T105-receptionist-chat.md`), best while trying it | Wording only; nothing waits for it | open |
| Read the Hebrew of "המוח העסקי" and of the sample suggestions (T201): is "חשוב במיוחד" on three of the four groups too much; "מה הוצע" or "מה שהוצע"; what the page says about where suggestions come from when there are none; the new tab, number and search words of T213 (`Details.tabs`, `stats`, `search`) | Wording only; nothing waits for it | open |
| May every team member, a viewer included, try the receptionist and read the others' test chats? Built: yes; one line to change | Before anyone can be invited (WS-6) | open |
| Phase 2: approve each task's brief; yes or no to write grants for the job role (T206); a price list and a website to try with; read the setup agent's Hebrew. The list: `docs/plan/phase-2-plan.md`, section 4 | T201 to T212 | each when its task starts |

## Phase 1 — Walking skeleton

Closed on 2026-12-04. Every task is done.

Regrouped on 2026-12-02 (owner): one task is one thing the owner can try. The eight core tasks that were left are four.

| ID | What the owner can do when it is done | Track | Tags | Depends on | Touches | Status |
|---|---|---|---|---|---|---|

The migration slot is free.

Dropped: T110, the free-tier voice sanity check (2026-12-01, ADR-021: WhatsApp first, voice moves to Phase 5).

## Phase 2 — Setup agent and knowledge

Planned on 2026-12-04 (owner): the dev plan's twelve sketched tasks are seven, each one thing the owner can try. The owner's
decisions for the phase, why the tasks were merged this way, and **the notes each brief must take in**:
[Phase 2 plan](../docs/plan/phase-2-plan.md), section 2.

| ID | What the owner can do when it is done | Track | Tags | Depends on | Touches | Status |
|---|---|---|---|---|---|---|
| T203 | **Be interviewed.** Start setup, answer in Hebrew, watch the Brain fill beside the chat with a readiness number and what is still missing; close the browser and carry on later; publishing warns about missing critical facts (was T203 + T204 + T205, with the requirement catalog) | full | `schema` `security` `ai` `ui` | T201 (done) | `supabase/migrations`, `apps/api`, `apps/web`, `packages/domain-schemas`, `packages/api-contracts`, `packages/eval-datasets`, `tests` | todo |
| T206 | **Upload a price list.** From "מוח עסקי" or the setup chat; suggestions appear with the file, the page and the quoted words (was T206 + T208, with half of T210) | full | `schema` `security` `ai` `ui` | T201, T203 | `supabase`, `apps/api`, `apps/workers`, `apps/web`, `packages/eval-datasets`, `pyproject.toml`, `tests` | todo |
| T207 | **Have the website read.** Give the address; the agent reads the owner's domain only and says in the chat what it found (was T207, with half of T210) | full | `security` `ai` | T206 | `apps/api`, `apps/workers`, `apps/web`, `packages/eval-datasets`, `scripts`, `Makefile` | todo |
| T209 | **Settle a disagreement.** When two sources, or a source and an approved fact, differ, see both values with their quotes and dates and pick one (was T209, with part of T202) | full | `ai` `ui` | T206 (T207 for the demo's case) | `apps/api`, `apps/web`, `packages/eval-datasets` | todo |
| T211 | **Set how the receptionist speaks.** "הגדרות מזכירה" with the agent's suggestions for tone, greeting, languages, topics to avoid and when to hand off (was T211) | full | `ai` `ui` | T203 | `apps/api`, `apps/web`, `packages/eval-datasets` | todo |
| T212 | **Judge it and run the Brain demo.** `make eval` on the whole extraction and interview set against the thresholds, the review of all the phase's screens, and the demo, timed against 30 minutes (was T210's thresholds + T212) | full | `ai` `owner` | all | `packages/eval-datasets`, `scripts`, `Makefile`, `docs/runbooks` | todo |

Order: T201 (done) → T203 → T206 → T207 → T209 → T212. T211 may run beside T206 or T207, and T209 beside T211, when their briefs
list disjoint files. T201, T203 and T206 each write a migration, one at a time.

## Later phases

Phases 3 to 5 are sketched in the dev plan and get their rows here when each phase starts (`plan-phase` skill), merged to the
same size as Phase 1's. New IDs outside a phase's own numbers continue from T099.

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
| T108 | Judge it: light evals with a baseline, `make demo`, the schema retro | 2026-12-04, pull request #91 |
| T097 | One name for the receptionist: "המזכירה", and "המזכירה הדיגיטלית" to customers | 2026-12-04, pull request #92 |
| T098 | Four more policy topics, and the owner's schema-retro decisions | 2026-12-04, pull request #93 |
| T201 | Review suggested facts on "מוח עסקי": every fact with its source, approve, edit, reject or approve many at once, undo of the owner's own changes | 2026-12-05, pull request #95 |
| T213 | A calmer "מוח עסקי": tabs, folded suggestions, one facts section at a time, search | 2026-12-05, pull request PRNUM |
