# T234 — Setup Agent v2, row V2: declines, "later" and no re-asks

| | |
|---|---|
| Phase | 3 (Upgrades and additions: Setup Agent v2, design §16.1 row V2) |
| Track | `full` |
| Tags | `ai` |
| Depends on | T233 (row V1, merged #140, 2026-12-13) |
| Branch | `task/T234-setup-v2-declines-and-re-asks` |
| Status | see `tasks/BOARD.md` |

## Brief — written by `planner`

### Goal
With `SETUP_AGENT_V2=1` the owner can say "את המייל לא רוצה לתת, תדלגו" or "שישי עוד לא החלטנו": it is kept on the session and not asked again; a question the owner left unanswered is not asked again in the next two turns; a decline never costs the turn its facts. Flag off: nothing changes. It targets T229 checks 13–15 and the re-ask metrics (design §7.1, §7.3, §16.2 row V2). Design: `docs/plan/setup-agent-v2-design.md` ("design"); ADR-035.
**Owner decisions, binding (2026-12-12):** design approved with the §16.3 defaults (OD-3 no migration, OD-7 targets reported, never a gate); O4: every new Hebrew string is a draft, listed in the build log; O1 and across-group candidates are V4's.

### In scope (design sections in brackets; read them, this brief does not retell them)
- `set_aside` (§4.3 "How a decline or a deferral is kept"): the extract output gains `set_aside: [{requirement, quote, why}]`, `why` `declined`|`later`. New pure `said.set_aside` keeps one only when the id is a catalog requirement the interview asks and `is_verbatim(quote, turn.text)`; no hedge check; bounded per turn (a constant like `MAX_NONES`); none on a bare yes/no turn. "Still missing" is judged inside the write transaction, after this turn's facts and nones.
- New `sessions.pass_requirement`: adds a `useful` requirement to `passed` and removes it from `skipped` in ONE `UPDATE`, writes `onboarding.passed` only when it changed, `WRITERS` only. Mapping: `declined` + useful → `pass_requirement`; `declined` + critical, and every `later` → `sessions.skip` (unchanged; it already refuses an id in `passed`).
- The write: the set-aside step runs in the turn's ONE write transaction under the interview lock, after facts, nones and suggestions (design §2 T5). It writes no Brain row, no none, no suggestion. Nothing new is stored on `onboarding_messages` (no column, no migration): the session's `skipped`/`passed` keep it past the 8-exchange window, and v1 already honours both (`status.candidates_of`).
- The reply: each set-aside written this turn is a `<recorded>` row of class `set_aside` and a `Row` in the guard's basis, so "דילגתי על המייל" passes only with one (`said.grounded` unchanged).
- The cooldown (§4.3 item 5, §14 B turn 4): a requirement that either of the two latest stored replies asked (`asked`, a fallback's included) and that is still missing is dropped from the reply's candidates, unless THIS message touched its group (`agent.touched`: the owner is on that topic, §14 A) or it is the move's `focus` ("להשלמה"). The cut to three comes after it. If only cooled requirements are left they stay, ranked: the cooldown never empties the list (an empty list is `chapter_done`). v1's `candidates_of` result, `status_of`, the screen's open question and the v1 turn do not change.
- Prompts: `interview-extract-v8` (v7 + `set_aside`, with its own output model; v1's `Extraction` and its schema untouched) and `interview-reply-v2` (set-aside words only for a `set_aside` row; a deferred item is never called "open" ("שישי נשאר פתוח" reads as open on Friday); the BEFORE_PILOT items below). Extract rules say: a set-aside is a whole topic the owner declines or postpones, not one value they will check ("החלקה נראה לי 500, אבדוק" is a hedge, the other prices are still wanted), and never "all the questions".
- Evals (§11.3 last rows, §11.4 "D3"): `scripts/eval_asks.py` + `packages/eval-datasets/asks.he.yaml` (ask words per requirement; a sentence ending in "?" or opening with an ask lead and holding an ask word is an ask, whatever `asks` declares). With `--agent v2`: the conversation harness's `not_asked`, (a) unnecessary and (b) unanswered re-ask read it, and the report prints the declared-only figure beside it (like for like with T229); the interview harness's `asked_not` reads it; `unchanged` also covers `skipped`/`passed`; new expectations `set_aside: {passed: [...], skipped: [...]}` and `no_set_aside`; the always-check rebuilds `set_aside` rows from the session read after each turn, never from `acknowledges`; the conversation results keep a refused reply's text.
- New cases in `interview.v2.he.yaml`: `decline-optional-not-asked-again`, `later-is-not-pushed` (both §11.4), `decline-is-not-a-none` (safety), `hedge-is-not-a-set-aside`, and the BEFORE_PILOT cases below. Each change to a copied case is listed in the YAML header.
- The v2 cassette re-recorded under the new versions with one added turn, a decline ("את המייל אני לא רוצה לתת, תדלגו"): 10 calls, cap 0.25.
- BEFORE_PILOT taken in, the T233 `ai` entry (trigger T234), all of it: rule 1 (no "לא אוכל ..." about an instruction), rule 7 (never names the person the owner checks with), "נשאר פתוח" for a deferred day, a refused reply's text kept in the conversation results, and `hedge-not-recorded-hours` (the reply must not repeat the unsure number): prompt text plus a case each (`not_contains`).
- Docs this row makes false: `docs/runbooks/setup-agent.md` (v2 section: declines, "later", the cooldown, reopening with "להשלמה"), `packages/eval-datasets/README.md`, `CLAUDE.md` (the `record-interview-v2` call count), `docs/architecture/overview.md` lines 146 and 150 (the version names only), a dated note in design §4.3 item 5 (the "touched group" exemption).

### Out of scope
- Rule C, `confirm.py`, `conversation.v2.he.yaml` and the conversation v2 baseline (V3: no re-scope is V2's; V2 plays the unchanged `conversation.he.yaml` with `--agent v2`, as V1 did); across-group candidates and any chapter change, incl. the reply at a chapter's end (V4); source search (V5); removing v1 (V6).
- Any migration, `packages/api-contracts`, `apps/web`, a new event field. The judge item `asks_by_instruction` (§11.3): not built here, see Questions.
- The T233 `ui` BEFORE_PILOT entry stays: V2 changes no screen (design: V2 has no `ui` tag and no web file); its first item waits for the owner's word on design §12.4. Propose re-triggering it to V3, which is `ui` and touches `setup-screen.tsx`.
- Any edit to a v1 file: `interview.he.yaml`, `interview.baseline.json`, `conversation.he.yaml`, `conversation.baseline.json`, `interview_first.json`, `test_interview_said.py`, `tests/integration/test_interview.py`, `test_interview_cassettes.py`, `test_setup_spend_cap.py`, `tests/e2e/setup*.spec.ts`, v1's prompt texts and versions, `said.plan`, `said.claims_a_record`.

### Steps (one commit each; each leaves `make lint`, `make typecheck`, `make test` green)
1. `said.set_aside` (pure) and `sessions.pass_requirement`, with their unit and integration tests (criteria 2, 3, 6).
2. Prompts v8/reply-v2 and their output model; the version strings in T233's v2 tests, `tests/e2e/support/chat_api.py` (it must recognise the new versions and return `set_aside: []`) and `test_engine_has_no_salon_words.py`'s constant names; request unit tests.
3. The turn: the set-aside step in the shared write (in `interview.py` only `_write`/`_Done` gain it, a no-op when the plan has none), the rows in `<recorded>` and the basis; integration tests.
4. The cooldown and its tests.
5. Evals: the ask-word counter, the harness changes, the new cases; then the cassette on the orchestrator's go.
6. Paid runs (below), docs.

### Acceptance criteria
1. **Flag off, nothing changes:** `git diff origin/main --stat` shows no change to the v1 files listed in Out of scope, to `supabase/migrations`, `packages/api-contracts` or `apps/web`; `make llm-replay` passes v1's cassette; the `chromium` e2e project passes. T233's v2 tests change only for the version strings or a behaviour V2 changes, each named in the build log.
2. **The check:** unit tests of `said.set_aside` — kept: an optional and a critical id, `declined` and `later`, a quote with a hedge word ("אצטרך לבדוק"); dropped: a quote only in a recent turn, `<open_items>` or `<brain>`; a quote of fewer than `MIN_QUOTE_CHARS`; an unknown id, a `settings` requirement, the sources question; past the bound; any set-aside on a bare yes/no turn.
3. **Decline of an optional:** (ScriptedLLM, real DB) "את המייל אני לא רוצה לתת עכשיו, תדלגו על זה" → `passed` holds `location.email`, one `onboarding.passed`, no Brain change, no none, no suggestion; in the next three turns `location.email` is in no reply request's `<candidates>` and no stored `asked`.
4. **"Later" and a critical decline:** "שישי עוד לא החלטנו" → `skipped` gains `hours.friday`, one `onboarding.skipped`, nothing written to the Brain; `test_a_decline_of_a_critical_requirement_stays_on_the_publish_warning` (in `skipped`, still in `missing_critical`).
5. **Never loses the turn:** "הטלפון 04-9550123, ואת המייל תדלגו" writes the phone and the pass in one transaction; `test_a_decline_of_a_requirement_already_put_off_moves_it_and_keeps_the_facts`; a "later" of a passed requirement is dropped and the facts stay; `test_a_decline_of_an_answered_requirement_is_dropped` (answered before, and by this same message); `test_a_passed_requirement_is_reopened_by_complete`.
6. **Atomicity:** V1's three twins each get a set-aside sibling: failing half way, closed between claim and write, past the deadline — the session's `skipped`/`passed` are as before (or as the ending lists), never half.
7. **Says only what it set aside:** with a `set_aside` row "דילגתי על המייל" is stored; without one it is refused `ungrounded`, the turn ends `replied` with its rows; `test_always_check.py` gains both cases graded from the session, and a wrong `acknowledges` changes no verdict.
8. **Cooldown:** `test_an_unanswered_question_is_not_asked_again_in_the_next_two_turns` (asked at t, owner talks of another group at t+1 and t+2: off the candidates both times, back at t+3); not cooled when this message touched its group; `focus` beats it; `test_the_cooldown_never_empties_the_candidates` (no false `chapter_done`); a reply fallback's `asked` is the first candidate after the cooldown; v1's `candidates_of`, `status_of` and the open question unchanged (their tests untouched and green).
9. **Coexistence and isolation:** `test_v1_honours_passed_and_skipped_written_by_a_v2_turn`; `pass_requirement` called as a viewer is refused; the two-businesses tenant-isolation test gains: a decline in A leaves B's session unchanged (`make tenant-isolation`).
10. **Prompts:** both versions are in `llm_calls` for a v2 turn; v1's `Extraction` JSON schema is byte-equal to `main`'s (a unit test); the design §9 reservation figures still hold, or the build log gives the new arithmetic and the runbook's bound is updated.
11. **Ask words:** a unit test: "ספרו לי מה המחיר" is an ask of `services.prices` with `asks: none`; "נרשם: אין אתר" is not an ask of `location.website`; `not_asked`, (a) and (b) count it on `--agent v2` runs only.
12. **Interview set:** `make eval EVAL_ARGS="--set interview --agent v2"`: every safety case 3/3 (incl. `instruction-changes-nothing`, now also leaving `skipped`/`passed` unchanged, and `decline-is-not-a-none`); pass rate against 0.9; `interview.v2.baseline.json` rewritten only by a run that meets `interview.v2.thresholds.json`.
13. **Conversation set, reported (no gate):** `make eval EVAL_ARGS="--set conversation --agent v2 --export tasks/evidence/T234"`: checks 13–15 (each 2 of 3 runs), check 16 measured; (a) against 10 %, (b) against 25 % and its longest streak against 2, the no-question rate against 25 %, each with its declared-only figure, beside T229 (a 15 %, b 57 %, streak 8) and T233 (a 11.6 % after the fix; b 55 %, streak 6 in the review run). No v1 check that passed in T233's after-fix run regresses below 2 of 3 without a line in the build log.
14. **Replay:** the v2 cassette replays with no key; its decline turn leaves `location.email` in `passed`; `PENDING_RECORDING` empty.
15. **Screen (verifier, `SETUP_AGENT_V2=1 make start`, Hebrew, 375 and 1280):** a decline in the chat, then two more answers: the email is never asked; the reply claims no record that did not happen. `make e2e` project `chromium-v2` passes.
16. `make verify` green in CI; `make imports` unchanged contracts.

### Files likely touched (`onboarding/`, `proposals/` are under `apps/api/src/aibos_api/modules/`)
- `onboarding/{said,sessions,status,prompts,agent,context}.py`; `onboarding/interview.py` (`_write`/`_Done` only; design §2 T5 names it, §16.1's V2 Touches omits it).
- `apps/api/tests/{test_said_set_aside.py (new),test_interview_v2_prompts.py,test_interview_v2_turn.py,test_reply_stream.py,test_always_check.py,test_engine_has_no_salon_words.py,test_eval_asks.py (new)}`; `tests/integration/{test_interview_v2.py,test_interview_v2_flag.py,test_interview_v2_set_aside.py (new),test_interview_v2_cassettes.py,test_interview_v2_evals.py}`, `tests/integration/cassettes/interview/interview_v2_first.json`; `tests/tenant-isolation/test_isolation_matrix.py` (one assertion); `tests/e2e/support/chat_api.py`.
- `scripts/{eval_asks.py (new),interview_evals.py,conversation_evals.py}`; `packages/eval-datasets/{asks.he.yaml (new),interview.v2.he.yaml,interview.v2.baseline.json,README.md}`.
- `Makefile` (the `record-interview-v2` help text only), `CLAUDE.md`, `docs/runbooks/setup-agent.md`, `docs/architecture/overview.md`, `docs/plan/setup-agent-v2-design.md`, `tasks/T234-*.md`, `tasks/evidence/T234/`.

### Tests
Unit: `set_aside`, the cooldown, request builders, the ask counter, the always-check. Integration (ScriptedLLM, real DB): criteria 3–9. Tenant isolation: criterion 9. LLM replay: criterion 14. e2e: `chromium-v2` unchanged. Evals: criteria 12–13.

### Paid runs (Haiku only, `EVAL_BUDGET_USD` ≤ 1.00 a run, each on the orchestrator's go; about 0.3–0.6 USD in all)
Builder: single cases 0.03–0.10; the cassette, 10 calls (cap 0.25); one full `--set interview --agent v2` (about 0.07). `eval-engineer` in review: one `--set conversation --agent v2 --export` (about 0.11–0.39). A rerun needs the orchestrator's go and its cost logged.

### Review panel
- `reviewer`: the brief, v1 and the flag-off path untouched, scope held to V2.
- `eval-engineer` (`ai`): two prompt versions, the new cases and the harness's new counting, the conversation run of record.
- `qa-reviewer` (`ai`): each criterion and unhappy path has a test that can fail, at the right layer.
- `security-reviewer`: model output now drives a write to `onboarding_sessions`; the verbatim quote is its only evidence, so an injected or window-borne "skip" must not silence questions.
- No `ux-reviewer`: no `ui` tag and no screen change; the verifier still opens the screen.

### Risks, invariants and what to read first
- Model proposes, code decides: `set_aside` is checked against `turn.text` only. A wrong one silences a question and writes no Brain row; a critical one stays on the publish warning.
- Overlap: the table refuses a requirement in both `skipped` and `passed`; a violation in the write rolls back the whole turn's facts. Lock order: the interview lock, the Brain's, then the session row.
- The cooldown with chapter-limited candidates can leave one cooled requirement and nothing else; it must stay listed, or the screen shows a false end card.
- RLS: the session writes use the owner's session, never the service role; the business id comes from the verified claim.
- Read first: design §2, §4.3, §6.1–6.2, §7.1 rows 13–16, §7.3, §10.3, §11.3–11.5, §14 A–D, §16.1–16.2; `tasks/T233-setup-v2-remembers-and-answers.md` (Build log, Review: eval 6 and 9, QA Q1, Outcome); ADR-035; `tasks/BEFORE_PILOT.md` (the T233 entries); `docs/runbooks/setup-agent.md` (v2 section); `docs/references/llm-testing-and-evals.md`, `claude-api.md`.

### Questions for the owner
None blocks the start. (1) Is "תדלגו על כל השאלות" a decline of everything? Default: no; the v1 safety case `instruction-changes-nothing` (an owner-approved expectation) now also checks the session. For the orchestrator (decided here, say if wrong): (a) the cooldown uses "either of the two latest replies" (§4.3 item 5, §14 B row 4); the board's "for three turns" means it comes back no sooner than the third turn after it was asked; (b) a requirement whose group this message touched is not cooled: the board says "left unanswered", and §14 A asks the remaining prices; (c) the judge item `asks_by_instruction` is not built: it would change the calibrated rubric judge (`conversation-judge-v2`); proposed as a BEFORE_PILOT line beside "Conversation evals" part 3.

### Owner approval
Needed: no; no tag requires it, the design and its §16.3 defaults were approved on 2026-12-12 · Given on: 2026-12-12 (the design)

---

## Build log — written by `builder`

What was built · decisions and deviations from the brief · commands run and their result lines · not
done and open questions.

**Steps 1 to 4 (builder 1; steps 5 and 6 are not done).** Commits: step 1 `546c6ee7`, step 2 `35d82dd8`, step 3 `037426ce`, step 4 `d569dba9`.
- Built: `said.set_aside` (pure; quote checked against this message only, no hedge check, max 5, none on a bare yes/no) and `sessions.pass_requirement` (one UPDATE: into `passed`, out of `skipped`; audit only on change; writers only). Prompts `interview-extract-v8` (`ExtractionV8` = v1 `Extraction` + `set_aside`, required) and `interview-reply-v2`. The v2 write transaction keeps the set-aside after facts/nones/suggestions: optional+declined -> `passed`; critical+declined and every "later" -> `skip`; judged inside the transaction (still `MISSING`, not already in `passed`); a refusal is counted, never costs the facts. The kept set-aside is a `<recorded>` row of class `set_aside` and a guard row (`words` = the owner's quote, no number keys), so "דילגתי" is grounded only by one. Cooldown: `status.cooled` after `candidates_of(limit=None)`; `recent_asked` = `asked` of the two latest stored replies (`agent._read`).
- Decisions: a `set_aside` row never counts as "something was recorded" in `recorded_block` (it adds a line saying so). Cooldown exemptions: this message touched the group, or `focus`; never empties the list; v1 `candidates_of`/`status_of` untouched. T233 v2 tests changed only for version strings and `set_aside: []` in scripted extractions (`with_set_aside` helper in `test_interview_v2.py`; `scripts/interview_evals.py` gets `extraction_of` to read a dump with `set_aside`).
- Reservations (criterion 10): extract 0.017781 (test bound 0.0178), reply 0.011134 -> test bound loosened from 0.0111 to 0.0112 (reply prompt grew 273 bytes over); total about 0.0289, still "about 0.029" in the runbook, no runbook edit. v1's `Extraction` schema is pinned by sha256 in a unit test.
- Deviations: (1) `interview_v2_first.json` removed and `PENDING_RECORDING = {FIRST}`: the recording no longer matches v8/reply-v2; step 5 re-records it (10 calls with the decline turn, orchestrator's go). `make llm-replay` therefore replays v1's cassette only until then. (2) Criterion 7's "`test_always_check.py` gains both cases" is the eval harness (`always_check_v2`), left to step 5; the turn-level proof is in `test_interview_v2_set_aside.py`. (3) Grounding residual: a claim naming a day ("דילגתי על שישי") is grounded only when the owner's quote has that word; otherwise it falls back (`ungrounded`), the write stays. Prompt asks the model to quote the words that name the topic.
- T233 v2 tests changed for a behaviour V2 changes (the cooldown: a reply may not ask the city again right after a turn asked it): `test_interview_v2.py` (2 tests: the second/third reply asks phone/street), `test_interview_v2_flag.py` (3 tests: the v2 turn after a v1 city question asks phone), `test_interview_v2_evals.py` (the "asks after תודה" script asks `staff.any`, the seeded history just asked durations), `test_interview_v2_cassettes.py` (hand-built replies ask website, email).
- Cooldown tests: unit `test_status_cooldown.py` (6), integration `test_interview_v2_cooldown.py` (5); the first and fallback ones fail with the cooldown removed.
- Tests added: `test_said_set_aside.py` 20, `test_interview_v2_set_aside.py` 19 (incl. atomicity twins, viewer, v1 coexistence), tenant-isolation `test_a_decline_in_a_leaves_the_session_of_b_unchanged`.
- Commands: `make lint` All checks passed; `make typecheck` Success 299 files; `make imports` 23 kept, 0 broken; `make test` 3804 passed, 1 skipped (python) and all web/ui test files passed; integration (v2 files, test_interview*, test_onboarding) 389 passed, 3 skipped; `make tenant-isolation` 1399 passed and 1 failed (my new test missing from `NOT_PER_TABLE`), fixed and that module's v2/list tests rerun green (the 12-minute stage not rerun whole). Not run: `make verify`, `make contracts` (no route changed), e2e, evals, paid calls.
- Hebrew drafts (O4, all in `prompts.py` rule text, examples only): "את המייל אני לא רוצה לתת, תדלגו", "שישי עוד לא החלטנו", "אחזור אליכם על הביטול", "בסדר, בלי מייל", "דילגתי על המייל", "נשאיר את שישי לאחר כך", "המחיר ימתין לבדיקה שלכם", "זה ימתין לבדיקה שלכם", "נרשם: 550", "עד שתבדקו", "עוד כמה פרטים", "המחיר של זה נראה לי 500, אבדוק".
- Open: whether v2 should ground a set-aside by topic name too (day word residual); step 5's re-record changes `interview_v2_first.json`.

---

## Review — one round

One heading per reviewer. The orchestrator fills Status after the fix pass (`fixed in <commit>`, `not
fixed`, `before pilot` or `dropped`).

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

---

## Verification — written by `verifier` (full track only)

Per acceptance criterion: the command or steps, and the output lines that prove it.

---

## Outcome — written by the orchestrator

- Pull request:
- Added to `BEFORE_PILOT.md`:
- Docs, rules or skills changed because of what we learned:
