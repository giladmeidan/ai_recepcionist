# T223 — Setup starts with your website and files; the receptionist's settings live on their own screen

| | |
|---|---|
| Phase | Outside the phases: Setup UX (owner, 2026-12-09), spec `docs/plan/setup-ux-plan.md` §3.7, §4 |
| Track | `full` |
| Tags | `schema`, `ai`, `ui` |
| Depends on | — (T224 and T225 depend on this) |
| Branch | `task/T223-sources-first` |
| Status | see `tasks/BOARD.md` |

## Brief — written by `planner`

### Goal
The setup opens on מקורות (website and files, in the chat), then interviews, and never asks how the receptionist speaks:
those three requirements are set on "הגדרות מזכירה", which the publish step links to (spec owner decisions 1 and 4).

### In scope
- **States (spec §4.1):** `created → sources → discovery → review → ready`, `FIRST = SOURCES`, `may_move` unchanged.
  `preferences.*` get `state: settings`; `AskedIn` gains `SETTINGS`, loses `PREFERENCES`; assert `{AskedIn} - {SETTINGS}
  <= {OnboardingState}`; `candidates_of` never picks `settings`, coverage counts them (34); regenerate the schema; contracts.
- **One writer of `has_sources` (§4.2):** new `POST /v1/businesses/{id}/onboarding/session/sources` `{has_sources: bool}`,
  writers only, from `sources` only (compare-and-set as `move_state`): sets it (`onboarding.sources_said` if changed) and
  moves to `discovery` (`onboarding.state_moved`) in one transaction; the only caller of `say_sources`. The turn stops
  writing it (`said.Plan`, `interview._write`); `setup.sources` goes (`status.py`, `question.py`, `prompts.TOPICS`).
- **One migration:** check narrowed to the four, default `'sources'`; `preferences → review`; `discovery` with no
  `onboarding_messages` row → `sources`; the rest stay; per moved session one `onboarding.state_moved {from, to,
  migration: true}` row, by the migration's own documented INSERT (Risks).
- **Prompts:** `interview-ask-v7` (`_STEPS` loses `preferences` and "website not available yet"); `interview-extract-v6` (rule 7, `Extraction.sources` go).
- **Sources step:** in the chat, the opening and intro lines, today's `SourcesPanel` as one card where the open question
  goes, then "ממשיכים" (primary once the list holds a source; sends `has_sources = list not empty`) and "אין לי, נמשיך"
  (`false`). No composer, "לא עכשיו" or header "לשלב הבא" here; `StepNote`'s sources case goes.
- **Ready step (§3.7):** "מה עוד חסר", critical first, folding like the panel's list, each with its fix: agent-asked →
  "להשלמה עם סוכן ההקמה" (to `discovery`); waiting → "מוח עסקי"; `preferences.*` → "הגדרות מזכירה" at
  `#receptionist-boundaries` (handoff_rules), `#receptionist-greeting`, `#receptionist-speech` (tone): **grep
  `components/receptionist-*.tsx` on `origin/main` for the ids; without T226, link the page top (say so in the build
  log).** Then `Receptionist.setupCard`'s card (moved from the old step) and publish. The warning (here and "מוח עסקי"):
  `publishWarning` gives `preferences.*` apart (`settings`) with that link; `toComplete`, `stepToComplete`, `askingStep`
  never send them to the interview; only `settings` missing → no "להשלמה".

### Out of scope
Spec §2, §3.1–3.6 (chapters, clean chats, thinking stages, end cards, "להשלמה" asking the clicked item, the smaller panel:
T224); §5 (T225); auto-start (the "מתחילים" card stays); removing unused locale keys; `scripts/demo_*.py` (set no state).
**Must not touch** (T226/T227): `components/receptionist-*.tsx`, `onboarding/preferences.py`, the `/receptionist` route,
`receptionistPath()`, keys `Receptionist.setupCard.{text,link}` (read-only use is fine). `messages/{he,en}.json`: add keys only.

### Steps
1. **API, catalog, migration** (`db-migration` skill; on a throwaway database only); mark the cassette `PENDING_RECORDING`.
2. **Web and e2e.** Each step: its changed tests, lint, typecheck green; at the end `make test`, `make e2e` once.
3. **Prompts, evals.** Then **paid, on the orchestrator's go only**: `make record-interview` (8 Haiku calls, cap 0.25 USD),
   clear the mark; `make eval EVAL_ARGS="--set interview"` (`claude-haiku-5-5`, `EVAL_BUDGET_USD` ≤ 1.00) vs 0.90.
4. **Docs:** product plan §8.1, v1.6; ADR-025 amendment; runbooks `setup-agent.md`, `demo-phase-2.md` (sources first);
   `docs/design/README.md` (D4: four steps); `.claude/rules/database.md` (the audit exception). `make integration` once.

### Acceptance criteria
1. A new business, after "מתחילים", is on `sources` (`onboarding.started {state: sources}`): "מקורות" 1 of 4, the intro,
   the website field and drop zone inside the chat, no composer. (integration, vitest, e2e `setup`, `websites`)
2. "אין לי, נמשיך" sets `has_sources = false` and moves to `discovery` (both audit events; then a catalog question);
   "ממשיכים" with a source sets `true`; no later interview answer ("יש לנו אתר") changes it. (integration, vitest, unit)
3. The action writes nothing, no audit row, for: operator/viewer 403, stranger 404, signed out 401, not started 409
   `not_started`, not in `sources` 409 `stale`, bad body 422; the move route refuses `preferences` (422). (integration)
4. `candidates_of` never returns `preferences.*` or `setup.sources` in any state, even with discovery done; the D2
   hold-back follows the action's `true`; coverage total 34; schema matches. (unit, new `test_onboarding_candidates.py`)
5. Throwaway db, a session per old state: `preferences → review`, `discovery` without a turn → `sources`, others kept; one
   `state_moved` row (`migration: true`, null actor) per moved session only; check, default. (new `test_onboarding_sources_first.py`)
6. The ready list links `preferences.handoff_rules` to "הגדרות מזכירה" (anchor or top), an agent-asked item to "להשלמה",
   a waiting one to "מוח עסקי"; card and publish follow. The warning lists `preferences.*` apart with that link, and with
   only those missing offers no "להשלמה"; `toComplete`/`stepToComplete` never pick them. (vitest, e2e `setup.spec.ts`)
7. An operator or viewer sees the sources intro and list, no website form, upload or buttons. A failed action shows
   today's alert, `has_sources` unchanged; `stale` reads the session again. (vitest, e2e `documents` viewer test)
8. A new eval case: `preferences.*` never asked; the six `sources-*` cases rewritten or removed (a line each in the build
   log); the harness starts in `discovery`; the set passes 0.90; the cassette re-recorded, replaying. (eval: paid)
