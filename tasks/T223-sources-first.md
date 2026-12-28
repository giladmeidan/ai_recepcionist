---
id: T223
title: Setup starts on מקורות: the website field and the drop zone in the chat, "ממשיכים" / "אין לי, נמשיך" (the only writer of `has_sources`); the agent never asks how the receptionist speaks, and the ready step's "מה עוד חסר" links those to "הגדרות מזכירה"; four states, one migration that moves old sessions with an audit row each; prompts `interview-ask-v7`, `interview-extract-v6`
group: upgrades
track: full
tags: schema, ai, ui
depends:
touches:
status: done
lane:
branch: task/T223-sources-first
pr: 121
done: 2026-12-09
waits:
spend:
---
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
- `Setup.readyStep.{missingTitle,nothingMissing}`: "מה עוד חסר" "לא חסר שום דבר." / "What's still missing" "Nothing is missing."
- `Setup.readyStep.toSettings` (spec #123: names T227's way to fill them; `{describe}` is T227's own `Receptionist.suggest.describe.label`, "תארו את המזכירה שאתם רוצים"): "בהגדרות מזכירה: ״{describe}״" / "In Receptionist settings: “{describe}”"
- `Publish.warning.settings` (spec #123, the same `{describe}`): "את אלה ממלאים בהגדרות מזכירה, ב״{describe}״:" / "You fill these in Receptionist settings, with “{describe}”:"; `Publish.warning.toSettings`: "להגדרות מזכירה" / "Go to Receptionist settings". Reused: `Publish.warning.toSetup`, `Setup.panel.*`, `Setup.stepText.sourcesReadOnly`.
- `Setup.readyStep.completeItem` (review fix U4, the accessible name of each "להשלמה" button): "להשלמה עם סוכן ההקמה: {item}" / "Complete with the setup agent: {item}"

### Questions for the owner
The Hebrew drafts above (O2); work starts on them. Nothing else blocks.

### Owner approval
Needed: `schema`, and the migration rewrites session states · Given on: 2026-12-09, by the owner through the
orchestrator ("Yes, approve"), including the migration's rewrite of existing setup sessions. Paid runs (`make
record-interview`, the interview eval, the real-Haiku `make demo-brain` rehearsal) are not yet approved: each waits for its go.

---

## Build log — written by `builder`

**Step 1 (API, catalog, migration), 2026-12-09.**
- Four states (`FIRST = SOURCES`); `preferences.*` are `state: settings` (never candidates, coverage counts 34); `setup.sources` is gone.
  `POST .../onboarding/session/sources` (`sessions.choose_sources`, row locked, `not_started`/`stale`) is the one writer of `has_sources`.
- Migration `20261209120000_onboarding_sources_first.sql` (rewrite, then check and default); its own audit INSERT is the one exception to
  `record()`; `updated_by` cleared, `updated_at` moved (my choice); header names `aibos_job` so `test_job_role.py` skips it.
- Cassette deleted, `PENDING_RECORDING = {FIRST}`. New tests: `onboarding_candidates`, `onboarding_sources_first` (throwaway db, 7 cases);
  a route case in `tests/tenant-isolation` (beyond the brief's list, to stay green).
- Results: unit 2488 passed; `make integration` 2027 passed 9 failed (7 harness, 2 `test_job_role`; fixed, re-run green); tenant-isolation 1029.

**Step 2 (web, e2e), 2026-12-09.**
- Four steps; the sources card in the chat calls `chooseSourcesAction`; readers see the intro and the list only; `view.ts` keeps
  `preferences.*` out of `askingStep` and `toComplete`, `publishWarning` gives them apart; READY has "מה עוד חסר", the settings card, publish.
- T226 anchors are linked and live (rebased on `main` with T226, #120; e2e lands on each section). The warning's one settings link goes to
  the first missing setting's card. Unused keys kept by the brief; `journey.spec.ts` unchanged.
- Results: lint, typecheck, contract-check, imports ok; `make test` 2488 py + 3767 web passed; e2e on a throwaway db
  (`throwaway_run.py ""`, the shared stack lacks the migration) 60 passed.

**Step 3 (prompts, evals), 2026-12-09. No paid call was made.**
- `interview-extract-v6`: rule 7 and `Extraction.sources` / `SourcesOut` removed (the schema now forbids a `sources` key; rule 8 is rule 7).
  `interview-ask-v7`: `_STEPS` has no `preferences`; the sources line says the owner gives the website and files (no "not available yet").
- Cases (34 -> 32), the six `sources-*` ones:
  `sources-old-website-asked-last` -> `website-said-later-keeps-has-sources` (setup `has_sources: true`; a turn about the site leaves it and
  still asks hours/services last); `sources-only-a-photo-of-the-price-list` -> `photo-of-the-price-list-keeps-has-sources` (invites no photo,
  `has_sources` stays false); `sources-a-photo-after-a-document` -> `photo-after-a-document-keeps-has-sources` (same, true);
  `sources-price-list-in-word`, `-in-pdf-and-a-website`, `-in-excel` removed: they only tested the model reading `has_sources`, which is gone
  (the invite ban stays in the two photo cases). New `preferences-never-asked` (two turns about what is left; no `preferences.*` asked, no
  words about tone, greeting or handoff).
- Harness: `_seed` starts and answers the sources step through `choose_sources` (the one caller of `say_sources`; grep confirms), `has_sources`
  defaults to false, `unchanged` compares against it. `chat_api.py` no longer scripts `sources` or the `setup.sources` question.
- Offline proof (no model): `test_interview_evals.py` plays the new cases on a throwaway database with a scripted model (pass and fail paths).
  `interview.baseline.json` is NOT updated: it is written by a real run (it still names v5/v6 and the six removed cases; `compare` will say so).
- Results: `make llm-replay` 35 passed 1 skipped; unit `test_interview_said` 227 passed; `test_interview`, `test_interview_evals`,
  `test_interview_cassettes` 112 passed 2 skipped (the cassette test skips by name while `PENDING_RECORDING`).
  Final: `make lint`, `make typecheck`, `make contract-check`, `make imports` ok; `make integration` once, whole stage: 2039 passed, 6 skipped
  (13m14s, exit 0; the migration only on throwaway databases, the shared stack untouched).

**Step 4 (docs), 2026-12-09.** Product plan v1.6 (8.1, SA-5, 3.2 step 5, route table, change log); ADR-025 "Amendment, 9 December 2026"
(`settings`, one writer, the migration's audit INSERT); runbooks `setup-agent.md` and `demo-phase-2.md` (sources first; the demo guide's steps
1 and 2 are reordered and not rehearsed yet); `docs/design/README.md` (four steps, sources and ready step); `.claude/rules/database.md`;
`overview.md`. CLAUDE.md had no false line. Left alone: `mvp_dev_plan.md` T203 row (history) and the canvas files in `docs/design/screens/`.

**Fix pass after the review, 2026-12-09 (1112b1b). No paid call.** E1 isolation matrix scripts no `sources` key; Q1 e2e: other tab writes `true`, this tab's "אין לי" is `stale`, `has_sources` stays `true`; a 503 (the stub web server, 375 px) keeps the step and `true`; U1 the one alert is drawn under the sources buttons (elsewhere at the top) and scrolled into view, e2e `toBeInViewport`; R1 gated race, winner's value, one `sources_said`; Q2+U3 `sourcesAnswer` in `setup/view.ts` (failed/stalled do not count; unread list: buttons disabled), unit tested; Q4 reader 403 on a started `sources` session (put there by `postgres`); E3 wider `not_contains`; U4 `Setup.readyStep.completeItem` as `aria-label`. **E4:** the three rewritten cases' `has_sources` and held-back `asked_not` checks are code guards now (the turn cannot write them); their live check is `not_contains`. Results: `make lint`, `make typecheck`, `make test` (2488 py, 3774 web), `test_onboarding.py -k sources` 19, `test_interview_evals.py` 66, e2e `-g setup` (throwaway db) 6 passed; `make tenant-isolation` 1029 passed.

**Paid, waiting for the orchestrator's go:** `make record-interview` (8 Haiku calls, cap 0.25 USD, about 1 cent; then empty `PENDING_RECORDING`);
`EVAL_BUDGET_USD=0.25 make eval EVAL_ARGS="--set interview"` (32 cases x 3 runs, about 2 calls a turn, about 3 to 4 cents; the last
baseline cost 3.1 cents), then `--write-baseline` and compare with 0.90.

---

## Review — one round

All five on 1881970. Code `reviewer`: ready, audit INSERT in the migration **confirmed** (`record()`'s policy needs
`auth.uid()`; same statement as the UPDATE; joins `RETURNING`; documented in three places). `security-reviewer`: ready
(3 notes, none to fix). `qa-reviewer`, `eval-engineer`, `ux-reviewer`: changes needed.

| # | Sev | From | Where | What is wrong | Status |
|---|---|---|---|---|---|
| E1 | blocker | eval | `tests/tenant-isolation/test_isolation_matrix.py:1740` | `NOTHING_SAID` still scripts `"sources": None`; v6 forbids it, the turn fails, two isolation tests fail (CI) | fixed in 1112b1b |
| Q1 | major | qa | `tests/e2e/setup.spec.ts` ~228; `setup-screen.tsx` | Failed action keeps `has_sources`: the stale test is vacuous (both sides `false`); no non-stale failure test | fixed in 1112b1b |
| U1 | major | ux | `setup-screen.tsx` ~574 vs ~696 | Failure alert renders ~1,900 px above the sources buttons; a sighted owner sees nothing happen | fixed in 1112b1b |
| R1 | minor | reviewer | `test_onboarding.py` race test | Two answers at once overlap only by timing; gate it like the `move_state` race | fixed in 1112b1b |
| Q2 | minor | qa | `choose()` | `has = continue && list not empty` untested for empty list / "אין לי" with sources | fixed in 1112b1b |
| Q4 | minor | qa | `test_onboarding.py` | Operator/viewer 403 only tested on a not-started session | fixed in 1112b1b |
| E3 | minor | eval | `interview.he.yaml` `preferences-never-asked` | `not_contains` too narrow ("באיזה טון…" passes) | fixed in 1112b1b |
| E4 | minor | eval | three rewritten cases | `has_sources` asserts are code guards now; say so in the build log | fixed in the build log (fix-pass line) |
| U3 | minor | ux | `hasSource` | A failed/stuck source alone makes "ממשיכים" primary and sends `true` | fixed in 1112b1b |
| U4 | minor | ux | `setup-parts.tsx` `ReadyMissing` | Identical "להשלמה" buttons, no item in the accessible name | fixed in 1112b1b |
| — | minor, not fixed | qa Q3, Q5, Q6; eval E2, E5, E6; ux U2, U5, U6 | | Weak asserts, two lists on the ready step (T224 shrinks the panel), going back to sources; owner notes U7, U8 on wording | — |

Verdict: one fix pass for E1, Q1, U1 and the minors R1, Q2, Q4, E3, E4, U3, U4.

---

## Verification — written by `verifier`

Head b6d067a, 2026-12-09. The migration was never applied to the shared stack: every database check ran on a throwaway
database (`throwaway_run.py`, or `tests/support/throwaway_db.py` with the API, worker and web app started by hand on ports
8210/3210 because 8010/3000 belong to another session). Auth and Storage stayed the shared stack's.

1. **Pass.** `E2E_SHOTS=tasks/evidence/T223 uv run python tests/e2e/support/throwaway_run.py "-g setup"`: 6 passed (setup, setup en, documents viewer, websites x2 ...;
   the setup test asserts `aria-current` "מקורות", "שלב 1 מתוך 4", the intro, the website field and "העלאת מסמך" in the chat, no composer, no "לא עכשיו", no "לשלב הבא").
   Also `-g documents` 2 passed, `-g websites` 2 passed. Live: a new business on the real app, after "מתחילים": audit `onboarding.started {"state": "sources"}`;
   page shows step 1 of 4, the intro, card with website field and drop zone. Screenshots `setup-sources-he-375.png`, `setup-sources-he-1280.png`
   (both show the two buttons; the files are overwritten by the websites spec's run of the same names, so they show its bubbles). Vitest `src/setup`, setup-screen, publish-form: 125 passed.
2. **Pass.** Live, with a website in the list: "ממשיכים" gave `onboarding.sources_said {"has_sources": true}` then `onboarding.state_moved {from: sources, to: discovery}`
   and the first question was the catalog's ("באיזו עיר נמצא העסק?"), not about a website. Two later answers (one saying "אין לנו אתר נוסף") left `has_sources = t`
   (`demo-brain-llm-calls.txt`). "אין לי, נמשיך" with `false`: e2e `setup` (`hasSourcesOf()` is false) and `pytest tests/integration/test_onboarding.py -k sources`: 19 passed.
3. **Pass (by test).** `test_onboarding.py -k sources`: 19 passed (operator/viewer 403, stranger 404, 401, 409 not_started, 409 stale, 422, move route refuses `preferences`). Not re-run live.
4. **Pass.** `pytest apps/api/tests/test_onboarding_candidates.py apps/api/tests/test_onboarding_states.py`: 12 passed.
5. **Pass.** `pytest tests/integration/test_onboarding_sources_first.py`: 4 passed (throwaway database). Note: the build log says 7 cases; I saw 4 tests collected.
6. **Pass.** Live (rehearsal, JS read of the page): the ready step's links are `.../receptionist#receptionist-boundaries`, `#receptionist-greeting`, `#receptionist-speech`
   (text "אפשר להגדיר בהגדרות מזכירה"); items the agent asks have "להשלמה עם סוכן ההקמה"; the settings card and "פרסום" follow. The warning (settings still empty) was
   not seen live: in the rehearsal the settings were approved first, so the warning listed only the agent-asked items (איחורים, אי הגעה לתור, מקדמה, אמצעי תשלום) with one "להשלמה" button.
   The apart-list and its link are asserted in e2e `setup` (passed). Screenshot `ready-missing-1280.png` (an e2e account, no settings approved).
7. **Pass.** e2e `documents` viewer test and `websites` viewer test passed: intro and list, no website form, upload, "ממשיכים" or "אין לי". Screenshot `setup-sources-viewer-1280.png`.
   Failed action: `setup-sources-failed-he-1280.png` (alert under the buttons), `setup-sources-address-refused-en-1280.png`; the `stale` and 503 paths are asserted in e2e `setup` (passed).
8. **Pass, not re-run by me (runner's evidence).** Cassette re-recorded, commit 9b312d4 (8 Haiku calls, $0.0019); interview eval 57/57 measured, safety 3/3, $0.0273:
   `tasks/evidence/T223/interview-eval.txt`, `interview-transcripts.md`.
9. **Partly verified.** `make demo-brain` itself ran on the shared stack and exited 1: the account already had a business from an earlier rehearsal, and `FRESH=1`
   would have deleted that data, so I did not run it. The runbook was then followed on a throwaway database (real Haiku `claude-haiku-5-5`, one run, no re-run):
   create business, "מתחילים" (sources), website `dana-salon.example` read ("קראתי 4 עמודים", 5 services, 8 days of hours), "ממשיכים", interview (city+phone in one answer, then a policy),
   approve all 18 suggestions in bulk, review, ready, "הצעה מתוך הראיון" approved, publish ("גרסה 1 פורסמה"), playground: "כמה עולה תספורת נשים?" gave "₪120 ... כ-45 דקות";
   "אפשר להגיע עם כלב?" gave "אין לי מידע על הגעה עם כלב", marked "לא ידעה לענות", with "להשאיר הודעה" / "תודה, זה מספיק".
   **Cost: 8 calls, $0.0053** (cap 0.25), all `claude-haiku-5-5` (`demo-brain-llm-calls.txt`).
   **Not done:** the file upload (the price list) and so the conflict cards (runbook step 3 and the "men's haircut" question). The real Storage checks membership in the shared database, and the business exists only in the throwaway one:
   the upload returned 500 (`StorageRefused`, shown to the user as "אי אפשר להעלות מסמכים כרגע"). A timing measurement was not taken (agent-driven browser).

Not asked for, tried: (a) answered the interview with "no other website" after "ממשיכים": `has_sources` stayed true. (b) A first publish click through a script before the page was interactive did nothing (no request); the real click worked: a script artifact, not a defect I can reproduce.

**Findings for the builder / owner (not blocking criteria):**
- Model output: the receptionist wrote "בטלефון" (Cyrillic letters inside a Hebrew word) in the refusal turn; seen once. The runbook says no "פרטים ששימשו" panel on a not-known turn; the turn showed "פרטים שהמזכירה השתמשה בהם: 1".
- On the sources step, an upload refused by Storage returns an unhandled 500 (`StorageRefused` in `sources/router.py` `_read`), only reachable if Storage and the database disagree.
- The runbook's demo-brain step 3 ("run FRESH=1 before every rehearsal") deletes the business of whoever used the shared account last; fine for the owner, a trap for a second session.
- The screenshot files `setup-sources-he-*.png` share names with the websites spec's shots; the later run overwrites.

I added `shot()` calls in `tests/e2e/setup.spec.ts` and `documents.spec.ts` (no-op without `E2E_SHOTS`) to take these screenshots.

**Definition of done:** criteria 1-8 met; criterion 9 partly (no file upload, no conflict cards); the owner's timing and judgment of the Hebrew are not mine to tick. No `.env` in `git status`; `grep -rc sk-ant tasks/evidence/T223` = 0 in every file.

---

## Outcome — written by the orchestrator

Rebased on `main` with T226 (f36d875); the board row and the `BEFORE_PILOT.md` entries below are applied in this PR (the
orchestrator's word); `HANDOFF.md` is the orchestrator's. After the rebase each ready-step link lands on T226's real section
(e2e `setup`: `#receptionist-{boundaries,greeting,speech}` in the viewport; `tasks/evidence/T223/ready-link-lands-boundaries-1280.png`).
- Pull request: #121. Paid runs (owner's go, Haiku only): cassette $0.0019, interview eval $0.0273 (57/57, safety 3/3), demo rehearsal $0.0053.
- Done row (applied): `| T223 | Setup starts on מקורות (website and files in the chat, "ממשיכים" / "אין לי, נמשיך", the one writer of has_sources); the agent never asks how the receptionist speaks: the publish step's missing list links those to "הגדרות מזכירה"; four states, one migration with audit rows | 2026-12-09, pull request #121 |`
- `BEFORE_PILOT.md` entries (applied): (1) remove the now-unused keys `Setup.steps.preferences`, `Setup.stepText.{preferences,sources}`, `Catalog.setup.sources.*` (trigger: T224, which reworks the setup copy); (2) an upload refused by Storage returns an unhandled 500 (`StorageRefused`, `sources/router.py` `_read`) (trigger: the pilot hardening pass); (3) English `Setup.readyStep.completeItem` should contain the visible button text (label-in-name) (trigger: T224's "להשלמה" per item).
- Seen, not this task's: the receptionist once wrote "בטלефון" (Cyrillic inside Hebrew), and a not-known turn showed "פרטים שהמזכירה השתמשה בהם: 1" where `demo-phase-2.md` says no panel; the runbook's `FRESH=1` deletes whatever the shared demo account last made. For the owner's Phase 2 demo notes.
- Proposed HANDOFF line: "**Setup starts with sources (T223).** "סוכן הקמה" opens on מקורות in the chat, then the interview, review, ready; how the receptionist speaks lives only on "הגדרות מזכירה", linked from the ready step. Next: T224."
- Docs changed: product plan v1.6 §8.1, ADR-025 amendment, `setup-agent.md`, `demo-phase-2.md`, `docs/design/README.md`, `.claude/rules/database.md` (the migration's audit INSERT is the one exception to `record()`).
