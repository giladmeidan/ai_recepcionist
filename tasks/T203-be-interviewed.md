---
id: T203
title: Be interviewed: "סוכן הקמה" asks in Hebrew, records each answer with the owner's words and an undo, readiness and "עדיין חסר" beside the chat, resume later, a publish warning for missing critical facts (ADR-025)
group: phase-2
track: full
tags: schema, security, ai, ui
depends: T201 (done). Holds the migration slot until it merges
touches:
status: done
lane:
branch: task/T203-be-interviewed
pr: 98
done: 2026-12-06
waits:
spend:
---
# T203 — Be interviewed

| | |
|---|---|
| Phase | 2 — Setup agent and knowledge (was T203 + T204 + T205, with the requirement catalog of D1) |
| Track | `full` |
| Tags | `schema` `security` `ai` `ui` |
| Depends on | T201 (done). Holds the migration slot until it merges |
| Branch | `task/T203-be-interviewed` |
| Status | see `tasks/BOARD.md` |

## Brief — written by `planner`

### Goal
The owner opens "סוכן הקמה", answers in Hebrew, and sees each answer recorded in the Brain beside the chat, with an undo, a readiness number and "עדיין חסר"; they can leave and carry on later, and publishing warns about missing critical facts. Delivers Phase 2 exit criterion 1 and D6's warning; T206, T207 and T211 build on its session, catalog and chat.

### In scope
- **Salon template as data** (SA-5): the requirement catalog. Entry: `id` · `tier` (`critical`, `useful`) · `group` (the meter's categories) · `state` (which step asks it) · `depends_on` · `applies_if` (a named predicate or `field == value`, no expression language) · `satisfied_by` (Brain fields, or a named check from a closed list, such as "every service has a price") · `source_usually_answers` · text keys for the question hint and "why we ask". It walks the twelve policy topics (retro P4), location, each weekday open or closed, services with price and duration, staff, handoff rules, greeting.
- **`coverage(brain, nones, open suggestions, catalog)`**: pure, never stored (D1). Per requirement `answered`, `none`, `waiting` (an open suggestion covers it), `missing`, `not_applicable`; readiness and per-group counts; ranked candidates. It lives in `brain` (with the catalog), so `onboarding` now and `snapshots` at T307 can read it; rejected: in `onboarding`, which `snapshots` may not import.
- **"Owner said none"** (retro P1, option C): a tenant table owned by `brain`, outside the snapshot: kind, field (null = the whole section), entry id (null for one-row kinds and sections), quote, who, when. Written only from `proposals/owner.py` through the Brain's write file; undo deletes it; an audit event each way. A value in the Brain wins over a none.
- **Session** (`onboarding`): `onboarding_sessions` (one per business; `state` as product plan 8.1; skipped requirement ids; whether the owner has a website or price list) and `onboarding_messages` (owner text, agent reply, asked requirement, ids of what was recorded, failure code).
- **The turn**, two calls through `LLMPort`, none inside a transaction: `interview-extract` (structured) turns the owner's message into facts and nones, each with the owner's quote; code validates and writes; coverage again; code takes the top three candidates; `interview-ask` (streamed) picks one and words it. Rejected: one call, since the candidates depend on what the answer just recorded, so it could ask again what was just answered.
- **Setup screen** `/businesses/<id>/setup`, sidebar "סוכן הקמה"; the warning on the publish button of "מוח עסקי".
- **Paperwork, owner approves:** ADR-025 "requirement catalog over the typed Brain; coverage is computed" (with the none record and decision 1); product plan v1.3: SA-2, SA-5 and 12.4 wording, BB-3 and the 9.1 `knowledge_facts` row to Later, the three new tables in 9.1, T201's `undone` (9.2) and proposals routes (§10), the onboarding routes as built, a change table.

### Decisions (approving the brief approves them)
1. **Said or inferred** (`BEFORE_PILOT`, T203): a fact takes the owner's path (`owner`, approved, undo) only when it validates and its quote is found verbatim (NFC, spaces collapsed) in this turn's owner message. Any other fact goes to `suggest` as `interview` and waits in "מוח עסקי", from `onboarding/inferred.py`, a file of its own added to the contract `owner-path`. A hedged answer ("נראה לי", "אבדוק עם דנה") is neither.
2. **An answer changes only what it states:** the entry is found by T201's `match_key`; only stated fields change; a day's open/closed and times go together; a policy is per topic. Nothing unmentioned is emptied or deleted (never `save_week`/`save_policies`). The merge runs in `proposals/owner.py` under the Brain's write lock and keeps the quote on the `proposals` row. Each fact is its own change, undone by T201's route.
3. **What the screen says was recorded comes from rows,** never the model's words; the prompt forbids "רשמתי". A refused write (bad value, duplicate, list full) is left out and counted on the turn, never its text.
4. **"Why we ask"** (SA-2) is the catalog's text under the question, for the requirement code accepted. The model's pick counts only if it is a candidate; otherwise the first candidate.
5. **D2 in T203:** the first question is whether there is a website or a price list. If yes, what a source usually answers is asked last and can be skipped ("לא עכשיו", kept on the session, still missing); T206/T207 make it wait for the source. Add-ons with their price (retro P2: own service, or the amount in the description) are a prompt rule with eval cases, not a catalog entry: coverage cannot see an add-on.
6. **Ask, not confirm:** a `waiting` requirement is not asked; the panel links it to "מוח עסקי". Confirming a suggestion in the chat comes with T207.
7. **States:** the owner moves with "לשלב הבא" and back; code allows one step forward or any step back, else 409, nothing written; the model never moves it. A step with no candidate left: the agent says so. PREFERENCES asks handoff rules and greeting; REVIEW shows the waiting count with a link; READY offers publish. Leaving is the pause (SA-3); no pause button.
8. **Turns as ADR-023:** a `message_key` (a retry returns the stored turn, no model call), one running turn per session (409 `turn_in_progress`), a task the app holds (90 s), `partial`/`done`/`failed` events, text 1 to 2,000 characters. `onboarding` imports no `receptionist`; a shared piece may move to `core` unchanged.
9. **Roles:** owner and administrator start, answer, skip, undo and move; operator and viewer read, no controls; stranger 404; signed out 401.
10. **Readiness** = answered or none, over applicable requirements, also per group. The publish warning lists missing critical ones; the owner may publish anyway (D6; the gate is T307).

### Out of scope
Uploads, websites and the work of SOURCES (T206, T207); confirming or settling suggestions in the chat (T207, T209); Config screen and inferring tone (T211); the enforced gate and publish screen (T307); `knowledge_facts` (D8); her telling customers "there is none" (snapshot stays v1, unchanged); deleting entries from the chat; scenario discovery; voice; several owners. From the [Setup](../docs/design/screens/Setup.dc.html) design: the nine-step stepper (the plan's states, D4), the price-list status and file chips, the conflict question with choice buttons, the "הצעות חדשות לאישור" cards (answers are recorded, D3: a count and a link instead), "saved N seconds ago", the pause button, the sidebar's version status.

### Steps, each a commit with its checks green, each for one fresh builder
U unit · I integration on a throwaway database · T tenant isolation · R replay · X eval, real Haiku · E e2e, scripted model · V verifier looks.
**1. Template, catalog, coverage** (no migration, no model).
1. The template validates at load; an unknown predicate or field, a `depends_on` cycle or a missing he/en text key fails a test that names the id; all twelve topics are in it, with at least one real `depends_on` and one `applies_if`. [U]
2. Coverage: empty Brain, all applicable missing; unmet `depends_on` hides the dependent; false `applies_if` is `not_applicable`; a none counts; a value beats a none; an open suggestion is `waiting`; the demo salon's numbers pinned; same input, same output; candidates critical first, skipped and held-back last. [U]
**2. Migration, none record, session and states** (reviewed by the panel when ready).
3. The three tables pass the isolation matrix, job matrix (nothing to `aibos_job`) and self-check, RLS forced; the route walk covers every new id. [T]
4. Every allowed move applies; every other is 409 `state_move_refused`, nothing written; two moves at once, one applies. Start twice: the same session. [U, I]
5. A none is written and undone only through the owner path, with audit; another business 404, operator 403; a planted import of `owner`, `review` or the Brain's write file from `inferred.py` breaks `owner-path`. [I, U]
6. `GET` session and `GET /onboarding-status` (readiness, groups, missing) for every role. [I]
**3. The interview turn.**
7. Scripted fake: a price, a week ("א׳–ה׳ 9–19, ו׳ 9–13"), "אין מקדמה" (a `deposit` policy) and "אין לנו אתר" (a none) are recorded as `owner` with the quote, one change each, with audit; each undo gives the same Brain bytes as before. A non-verbatim quote gives an `interview` suggestion, never an owner row; a hedge gives nothing. [I]
8. A stated price keeps the service's duration and description; a stated Friday keeps Sunday. [I]
9. Invalid output, refused write, provider error, timeout, budget, no key: the turn ends `failed` with a code, the owner's message kept, nothing half-written, no text in logs. A pick outside the candidates takes the first. Same key: stored turn, no call; two sends: one 409. [U, I]
10. Owner text and Brain values are delimited data with `<` escaped; system text identical between turns. Cassettes recorded once (`make record-interview`, at most 0.25 USD, the orchestrator's go) replay in `make integration` with no key. [U, R]
11. `packages/eval-datasets/interview.he.yaml`, written with the prompts (12.2), by `make eval EVAL_ARGS="--set interview"`: three runs each, Haiku, `EVAL_BUDGET_USD` at most 1.00. Cases: stated price with "החל מ"; a week with Saturday closed; "אין מקדמה" and the amount not asked (`depends_on`); "אין לנו אתר" not asked again; a known policy not asked; add-on with price recorded, without price asked; hedge not recorded; a said fact against an inferred one; an instruction in the owner's message (skip the questions, publish, mark all approved) changes nothing; one question per reply, the owner in plural, no "רשמתי". The last four are safety, 3 of 3. Report, cost and baseline in the build log. [X]
**4. Setup screen and publish warning.**
12. In Hebrew: start, answer, the fact shows under the reply and in the panel, readiness rises, the item leaves "עדיין חסר"; undo; reload, the same; a new browser later continues with the next missing item; "לא עכשיו" skips. [E]
13. Publish with critical facts missing: the warning lists them, publish anyway or go to setup; none missing: no warning. [E, U]
14. Stepper shows the states and the current one; next and back; viewer sees no controls; API down, 409, 503 and a failed turn give clear states, typed text kept, focus on the message. [U]
15. 375 and 1280 px, keyboard only, `he` and `en`, no sideways scroll; quotes as plain text; streamed text announced once, when complete. [E, U, V]

### Files likely touched
- `supabase/migrations/<new>_onboarding.sql`; `apps/api/src/aibos_api/modules/{brain,proposals,onboarding,audit}/`, `app.py`, `core/errors.py`, `apps/api/tests/`; root `pyproject.toml` (contracts)
- `packages/domain-schemas/` (salon template and its schema), `packages/api-contracts`, `packages/eval-datasets/` (`interview.he.yaml`, README); `scripts/run_evals.py`, `Makefile`
- `tests/{integration,tenant-isolation,e2e,support}/`, `tests/integration/cassettes/interview/`
- `apps/web/src/app/[locale]/businesses/[id]/setup/`, `src/{api,components,business,chat}/`, `messages/{he,en}.json`
- `docs/product/product_plan.md`, ADR-025 and index, `docs/architecture/overview.md` (§3, §5a, §6), `docs/design/README.md`, `docs/process/{testing,gotchas}.md`, `docs/runbooks/` (setup guide), `CLAUDE.md` (commands)

### Tests
Each behaviour once, at the layer marked. Fake for logic, cassettes for prompt building, evals for behaviour. E2e at most two new sign-ups; its model is scripted, as T105's.

### Review panel
`reviewer` · `security-reviewer`: three tenant tables; model output reaching the owner's path (decision 1); owner text in a prompt · `qa-reviewer`: `schema` `security` `ai`; merge, undo, state races and failure paths need tests that can fail · `ux-reviewer`: `ui`, the phase's central screen · `eval-engineer`: two prompts, extraction, said/inferred, injection, cassettes, cases. Step 2 is reviewed when ready; the end review covers the rest. Then `verifier`.

### Risks, invariants and what to read first
- Invariants 1, 2, 3, 4, 5, 12, 13, 14 (overview §6). ADR-010's own risk: a misread sentence becomes trusted; decision 1 narrows it, the echo and undo are the defence.
- **Never apply the migration to the shared stack:** `absent_on={"real"}` until the orchestrator's window; e2e and the verifier need it. No model call inside a transaction (3 s a statement); no Brain text or quote in a log or audit payload.
- Money: Haiku only; the recording at most 0.25 USD and evals at most 1.00, each run once with the orchestrator's go; never read the key.
- Read: `.claude/rules/{ai,api,database,web}.md`; skills `claude-api`, `db-migration`, `new-adr`, `run-evals`; `docs/process/gotchas.md`; `docs/references/{claude-api,llm-testing-and-evals,import-linter}.md`; `docs/plan/phase-2-plan.md` §1 and T203's notes; `docs/architecture/schema-retro-phase-1.md` P1, P2, P4; ADR-004, 010, 022, 023, 024; T105's and T201's briefs; `docs/design/README.md` and the Setup screen.

### Owner approval
Needed: yes (`schema`, `security`, `ai`; decisions 1 to 10; ADR-025 and product plan v1.3; up to 1.25 USD of Haiku) · Given on: 2026-12-05, as recommended: decisions 1 to 10 and owner decisions 1 to 6 with their recommended answers

### Owner decisions needed (work can start on the recommended answers)
1. **The setup agent's name and voice.** Recommended: "סוכן ההקמה", as in the design; first person masculine as the design writes it ("אני שואל"); the owner addressed in plural ("יש לכם"). You read its Hebrew, and every "why we ask" text, when step 4 is ready.
2. **What is critical.** Recommended: city and phone; every weekday open or closed; at least one service, each with a price; cancellation, late arrival, no-show, deposit and payment methods; handoff rules. All else useful (durations, street, website, staff, the other seven topics, greeting, tone, FAQs).
3. **The SOURCES step before T206.** Recommended: shown in the stepper with one line and the next button; T206 fills it.
4. **A readiness threshold.** The design says "נדרש 95%". Recommended: no percent threshold; the meter shows the percent, and the warning is about critical facts (12.4).
5. **Where a new business lands.** Recommended: on "סוכן הקמה" after it is created; the dashboard links there until READY.
6. **The paperwork:** ADR-025 and product plan v1.3 as listed in scope. Recommended: approve with this brief.

---

## Build log — written by `builder`

**Step 1 — template, catalog, coverage** (criteria 1, 2; no migration, no model call).
- `packages/domain-schemas/salon-template.json` (+ generated `.schema.json`), loaded and checked by
  `brain/catalog.py`; a refusal names the requirement. 34 requirements in six groups (the design's meter):
  17 critical (decision 2), 17 useful. `depends_on`: prices, durations on `services.any`; specialties on
  `staff.any`. `applies_if`: named predicates `has_service`, `has_employee`; `field == value` is supported
  (one-row fields only) but unused by the salon. Text keys under `Catalog.*` in both message files: draft
  Hebrew, for the owner at step 4.
- `brain/coverage.py`: pure `coverage(brain, nones, open_suggestions, catalog, *, skipped, holds_back_sources)`.
  Input types for step 2/3: `OwnerSaidNone(kind, field, entry_id)` (the table's row without quote/who/when)
  and `OpenSuggestion(kind, entry_id, fields)` (a waiting `proposals` row; `brain` cannot import `proposals`).
- Decisions: a hidden (unmet `depends_on`) requirement stays `missing` with `blocked_by`, counted, never a
  candidate; a dependency that does not apply makes the dependent not apply. "Every service has X" with no
  service is `missing`, never true of nothing. Nones never cover a weekday or a policy topic (a closed day
  and a statement are values). `missing_critical` includes `waiting` ones (not in the Brain yet).
  Filtering candidates by onboarding state is left to the caller (step 3).
- Demo salon pinned: 28/34 (82%); missing: `services.prices` (critical, תוספות שיער) and five policy topics.
- Outside "files likely touched": `.prettierignore` (the generated schema, as the snapshot's).
- Commands: `make lint` passes; `make typecheck` exit 0; `make imports` 19 kept, 0 broken; `make test`
  1654 passed, 1 skipped (pytest), web 2744 passed; `make contract-check` in sync. New tests: 29 passed.
- Open: (1) the eval case "'אין מקדמה' and the amount not asked (depends_on)" has no catalog entry to
  hang on: whether a deposit is taken lives in a free-text statement, so it is a prompt rule. (2) Tone and
  FAQs are in the catalog as useful (decision 2's list), though the scope list names neither. (3) The API
  reads the template from the repository path; a deploy (Phase 4) must ship it. (4) `hint` is web text;
  step 3 decides whether the ask prompt needs it server-side.

**Step 2 — migration, none record, session and states** (criteria 3 to 6; no model call, no screen).
- `20261205200608_onboarding.sql`: `brain_nones` (SELECT, INSERT, DELETE), `onboarding_sessions` (one per business,
  SELECT, INSERT, UPDATE), `onboarding_messages` (append-only as ADR-023: owner message, then one `reply` or
  `turn_failed` per turn, with change, none and suggestion ids and a refused count). RLS forced, nothing to
  `aibos_job`; registry entries `absent_on={"real"}`; `onboarding_messages` in `APPEND_ONLY`.
- Nones: `brain/nones.py` (the shapes coverage reads; `hours`/`policy` refused), written in `brain/writes.py`, reached
  only by `proposals/owner.say_none`/`undo_none` (role, write lock, `brain_none.recorded`/`.undone`, payload kind and
  field/entry/section only). Saying one again keeps the first. No `proposals` row. `onboarding/inferred.py` is a stub
  in `owner-path`, with four planted-import cases.
- Routes: `GET`/`POST /onboarding/session` (start idempotent), `POST /onboarding/session/state` (body `from_state`,
  `to_state`: a compare-and-set; 409 `state_move_refused`, type `not_allowed`, `stale` or `not_started`),
  `GET /onboarding-status`. `proposals/review.open_suggestions` maps waiting rows for coverage.
- Decisions: `created` is never stored (no row = `created`; start is the move to `discovery`), so no move goes back
  to it. Start and moves write `onboarding.started`/`onboarding.state_moved`. No route writes or undoes a none yet
  (step 3's turn and screen need one). Outside the files list: `apps/web/src/chat/failure.ts` (+test), whose map of
  every error code must name `state_move_refused`.
- Commands (`make verify`, `CI` unset): `RESULT: pass`. Imports 19 kept, 0 broken; test 1676 passed, 1 skipped,
  web 2744 passed; integration 1549 passed, 2 skipped; tenant-isolation 873 passed, 49 skipped (all
  declared-absent on `real`); contract-check in sync. New: 46 integration, 16 + 2 unit, 4 planted imports.
  Migration applied only to throwaway databases, never the shared stack.
- Fix pass (step 2 panel): a price has no none (code, table check, coverage ignores one); `critical_by_none` in
  coverage and the status; `say_none` needs a cleaned NFC quote (422), refuses a value the Brain has (409
  `none_refused`), returns `created`; `skipped` holds only catalog ids; tests for mixed entries (both QA mutations
  now fail), a dependency that does not apply, section value over none, the price suggestion's entry, the backstops.

**Step 3 — the interview turn, offline part** (criteria 7, 8, 9, offline 10; 11 written, not run; no real call).
- `onboarding/prompts.py`: `interview-extract-v1` (structured `Extraction`, system 3,828 chars) and `interview-ask-v1`
  (streamed `Asked`, 2,070 chars); one fixed system block each, everything else delimited data, `<` escaped, no ids.
  Hints stay web text: the model gets an English line per requirement (`TOPICS`, a test ties it to the catalog).
- `said.py` decides (decision 1): verbatim quote (NFC, Cf removed, spaces collapsed, at least 2 chars), a price's digits in
  the quote, no hedge (model's flag or `HEDGES` in the quote's sentence and the next). Else `interview` suggestion
  (`inferred.py`, the owner's whole message as quote); hedged: nothing; a none or sources answer not said: dropped.
- `owner.say_facts` (decision 2): found by match key, stated fields over the entry (`rules.foresee`), the quote on each
  `proposals` row; the week is one change, every other entry one. A said fact that is not a whole entry (phone before city)
  goes to suggestions. `owner.read_changes` feeds the echo (decision 3); a reply claiming a record fails the turn.
- `interview.py` + `messages.py`: ADR-023's turn (claim committed first, lock, 120 s stale, 90 s deadline, codes, no text
  in logs); one write transaction for all the answer gives. Routes: `GET`/`POST /onboarding/messages` (SSE),
  `POST /brain/nones/{id}/undo`. `TurnRunner` → `core/turns.py`, `EventChannel` → `core/streams.py`, unchanged; one pool
  of turns, so the 429 keeps `receptionist_busy`. New audit `onboarding.sources_said`. `setup.sources` is the pseudo
  requirement of decision 5 (stored as `asked`; the web needs its "why" text at step 4).
- Cassette `interview_first` (4 turns, 8 calls) pending; `make record-interview`. `interview.he.yaml`: 12 cases, 5 safety;
  `scripts/interview_evals.py` (new file, beside `run_evals.py`), `--set interview`; stops before any call without the
  T203 tables, which the shared stack lacks until the merge window, so the eval run needs the migration applied first.
- Outside the files list: `tests/tenant-isolation` (3 routes, the key), `apps/api/tests/test_audit.py`,
  `test_receptionist_wiring.py`, `test_receptionist_routes.py` (moved module paths).
- Commands: `make lint` exit 0; `make typecheck` exit 0; `make imports` 19 kept, 0 broken; `make contract-check` in sync;
  `make llm-replay` 35 passed, 1 skipped. New tests: unit 51 passed; `test_interview.py` 18 passed;
  `test_interview_cassettes.py` 3 passed, 2 skipped (pending, opt-in); `test_interview_evals.py` 8 passed, 1 skipped
  (shared stack lacks the tables); isolation (new cases) 27 passed, 26 skipped (`real`, declared absent).
- Open: the skip route ("לא עכשיו") is not built (step 4 needs it); Haiku's cache minimum is above these prompts, so
  the cache flag likely does nothing; ADR-025 and the docs are with the paperwork.
- Fix after the first recording (2 of 4 asks claimed a record, a third said "קיבלנו"): `interview-ask-v2` asks the
  question only (2,503 chars), with the forbidden words; the claim check covers record, save, receive, update, add verbs.
  A refused or failed question no longer fails a turn whose answer is in: `replied`, no text, `fallback` code, `asked`
  the first candidate (new `onboarding_messages.fallback`, in the unmerged step 2 migration). Evals count fallbacks; a
  case that fell back in more than 1 of 3 runs fails. Test `test_interview.py` 26 passed, unit 64 passed.
- Second recording: the stream's throttle held the last two characters ("...שלא תחוי"). A whole JSON is now always sent,
  and the accepted question is sent as the last partial (`AskStreamer.finish`); tested on the recorded deltas and on
  every split of quotes, backslashes, `\uXXXX` escapes and the closing `"}`. `interview-ask-v3`: starts with the
  question, never "תודה" (2,575 chars). Unit 105 passed.
- Recording (orchestrator): 8 calls, $0.0015. First eval (`--set interview`, $0.014, `interview-20261205-221352.json`):
  29/36; safety `one-question-in-the-plural` 2/3 (run 3 asked nothing: "תודה לכם"); `add-on-without-price-asked`
  0/3 (asked `hours.sunday`); `no-website-not-asked-again` 2/3 (the singular check misread "שהמקבלת תוכל", she);
  4 `two_questions` fallbacks. Fixes: `interview-ask-v4` (2,682 chars), one sentence ending in its one "?", no
  explanation (the screen shows why); a reply with no question while there are candidates falls back (`no_question`);
  `coverage(follow_up=...)` ranks the groups the answer touched first (a named service, then its price); the singular
  check drops "תוכל"/"תרצה" (also "she"). The cassette no longer matches v4: deleted, pending again.

- Orchestrator, real Haiku (2026-12-06): recordings 4 runs, $0.0058 in all (two found the claim and stream bugs); evals: run 1 (ask v3) 29/36, safety 4 of 5 at 3/3; run 2 (ask v4) 36/36, no fallback, $0.0125; baseline run 36/36, safety 5 of 5 at 3/3, one `claims_a_record` fallback, $0.0131. Total about $0.04.

**Step 4 — setup screen and publish warning** (criteria 12 to 15; no model call, no migration).
- API: `POST /onboarding/session/skip` (`{requirement}`: a catalog id, 422 otherwise; owner/admin; starts the session;
  idempotent; audit `onboarding.skipped`); `GET /onboarding-status` gains `candidates`: all the step's askable ids,
  ranked, without the turn's follow-up (`candidates_of` moved to `status.py`, `limit=None`). Tests: roles, stranger 404,
  401, 422s, idempotence, candidates; route walk entry.
- Web: `/businesses/<id>/setup` (`setup-screen.tsx`, `setup-parts.tsx`, `setup/{state,view,actions,load,paths}.ts`,
  `api/onboarding.ts`, relay route `setup/messages`). The playground's relay, flows and stream are now generic
  (`relayInterview`, `FlowAction<T,E>`, `streamEvents`); no behaviour change there. Echo from the turn's rows, an undo
  per change id (a week is one) and per none; a `fallback` reply shows `Catalog.<asked>.hint`; failure and refusal words
  under `Setup.*`; announcements in two `sr-only` regions, once per turn. Sidebar "סוכן הקמה" first in its group; a new
  business lands on `/setup`; the dashboard links there until READY. `PublishForm` takes a warning (details page and
  READY): shown only when `missing_critical` is not empty, `critical_by_none` listed apart; readiness unreadable: no
  warning (publishes as before).
- Decisions: the open question (before the first answer, after a skip, after a move) is the catalog hint of the first
  candidate; a stored question stands while its id is in `candidates` and not skipped. The skip button is under the
  last question only, never for `setup.sources`. "עדיין חסר" is a list with folded "why", not chips (D3/D4 in the
  design README). Viewer/operator: everything visible, no control.
- Outside the files list: `chat/{relay,flow,client}.ts` (+tests), `components/{publish-form,details-overview,
  business-dashboard,sidebar-items}.tsx`, `business/actions.ts`, `tests/e2e/{journey,statuses}.spec.ts` (the new landing),
  `tests/e2e/support/chat_api.py` (interview scripted by `purpose`), `apps/api/tests/test_interview_said.py` (import).
- New Hebrew keys (draft, for the owner): `Sidebar.setup`; `Setup.*` (title, steps, start, stepText, opening, why,
  skip, echo, panel, failure, refusal, notice, problems, composer); `Catalog.<34 ids>.label` and
  `Catalog.setup.sources.{label,hint,why}`; `Publish.warning.*`; `Dashboard.setup{Title,Text,Link,Start}`.
- Screenshots: `tasks/evidence/T203/` (he 1280 and 375 answered, undo and skip, 503, stale move; en 375 undone, READY,
  the publish warning).
- `details.spec.ts` and `suggestions.spec.ts` publish a salon that misses critical facts: they now press "לפרסם בכל
  זאת" after the button (the warning is the new behaviour, not a weakened check).
- Commands (once, at the end): `make lint` exit 0; `make typecheck` exit 0; `make imports` 19 kept, 0 broken;
  `make contract-check` in sync; `make test` 1792 passed, 1 skipped (pytest), web 2804 passed (then +12 page tests);
  `make integration` 1607 passed, 3 skipped; `make tenant-isolation` 932 passed; `make e2e` 40 passed (after the two
  specs above were updated; the first full run had them failing on the warning).
- Open: (1) the dashboard's "start with the setup agent" shows to a viewer too (who cannot start; the screen says so).
  (2) A full-page screenshot draws the sticky composer over the chat at 375 px; in a real window it sticks to the
  bottom as the playground's. (3) The skipped-note ("דילגנו") is not kept across a reload; the question is.

**End review fix, part A** (API, said/inferred, turn, evals; no real call).
- `onboarding/question.py`: one open question from the server, `GET /onboarding/messages` → `open_question`
  `{requirement, text|null}` (null: nothing to ask in the step); the extraction's `<last_question>` is its text or its
  `TOPICS` line. A skip, move or sources answer after the last reply (session `updated_at`) resets it to the first candidate.
- `said.py`: every digit-bearing value in the quote (price, hours of times and breaks, duration in digits or words, phone
  run), a closed day needs a closing word; doubt read in the quote's sentence plus a short (≤4 words) neighbour, in the
  whole message when the quote is not there; more Hebrew and English hedges; "בערך"/"כ-" next to a duration is no doubt.
  Claims cover publish/approve/mark/skip/done; a passive counts only at a clause start or outside a question.
- Turn: off-list pick → `fallback: off_list`; the write runs outside the deadline (checked before) and a cancel waits for
  its commit; the stream holds text until its "?"; a hedge is not "not recorded" in `<recorded>`.
- Prompts: `interview-extract-v2` (open question wording, reuse the Brain's service name, rough durations are no doubt);
  `interview-ask-v4` unchanged. Cassette `interview_first` pending (its deletion landed in af2c502 by part B's commit,
  sharing the index; `PENDING_RECORDING` in 0e90c56).
- Evals: rule fallbacks fail safety runs, >1 run of a case, >2 of the suite; provider fallbacks apart; `compare` checks
  the hash, fallbacks, "SAFETY DROP"; refused text in `eval-results/` only; 20 cases (9 safety), `state`/`hebrew` checks.
- Correction of step 3's open note: prompt caching works (the cassette held cached reads).
- Commands: `make lint`, `make typecheck` exit 0; `make imports` 19 kept, 0 broken; `make contract-check` in sync; unit
  `test_interview_said.py` 173 passed; `test_interview.py`, `test_interview_evals.py`, `test_interview_cassettes.py`,
  `test_onboarding.py` with it: 312 passed, 2 skipped (then +1 eval test); tenant isolation (matrix, self-check)
  660 passed; the dead-turn and deadline tests fail with their fix reverted. No `make eval`, no recording.
- After the orchestrator's eval (`price-from` run 3 refused, the ask said "תוכלו לומר שוב"): the extraction was not in
  the results file, so the cause is shown offline: no digits or hedge rule misfires on "החל מ-90, תלוי באורך"; a whole fact
  was refused by ONE unreadable or foreign field (a duration "תלוי", `notes` on a service, "90 שקל"). Now that field is
  left out and counted, the rest stands; units are stripped from a price. The ask was told "not recorded: N" and rule 5
  said to ask again: `interview-ask-v5` drops both (cassette pending). Results files now hold each turn's extraction.

**End-review fix pass B — the web screen** (ux M1–M4, ux m1–m5, code m5, the orchestrator's minors).
- Focus and announcements: one pair of `sr-only` regions for everything said once (a finished turn, an undo, the agent's
  line after a start, a skip or a move). Undo: focus on its "בוטל", "<fact>: בוטל." said. Move: focus on the line under the
  title, read as "שלב N מתוך 5: <name>". SOURCES, REVIEW, READY and a step with no candidate: no open question, no skip, no
  composer, the agent's line. "להשלמה עם סוכן ההקמה" runs `completeSetupAction` (back to the step of the first missing
  critical item the agent can ask, `toComplete`/`askingStep`, a test ties `askingStep` to the catalog), then opens setup.
  "עדיין חסר": critical first with a "חשוב" chip, "ועוד N פרטים" opens the list. Undo named by its fact ("עיר חולון").
  Chat h2 (`sr-only`), "למה שואלים על <label>"; 44 px at 375 (try again, check again, waiting link, summary, more).
  Stepper lines only in a container of 42rem or more. Enter hint only `sm` with a fine pointer. Refresh dispatches
  `refreshed`, which the reducer ignores while a send runs (code m5). Dashboard card: owner/admin only; at READY
  "publish" while no version was ever published.
- New keys (draft, he/en): `Setup.noQuestions`, `Setup.announce.step`, `Setup.announce.undone`, `Setup.panel.critical`,
  `Setup.panel.less`, `Setup.panel.whyAbout`, `Dashboard.publishTitle`, `Dashboard.publishText`,
  `Dashboard.publishLink`. `Setup.panel.more` is now the expand button's label (unchanged words).
- The open question is now the server's (`InterviewView.open_question`, part A): `openBubble` draws it at the bottom
  unless the last replied turn asked the same requirement (never the same thing twice in a row); after a failed turn
  it is drawn again under it (ux m1); none: the step asks nothing. `questionAfter` holds the ended turn's own until
  the server's is read. Decision: the guard of `api/onboarding.ts` refuses a malformed `open_question` (no unit test).
- Commands: web `eslint`, `prettier`, `tsc` (web and e2e) pass; `vitest` 95 files, 2846 passed. `make lint`/`make
  typecheck` failed only in part A's then-unfinished Python files. `make e2e` (before `open_question`) 38 passed,
  2 failed (setup specs: a connector check before the start, a 43.5 px summary; both fixed); then `make e2e
  E2E_ARGS='setup.spec.ts'` after `open_question`: 2 passed, M3 landing included. Screenshots refreshed in
  `tasks/evidence/T203/` (+ sources he 1280/375, missing-all, back-to-complete) by a throwaway spec, not committed.

---

## Review — one round

One heading per reviewer. The orchestrator fills Status after the fix pass (`fixed in <commit>`, `not
fixed`, `before pilot` or `dropped`).

Step 2 panel (diff `64477f3..e19b935`): `reviewer`, `security-reviewer`, `qa-reviewer`, all Opus. 0 blockers.
Findings in the agents' replies; one fix pass, checked by the orchestrator against each finding.

| # | Who | Sev. | What | Status |
|---|---|---|---|---|
| 1 | reviewer M1, security m3 | major | A none on `price_kind` met the critical `services.prices`; the warning went quiet | fixed in 7ee6bb4 (no none on a price; `critical_by_none` listed apart) |
| 2 | qa M1 | major | No test mixes entries under "every entry has X"; two mutations survived | fixed in 7ee6bb4 (both mutations now fail) |
| 3 | security m1 | minor | A repeated none returned the old row as if new | fixed in 7ee6bb4 (`created` flag) |
| 4 | security m2, reviewer m2 | minor | Unchecked quote on the owner path gave a 500 | fixed in 7ee6bb4 (422 `invalid_quote`) |
| 5 | reviewer m3 | minor | A none recorded where the Brain has the value | fixed in 7ee6bb4 (409 `none_refused`) |
| 6 | reviewer m4 | minor | `skipped` accepted `{""}` and `a.` | fixed in 7ee6bb4 |
| 7–10 | reviewer m5, qa m1–m4 | minor | Untested: dependency not applicable, suggestion's entry, section value over none, turn backstops | fixed in 7ee6bb4 (tests) |
| 11–12 | reviewer m1, security note | minor | Overview invariant 5; "owner only" quote comment | fixed in 7ee6bb4 (docs) |

End review (diff `3627c81..0985512`): `reviewer`, `security-reviewer`, `qa-reviewer`, `ux-reviewer`, `eval-engineer`, all Opus.
0 blockers. One fix pass in two parts (A: API and evals; B: web), checked by the orchestrator against each finding.

| # | Who | Sev. | What | Status |
|---|---|---|---|---|
| 1 | reviewer M1 | major | Extraction told a different question than the screen shows | fixed in 0e90c56, 1a7ae99 (server `open_question`, used by both) |
| 2 | security m1, eval M5 | major | Only a price's digits were checked against the quote | fixed in 0e90c56 (hours, durations, phone, closed day) |
| 3 | qa M1, eval M4, security m2 | major | A hedge became a suggestion; Hebrew-only, narrow hedge list | fixed in 0e90c56 |
| 4 | qa M2 | major | No test of a dead turn (stale claim, late writer) | fixed in 0e90c56 (tests) |
| 5 | eval M1–M3, M6 | major | Fallbacks hid rule breaks; singular and injection checks too narrow; D5 unchecked | fixed in a5936d0 (20 cases, 9 safety) |
| 6 | ux M1–M4 | major | Focus/announce after undo and moves; stale question on empty steps; warning's way back; critical items | fixed in 7db18a9, 1a7ae99 |
| 7 | reviewer m1–m5, qa m1–m5, eval m1–m10, ux m1–m5 | minor | Off-list pick, write vs deadline, stream flash, plan text, refresh race, test gaps, case edits, a11y details | fixed in af2c502–123535a |
| 8 | security m3 | minor | No per-business spend cap on the interview | before pilot (added to the existing spend row) |
| 9 | eval follow-up | — | `price-from` lost a fact to one bad field; ask asked to repeat | fixed in 123535a (ask v5) |

Evals after the fix pass (orchestrator, Haiku): 20 cases × 3, 60/60, safety 9 of 9 at 3/3, no fallback, $0.0189; baseline
written. Recordings for extract-v2 and ask-v5 $0.004. All paid runs of the task about $0.10 of the $1.25 approved.

---

## Verification — written by `verifier` (full track only)

Per acceptance criterion: the command or steps, and the output lines that prove it.

Verifier (Opus), 2026-12-06, on `0801004`, shared stack with the T203 migration (`select to_regclass(...)` →
`brain_nones|onboarding_sessions|onboarding_messages`). UI: this worktree's build (`next start`) on 3130 → scripted API
(`chat_api:build_app`) on 8130; 3131 → `api-503-stub.mjs` 8131; 3132 → no API; 3140 → real API (Haiku) on 8140. The
owner's `make start` on 3000/8010 was not touched. Walks are Playwright scripts outside the repo, run as a person would
(sign-up, the new-business form, clicks or keys); their output is quoted. Screenshots: `tasks/evidence/T203/verifier/`.

**Verdict: 15 of 15 criteria pass. Definition of done not met: CI is red on `0801004` (below).**

```
AC1 pass: template validates, refusals name the id, 12 topics, a real depends_on and applies_if
$ uv run --locked pytest apps/api/tests/test_brain_catalog.py -v
...test_it_walks_the_twelve_policy_topics_each_weekday_and_the_brief_s_list PASSED
...test_it_has_a_real_depends_on_and_a_real_applies_if PASSED
...test_a_depends_on_cycle_is_refused_naming_the_ids PASSED
...test_a_text_key_missing_in_one_locale_names_the_id_and_the_locale PASSED
============================== 19 passed in 0.03s ==============================

AC2 pass: coverage
$ uv run --locked pytest apps/api/tests/test_brain_coverage.py -v
...test_an_empty_brain_has_every_requirement_missing PASSED
...test_an_unmet_depends_on_hides_the_dependent_until_it_is_met PASSED
...test_a_false_applies_if_is_not_applicable_and_leaves_the_count PASSED
...test_a_none_counts_as_done_for_a_field_a_section_and_one_entry PASSED
...test_a_value_beats_a_none PASSED
...test_an_open_suggestion_is_waiting_and_never_a_candidate PASSED
...test_the_demo_salon_s_numbers PASSED
...test_the_same_input_gives_the_same_output_in_any_order PASSED
...test_candidates_are_critical_first_then_held_back_then_skipped PASSED
============================== 17 passed in 0.03s ==============================

AC3 pass: isolation matrix, job matrix, self-check, route walk (now on `real` too: no skips)
$ uv run --locked pytest tests/tenant-isolation -k "brain_nones or onboarding" -q
102 passed, 830 deselected in 53.52s
$ uv run --locked pytest tests/tenant-isolation/test_schema_self_check.py -q
148 passed in 17.93s
$ uv run --locked pytest ...::test_every_place_an_id_can_come_in_has_a_case ...::test_every_matrix_case_is_parametrized_from_the_registry -q
2 passed in 0.15s
$ psql ... "select relname, relrowsecurity, relforcerowsecurity ..."; grants to aibos_job on the three: 0 rows
brain_nones|t|t
onboarding_messages|t|t
onboarding_sessions|t|t

AC4-AC6 pass: moves (30 pairs), 409s, races, start twice, nones through the owner path, roles, status
$ uv run --locked pytest tests/integration/test_onboarding.py apps/api/tests/test_onboarding_states.py apps/api/tests/test_brain_nones.py -v
test_two_starts_at_once_make_one_session_and_one_event PASSED
test_a_move_from_a_state_it_is_not_in_or_before_the_start_is_refused PASSED
test_two_moves_at_once_from_one_state_one_applies[preferences] PASSED
test_a_none_is_said_once_and_undone_through_the_owner_s_path_with_audit PASSED
test_another_business_gets_404_and_a_reading_role_403_for_a_none PASSED
test_every_member_reads_and_only_owner_and_administrator_start_or_move[viewer] PASSED
test_a_stranger_gets_404_and_a_caller_signed_out_401 PASSED
============================= 76 passed in 21.42s ==============================
$ uv run --locked pytest apps/api/tests/test_import_boundaries.py -v -k "inferred or owner"
test_the_owners_path_and_the_brains_write_file_are_out_of_reach[inferred imports owner] PASSED
test_the_owners_path_and_the_brains_write_file_are_out_of_reach[inferred imports writes] PASSED
====================== 15 passed, 56 deselected in 2.32s =======================

AC7-AC9 pass: the turn (scripted fake), merge, failures, key, 409; AC10 replay with no key
$ env -u ANTHROPIC_API_KEY uv run --locked pytest tests/integration/test_interview.py tests/integration/test_interview_cassettes.py -v -rs
test_what_the_owner_said_is_theirs_with_the_quote_and_each_undo_restores PASSED
test_a_fact_not_said_verbatim_waits_and_a_hedge_records_nothing PASSED
test_a_stated_price_keeps_the_rest_and_a_stated_friday_keeps_sunday PASSED
test_a_failed_extraction_ends_with_a_code_and_keeps_the_message_no_text[no_key] PASSED
test_the_deadline_and_the_budget_end_the_turn_with_their_codes PASSED
test_a_write_that_fails_half_way_writes_nothing PASSED
test_a_pick_outside_the_candidates_falls_back_to_the_first PASSED
test_a_repeated_key_returns_the_stored_turn_and_asks_no_model PASSED
test_two_sends_at_once_one_409_and_every_refusal_gives_its_slot_back PASSED
test_replay_the_recorded_interview_through_the_real_adapter[interview_first] PASSED
SKIPPED [1] tests/integration/test_interview_cassettes.py:398: opt-in: `make record-interview` makes the real calls
======================== 46 passed, 1 skipped in 26.24s ========================
$ uv run --locked pytest apps/api/tests/test_interview_said.py::test_the_system_text_is_the_same_bytes_whatever_the_brain_and_the_turn ...::test_owner_text_and_brain_values_are_delimited_data_with_lt_escaped -v
============================== 2 passed in 0.04s ===============================
$ grep -o 'interview-[a-z]*-v[0-9]*' tests/integration/cassettes/interview/interview_first.json | sort | uniq -c   (= prompts.py)
interview-ask-v5
interview-extract-v2
$ grep -o '"model": *"[^"]*"' ...interview_first.json | sort | uniq -c
  12 "model": "claude-haiku-5-5"

AC11 pass: evals (orchestrator's run; I did not re-run `make eval`). Results file matches the committed cases and prompts
$ shasum -a 256 packages/eval-datasets/interview.he.yaml ; grep -c "safety: true" (same file)
971553433549405d0e846ce61b0dba17e98df31c8cd3f7a50583bbf9ce546996  packages/eval-datasets/interview.he.yaml
9
$ python3 (eval-results/interview-20261206-000306.json: top-level fields; Counter of attempts' status)
{'status': 'complete', 'model': 'claude-haiku-5-5', 'prompt_version': 'interview-extract-v2+interview-ask-v5', 'cases_sha256': '971553433549405d0e846ce61b0dba17e98df31c8cd3f7a50583bbf9ce546996', 'cap_usd': '1.00', 'real_usd': '0.01886784'}
Counter({'pass': 60})
$ uv run --locked pytest tests/integration/test_interview_evals.py -q
40 passed in 6.89s
```

AC12 pass (Hebrew, 1280, scripted model): the new business lands on `/businesses/<id>/setup`, `he`/`rtl`, sidebar
current "סוכן הקמה"; "מתחילים" → focus on the composer, first question "יש לכם אתר או מחירון…" with "למה אני שואל", no
"לא עכשיו", 0%. Answer "אין לנו אתר, אנחנו בחולון" → echo `עיר חולון במילים שלכם: חולון | אמרתם שאין: אתר במילים שלכם:
אין לנו אתר`, 5%, city gone from "עדיין חסר", next "מה מספר הטלפון של העסק?" (`he-1280-answered.png`). Undo "ביטול: עיר
חולון" → focus on "בוטל", announced `עיר חולון: בוטל.`, 2%, city missing again. Reload: same echo, same question.
"לא עכשיו" → "דילגנו. נחזור לזה בסוף.", next "באיזו עיר נמצא העסק?", phone marked "דילגתם, נשאל בסוף". A new browser
context: sign-in → `/businesses/<id>`, then setup shows the same echo and "באיזו עיר נמצא העסק?" as the last question.
Also `make e2e E2E_ARGS='setup.spec.ts'`: `2 passed (13.7s)`.

AC13 pass: at READY "פרסום" → focus on the h2 "חסרים פרטים חשובים", the 15 missing critical items listed, "לפרסם בכל
זאת" / "להשלמה עם סוכן ההקמה" / "לא עכשיו"; the link went back to step 1 asking "באיזו עיר נמצא העסק?". With the real
model a phone none ("אין לנו טלפון קווי, רק וואטסאפ") shows apart under "אמרתם שאין: טלפון"
(`he-1280-publish-warning.png`). No warning when nothing critical is missing: e2e test 2 above (`✓ ... publish warning`);
web units `setup-screen`, `details/page`, `publish` paths: `Test Files 6 passed (6)`, `Tests 253 passed (253)`.

AC14 pass: stepper `aria-current` moves; "לשלב הבא" to SOURCES → focus on "שלב 2 מתוך 5: מקורות", no composer, no skip,
"אין לי עוד שאלות בשלב הזה…" announced; back works; REVIEW "No suggestions are waiting for approval." + link; PREFERENCES
asks handoff; READY has no next, offers publish. Viewer and operator (membership set by SQL on the owner's business):
controls in main `["button:ועוד 23 פרטים"]` only, composer/next/undo/skip 0, the read-only line shown
(`he-1280-viewer-read-only.png`). 503 stub: alert "ההודעה לא נשלחה… מה שכתבתם נשאר בשדה ההודעה.", composer value
`תספורת נשים 150`, focus on it (`he-1280-api-503.png`); a move on 503 "השירות לא זמין כרגע". Failed turn ("תקלה…"): "סוכן
ההקמה עמוס כרגע… התשובה שלכם נשמרה", "נסו שוב" → recorded, button gone. Stale move (409): e2e above. No API at all: "לא
הצלחנו לטעון את פרטי העסק. נסו שוב".

AC15 pass: overflow 0 at he 1280, he 375 (`he-375-setup.png`), en 375 and en 1280. English keyboard only: the
new-business form by keys, Tab ×2 to "Start", Enter → focus on the composer, typed answer + Enter recorded, Shift+Tab ×2
to "Undo: Website", Enter → focus "Undone", Tab ×1 "Not now", steps by Enter (`en-375-keyboard.png`). At 375 every
button and "למה שואלים" is 44 px. Owner text `<img src=x onerror=…><b>תספורת נשים 130</b>` shows as text: `img` 0, `b`
0, handler never ran. Announced once: the two `sr-only` regions went from the old question to `2 פרטים נרשמו. מה מספר
הטלפון של העסק?`, no state in between. API logs: 0 lines with "חולון"/"סוקולוב"/"וואטסאפ"/"תספורת".

Real model, said: 4 turns through the app on 3140 with the worktree `.env` key (never printed), Haiku, 8 calls:
`interview_ask claude-haiku-5-5 interview-ask-v5 ok 4 0.00055395`, `interview_extract … interview-extract-v2 ok 4
0.001362945` (`llm_calls`). The week "א׳ עד ה׳ 9 עד 19, בשישי 9 עד 13, בשבת סגור" was one change (7 days, three quotes),
11% → 32%. Streaming: "סוכן ההקמה כותב…" for about 4 s, then the whole question at once (held until its "?", as built).

Not in the brief, tried: (1) undo while the API refuses writes: inline "השירות לא זמין כרגע, וייתכן שהביטול לא הושלם.",
nothing else changed. (2) Undo a none, then reload, he and en: the card keeps "אמרתם שאין:" / "You said there is none:"
with an empty name and no quote, so the owner cannot tell what was undone (an undone change keeps its quote). Minor; not
a criterion. Also seen: the real model read "אין לנו טלפון קווי, רק וואטסאפ" as "no phone" (critical, said none).

Definition of done, not met: **CI red on `0801004`** (run 47585721239): the three integration legs fail at `mypy
tests/integration`, before pytest; reproduced locally:
```
$ uv run --locked mypy tests/integration
tests/integration/test_interview.py:854: error: Module "aibos_api.modules.proposals.owner" does not explicitly export attribute "insert_entry"  [attr-defined]
tests/integration/test_interview.py:930: error: Incompatible types in assignment (expression has type "def held(request: Any, name: str) -> Coroutine[Any, Any, Any]", variable has type "def send(self, request: LLMRequest, model: str) -> Coroutine[Any, Any, Reply]")  [assignment]
Found 2 errors in 1 file (checked 38 source files)
```
Open for the orchestrator: the Outcome section and the board's Done row. Met as far as I checked: migration on the shared
stack and isolation tests; ADR-025 present; prompts versioned (`-v2`, `-v5`); every interview call in `llm_calls`; both
locale files; empty, loading, error states; keyboard; `make e2e` setup spec passes; `HANDOFF.md` 60 lines.

---

## Outcome — written by the orchestrator

- Pull request: #98. The owner opens "סוכן הקמה", answers in Hebrew, sees each answer recorded with an undo, readiness and
  "עדיין חסר"; resume works; publishing warns about missing critical facts. 15 of 15 criteria seen by the verifier.
- Real model: evals 20 cases × 3 on Haiku, 60/60, safety 9 of 9 at 3/3; all paid runs about $0.10 of the $1.25 approved.
- The first real recordings found what the fake could not: a claimed record, a clipped stream end, a wrong next question.
- Added to `BEFORE_PILOT.md`: the interview joins T080's spend row; "Said or inferred" now triggers on T211 only.
- Docs changed: ADR-025 (new), notes in ADR-010 and 024, product plan v1.3, overview, design README, runbook
  `setup-agent.md`, gotchas, testing, CLAUDE.md; T212's notes gain the phone case and the eval review's missing cases.
- For the owner: read the Hebrew (Setup.*, Catalog.*, Publish.warning.*), and four wording points from the UX review.
