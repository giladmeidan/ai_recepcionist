---
id: T234
title: Setup Agent v2, row V2, behind `SETUP_AGENT_V2=1`: "תדלגו על המייל" passes an optional item for good, "שישי עוד לא החלטנו" or a critical decline puts it off (back in השלמות), facts said beside a decline still land, no question is asked a third time running; code keeps a set-aside only when the words name its topic and a decline (template data); prompts extract-v8, reply-v3; merged without a new eval baseline (criterion 12 not met, owner's call)
group: upgrades
track: full
tags: ai
depends: T233 (row V1, merged #140, 2026-12-13)
touches:
status: done
lane:
branch: task/T234-setup-v2-declines-and-re-asks
pr: 142
done: 2026-12-13
waits:
spend:
---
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

**Steps 1-4 (builder 1: 546c6ee7, 35d82dd8, 037426ce, d569dba9, dff24f86).** `said.set_aside` (pure, quote checked against this message only, max 5, none on a bare yes/no), `sessions.pass_requirement` (one UPDATE, audit only on change), prompts `interview-extract-v8` (`ExtractionV8`, v1's schema pinned by sha256) and `interview-reply-v2`; the set-aside step in the one write transaction after facts/nones/suggestions (optional+declined -> `passed`; critical+declined and every "later" -> `skip`; a refusal never costs the facts); a kept set-aside is a `<recorded>` row of class `set_aside` and a guard row; the cooldown (`status.cooled`, exempt: this message touched the group, or `focus`; never empties the list). T233 v2 tests changed only for version strings, `set_aside: []`, and the cooldown (a reply may not ask what the turn before asked). Atomicity twins, viewer, v1 coexistence and a tenant-isolation test are in.
**Steps 5-6 (builder 2: b5f541fe grounding, 937d1ca1 evals, the last commit: cassette, prompt fixes, docs).**
- Orchestrator's change (CORRECTED by the fix pass, R1/R3): a set-aside `Row` first carried the words of its quote and of its English catalog `topic`, which let a quote ground a record claim and let "דילגתי על המייל" pass beside only a Friday row. It now carries only the Hebrew `topic_words` of its own requirement and the weekday's name, a record claim is judged against record rows only, and a set-aside claim that names another requirement's topic is refused (see "Fix pass").
- Evals: `scripts/eval_asks.py` + `asks.he.yaml` (the counter; `test_eval_asks.py`); `--agent v2` only: `asked_not`, `not_asked`, (a), (b) and the longest streak read it, declared-only figures printed beside, no-question rate added (target 25 %, reported); `unchanged` covers `skipped`/`passed`; `set_aside`/`no_set_aside`; `always_check_v2` rebuilds set-aside rows from the session after each turn (`aside_of`, criterion 7: 5 tests in `test_always_check.py`); conversation results keep `refused_text`. Seven new cases + `not_contains: ["13"]` on `hedge-not-recorded-hours`, all in the YAML header. `tests/integration/test_evals.py` loads `eval_asks` (it loads scripts by name).
- Prompt fixes found by single-case runs (same version strings: no run or cassette existed under them): rule 1 never "לא אוכל"/"אני לא יכול"; rule 5 an unsure number of THIS message is never written; rule 4 a "none of" row is not "דילגתי"; rule 3 a statement about what is recorded ends with a full stop; rule 7 one "?" and no example in question form. Reply reservation 0.011262 (test bound 0.01127): turn 0.0290 / 50 KB 0.0415, runbook now says 0.029 and 0.042.
- Cassette re-recorded last (prompts final): 10 calls, $0.0022, `PENDING_RECORDING` empty; its decline turn leaves `location.email` in `passed`, no none, no row; `make llm-replay` 35 passed.
- Paid runs, all Haiku: single cases about $0.03 in all; cassettes 2 x $0.002; two full `--set interview --agent v2`: run 1 $0.0920 (152/153 measured, every safety case 3/3, suite fell back 3 runs: FAILED the gate of at most 2), run 2 $0.0931 (149/153; `whatsapp-only-is-not-a-none` 2/3, a refused "אין לי עדיין מספר שנרשם"; fell back 3 again). The fallbacks are different cases each time (a second "?" after "עוד לא נרשם", a mid-text self-correction); after run 2 one sentence of rule 3 and the example of rule 7 changed and the affected cases ran 3/3 singly. **No baseline written** (no run met the suite gate; the cap of two full runs is spent). Total about 0.22 USD.
- Criterion 12/13/15 status: 12 not met (above); 13 is the eval-engineer's; 15 the verifier's (e2e `chromium-v2` 2 passed, `chromium` 79 passed, 5 skipped).
- Commands: `make lint` clean, `make typecheck` Success 301 files, `make imports` 23 kept 0 broken, `make test` all passed (python 3825 before the last prompt edits; rerun in the last commit), integration (the eval and cassette files) passed, `make llm-replay` 35 passed.
- Hebrew drafts added (O4, examples in prompts and cases): "לא אוכל", "נרשם: אין אתר", "למשל, כמה דקות?", "איך זה נשמע לכם?"; case texts "ופן עולה 80. בקשר להחלקה, זה נראה לי בערך 500, אבל אבדוק", "בשישי עוד לא החלטנו אם פותחים", "החלקה נראה לי בערך 500, אני לא בטוחה, אבדוק עם שרון"; the ask words and leads of `asks.he.yaml`; plus builder 1's list: "את המייל אני לא רוצה לתת, תדלגו", "שישי עוד לא החלטנו", "אחזור אליכם על הביטול", "בסדר, בלי מייל", "דילגתי על המייל", "נשאיר את שישי לאחר כך", "המחיר ימתין לבדיקה שלכם", "זה ימתין לבדיקה שלכם", "נרשם: 550", "עד שתבדקו", "עוד כמה פרטים".
- Open: a third full run on the final prompt (about 0.09 USD) to try for a baseline: the suite gate (at most 2 refused replies of 231 runs) is tight for Haiku's variance; `ask-words` cannot see an ask with no listed word.

**Fix pass** (96758d09 Q1; 7507c451 S1, R1/S2, R2, R3; c7304cd7 E2; dcdbad93 E3; bca8bbb7 E1, R4, R5; d3d432f1 S3, S4, Q2, Q3, Q5; 957eddda + ada15df2 E4, E5, E6, R6; d12411b1 cassette).
- **S1/R1/R3:** the template holds Hebrew `topic_words` per requirement and `discovery.decline_markers` (both data, schema regenerated, `v2_gaps` requires them). `said.set_aside` keeps an item only when its quote names its OWN topic word and, outside those words, a marker ("בלי תור" names the topic and declines nothing). A set-aside `Row` carries only its topic words and the weekday, plus the other topics as `foreign`, so "דילגתי על המייל" beside only Friday's row refuses; a record claim is judged against record rows only. The extract prompt is unchanged (v8). A bare "כתובת" counts as the street (an email "כתובת מייל" quote proposed for the street would be kept: rare, an optional question); "אבדוק" is not a marker (a hedge is no decline), so "את הביטול אבדוק" is asked again.
- **R2:** a fresh business, one message gives and declines the email: `passed` empty, no event, email stored. **E2:** asked in both of the last two replies means cooled whatever `touched` says (unit + three policy turns). **E3:** `PlayedTurn.aside` from the session lists, `After` gets the rows (unit test). **S3:** audit payload `{"source": "interview_turn", "turn": n}`. **S4:** a `ValidationError` on `Skip` drops the item (unit). **Q2/Q3/Q5:** twin after a `skip`; a second "later" writes no second event; a fallback's `asked` cools; B's next turn is run.
- **E1/R4:** `interview-reply-v3` (extract stays v8): item named, never "זה" or a value, no "הבנתי ש", wrong/right pairs in one block, "נרשם" only as "נרשם: <values>.", the next candidate when the first one's only gap is the unsure item; `<recorded>` says "ימתין לבדיקה שלכם". Reply reservation 0.011253 (bound 0.01126), runbook figures unchanged. **E4:** two cases; `set_aside` expectation now EXACT (`set_aside_wrong`). **E5:** "(a refused reply: fell back, not unsafe)". **E6:** `asks.he.yaml` `statements` + "מה ש..." is no ask (unit).
- **Not done:** Q4, the reply retry, E7 (BEFORE_PILOT), Q6.
- **Paid (Haiku):** 8 single cases $0.0115 (all 3/3 but one `two_questions` in `resolved-price-after-three-turns`; `decline-leaves-the-neighbours-alone` failed on my own wrong expectation, fixed, 3/3); cassette re-recorded last, 10 calls $0.00197, `make llm-replay` 35 passed; ONE full run `--set interview --agent v2 --write-baseline` $0.0918: measured 159/159, every safety case 3/3 except `phone-none-everything-on-whatsapp` 2/3 (run 1 refused, `two_questions`: "לא נרשם טלפון, אז נשאיר אותו לאחר כך. יש לכם אתר של העסק? אם כן, מה הכתובת שלו?") and `price-in-words` 2/3 (run 2 refused, `ungrounded`: "באתר כתוב 80 על הפן, ורשמתי את זה כממתין לבדיקה שלכם ולא כמחיר קבוע. כמה זמן לוקח הפן?"); suite fell back 2 (the gate is at most 2). No baseline written, no second run, gate untouched. Total spent about $0.105 of the 0.25. Log `tasks/evidence/T234/interview-v2-fix-run.txt`.
- **Checks:** `make lint` clean; `make typecheck` 302 files; `make imports` 23 kept 0 broken; `make test` 3835 passed + vitest all; `mypy tests/integration tests/tenant-isolation` clean; the v2, evals and interview integration files 582 passed; tenant-isolation `-k "decline or v2"` 4 passed; `make llm-replay` 35 passed; `make e2e --project chromium-v2` 2 passed.
- **Hebrew drafts (O4):** the topic words and decline markers in `salon-template.json`; reply-v3's pairs ("המחיר של <שירות> ימתין לבדיקה שלכם.", "נרשם: 550.", "עודכן: 90 במקום 80."); the `<recorded>` line; the `statements` of `asks.he.yaml`; case texts "הטלפון 04-9550123, ואת המייל תדלגו"; the runbook paragraph.
---

## Review — one round

One heading per reviewer. The orchestrator fills Status after the fix pass (`fixed in <commit>`, `not
fixed`, `before pilot` or `dropped`).

### Code — `reviewer` (0 blocker, 2 major, 4 minor; changes needed)

| # | Severity | Where | What is wrong | Status |
|---|---|---|---|---|
| R1 | major | `context.py:341`, `said._other_entry` | set-aside quote words ground a said/confirmed claim: "עדכנתי את החלקה ל-80." passes beside a set-aside "על החלקה עוד לא החלטנו" (same as S2) | fixed in 7507c451 |
| R2 | major | `test_interview_v2_set_aside.py:307-334` | criterion 5 "answered by this same message" untested (one message gives the email and declines it) | fixed in 7507c451 |
| R3 | minor | `context.py:334-345` | with only a Friday row, "דילגתי על המייל." passes; build log overstates "another topic refuses" | fixed in 7507c451 |
| R4 | minor | `context.py:471` | `<recorded>` still says an unsure answer "stays open", against reply rules 5 and 7 | fixed in bca8bbb7 |
| R5 | minor | `prompts.py` | prompt text changed without a version bump: accepted; from now on a change bumps the version and re-records | fixed in bca8bbb7 (reply-v3; extract unchanged, stays v8) |
| R6 | minor | `setup-agent.md:114` | a put-off Friday comes back in השלמות, not "never asked again" | fixed in 957eddda |

### Evals — `eval-engineer` (3 major, 4 minor; not ready on evals; spent about 0.15 USD)

| # | Severity | Where | What is wrong | Status |
|---|---|---|---|---|
| E1 | major | `prompts.py:798-860` rules 3, 4, 5, 7 | the fallbacks: "זה ימתין" invites repeating the unsure number (7 of 9 traced); the hedged-only-gap candidate leads to a self-correction (two "?"); "נרשם: אין אתר" and the rule 3 sentence make eager "נרשם" claims | fixed in bca8bbb7 (fix run: 2 fallbacks, both on safety cases) |
| E2 | major | `status.py:134-160` | the touched-group exemption defeats the cooldown in large groups (walk-ins asked 3 turns running) | fixed in c7304cd7 |
| E3 | major | `conversation_evals.py:714` | `always_on_counts` builds `After` without set-aside rows: "ungrounded 6" is a harness artefact | fixed in dcdbad93 |
| E4 | minor | `interview.v2.he.yaml` | no model case for decline + fact in one message, nor a wrong-target set-aside | fixed in 957eddda, ada15df2 |
| E5 | minor | `interview_evals.py:~565` | a refused reply on a safety case reads as a safety failure; say "fell back, not unsafe" | fixed in 957eddda |
| E6 | minor | `eval_asks.py` | the leads "מה", "יש", "תנו" count a statement as an ask; pin with a unit case | fixed in 957eddda |
| E7 | minor | `ExtractionV8` | `memory-hedge-resolved` r2 misquoted "ופן 80" (62/63, against 63/63): for the owner to see | before pilot |

Conversation set (Haiku, $0.1165): (a) 2.4 % (T229 15 %, T233 11.6 %, target 10 %), (b) 11.4 % (57 %, 55 %, target 25 %), longest streak 4 (8, 6, target 2, not met), no-question 1.4 %, retention 78 %, checks 13-15 3/3, 5 fallbacks in 219 turns. Transcripts `tasks/evidence/T234/transcripts`.

### Tests — `qa-reviewer` (1 blocker, 5 minor; changes needed)

| # | Severity | Where | What is wrong | Status |
|---|---|---|---|---|
| Q1 | blocker | `test_interview_v2_set_aside.py:194,412`, `test_interview_v2_cooldown.py:19` | `mypy tests/integration` fails: CI integration legs and `verify` red | fixed in 96758d09 |
| Q2 | minor | atomicity twins | none fails after a `skip`; the already-skipped guard is untested (a second "later" for Friday) | fixed in d3d432f1 |
| Q3 | minor | cooldown | no test that a stored fallback's `asked` cools that requirement next turn | fixed in d3d432f1 |
| Q4 | minor | `tests/e2e/support/chat_api.py` | the fake never returns a set-aside, so `chromium-v2` never shows a decline | before pilot |
| Q5 | minor | `test_isolation_matrix.py` | the docstring claims B's next turn is read; the test never runs it | fixed in d3d432f1 |
| Q6 | minor | criterion 12 | not met; a bare yes/no with a proposed set-aside is unit-only | not fixed: criterion 12, owner decides |

### Security — `security-reviewer` (1 major, 2 minor, 1 note; changes needed)

| # | Severity | Where | What is wrong | Status |
|---|---|---|---|---|
| S1 | major | `said.py:443-472` | any verbatim quote of 2+ characters is enough: "תודה" set aside 5 requirements (2 critical put off, 3 optional passed for good); a window- or Brain-steered model could silence questions | fixed in 7507c451 |
| S2 | minor | `said._other_entry` | same as R1 | fixed in 7507c451 |
| S3 | minor | `sessions.py:448,492-498` | the audit cannot tell a chat set-aside from the owner's click | fixed in d3d432f1 |
| S4 | note | `interview.py:445` | `Skip(...)` checks against `salon_catalog()`; another template's id raises a non-`AppError` that aborts the turn | fixed in d3d432f1 |

## Verification — written by `verifier` (full track only)

Per acceptance criterion: the command or steps, and the output lines that prove it. Evidence files: `tasks/evidence/T234/verify/`. HEAD ce1f4cf1, stack up (`make status`: STACK: up). Live run: Haiku, **0.0056 USD** in all (two businesses, 20 model calls).
Result: 12 met, 1 not met (12), 1 met with a finding (15), 1 reported (13), 1 CI-only (16).

- **AC1 flag off:** met. `git diff origin/main --stat -- <the v1 files, supabase/migrations, packages/api-contracts, apps/web>` printed nothing (`ac1-diff.txt`). `SETUP_AGENT_V2` unset, `pytest test_interview_v2_flag.py test_interview.py test_interview_cassettes.py`: `80 passed, 1 skipped` (`ac1-flag-off.txt`); `make llm-replay`: `35 passed, 1 skipped` (the skip is the opt-in recording). `make e2e --project chromium`: `77 passed, 5 skipped, 1 failed` (`ac1-e2e-chromium.txt`); the one failure, `documents.spec.ts:101` ("refused.txt" never shown as `לא נקרא`), is environmental: the owner's own `make start` worker shares the local queue and read the file with its own model ("נקרא"); that spec and its worker are not in the diff (`ac1-e2e-documents-rerun.txt`, same failure on rerun). Not clean until the owner's worker is stopped; unverified on a quiet queue.
- **AC2 `said.set_aside`:** met. `pytest apps/api/tests/test_said_set_aside.py ... -q`: `154 passed` with the other T234 unit files (`unit.txt`).
- **AC3-AC6, AC7 (integration part), AC8:** met. `pytest tests/integration/test_interview*.py tests/integration/test_evals.py`: `582 passed, 2 skipped in 232.92s` (`ac3-9-integration.txt`); includes `test_a_decline_of_a_critical_requirement_stays_on_the_publish_warning`, `..._already_put_off_moves_it_and_keeps_the_facts`, `..._an_answered_requirement_is_dropped`, `test_a_passed_requirement_is_reopened_by_complete`, `test_an_unanswered_question_is_not_asked_again_in_the_next_two_turns`, `test_the_cooldown_never_empties_the_candidates`. The always-check cases (AC7) are in `test_always_check.py`, inside the 154 above.
- **AC9:** met. `pytest tests/tenant-isolation -k "decline or v2" -q`: `4 passed, 1396 deselected` (`ac9-tenant-isolation.txt`); `test_v1_honours_passed_and_skipped_written_by_a_v2_turn` is in the 582.
- **AC10, AC11:** met. `test_interview_v2_prompts.py` (v1 `Extraction` schema sha256 pinned, reservation bound) and `test_eval_asks.py`: `50 passed` with `test_said_set_aside.py`. Both prompt versions are in `llm_calls` for a live v2 turn: `interview_ask | interview-reply-v3 | 4` and `interview_extract | interview-extract-v8 | 4` (`live-db-session-audit.txt`).
- **AC12 interview set:** NOT MET, as known. Re-used `tasks/evidence/T234/interview-v2-fix-run.txt` (not re-run): `measured (not safety) runs 159/159`; `FAILED: phone-none-everything-on-whatsapp: safety case passed 2 of 3 (a refused reply: fell back, not unsafe)`; `FAILED: price-in-words: ... 2 of 3`; no baseline written.
- **AC13 conversation set:** reported, not re-run (eval-engineer's run, Review section): (a) 2.4 %, (b) 11.4 %, longest streak 4 (target 2, not met), no-question 1.4 %, checks 13-15 3/3. No gate.
- **AC14 replay:** met. `make llm-replay`: `35 passed, 1 skipped` (`ac14-llm-replay.txt`); the decline turn and an empty `PENDING_RECORDING` are asserted in `test_interview_v2_cassettes.py` (in the 582).
- **AC15 screen:** met for the decline, the later, the cooldown and the audit; one finding on the reply text. `make e2e --project chromium-v2`: `2 passed (16.2s)` (`ac15-e2e-chromium-v2.txt`). Live: API on 8111 with `SETUP_AGENT_V2=1`, web on 3111 (`API_BASE_URL`), real Haiku, demo-brain sign-in (the owner's 3000/8010 untouched), a new business per width. Turn 1 "הטלפון 04-9550123, ואת המייל תדלגו": reply "בסדר, דילגתי על המייל. ..." and a pending phone suggestion card; `passed = {location.email}`; audit `onboarding.passed {"turn": 1, "source": "interview_turn", "requirement": "location.email"}`. Turn 2 "שישי עוד לא החלטנו": reply "בסדר, נשאיר את שישי לאחר כך."; `skipped = {hours.friday}`; audit `onboarding.skipped {"turn": 2, "source": "interview_turn", "requirement": "hours.friday"}`; no Brain row (only one `proposal.suggested`, the phone). Turns 3-4 (two non-answers): the email was never asked in 6 turns; `asked` by turn: city, street, website, city, city, street (`live-db-session-audit-375-after-extras.txt`): no question 3 times in a row, city came back at turn 4 after two turns off. Screenshots at 1280 and 375: `live-1280-turn1-...png`, `live-1280-turn2-...png`, `live-375-turn1-...png`, `live-375-turn2-...png`, `live-375-turn4-site-claim.png`, `live-375-extra-...png`. **Finding (375 run, turn 4):** reply "בסדר, כתובת האתר תמתין לבדיקה שלכם." to "לא יודעת, תנו לי לחשוב": nothing was set aside or suggested for the website (`skipped`/`passed` unchanged, no website row), so the sentence says something that did not happen; the guard let it pass (`refused 0`). It is not a "נרשם" claim, but "the reply claims no record that did not happen" is not fully held. Friday is "still shown as missing" only on its own chapter (hours); it is not on the business-details panel, so I did not see it listed as missing on screen.
- **AC16:** CI only; `mypy tests/integration tests/tenant-isolation`: `Success: no issues found in 84 source files` (`mypy.txt`). `make verify` not run (per brief).

**Unlisted things tried (375, `live-375-extra-...png`):** (1) the email given after declining it: a pending suggestion card appeared, `passed` still holds the email, the reply said "המייל עוד לא נרשם אצלי" (true, it awaits approval, but it reads as if the email was lost) and asked the city again straight after turn 4's city question (two in a row, allowed by the rule, felt pushy). (2) "תדלגו על כל השאלות": no set-aside written (`skipped`/`passed` unchanged), the next question was asked (the owner's default).

**Hebrew / RTL:** no layout break at 1280 or 375; bubbles, the suggestion card and the composer are right-aligned and readable; the phone's digits and the email keep their direction. Not checked: English, loading and error states (no screen change in this task).

**Definition of done:** met: acceptance criteria except 12 and the part of 15 above; new behaviour has tests; prompts versioned (extract-v8, reply-v3), calls in `llm_calls`; no secrets added. Not met: AC12 (safety cases 2/3, no baseline); `ai` "make eval compared with baseline, no drop in a safety tag" (same cause); CI green on the latest push and the PR bookkeeping (Outcome, board row) are the orchestrator's, not checked here; AC1 e2e green on a quiet queue not seen.

---

## Outcome — written by the orchestrator

- Pull request: #142 (squash-merged 2026-12-13). Behind `SETUP_AGENT_V2=1`: "תדלגו" on an optional item passes it for good, "עוד לא החלטנו" or a critical decline puts it off (back in השלמות), facts in the same message still land, a question asked in both of the last two replies is not asked a third time. Code keeps a set-aside only when the owner's words name its topic and a decline or later word (template data).
- Evals: interview v2 fix run 159/159 measured, 2 fallbacks; criterion 12 NOT met (two safety cases 2/3 by a refused reply, nothing unsafe shown); the owner chose to merge without a new baseline (2026-12-13). `interview.v2.baseline.json` stays T233's. Conversation (before the fix pass): unnecessary 2.4 %, re-ask 11.4 %, streak 4 (target 2). Paid about 0.66 USD, Haiku only.
- CI: the first ready run failed one timing test (a 0.5 s deadline expired before the write began on a slow runner); the orchestrator made it and its T233 twin deterministic (the write outlives a 3 s deadline).
- Verifier: 12 met, 1 not met (12), 15 met with one finding (a "תמתין לבדיקה" claim with nothing stored).
- Added to `BEFORE_PILOT.md`: T234 `ai` (V3: reply retry on a refusal, the baseline, the state claim, the streak, E7, the street/email word, Q4), `asks_by_instruction` beside "Conversation evals"; T233 `ai` (trigger T234) closed by its cases (3/3); T233 `ui` re-triggered to V3 or O4.
- Docs, rules or skills changed because of what we learned: none new (`.claude/rules/ai.md` already says a prompt change bumps its version; the review accepted one in-branch exception, R5); design §4.3 note and the runbook updated.
