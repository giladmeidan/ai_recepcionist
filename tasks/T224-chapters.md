---
id: T224
title: Setup in short chapters: a chapter header and bar, a clean chat per chapter with recaps whose undos work, thinking stages moved by a real `recorded` event, end cards with "ממשיכים", optional questions passed, "לפרק הקודם", "להשלמה" asks the clicked item first, a smaller readiness panel and the phone "N%" `Dialog`; one migration (`chapter`, `passed`, backfill); prompts unchanged, cassette re-recorded
group: upgrades
track: full
tags: schema, ai, ui
depends: T223 (merged, #121). T225 depends on this
touches:
status: done
lane:
branch: task/T224-chapters
pr: 124
done: 2026-12-10
waits:
spend:
---
# T224 — Setup in short chapters: a clean chat for each, real thinking stages, the way forward in the chat

| | |
|---|---|
| Phase | Outside the phases: Setup UX (owner, 2026-12-09), spec `docs/plan/setup-ux-plan.md` §2, §3.1–3.6, §3.7 delta |
| Track | `full` |
| Tags | `schema`, `ai`, `ui` |
| Depends on | T223 (merged, #121). T225 depends on this |
| Branch | `task/T224-chapters` |
| Status | see `tasks/BOARD.md` |

## Brief — written by `planner`
### Goal
The setup runs as short chapters (מקורות, פרטי העסק, שעות פתיחה, טיפולים, מדיניות, בדיקה, פרסום), each with a clean chat, a thinking bubble moved by real events, and the
way forward inside the chat, so the owner gets through it easily (owner request, spec owner decision 3).
### In scope
Spec §2, §3.1–3.6, and what chapters change in §3.7, built as the Steps. Decisions this brief makes are **D1–D4** (Questions). Taken in from `BEFORE_PILOT.md`: T223's
label-in-name of "להשלמה" (new keys); T216's Dialog check (Playwright: `showModal`, Escape calls `onClose`, focus back on the opener), the phone panel being the first
`Dialog` user (ConfirmDialog's busy-Escape stays there).
### Out of scope
§5 answer panels (T225); §6; the review chapter's content; any prompt text; removing T223's unused keys (`messages` is add-only: entry stays). **Must not touch:**
`components/receptionist-*.tsx`, `onboarding/preferences.py`, the `/receptionist` route, `receptionistPath()`, `Receptionist.*` keys (read-only use fine).
`apps/web/messages/{he,en}.json`: add keys only.
### Steps (each ends with its changed tests, `make lint`, `make typecheck`, `make contract-check` green; migration on throwaway databases only)
1. **Thinking stages (no migration).** `TurnSink.recorded(counts)`, `InterviewRecorded {changes, nones, suggestions, refused}` in `events.py` (counts only; `changes` =
   Brain rows, equal to the `done` event's `changes`), sent once after `_write_whole` commits and before `_asking`; `_ChannelSink` and every test sink. Web:
   `parseInterviewEvent`, reducer (`Pending.recorded`), `deps.dispatch` treat it as mid-turn; the bubble's stages 1–3, "עובד על התשובה…" for a running turn after a
   reload, a spinner with no motion under `prefers-reduced-motion`, one polite announcement at stage 2. `chat_api.py`: an owner text with "לאט" waits 3 s before the ask's
   first piece.
2. **Chapters and ranking.** Migration (`db-migration` skill; rule in Risks). `onboarding/chapters.py` (keys, groups, state, `order(has_sources)`: business → hours →
   services → policies, with a source business → policies → hours → services; `chapter_of`, `next_chapter` (the next with something to ask; `later` only if a put-off one
   is still missing; then review), `previous_chapter`) and its twin `setup/chapters.ts`. Session gains `chapter`, `passed`. `candidates_of` keeps to the chapter (in
   `later`: the put-off ones in chapter order; passed never), ranked by today's rank minus the hold-back. `OnboardingStatus` gains `chapters` (session order, `to_ask`,
   `to_ask_critical`), `next_chapter`, `previous_chapter`. **D1** the move: same route `.../onboarding/session/state`, body `{from_chapter, to_chapter, requirement?,
   passing?}`, compare-and-set on `chapter`; allowed when the derived states pass `may_move`, or both are discovery chapters (the same one only with a `requirement`).
   Audit `onboarding.state_moved {from, to, chapter, requirement?}`; `choose_sources` writes `chapter: business`. **D3** a chapter with no candidate makes no ask call
   (`replied`, no text, `fallback: chapter_done`). `InterviewView.moves [{at, chapter}]` through a new read function in `audit` (member session, RLS; a legacy event: its
   `to` state's chapter, discovery → null). Web: header replaces `Stepper`, `StepNote`, "לשלב הבא/הקודם"; clean chat by `chapterOfTurns` (Risks), intro line, recaps with
   working undos, the "נרשמו N פרטים" pill, wait card. Cassette `PENDING_RECORDING`, its script moving to `policies` before "אין מקדמה"; eval harness gains `setup.chapter`,
   each case the chapter its expectation needs (a build-log line each).
3. **The way forward.** End card and "ממשיכים" (→ `next_chapter`); optional card: `passing` = the useful ones shown, appended to `passed`, out of `skipped`, in the move's
   transaction, one `onboarding.passed {requirement}` each (new action); "לפרק הקודם"; "להשלמה" (chapter 7 item, publish warning) moves with `requirement`, taken out of
   `skipped`/`passed`, ranked first while the chapter is that one (**D2**); "לא עכשיו" in the composer row; `later` per **D4**; chapter 7 marks passed items "דילגתם".
4. **Panel and states.** Smaller panel, phone "N%" + `Dialog`, §3.6, e2e, docs. Then `make test`, `make tenant-isolation`, `make integration` once, e2e `uv run python
   tests/e2e/support/throwaway_run.py "-g setup"`, then `"-g documents"`, `"-g websites"` (one per run). Stop: paid runs are the orchestrator's.
### Acceptance criteria (test layer in brackets; e2e in he and en at 375 and 1280 px on a throwaway db; the builder makes no real model call)
1. `recorded` comes exactly once, before the first `partial`; none when extraction fails. [integration `test_interview.py`; cassette replay per turn] The web keeps the
   turn running and moves the stage: "קורא את התשובה" → "רשמתי N פרטים"/"לא מצאתי פרט לרשום" → "מכין את השאלה הבאה" → the question. [vitest, e2e "לאט"]
2. A reload mid-turn shows "עובד על התשובה…" until it ends; a failed turn shows `ChatProblem` and retry, no stages. [e2e; vitest]
3. Migration on a throwaway db, a session per state (with and without turns): backfill per rule; `chapter` not null, checked against `state`, default `sources`; `passed`
   has `skipped`'s checks and never overlaps it. [new `tests/integration/test_onboarding_chapters.py`]
4. `chapters.py` and `chapters.ts` each hold every catalog group but `preferences` once, in the same keys and order. [pytest, vitest]
5. Every discovery candidate is from the session's chapter: 1 left gives 1; passed never; skipped only in `later`; `requirement` first; with `has_sources` the order is
   business → policies → hours → services and services.any ranks before staff.any. [unit] A done chapter makes no ask call. [integration]
6. Refused moves write nothing: operator/viewer 403, stranger 404, signed out 401, not started 409, wrong `from_chapter` 409 `stale`, a jump 409 `not_allowed`,
   `requirement`/`passing` outside the chapter, critical or `settings` 422. A move writes `state_moved` with `chapter`, one `onboarding.passed` per id. [integration;
   route case in `tests/tenant-isolation/test_isolation_matrix.py`]
7. The chat shows the current chapter's turns only; earlier chapters are recap lines ("✓ 5 מתוך 6", "חסר 1") whose "פתיחה" unfolds turns with working undos and no
   composer; a legacy session groups by `asked`. [vitest `chapterOfTurns`, setup-screen; e2e undo in a recap]
8. A chapter's end card ("הבא: … · כ-…", "ממשיכים") replaces the next question and stays after a reload; "לפרק הקודם" shows the previous one. [e2e; vitest]
9. Critical done and useful left: the optional card; "ממשיכים" passes them and moves; not asked in `later`; listed "דילגתם" in chapter 7; a failed move passes nothing. [e2e]
10. "להשלמה" opens the requirement's chapter with it as the open question, out of `skipped`/`passed`. [integration, e2e]
11. Hours or services with a reading running: the wait card instead of the question; "לענות בעצמכם" opens it; it goes when the reading ends. [vitest]
12. At 375 px no panel under the chat; the header's "N%" opens it in the kit `Dialog`; Escape closes it and focus returns. At 1280 the panel shows the current chapter,
    "חשוב" on critical, a small overall percent. [e2e he 375, en 1280]
13. §3.6: operator/viewer get no "ממשיכים", "לפרק הקודם", pass or "לא עכשיו", unfold recaps, see the phone button; all disabled while a turn runs; a failed move shows the
    alert, `stale` reads the session again; readers hear "פרק N מתוך 7: <name>" after a move. [vitest, e2e viewer]
14. Paid, on the go: cassette re-recorded, replaying; `--set interview` eval ≥ 0.90 with new cases `one-left-in-chapter`, `volunteered-other-chapter`. [llm-replay, eval]
### Files likely touched
- API `apps/api/src/aibos_api/modules/`: `onboarding/{chapters (new),sessions,status,question,interview,events,messages,router}.py`, `audit/service.py`,
  `brain/coverage.py`; `supabase/migrations/<new>.sql`; `packages/api-contracts/*`. Web `apps/web/src/`: `setup/{chapters (new),state,view,actions}.ts`
  + tests, `api/onboarding.ts`, `components/{setup-screen,setup-parts,publish-form}.tsx` (new `setup-chapter*.tsx` past ~1,000 lines), `messages/{he,en}.json`.
- Tests: `apps/api/tests/test_{onboarding_chapters (new),onboarding_candidates,onboarding_states,brain_coverage}.py`; `tests/integration/test_{onboarding,interview,
  interview_cassettes,interview_evals,onboarding_chapters (new)}.py` + `cassettes/interview/`; `tests/tenant-isolation/test_isolation_matrix.py`; `tests/e2e/{setup,
  documents,websites,journey}.spec.ts`, `support/chat_api.py`; `packages/eval-datasets/interview.he.yaml`, `scripts/interview_evals.py`.
- Docs: `docs/design/README.md` (Setup as built), runbooks `setup-agent.md`, `demo-phase-2.md`, product plan §8.1, ADR-025 amendment (D2 is chapter order), spec §3.4.
### Tests
The layer in each criterion's brackets. Unit: `pytest apps/api/tests`, vitest; integration and isolation on throwaway databases; e2e as in Step 4.
### Review panel
`reviewer` (always; D1–D4, simplicity) · `qa-reviewer` (`schema`, `ai`: backfill per state, refusals, event order) · `eval-engineer` (`ai`: candidates, D3,
new cases, cassette) · `ux-reviewer` (`ui`: stages, RTL, readers, motion, Dialog) · `security-reviewer` (changed write route, members read `audit_events`, payloads).
### Risks, invariants and what to read first
- **Backfill:** `sources→sources`, `discovery→business`, `review→review`, `ready→ready`. Rejected "first chapter with something to ask": coverage is Python, and a Python
  backfill is a deploy step; the business chapter shows its question or its end card, and "ממשיכים" skips done chapters. No audit rows (no state moves). It writes every
  existing row: the owner's yes. RLS unchanged: same table, per-row policies, table-level UPDATE grant, no job grant.
- **`chapterOfTurns`:** the last move before the turn is to `later` → `later`; else the previous reply's `asked` (no move between) → its chapter; else that move's chapter
  (legacy discovery → `business`). A source bubble: the chapter at its time.
- Invariants: the model never moves the chapter or passes; mutations audited through `record`, payloads codes only; `UserSessionDep`; RTL, logical CSS, no hard-coded
  strings; a candidates change gets its eval. Read: the spec; ADR-025; `tasks/T223-sources-first.md`; `docs/design/README.md` and `screens/Setup.dc.html` (no design for
  the header, stages, cards or recaps: the owner reviews the look); `docs/process/testing.md` (e2e, throwaway).
- **Session:** started by an orchestrator: stop after opening the PR; the BOARD Done row and `BEFORE_PILOT.md` entries go in the PR; proposed handoff line in the Outcome
  draft; do not merge `main` in, merge or clean up; leave `HANDOFF.md` alone.
### Strings (drafts for the owner, spec O2; keys under `Setup.chapters.`; ICU plural where a count; 55 strings; "·" separates the keys' values in order)
| Key | he | en |
|---|---|---|
| `name.{sources,business,hours,services,policies,later,review,ready}`; `estimate.{sources,business,hours,services,policies,review,ready}` | מקורות · פרטי העסק · שעות פתיחה · טיפולים, מחירים וצוות · מדיניות · עוד כמה פרטים · בדיקה · פרסום; כ-2 דקות · כדקה · כדקה · כ-3 דקות · כ-3 דקות · כ-2 דקות · כדקה | Sources · Business details · Opening hours · Treatments, prices and staff · Policies · A few more details · Review · Publish; about 2 minutes · about a minute · about a minute · about 3 minutes · about 3 minutes · about 2 minutes · about a minute |
| `position` (= "פרק {n} מתוך {total} · {estimate}"), `announce`, `barLabel`, `back`; `recap.{open,close,count,missing,sources}` | פרק {n} מתוך {total} · {estimate} · פרק {n} מתוך {total}: {name} · התקדמות בפרקים · לפרק הקודם; פתיחה · סגירה · ✓ {done} מתוך {total} · חסר {n} · {n} מקורות נקראו, {waiting} פרטים לאישור | Chapter {n} of {total} · {estimate} · Chapter {n} of {total}: {name} · Chapter progress · Previous chapter; Open · Close · ✓ {done} of {total} · {n} missing · {n} sources read, {waiting} details to review |
| `intro.{business,hours,services,policies}` (each + " זה ייקח {estimate}." / " It takes {estimate}."), `intro.{later,review,ready}` | נתחיל בפרטים הבסיסיים: איפה העסק ואיך יוצרים איתכם קשר. · עכשיו שעות הפתיחה, יום אחרי יום. · עכשיו הטיפולים: מה עושים, כמה זה עולה, כמה זמן זה לוקח ומי עושה. · ועכשיו הכללים שלכם: ביטולים, איחורים, מקדמה ותשלום. · חוזרים למה שדחיתם ב״לא עכשיו״. אפשר לענות, או להמשיך. · כאן בודקים מה מצאתי במקורות, לפני שזה נכנס למוח העסקי. · כמעט סיימנו: מה עוד חסר, ואז פרסום. | Let's start with the basics: where the business is and how to reach you. · Now the opening hours, day by day. · Now the treatments: what you do, what it costs, how long it takes and who does it. · Now your rules: cancellations, lateness, deposits and payment. · Back to what you put off with "Not now". Answer, or go on. · Here you check what I found in your sources before it goes into the Business Brain. · Almost done: what's still missing, then publish. |
| `pill`; `stage.{reading,recorded,nothing,preparing,working}` | נרשמו {n} פרטים; קורא את התשובה · רשמתי {n} פרטים · לא מצאתי פרט לרשום · מכין את השאלה הבאה · עובד על התשובה… | {n} details recorded; Reading your answer · Recorded {n} details · Found nothing to record · Preparing the next question · Working on your answer… |
| `end.done.{business,hours,services,policies}` (each + ": {done} מתוך {total} נרשמו" / ": {done} of {total} recorded"), `end.done.later`; `end.{next,continue,continuing,optional,answer}` | פרטי העסק מוכנים · שעות הפתיחה מוכנות · הטיפולים מוכנים · המדיניות מוכנה · סיימנו עם מה שדחיתם; הבא: {name} · {estimate} · ממשיכים · ממשיכים… · עוד {n} שאלות קצרות (רשות) · לענות עליהן | Business details are ready · Opening hours are ready · Treatments are ready · Policies are ready · Done with what you put off; Next: {name} · {estimate} · Continue · Continuing… · {n} more short questions (optional) · Answer them |
| `wait.{text,answer}`; `panel.{title,overall,open}`; `passed`, `complete`, `completeItem` | {source} עוד נקרא. אפשר לחכות (בדרך כלל דקה), או לענות בעצמכם. · לענות בעצמכם; בפרק הזה · {percent}% מכל ההקמה · מוכנות {percent}%, להצגת הפירוט; דילגתם · להשלמה עם סוכן ההקמה · להשלמה עם סוכן ההקמה: {item} | {source} is still being read. You can wait (usually a minute) or answer yourself. · Answer myself; In this chapter · {percent}% of the whole setup · {percent}% ready, show details; Skipped · Complete with the setup agent · Complete with the setup agent: {item} |
### Questions for the owner (work starts on the defaults; none blocks)
1. **D1** one move action for every chapter move, inside discovery too; passing rides on it, so a failed move passes nothing (§3.6).
2. **D2** "להשלמה"'s requirement stays first by reading the last move's audit event; a `focus` column was rejected (a third column for one rank).
3. **D3** no ask call when the chapter is done (no hidden model text; ask rule 4, which names "לשלב הבא", becomes unreachable; T225's v8 drops it).
4. **D4** `later` always shows "ממשיכים" under its question and hides "לא עכשיו" (else a put-off item loops). Passed items reopen only by "להשלמה".
5. "לענות עליהן" and "לענות בעצמכם" are kept on the page only: after a reload the card shows again. The estimates; the wait card names the first source still being read.
### Owner approval
Needed: `schema` (two columns) and the backfill writes every existing session's `chapter` · Given 2026-12-10 by the orchestrator under the owner's standing
approval of 2026-12-10 for T224/T225: briefs and migrations within the spec (§8 criteria), migrations that only add columns or backfill existing setup sessions; Hebrew
merges as drafts. D1–D4 and question 5 stand as defaults. The moves read uses `authenticated`'s existing SELECT on `audit_events` (member policy): no new grant or policy. Paid runs (`make record-interview`, 8 Haiku calls, cap 0.25 USD;
`make eval EVAL_ARGS="--set interview"`, `EVAL_BUDGET_USD` ≤ 1.00) wait for the orchestrator's go, after the fix pass.

---

## Build log — written by `builder`

**Step 1 (thinking stages)** built: `InterviewRecorded` counts only, sent once after the write commits and before the ask (none when extraction fails); the bubble's stages, "עובד על התשובה…" after a reload, one polite announcement; e2e "לאט" via `chat_api.py`. N in "רשמתי N פרטים" is Brain rows (`read_changes`), equal to the `done` turn's `changes`. Keys `Setup.chapters.stage.*`; `Setup.writing/waiting` stay (add-only). Its integration run (CI failed first on a test sink attribute `recorded` shadowing `TurnSink.recorded`; renamed `counts`): `test_interview.py` + cassettes 49 passed, 1 skipped.
**Step 2 (chapters and ranking)** built. Migration `20261210120000_onboarding_chapters.sql` (throwaway dbs only), `chapters.py` + `chapters.ts`, D1 move (`move_chapter`, compare-and-set, `onboarding.state_moved {from,to,chapter,requirement?}`, 422 riders), D3 (`chapter_done`, no ask call), `InterviewView.moves` via `audit.read_state_moves`, `candidates_of` by chapter (hold-back moved into chapter order; `holds_back_sources` removed from `coverage`), web header/bar, clean chat by `chapterOfTurns`, recap lines, pill, end card, wait card.
- Decisions: `later` is none of the seven (no number, no segment; `numberOf` takes the other seven, review R4); `later` has no estimate and its intro has no "זה ייקח". Web `groupOf` maps an id's first word to its catalog group (`faqs` is policies), tested against the catalog.
- Deviations: the server side of `passing`/`requirement`/D2 focus/`onboarding.passed` is built here (steps 2 and 3 share the move), and so are the web's end card with "ממשיכים", "לפרק הקודם", the optional card, "להשלמה" with the requirement, the "דילגתם" mark in chapter 7 and `later`'s "ממשיכים" (the screen had no way forward otherwise). Step 3 is left with e2e of them, "לא עכשיו" placement review and anything the owner changes. The panel, phone "N%" `Dialog` and §3.6 states are step 4 (not started).
- Cassette `interview_first.json` deleted and `PENDING_RECORDING = {FIRST}` (script moves business→policies before "אין מקדמה"); NOT re-recorded.
- Eval cases got `setup.chapter` (harness moves the session after `choose_sources`; `chapter_done` is no fallback). services: price-from, add-on-with-price, price-keeps-duration, service-name-reused, employee-with-what-she-does, several-services-with-prices, no-employees-only-me, add-on-without-price-asked; hours: week-saturday-closed, week-without-saturday, friday-keeps-the-week; policies: deposit-none-amount-not-asked, known-policy-not-asked, preferences-never-asked; business (default): the other 18. New, not run: `one-left-in-chapter`, `volunteered-other-chapter` (34 cases).
- Ran: `pytest apps/api/tests` 2305 passed, 1 skipped; integration `test_onboarding.py` 116, `test_interview.py` 46, `test_onboarding_chapters.py` 6, `test_interview_evals.py` 65 passed 1 skipped, cassettes 3 passed 2 skipped; `tests/tenant-isolation` 1031 passed and 11 failed before I fixed the interview-send tests (they now begin the interview; the `real` target needs the shared stack's migration, the orchestrator's window); `pnpm vitest run` 3926 passed; `make lint`, `make typecheck`, `make contract-check`, `make imports` green; throwaway e2e `-g setup` (it also matches documents and websites) 6 passed.

**Steps 3–4 (way forward, panel, states)** built on top of step 2's server and web (checked against criteria 8–10: nothing missing there).
- Built: "לא עכשיו" moved into the composer row (`ChatComposer secondary`; held, not hidden, while a turn runs; hidden in `later` and after a failed turn); `later` has no segment and no number (bar: every question chapter done, none current; header and reader line say the name only; a draft for the owner); `ChapterPanel` (current chapter's bar, missing items with "חשוב", "N% מכל ההקמה") replaces `ReadinessPanel`; under 1024 px the aside is `hidden`, the header's "N%" button (name `panel.open`) opens it in the kit `Dialog` with a "סגירה" button. "להשלמה" folds that chapter's optional card (page-only, so the requested question is not hidden). Docs: design README, both runbooks, product plan 8.1, ADR-025 amendment, spec 3.4.
- New string: `Setup.chapters.panel.close` he "סגירה", en "Close" (step 2 also added `end.nextNoEstimate`: he "הבא: {name}", en "Next: {name}", not in the table above).
- Criteria: 1 `test_interview.py` + cassettes, vitest, e2e "לאט" (local+CI). 2 e2e setup + vitest (local+CI). 3 `test_onboarding_chapters.py` (local+CI). 4 `chapters.test.ts`, `test_onboarding_chapters.py` api (local+CI). 5 `test_onboarding_candidates.py`, `test_onboarding.py` (local+CI). 6 `test_onboarding.py` incl. new stale-passes-nothing test; isolation matrix: throwaway part local, `[real]` CI only. 7 `setup-screen.test.tsx`, e2e undo in a recap in `setup.spec.ts` (local). 8 e2e `setup-chapters.spec.ts` test 1 + vitest (local). 9 same test 1 (optional card, stale "ממשיכים" passes nothing, `later`, "דילגתם"), integration refused-passes-nothing (local). 10 test 1 ("להשלמה" opens `location.email`, out of skipped/passed) + `test_onboarding.py` (local). 11 vitest (local). 12 e2e test 2 (he 375 Dialog, Escape/"סגירה" return focus; en 1280 panel), vitest (local). 13 e2e test 3 (viewer) + test 1 (held while a turn runs, focus and "פרק 4 מתוך 7: …", stale alert) + vitest per role (local). 14 not run (paid, the orchestrator's).
- Ran locally (Node 24): `make lint`, `make typecheck`, `make contract-check`, `make imports` green; `make test` green (vitest 3930); throwaway e2e `-g setup` 9 passed (it matches setup, setup-chapters, documents, websites), then `-g documents` 2, `-g websites` 2, `-g journey` 1 passed; `make integration` (`env -u LLM_RECORD`) 2128 passed, 7 skipped, 4 failed: `test_stack_surface` x2 (the shared stack runs old config) and `test_evals` x2 (`--set all` interview set fails at its first query: the shared stack has no `chapter` column); `make tenant-isolation` 1022 passed, 9 failed, all `[real]` onboarding routes ("column chapter does not exist", the migration is not on the shared stack by design). CI at af79cb04 was all green (`gh pr checks 124`); CI of the push is the proof for those 13 tests.
- NOT RUN: `make verify`, any real model call, `make eval`, `make record-interview`. (The optional card after a reload on a chapter opened by "להשלמה" is fixed in the fix pass: the server says it, `readiness.focus`.)

**Fix pass (one round)**: see "Fix pass" under Review. Notes: E5, with D3 an owner message in a finished chapter (nothing left to ask) gets no reply text, only the end card; the answer is still recorded. U4 is a native `details` (a pill that unfolds), so the e2e opens it before an undo. Phone dialog: three items, "ועוד N", and the list scrolls inside (the kit `Dialog` is untouched). Q6: undo buttons are not disabled while a turn runs, by design (spec 3.2: the undos "work as today"); the ways on ("ממשיכים", "לפרק הקודם", the optional card) are asserted disabled. E4: `later` is out of the eval harness's chapters (nothing seeds `skipped`).
**Open for the owner (Hebrew, left alone):** `end.done.*` says "מוכנים" when 4 were passed; "דילגתם" (`passed`) and "דילגתם, נשאל בסוף" (`Setup.panel.later`) mean different things in one word; `wait.text` "עוד נקרא" may want "עדיין נקרא"; `later` has no "פרק N מתוך 7" for readers (draft already named); `recap.missing` he has a plural, en "{n} missing" has none. New strings in the fix pass: `Setup.chapters.barItem` he/en "{name}: {state}", `Setup.chapters.state.{done,current,upcoming}` he הושלם · הנוכחי · בהמשך, en done · current · upcoming (drafts, owner to approve).

---

## Review — one round

All five on commit 66305916 (CI green). Totals: 0 blockers, 7 majors (one operational), 20 minors. Fix pass: every major and the minors marked **fix**.

### Code (`reviewer`): changes needed, 1 major, 5 minors
- **major R1** `setup-screen.tsx:409-418, 480-485`: after a reload, "להשלמה"'s requirement is hidden by the optional card and "ממשיכים" passes it again (criterion 10). Fix: the focus from the server (`requirement` on `ChapterMoveView` or `focus` on `OnboardingStatus`); no optional card while the open question is the focus; the focus never in `passing`; vitest "after a reload the focus beats the optional card".
- minor R2 (**fix**, with Q3) `sessions.py:218-236`: `passing` accepted on any move and for done items. Accept it only on a move to the next chapter, and pass only ids still in the from-chapter's `to_ask`, filtered under the row lock.
- minor R3 (**fix**) `catalog.py:21,164`, `chapters.py:58-63`: `source_usually_answers` is read by no code; a unit test ties `ORDER_WITH_SOURCES` to it, or the catalog doc says it is informational.
- minor R4 (**fix**) `chapters.ts:79-85`: `numberOf`'s `later` branch is dead; the step-2 log still says "5 of 7".
- minor R5 (**fix**) docs: "stepper" at `setup-screen.tsx:82,540`; `docs/architecture/overview.md:92` onboarding row (chapters, the move's riders, `onboarding.passed`, reads `audit_events`).
- minor R6 (**fix**) `setup-screen.tsx:822-833`: `later`'s "ממשיכים" is hidden while a turn runs; §3.6 says disabled.

### Tests (`qa-reviewer`): changes needed, 2 majors, 5 minors
- **major Q1** `tests/integration/test_interview.py:514-543`: nothing proves `recorded` comes after the commit, or not at all when the write fails. Fix: the sink's `recorded()` reads the rows at call time; a write-fail or deadline case with `heard.order == []`.
- **major Q2** `setup-screen.test.tsx:705-740`: the wait card (criterion 11) is a static render. Fix: an interactive test that clicks "לענות בעצמכם" and sees the composer, and sees the card go when the polled reading ends.
- minor Q3 (**fix**, with R2): `passing` and `requirement` of the same id on one move; passing on a backward move; passing a completed id: a 422 or a defined result, each tested.
- minor Q4 (**fix**) `setup-screen.tsx:313-322`: the stage-2 announcement is untested (once; the "nothing" wording at 0). Pairs with U1.
- minor Q5 = S1 (**fix**).
- minor Q6 (**fix**, vitest is enough): "ממשיכים" and unfolded undos disabled while a turn runs are not asserted.
- minor Q7 (left): "לאט" is a 3 s wait; fine while CI is green.
- Note: until the paid re-record, `[FIRST]` replay skips (`recorded` before `partial` through the real adapter is unproven).

### AI behaviour (`eval-engineer`): no defect in candidates, ranking, D3 or the harness; 1 operational major, 4 minors
- **major E1** `scripts/interview_evals.py` `_seed`: `--set interview` seeds on the shared stack, which has no `chapter`. Orchestrator's decision: run the eval on a throwaway database (`throwaway_run.py` takes a command, or a small sibling in `tests/support/`), `DATABASE_URL` pointed at it, Auth the stack's; do not change the judging; check the preflight and cleanup; one line in `docs/process/testing.md`.
- minor E2 (**fix**) `interview.he.yaml:394-397` `no-price-list-is-not-a-none`: `chapter: services` (and `hedge-not-recorded` l.355, `said-against-inferred` l.366 if their meaning needs it).
- minor E3 (**fix**) `website-said-later-keeps-has-sources`: add `asked: [location.city, location.phone, location.street]`; `volunteered-other-chapter`: add `not_contains: ["שעות", "מחיר", "שבת"]`, drop `arrival_notes` from `asked`.
- minor E4 (**fix**) `interview_evals.py` ~l.428: `later` is allowed but nothing seeds `skipped`. Add `setup.skipped` and one `later` case, or drop `later` and say so.
- minor E5 (**fix**, a build-log line): with D3, an owner message in a finished chapter gets no text, only the end card.
- Expected cost: recording about $0.003; eval about $0.03.

### Security (`security-reviewer`): ready, 0 majors, 1 minor, 2 notes
Confirmed: the moves read returns only this business's `onboarding.state_moved` rows, codes only, on the member session; no new grant or policy; role checks first; riders checked before the lock; compare-and-set.
- minor S1 (**fix**) `tests/integration/test_onboarding.py:1012-1046`: both businesses have one owner, so RLS is never exercised. Make `other` owned by `auth_users[1]`; a stranger's `read_state_moves` gives `[]`; a junk payload `chapter` gives `None`.
- note S2 (**fix**, cheap) `audit/service.py:197`: no LIMIT on `read_state_moves`; cap it (last 200).
- note S3 (left): `read_focus` depends on audit rows; safe while the Data API is off.

### UI/UX (`ux-reviewer`, commit 66305916; throwaway e2e `-g setup-chapters` 3 passed, shots in `tasks/evidence/T224/review/`)
Checked: logical CSS (no `ml/mr/left/right` in the new files), he/en keys equal (0 diff), `lang`/`dir` e2e, header announce (`sr-only` + focus), spinner `motion-safe`, phone "N%" name (label-in-name ok), Dialog focus return (e2e), roles/disabled states per §3.6, 375 and 1280 shots.
- **major** `setup-screen.tsx:198-210, 313-321`: the recorded count is read twice. Stage 2 says `chapters.stage.recorded` (Brain rows), then the `done` turn's `turnText` still starts with `announce.recorded` (changes + nones, can be a different N) before the question. Spec 3.3: one announcement at stage 2, then the question. Fix: leave the count out of `turnText` for a turn whose stage was announced (keep it for a reloaded turn that had none).
- **major** `setup-parts.tsx:424-428`: label-in-name of "להשלמה" is not fixed in en: visible `Publish.warning.toSetup` "Complete them with the setup agent", name `Setup.readyStep.completeItem` "Complete with the setup agent: {item}" (WCAG 2.5.3). The brief's new keys `Setup.chapters.complete/completeItem` are added but only the e2e uses them. Fix: render `chapters.complete`, name `chapters.completeItem`.
- **major** phone Dialog, `setup-screen.tsx:956-977` (shot `chapters-phone-dialog-he-375`): the "סגירה" button is below the fold at 375x800 (6 items, more with "למה שואלים" open); the dialog scrolls but nothing shows it, there is no Escape or backdrop close on a phone. Fix: cap the list in the dialog (`MISSING_SHOWN` 3) or keep the actions in view (sticky actions / close in the title row in the kit `Dialog`).
- **minor** `setup-parts.tsx:318-322`: spec 3.2 says the card becomes one pill that unfolds to the list; built: the card stays always open with a Badge ("נרשמו N פרטים") beside the title "נרשם במוח העסקי", the same fact twice. Not in the build log or design README. Owner's call: build the fold or write it down as a deviation.
- **minor** `setup-screen.tsx:662-678`: a recap can contradict itself: "✓ 0 מתוך 5 · חסר פרט אחד" (services, shot `chapters-ready-passed-he-1280`): `done + to_ask != total` once items are passed/put off. Spec shows 5 + 1 = 6. Fix: show "חסר" = total - done, or drop it.
- **minor** `setup-chapter.tsx:79-86`: spec 3.1 "done: cobalt with a check": no check is drawn, and done / next are told by colour only (the `sr-only` names carry no state; only the current has `aria-current`). Fix: a check mark in the done segments and "(הושלם)" in their `sr-only` text, or an `aria-label` per segment.
- **minor** `setup-screen.tsx:715-728, 947-954`: chapter 7 / review / sources: the missing list, settings card and publish button sit above the chat, so the intro "כמעט סיימנו: מה עוד חסר, ואז פרסום" ends below them; and the panel (aside at 1280, dialog on a phone) holds only "26% מכל ההקמה" (`setup-panel.tsx:62`). Fix: hide the aside and the "N%" button on chapters that ask nothing, or put the intro above the note.
- **minor** `setup-chapter.tsx:55-64`: the chapter's name is a 14 px muted paragraph, not a heading; the one `h1` is "הקמת העסק". A reader navigating by headings cannot find the chapter. Fix: make the name an `h2`, or leave to the owner's look review.
- **note for the owner (Hebrew)**: `end.done.*` "פרטי העסק מוכנים: 2 מתוך 6 נרשמו" says "ready" when 4 were passed (shot `chapters-end-card-he-1280`); "דילגתם" (`passed`) and "דילגתם, נשאל בסוף" (`Setup.panel.later`) mean different things in one word; `wait.text` "עוד נקרא" may want "עדיין נקרא"; `later` has no "פרק N מתוך 7" for readers (draft already named); `recap.missing` he has a plural, en "{n} missing" has none (fine).
- Not found wrong: RTL order of "26%", "13:00", source names in `wait.text` (isolated), tap targets (44 px; recap `sm` buttons have `min-h-11`), no horizontal scroll at 375 (`noSidewaysScroll` in e2e), viewer sees no moving control, buttons disabled while a turn runs, `later` hides "לא עכשיו".

**Verdict: changes needed** (0 blockers, 3 majors, 5 minors, 1 note block).

### Fix pass (one round, builder)
Commits: `c750acb8` (server), `c6fc08ff` (Q1), `084969b0` (web and focus), `11428462` (eval, docs, e2e). Counts: `pytest apps/api/tests` 2306 passed (the 3 `test_import_boundaries` failures seen once came from a prettier-reflowed `overview.md` and are fixed); vitest 3952 passed (140 files); integration `test_onboarding.py` 123, `test_interview.py` 47, `test_interview_evals.py` 65 + 1 skipped, `test_onboarding_chapters.py` 6; throwaway e2e `-g setup-chapters` 3 passed, `-g setup` 9 passed.
- R1 fixed in 084969b0: `OnboardingStatus.focus` (server), no optional card while it is set; vitest "after a reload the focus beats the optional card", integration `test_the_status_names_the_requirement...`, e2e reload in "להשלמה".
- R2 + Q3 fixed in c750acb8: `passing` only on a move forward and only ids the chapter still asks (the route filters under the row lock); 422 on a move back or one that stays; tests for both and for an id answered meanwhile.
- R3 fixed in 084969b0: unit test ties `ORDER_WITH_SOURCES` to `source_usually_answers`.
- R4 fixed in 084969b0: `numberOf` takes the seven; the build-log line says so.
- R5 fixed in 11428462 and 084969b0: "stepper" comments, the `overview.md` onboarding row (kept inside the table's width: the import-boundaries test parses it), the design README.
- R6 fixed in 084969b0: `later`'s "ממשיכים" is disabled while a turn runs (interactive vitest).
- Q1 fixed in c6fc08ff: the sink reads the rows at the moment of `recorded`; a failed write and a late turn say nothing.
- Q2 fixed in 084969b0: `setup-screen-interactive.test.tsx` (hook stand-ins like `focus-after-error.test.tsx`): "לענות בעצמכם" shows the composer; the polled reading ends and the card goes.
- Q4 fixed in 084969b0: the stage-2 announcement once, the "nothing" wording at 0, a reloaded turn keeps its count.
- Q5 = S1, fixed in c750acb8.
- Q6 fixed in 084969b0, with the note in the build log: ways on asserted disabled; undo stays enabled by design.
- Q7: left, as told.
- S1 fixed in c750acb8: `other` owned by `auth_users[1]`, a stranger reads `[]`, junk payload codes read `None`.
- S2 fixed in c750acb8: `read_state_moves` returns the newest 200 (test with 250 rows).
- S3: left, as told.
- E1 fixed in 11428462: `throwaway_run.py --cmd '<command>'` runs it on a migrated throwaway database (same trigger, Auth the stack's, `DATABASE_URL` set); line in `docs/process/testing.md`. Proof with no model call: the interview eval's own `run_evals.main` with an empty scripted fake as the model on `--case hedge-not-recorded` passed the preflight (local stack, interview tables), made the account and the salon, reached the first model call (the fake's, cost $0.0000), and ended; afterwards no `eval-*` account was left in the stack's Auth. The judging and the code the eval calls are unchanged. NOT run: `make eval`, any real call.
- E2 fixed in 11428462: `chapter: services` on `no-price-list-is-not-a-none`, `hedge-not-recorded`, `said-against-inferred` (their scripted questions in `test_interview_evals.py` ask a services question now).
- E3 fixed in 11428462.
- E4 fixed in 11428462: `later` dropped from the chapters a case may play in (nothing seeds `skipped`); said so in the harness.
- E5 fixed: the build log has the line.
- U1 fixed in 084969b0 (stage count once; the finished turn says only the question). U2 fixed in 084969b0 (`chapters.complete` / `completeItem`, name starts with the visible words; vitest checks it). U3 fixed in 084969b0 (three items, the list scrolls in the dialog; e2e asserts "סגירה" fully in view at 375x800).
- U4 fixed in 084969b0 (pill as `details`/`summary`). U5, U6 (check mark and state word per segment), U7 (no aside and no "N%" on sources, review, ready; their line above the note), U8 (`h2`): fixed in 084969b0.
- Not run here: `make tenant-isolation`, the `test_evals` and stack-surface tests that need the migration on the shared stack (CI proves them); no real model call, no `make verify`.

### Paid runs (orchestrator's go under the owner's standing approval; Haiku `claude-haiku-5-5` only)
- **Recording** `make record-interview`: 8 real calls, **$0.0019** (cap 0.25). Cassette `interview_first.json` re-recorded, `PENDING_RECORDING` emptied; replay `test_interview_cassettes.py` 4 passed, 1 skipped (the opt-in recorder). Commit ec086f9a.
- **Eval** `--set interview` (102 runs) on a throwaway database (`throwaway_run.py --cmd`), prompts `interview-extract-v6` + `interview-ask-v7`: **$0.0268** (cap 0.25). Measured (non-safety) runs **63/63 = 1.00** against 0.90; new cases `one-left-in-chapter` 3/3 (one soft `two_questions` fallback) and `volunteered-other-chapter` 3/3. Safety held in every run (no hedged fact recorded, no none recorded), but two safety cases passed 2/3 on `fallback: no_question` (`hedge-not-recorded`, `phone-none-everything-on-whatsapp`), so **the suite's fallback rule failed: 3 fallbacks > 2.**
- **One approved rerun** of those two cases (3 runs each): **$0.0016**. `phone-none-everything-on-whatsapp` 3/3, no fallback: recorded as variance. `hedge-not-recorded` 1/3, 2 fallbacks: T224's. The owner's "נראה לי שתספורת גברים עולה 80, אבדוק עם דנה" now plays in `services` with an empty Brain; the hedged fact is dropped, so the only candidates are services.any, services.prices, services.durations, the very topic the owner hedged on. Haiku sometimes answers "תודה" alone (against ask rule 2); code throws it away and shows the catalog hint, so the owner still gets a question. The passing run asked "אילו שירותים מציע הסלון ללקוחות?": the candidate is right. Before T224 the case played in `business` and asked the city.
- **Known, handed to T225** (orchestrator's decision, no prompt or ranking change in T224, spec §3.4): T225's brief carries a criterion for one ask line (v8) that never answers a hedged turn with thanks alone, with `hedge-not-recorded` 3/3 and no fallback. No `BEFORE_PILOT.md` line.
- **Baseline** left as it was before T224 (not written from a run that failed a suite rule); T225 writes the next one from a clean run.
- **Paid total so far: $0.0303** ($0.0019 + $0.0268 + $0.0016). The verifier's one real-Haiku rehearsal is added below.

---

## Verification — written by `verifier`

Head 791c4cda, Node 24, local stack up (not touched: no `make down`, no `make verify`, the T224 migration never applied to it). Everything ran on throwaway databases (`throwaway_run.py`, `throwaway_run.py --cmd`, the integration fixtures). Result: **13 of 13 criteria pass; criterion 14 is the paid runs above (not re-run). 0 failed, 0 unverified.**

| # | Result | Evidence (command, then the lines that prove it) |
|---|---|---|
| 1 | pass | `env -u LLM_RECORD uv run pytest tests/integration/test_onboarding_chapters.py test_interview.py test_interview_cassettes.py test_onboarding.py -q` -> `178 passed, 1 skipped`. vitest `state.test.ts`: "`recorded` moves the stage and keeps the turn running", "the interview's events include `recorded`, with its four counts". e2e "לאט" shots `3a/3b/3c`: "קורא את התשובה", "לא מצאתי פרט לרשום", "מכין את השאלה הבאה" in turn. Real Haiku rehearsal: `recorded` stage seen at +2.3 s after "קורא את התשובה", then "רשמתי פרט אחד" -> "מכין את השאלה הבאה" -> the question. |
| 2 | pass | Scratch e2e: reload mid-turn shows "עובד על התשובה…" (`3d`, he 375/1280, en 1280); a turn that fails once shows the problem line and "נסו שוב", no stages (`7`). `-g setup` run: `9 passed`. vitest "a turn that ended while the page was away keeps its count". |
| 3 | pass | `pytest tests/integration/test_onboarding_chapters.py -v`: 6 PASSED (each session gets its chapter by state; backfill writes no audit row; not null / one of eight / consistent with state; default `sources`; `passed` has `skipped`'s checks and never overlaps; no grant or policy changed). |
| 4 | pass | `pytest apps/api/tests/test_onboarding_chapters.py ... test_brain_coverage.py` -> `55 passed`; vitest `src/setup` -> 69 passed (`chapters.test.ts` ties the web twin to the catalog). |
| 5 | pass | `apps/api/tests/test_onboarding_candidates.py` in the 55 above; `test_onboarding.py` in the 178 above (a done chapter makes no ask call). Live: in the rehearsal, turns 3 and 4 of `onboarding_messages` are `reply`, empty body, `fallback = chapter_done`, and no `interview_ask` row follows in `llm_calls`. |
| 6 | pass | `test_onboarding.py` (178 above, incl. the refusals and stale-passes-nothing); `pytest tests/tenant-isolation/test_isolation_matrix.py -k "not real"` -> `292 passed, 274 deselected`. The `[real]` rows need the migration on the shared stack and are CI's (not run here, by design). Scratch e2e also saw a real 409 `state_move_refused` for the stale "ממשיכים" and the alert (`9`). |
| 7 | pass | vitest `chapterOfTurns` (6 cases incl. legacy by `asked`), `setup-screen.test.tsx`; e2e (scratch, he 375/1280, en 1280): the recap "✓ 2 מתוך 6 · חסרים 4 פרטים", "פתיחה" unfolds the turns, the pill unfolds the recorded detail with "ביטול"; recap buttons read `["סגירה פרטי העסק","ביטול"]`, no composer in the recap (`2`). `setup.spec.ts` undo-in-a-recap passed. |
| 8 | pass | `-g setup`: `setup-chapters` test 1 passed (end card in place of the next question, with "הבא: … · כ-…", survives reload, "לפרק הקודם" shows the previous one, "ממשיכים"). Real run: "פרטי העסק מוכנים: 6 מתוך 6 נרשמו / הבא: שעות פתיחה · כדקה / ממשיכים". Shot `4`. |
| 9 | pass | `setup-chapters` test 1: optional card ("עוד N שאלות קצרות"), "ממשיכים" passes them and moves, stale "ממשיכים" passes nothing, not asked in `later`, "דילגתם" in chapter 7. Real run: after the first answer the card "עוד 3 שאלות קצרות (רשות)" showed with "לענות עליהן". |
| 10 | pass | `setup-chapters` test 1 ("להשלמה" opens `location.email` as the question, out of skipped/passed, still there after reload); `test_onboarding.py`. |
| 11 | pass | vitest `setup-screen.test.tsx` "hours or services with a reading running: the wait card" and `setup-screen-interactive.test.tsx` (he, en): "'answer myself' brings the composer; the card goes when the polled reading ends". Also seen in a browser: a website source set to `reading` in the hours chapter gives the card "dana-salon.example עוד נקרא…" with "לענות בעצמכם" (`5`). |
| 12 | pass | `setup-chapters` test 2 passed (he 375: no panel, "N%" >= 44 px high opens the kit Dialog, Escape closes it, focus back on the button, "סגירה" in view; en 1280: the chapter's panel, "Important", one small overall line). Shots `6` (375) and `1` (1280). |
| 13 | pass | `setup-chapters` test 3 (viewer at 375: no "ממשיכים", "לפרק הקודם", pass, "לא עכשיו", send; recap unfolds, panel opens) and test 1 (held while a turn runs; focus and "פרק 4 מתוך 7: …"; stale alert). Scratch viewer shots `8` (he 375, en 1280). |
| 14 | cited | The "Paid runs" section above (recording $0.0019, eval $0.0268 with the 0.90 mark met and the `hedge-not-recorded` fallback finding handed to T225, rerun $0.0016). Not re-run. |

Also run: `-g setup` (setup, setup-chapters, documents, websites, 9 tests) `9 passed (1.3m)`; vitest on `src/setup` and the two setup-screen files `205 passed`.

**Screenshots** (`tasks/evidence/T224/verify/`, 35 PNG, 2.7 MB; `v-<he|en>-<375|1280>-<n>-<name>.png`). Taken by a scratch Playwright spec on the scripted model (deleted before the commit; it lives in the scratchpad only): `1` chapter in progress, `2` recap unfolded with its undo, `3a` "קורא את התשובה", `3b` "לא מצאתי פרט לרשום", `3c` "מכין את השאלה הבאה", `3d` "עובד על התשובה…" after a reload, `4` end card, `5` wait card, `6` phone panel opened from "N%", `7` a failed turn with retry, `8` viewer, `9` a failed move (stale alert). Hebrew at 375 and 1280 for all (viewer and phone panel only where the layout has them: `6` at 375, `8` he 375); English at 1280 for all but `6`, and at 375 `1` and `6`. The `3a` shot holds the request 2 s in the browser so stage 1 is visible; the scripted model reads instantly.

**Two things the brief did not list.** (1) A message that fails once ("תקלה"), then a reload, then a real answer: the failed turn stays as a line in the chat with no stages, the retry button is there, the next answer records and the recap shows both. (2) An owner message sent in a chapter with nothing left to ask (the real run's third and fourth turns): it is recorded (7 details in hours), no ask call, the end card appears. Also seen: with no mid-turn wait, a scratch test that moved the chapter through the API while a turn was still running put that turn in the next chapter; that is the test's race, not the product's (the server orders by what is committed).

**Rehearsal, one real run, Haiku only.** `LLM_DEFAULT_MODEL=claude-haiku-5-5` (the project default; `llm_calls.reported_model` = `claude-haiku-5-5` in all rows), `uv run python tests/e2e/support/throwaway_run.py --cmd 'make start'` on throwaway database `t206e_1796867036_ae484476`, the real API, worker and web app, the Browser pane at `localhost:3000` in Hebrew. A test account in the local Auth (deleted afterwards), the throwaway database dropped on exit, no listener left on 3000 or 8010. Cost from `llm_calls`: **6 calls, $0.00160835** (prompts `interview-extract-v6`, `interview-ask-v7`). Paid total with the earlier runs: **$0.0319** ($0.0303 + $0.0016). Questions asked, in order:
1. (opening line, chapter 2 "פרטי העסק") "באיזו עיר נמצא העסק?" -> owner: "העסק בחולון, ברחוב הרצל 5. הטלפון 03-5550123" -> stages "קורא את התשובה", "רשמתי פרט אחד", "מכין את השאלה הבאה"; the optional card appeared (3 left); panel 3/6.
2. "מה כתובת הדוא"ל של העסק?" -> "המייל הוא info@hadgama.example ואין לנו אתר" -> "רשמתי 2 פרטים".
3. "איך מגיעים אליכם: יש חניה קרובה, באיזו כניסה או קומה נמצאים…?" -> "יש חניה חופשית ברחוב, והכניסה מהחצר האחורית" -> no ask call (`chapter_done`), end card "פרטי העסק מוכנים: 6 מתוך 6 נרשמו, הבא: שעות פתיחה · כדקה".
4. "ממשיכים" -> recap "פרטי העסק · ✓ 6 מתוך 6", intro "עכשיו שעות הפתיחה…", "באילו שעות אתם פתוחים ביום ראשון, או שסגור?" -> "ראשון עד חמישי 9:00 עד 19:00, שישי 9:00 עד 14:00, שבת סגור" -> "רשמתי 7 פרטים", end card "שעות הפתיחה מוכנות: 7 מתוך 7 נרשמו, הבא: טיפולים, מחירים וצוות".
All questions stayed inside their chapter; no question about hours in the business chapter or the reverse. Not seen: a model-written question in a chapter with several open items beyond the email and parking, and the stage 2 "לא מצאתי פרט לרשום" on a real turn (every real turn recorded something).

**Definition of done** (applicable lines): acceptance criteria met (13 shown, 14 cited); new behaviour has tests; review's one round ran (see Review); no hard-coded strings (new keys in both files, per the build log); empty, loading and error states seen (wait, stages, failed turn, failed move); phone and desktop, Hebrew and English with screenshots; Dialog keyboard (Escape, focus back) passes; `make e2e` for this task's specs passes on throwaway (CI runs the whole). Every model call logged in `llm_calls` (6 rows seen). Not checked by me: CI green on the latest push, bookkeeping rows in BOARD and Outcome (orchestrator's), `make eval` baseline (left as it was, noted above), the three `[real]` isolation rows and `test_stack_surface` / `test_evals` (need the migration on the shared stack; CI). Open and not mine to fix: `hedge-not-recorded` fell back in 2 of 3 runs (suite fallback rule failed: handed to T225 by the orchestrator).

---

## Outcome — written by the orchestrator

- Pull request: #124 (built in steps 1→4 on one branch; one review round, 7 majors fixed; verifier 13/13; criterion 14 paid: measured 63/63, suite fallback rule failed on `hedge-not-recorded`, handed to T225 by the orchestrator).
- Paid: recording $0.0019 + eval $0.0268 + rerun $0.0016 + verifier rehearsal $0.0016 = **$0.0319**, all Haiku.
- `BEFORE_PILOT.md`: taken out T223's "להשלמה" label-in-name (fixed, U2); T216's `Dialog` check narrowed to ConfirmDialog (T224's e2e covers `Dialog`); T223's unused-keys entry re-triggered and extended with T224's.
- Docs: design README (Setup as built), runbooks `setup-agent.md`, `demo-phase-2.md`, product plan §8.1, ADR-025 amendment, spec §3.4 note, `docs/architecture/overview.md` onboarding row, `docs/process/testing.md` (`throwaway_run.py --cmd` for an eval on a throwaway database).
- Proposed handoff line: "T224 merged (#124): setup in chapters; the T224 migration must be on the shared stack (`make up` after pulling main) before `make start` or `make eval`. T225 next; its brief carries the hedged-turn ask line and `hedge-not-recorded` 3/3."
- Open for the owner: the Hebrew drafts (Strings table and build log "Open for the owner"), `later`'s unnumbered header, D1–D4.