9. `make demo-brain` rehearses by the updated runbook. (verifier; real Haiku calls: orchestrator's go)

### Files likely touched
- `apps/api/src/aibos_api/modules/onboarding/{states,status,sessions,router,interview,said,prompts,question}.py`, `brain/catalog.py`,
  `packages/domain-schemas/salon-template{,.schema}.json`, `packages/api-contracts/*`, `supabase/migrations/<new>.sql`;
  `apps/web/src/{setup/view,setup/actions,api/onboarding}.ts`, `src/components/{setup-screen,setup-parts,publish-form,
  business-dashboard}.tsx` and tests, `messages/{he,en}.json`; `apps/api/tests/test_{onboarding_states,brain_catalog,
  interview_said,onboarding_candidates}.py`, `tests/integration/test_{onboarding,interview,interview_cassettes,
  onboarding_sources_first}.py` and `cassettes/interview/`, `tests/e2e/{setup,documents,websites,journey}.spec.ts`,
  `packages/eval-datasets/interview.{he.yaml,baseline.json}`, `scripts/interview_evals.py`; Step 4's docs.

### Tests
The layer named in each criterion; e2e in he and en at 375 and 1280 px.

### Review panel
`reviewer` (always; confirms the audit-row choice) · `security-reviewer` (new write route, `audit_events` written outside
`record`, uploads in the chat) · `qa-reviewer` (`schema`, `ai`: a failing test per data move and refusal) · `eval-engineer`
(`ai`: two prompt versions, rewritten cases) · `ux-reviewer` (`ui`: new step layouts, RTL, readers).

### Risks, invariants and what to read first
- **Audit from the migration:** `record()` needs a caller session with `auth.uid()` and membership; a migration is SQL as
  `postgres` (BYPASSRLS) with neither, and a Python backfill is a deploy step of its own. So it inserts `record`'s five
  columns, actor null (allowed since T206), a payload within `record`'s format rules, commented as the one exception.
- **Data is rewritten:** needs the owner's explicit yes (db-migration skill). Invariants: the model never moves the state
  or writes `has_sources`; mutations audited; `UserSessionDep`; RTL; no hard-coded strings; a prompt change gets its eval.
  Read: spec §3.7, §4, §7; ADR-025; `docs/design/README.md`, `screens/Setup.dc.html` (no design for the new card or list).

### Strings (drafts for the owner, spec O2; new keys only)
- `Setup.sourcesStep.intro`: "נתחיל ממה שכבר כתוב: אתר העסק, מחירון או מסמך אחר. אקרא אותם, ואחר כך אשאל רק מה שחסר." /
  "Let's start with what's already written: the website, a price list or another document. I'll read them, then ask only what's missing."
- `Setup.sourcesStep.{continue,none,moving}`: "ממשיכים" "אין לי, נמשיך" "ממשיכים…" / "Continue" "I don't have any, go on" "Continuing…"
- `Setup.readyStep.{missingTitle,nothingMissing,toSettings}`: "מה עוד חסר" "לא חסר שום דבר." "אפשר להגדיר בהגדרות מזכירה" / "What's still missing" "Nothing is missing." "You can set it in Receptionist settings"
- `Publish.warning.{settings,toSettings}`: "את אלה מגדירים בהגדרות מזכירה:" "להגדרות מזכירה" / "You set these in Receptionist settings:" "Go to Receptionist settings". Reused: `Publish.warning.toSetup`, `Setup.panel.*`, `Setup.stepText.sourcesReadOnly`.

### Questions for the owner
The Hebrew drafts above (O2); work starts on them. Nothing else blocks.

### Owner approval
Needed: `schema`, and the migration rewrites session states · Given on: 2026-12-09, by the owner through the
orchestrator ("Yes, approve"), including the migration's rewrite of existing setup sessions. Paid runs (`make
record-interview`, the interview eval, the real-Haiku `make demo-brain` rehearsal) are not yet approved: each waits for its go.

---

## Build log — written by `builder`

**Step 1 (API, catalog, migration), builder, 2026-12-09.**
- Built: `OnboardingState` = created, sources, discovery, review, ready (`FIRST = SOURCES`); `AskedIn` = discovery, settings; the
  three `preferences.*` are `state: settings` (template and regenerated schema); `candidates_of` lost its `has_sources`
  parameter and the `setup.sources` insertion and skips `settings`; coverage still counts 34. `setup.sources` is gone from
  `prompts` (`SOURCES_QUESTION`, `TOPICS`) and `question.py` (a not-started business has no open question: `FIRST` asks nothing).
- New `POST .../onboarding/session/sources` (`sessions.choose_sources`): `SELECT ... FOR UPDATE` where `state = 'sources'`
  (refusal `not_started` / `stale`, as a move), `say_sources`, then the move, one transaction; body `StrictBool`, extra forbidden.
  `say_sources` stays as the helper it calls (also seeded by `scripts/interview_evals.py`). `said.Plan.has_sources` and the write in
  `interview._write` are gone; `Extraction.sources` is still parsed and ignored (prompts are step 3).
- Migration `20261209120000_onboarding_sources_first.sql`: rewrite first (one CTE: update + audit insert), then check and default.
  Audit rows by its own INSERT (actor null, `{from,to,migration:true}`), commented as the one exception to `record()`.
  `updated_by` is cleared and `updated_at` moves on a moved session (my choice; the brief is silent).
- Cassette: `interview_first.json` deleted and `PENDING_RECORDING = {FIRST}` (the gotcha's way: a file that exists while pending
  fails). Its test's `Salon.play` now starts the session and answers the sources step first. No real call was made.
- Tests: unit `test_onboarding_states`, new `test_onboarding_candidates`, `test_interview_said`; integration `test_onboarding`
  (the action, its refusals, roles), `test_interview` (a `Rig.begin()` helper starts in discovery through the action; new check
  that a turn never sets `has_sources`), new `test_onboarding_sources_first` (migration on a throwaway db, 7 old-state cases).
- Beyond the brief's file list (needed to keep stages green): `tests/tenant-isolation/test_isolation_matrix.py` (a route case for
  the new action; the move case now runs sources to discovery) and `scripts/interview_evals.py` (`_seed` moves to discovery after
  `start_session`; the rest of the harness is still step 3). The migration's header names `aibos_job` so `test_job_role.py`'s
  planted builds skip it (they skip every file that does, as T203's, which it depends on).
- Commands: unit `pytest apps/api/tests apps/workers/tests packages/api-contracts/tests` 2488 passed 1 skipped; `make lint`,
  `make imports`, `make contract-check` ok; mypy (src, tests, tests/integration, tests/tenant-isolation) clean; `make integration`
  ran once (2027 passed, 9 failed: the 7 harness cases and 2 `test_job_role`, both fixed, re-run 55 + 112 passed);
  `make tenant-isolation` 1029 passed after the route case. `make typecheck` fails in `apps/web` only (step 2).
- Not done in step 1, by design: web, prompts v7/v6, the rest of the harness, docs, the cassette recording.

**Step 2 (web, e2e), builder, 2026-12-09.**
- Built: four steps (`STEPS`); the sources card in the chat (intro, `SourcesPanel`, "ממשיכים" primary once the list is not empty, "אין לי, נמשיך")
  calling `chooseSources` -> `POST .../onboarding/session/sources` (`chooseSourcesAction`; `moveState` and it share `refusableWrite`); no composer, "לא עכשיו"
  or header "next" there; `StepNote` keeps review and ready only. Readers: intro, `sourcesReadOnly`, the list, no form, upload or button. A failed action
  uses today's alert; `stale` refreshes. `view.ts`: `askingStep` null for `preferences.*`, `toComplete` skips them, `publishWarning` gives `settings` apart,
  `settingsAnchor`; `SOURCES_QUESTION` removed. READY: "מה עוד חסר" (`ReadyMissing`, critical first, folds after 8), then the settings card, then publish.
- T226 anchors: ON `origin/main` (f36d875, `receptionist-profile.ts` `groupId`: `receptionist-{speech,greeting,boundaries}`); linked per requirement
  (`handoff_rules` boundaries, `greeting`, `tone` speech). This branch does not hold T226's page, so the anchors resolve only after the merge.
- Decisions: the publish warning's one "הגדרות מזכירה" link goes to the card of the first setting missing. `business-dashboard` needed only its step count
  (four). `journey.spec.ts` needed no change (a new business lands on the "מתחילים" card, no session). No screenshots taken. `chat_api.py` untouched
  (still scripts `Extraction.sources`, ignored until step 3). Unused keys (`Setup.steps.preferences`, `stepText.{sources,preferences}`) kept by the brief.
- Tests: vitest `view` (steps, `settings`, anchors, `toComplete`), `setup-screen` (stepper, sources card both roles, ready list), new `api/onboarding` and
  `setup/actions`; e2e `setup` (stale sources answer, ready fixes, warning with settings only), `documents`, `websites` updated.
- Commands (all in this worktree): `make lint`, `make typecheck`, `make contract-check`, `make imports` ok; `make test` 2488 py + 3767 web passed. `make e2e`
  could not run on the shared stack (the migration is not on it): `uv run python tests/e2e/support/throwaway_run.py ""` ran the whole suite on a
  throwaway database, 60 passed (2.7m). CI runs `make e2e` as is.

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

---

## Verification — written by `verifier`

---

## Outcome — written by the orchestrator

- Pull request:
- Added to `BEFORE_PILOT.md`:
- Docs, rules or skills changed because of what we learned:
