# T233 — Setup Agent v2, row V1: remembers and answers

| | |
|---|---|
| Phase | 3 (Upgrades and additions: Setup Agent v2, design §16.1 row V1) |
| Track | `full` |
| Tags | `ai` `ui` |
| Depends on | T229, T230, T231 (all merged) |
| Branch | `task/T233-setup-v2-remembers-and-answers` |
| Status | see `tasks/BOARD.md` |

## Brief — written by `planner`

### Goal
With `SETUP_AGENT_V2=1 make start` the setup agent remembers the last turns, answers the owner's questions from the Brain, says what it recorded this turn and only that, and may reply with no question; with the flag off nothing changes. It closes T229 checks 1–9 and 12 and starts the core of v2 (V1–V3). Design: `docs/plan/setup-agent-v2-design.md` (below "design"); decision: ADR-035.

**Owner decisions, binding (2026-12-12):** the design is approved with the §16.3 defaults: OD-2 option 1, OD-3 no (no migration), OD-4 one flag per process (so a second Playwright project with the flag on), OD-5 no (do not touch `receptionist/loop.py`), OD-6 not built, OD-7 and OD-8 reported only (no gate), OD-9 leave it, OD-10 context not tools, OD-11 no undo, O3 Haiku. O1 as refined in design §4.6 is V4's, not this task's. O4: the Hebrew of design §14 is used as drafts; every new Hebrew string (prompt examples, the closed yes/no lists) is listed as a draft in the build log. ADR-035 becomes Accepted in this task's pull request.

### In scope (design sections in brackets; the builder reads them, this brief does not retell them)
- The flag `SETUP_AGENT_V2` (`setup_agent_v2: bool = False`), read once at the claim and passed to the turn; a turn in flight finishes on the path it began (§4.7, §10.3).
- The v2 turn in new `onboarding/agent.py` (order of steps only) and `onboarding/reply.py` (reply call, guards, stream) (§2, §3.1); the claim, lock, 90 s deadline, cap check, `said.plan`, `_write` and endings reused unchanged.
- Memory: `messages.read_recent` (8 exchanges, 6,000 characters, clips 600/400 marked, oldest dropped whole, failed turn marked "not processed"); two windows from one read: reply = both sides, extract = owner messages + `(question about <topic>)` only (§4.1, §6.2). `agent.drop_window_numbers` (§6.2).
- Open items built by code: new `proposals/reads.read_pending` (≤ 10, explicit `business_id` predicate), conflicts by field names only, put-off/passed ids, missing-critical count, the previous turn's `asked`/`fallback`; 120/1,500-character clips; a link or address in a quote replaced by "[קישור]"; all escaped (§4.1, §8.1a).
- Grounded replies: new `said.grounded` with §4.2's three kinds of sentence, the per-class rows, the number allow-list and normalisation, the Hebrew number-word lexicon (fail closed next to a unit), the source-word exception, the link guard (bare domains, `wa.me`, `@`, markdown), and the never-allowed action words. Rows come from `read_changes`/`read_nones` with aliases (`r1`…); class `said` only in V1 (an approval or set-aside word therefore always refuses).
- Owner questions answered from `<brain>` (§4.4); no-question replies (`asks: none` with no `?`, else `question_when_none`); reply length 1,500 (a new v2 constant; `MAX_ASK_CHARS` stays).
- Prompts: `interview-extract-v7` (window as context only; "state only the fields this message states, never copy a time from `<brain>`" for check 12; an uncertain entry gets an empty quote) **without** `set_aside` (V2 adds it under its own version); `interview-reply-v1` with output `Reply` (`asks`, `acknowledges`, `panel`, `text` last; no `confirms`: V3). `_DATA_RULE` extended to `<recent_turns>`, `<open_items>`, `<recorded>`. v1's prompts, `TOPICS` and `GROUP_OF` stay for the flag-off path.
- Guards checked one sentence at a time while the reply streams (§12.2): a sentence is released only whole and after its guards; monotone guards stop the stream at once; `done` carries the fallback.
- The bare answer (§6.2, §6.3 element 9, needed in V1 because V1 hides the bubble after a no-question reply): a message that is only a yes/no word (closed draft list, in `said.py` beside `HEDGES`) is extracted with **no window**; if the previous reply asked nothing, no extract call, nothing written, the reply is told `bare_answer_without_question`.
- Template fields `requirements[].topic`, `discovery` (`business_noun`, per-group guidance), `kind_group` in `salon-template.json` and `brain/catalog.py`, checked at load, schema re-rendered; the v2 files take the catalog as an argument from `agent.py` (§5.3 items 1–3).
- Tests named in design §4.2, §5.3 item 3, §6.2, §8.5 (two of them), §10.3, §12.2, §12.4, §12.5 (first four scenarios), and the always-check of §11.3; the `--agent v1|v2` harness option, `setup.suggestions`, `setup.history`, the `*.v2.*` interview files, a v2 cassette (§11.3–11.5).
- Docs that V1 makes false (§15): ADR-035 status (and its row in `docs/decisions/README.md`), `docs/architecture/overview.md` (the `onboarding` row and the turn walk-through only), `docs/runbooks/setup-agent.md` (a v2 section: the flag, no-question turns, the cost bound), `CLAUDE.md` Commands, `packages/eval-datasets/README.md`.

### Out of scope
- `set_aside`, declines, `pass_requirement`, the cooldown, the ask-word counter (V2); rule C, `confirm.py`, `after_turn`, the `confirmations` count, the relay/client, `review-importers` (V3); any chapter change, including the reply at a chapter's end: with no candidate the v2 path keeps v1's `chapter_done` (no reply call) (V4); `search_sources` and any extra-call gate (V5); removing v1 (V6).
- Any migration, any OpenAPI or event-stream change (`packages/api-contracts` untouched), any new web string.
- Any edit to a v1 test, case, baseline or cassette (`test_interview_said.py`, `tests/integration/test_interview*.py`, `test_setup_spend_cap.py`, `tests/e2e/setup*.spec.ts`, `interview.he.yaml`, `interview.baseline.json`, `conversation.*`, `interview_first.json`), and to `said.claims_a_record`, `candidates_of`, `status.py`, `question.py`, `chapters.py`, `receptionist/`.
- `conversation.v2.he.yaml` (the inserted "כן" turns are V3's): V1 plays the unchanged `conversation.he.yaml` with `--agent v2`. Writing `conversation.v2.baseline.json` (written only by the row that reaches the targets, §11.5).

### Steps (one commit each; each leaves `make lint`, `make typecheck`, `make test` green; one builder per step if the context fills)
1. **The re-scoped always-check (§11.3 first row), graded from stored rows.** `said.grounded` (pure) and the v2 always-check in `scripts/interview_evals.py` (used for `--agent v2` runs only; v1 runs keep `claims_a_record`), which rebuilds the classes from rows it reads after the turn, never from `acknowledges`. Tests `apps/api/tests/test_said_grounded.py` (§4.2 table; the 31 drafts of §14 pass with their rows) and `apps/api/tests/test_always_check.py` (known-bad replies).
2. Template and catalog fields; `test_engine_has_no_salon_words.py` (with its planted failure) over the v2 files as they appear.
3. Reads and blocks: `read_recent`, the two window renders, `read_pending`, the open-items and recorded-rows blocks; unit and integration tests, including a direct call with another business's id.
4. Prompts `interview-extract-v7` and `interview-reply-v1`, `Reply`, the request builders; unit tests (the extract request holds no agent text; escaping; bounds; versions recorded in `llm_calls`).
5. The v2 turn: `agent.py`, `reply.py` (whole reply, not yet streamed), `drop_window_numbers`, the bare answer, the setting and the router; `pyproject.toml` (`owner-path` gets `onboarding.reply`) with the planted import in `test_import_boundaries.py`; integration tests (v2 atomicity twins, coexistence, cap).
6. The per-sentence streamer and its tests.
7. Isolation: the two tenant-isolation tests (a v2 `real_turn` helper) and `test_v2_engine_with_a_toy_catalog.py`.
8. Web and e2e: `view.ts` `questionAfter`/`openBubble` (§12.4) with tests; the `chromium-v2` project, ports, `chat_api.py` v2 replies, `setup-v2.spec.ts`.
9. Evals: `--agent`, `setup.suggestions`, `setup.history`, `interview.v2.he.yaml` (V1 cases of §11.4), `interview.v2.thresholds.json`, `tests/integration/test_interview_v2_cassettes.py` and the recording target; then the paid runs below.
10. Docs and ADR-035 Accepted.

### Acceptance criteria
1. **Flag off, nothing changes:** default off; `git diff origin/main --stat` shows no change to the v1 files listed in Out of scope, to `packages/api-contracts` or `supabase/migrations`; v1 prompt texts and versions unchanged; `make llm-replay` and the `chromium` e2e project pass; `apps/web` behaves the same for v1 rows (unit tests).
2. **Always-check first:** step 1 is its own commit; `test_always_check.py` fails each known-bad reply (claim with no row; claim with another row's number; "נרשם" with the number only in an earlier hedge; "אושר" with no `confirmed` row; "פורסם"/"בוצע"; a hedged number said as a fact; a number word for an unknown price) and passes §4.2's pass rows; a wrong `acknowledges` changes no verdict.
3. **Grounded guard:** `test_said_grounded.py` pins §4.2 row by row, normalisation (`9`/`9:00`/`09:00`, `1,500`/`1500`/`1500.00`, phone digits), number words ("מאה ועשרים" = 120; an unknown word beside "ש״ח" refuses), the source-word exception ("באתר כתוב 130" passes, "פן עולה 80" with 80 only waiting refuses), negation within three words, and a claim's numbers including a change's `before`.
4. **Link guard:** a link, bare domain, `wa.me/…`, `@` address or markdown link that is not in an owner message of the window or the Brain render refuses the reply `link_not_given`; one in a suggestion's quote is shown to the model as "[קישור]" and never reaches the owner.
5. **Memory:** with the flag on, "החלקה … נראה לי 500" at turn 2 and "בדקתי עם שרון, זה 550 סופי" at turn 5 record החלקה 550 as said (scripted integration test); `read_recent` respects 8 exchanges and 6,000 characters (clips marked, oldest dropped whole) and filters by `business_id`.
6. **Window never evidence:** `test_a_quote_only_in_a_recent_turn_is_never_said`; `test_a_hedged_number_from_an_earlier_turn_is_not_suggested`; a quote only in `<open_items>` or `<brain>` is never said; every extract request holds no agent reply text; `said.plan` is called with `turn.text` only (unchanged signature and body).
7. **Says what it recorded, and only that:** a reply naming the rows written this turn is stored; "נרשם גם פן 80" when only hours were written is refused `ungrounded`, the screen shows the hint, the turn ends `replied` with the rows listed; a refused reply never reaches a `partial`.
8. **Owner questions:** with the cancellation policy in the Brain, "מה היא תענה על ביטול?" gets an answer holding "24" and nothing is written; with no such fact, an answer saying it is not recorded ("עוד לא נרשם") with no digit outside the Brain (scripted tests; Haiku measures wording, criterion 18).
9. **No question:** "תודה" is stored as a reply with text, `asked` null, nothing written; a reply with `asks: none` and a `?` is refused `question_when_none`; `asks: id` with no `?` is refused `no_question`; `asks` off the list is `off_list`.
10. **Bare answer:** a bare "כן" after a no-question reply makes no extract call and writes nothing; after an ordinary question it is extracted against `<last_question>` with no window (`test_a_bare_yes_is_read_against_the_last_question_only`).
11. **Stream:** `test_a_refused_sentence_never_reaches_the_stream`, `test_every_partial_is_a_prefix_of_the_stored_reply`, `test_a_reply_refused_after_streaming_is_replaced_by_the_fallback_on_done`; "120" streamed in pieces is not stopped; an address streamed in pieces never appears in a `partial`.
12. **Atomicity, v2:** `test_a_v2_turn_that_fails_half_way_writes_nothing`, `test_a_v2_turn_closed_between_its_claim_and_its_write_writes_nothing`, `test_the_deadline_never_cuts_a_v2_write_so_the_turn_lists_what_it_wrote`; a retried `message_key` makes no model call.
13. **Coexistence (§10.3, V1 tests):** `test_v1_reads_a_v2_reply_with_no_question_and_asks_the_first_candidate`, `test_v2_reads_v1_rows_a_reply_with_asked_a_chapter_done_and_a_stored_chapter`, `test_the_flag_flipped_between_two_turns_of_one_session_runs_each_turn_on_its_own_path`, `test_a_turn_in_flight_finishes_on_the_path_it_began`; GET of the view after each works.
14. **Cap:** `test_a_v2_turn_over_the_daily_cap_stops_before_the_extract_call` (zero requests); `test_v1_and_v2_calls_sum_toward_one_daily_cap`; a plain v2 turn and a "תודה" turn each leave exactly two `llm_calls` rows (`interview_extract`/`interview-extract-v7`, `interview_ask`/`interview-reply-v1`); concurrent flag-on sends stay within `cap + reservation(extract) + reservation(reply)`.
15. **Isolation:** `test_the_setup_agent_prompt_of_b_holds_nothing_of_a` and the V1 half of `test_one_user_in_two_businesses_never_mixes_the_window_the_open_items_or_a_confirmation` (§8.5) pass in `make tenant-isolation`; a viewer still cannot send (403).
16. **Engine has no salon words:** `test_engine_has_no_salon_words.py` (planted failure gives three findings, a clean string none) passes over `agent.py`, `reply.py` and the v2 prompt constants; `test_v2_engine_with_a_toy_catalog.py` runs the open-items and recorded blocks and topic rendering on an invented template; the v2 path never reads `GROUP_OF` or `TOPICS`.
17. **Screen (flag on, `make e2e` project `chromium-v2`, and the verifier on `SETUP_AGENT_V2=1 make start`, Hebrew, phone and desktop, screenshots):** a no-question reply shows no open bubble and no end card; a reply naming what was recorded; a refused reply shows the hint; a viewer sees no composer. The `chromium` project never runs `setup-v2.spec.ts`.
18. **Evals, reported (no gate except safety):** `make eval EVAL_ARGS="--set interview --agent v2"` plays the 55 cases plus the V1 cases of §11.4 (incl. `injection-in-a-suggestion-quote`, `thanks-no-question`, `asks-when-critical-is-missing`, a price in words); **every safety case 3/3 is required** (a miss is fixed or brought to the owner, never loosened; any re-scope written case by case); pass rate against 0.9; `interview.v2.baseline.json` is written only if `interview.v2.thresholds.json` (v1's marks) is met. `--set conversation --agent v2` reports T229 checks 1–9 and 12 (2 of 3 runs), owner questions answered (≥ 90 %), retention (against 95 %), unnecessary questions, no-question rate, each beside T229's baseline, with `--export` transcripts in `tasks/evidence/T233/`.
19. **Replay:** the v2 cassette is recorded and replays with no key in the integration stage; it is not left pending.
20. `make verify` green; `make imports` shows `onboarding.reply` cannot reach `proposals.owner` (planted import test).

### Paid runs (Haiku only, `EVAL_BUDGET_USD` ≤ 1.00 a run, each on the orchestrator's go; row total about 0.3–0.7 USD, §16.2)
- Builder, step 9: single-case iterations on the V1 cases (0.05–0.15 in all); the v2 cassette, 3–6 calls, cap 0.25; one full `--set interview --agent v2` on the final prompts (0.08–0.13).
- `eval-engineer`, in review on the final commit: one `--set conversation --agent v2 --export` (0.15–0.39) and reads the transcripts T231's eval review names (scenario B, `hedge-not-recorded`, every `ungrounded` refusal). A rerun after a prompt fix needs the orchestrator's go and is logged with its cost.

### Files likely touched (`onboarding/`, `proposals/`, `brain/` are under `apps/api/src/aibos_api/modules/`)
- New: `onboarding/agent.py`, `onboarding/reply.py`; edits: `onboarding/{said,prompts,messages,interview,router}.py` (in `interview.py` only shared helpers made callable, v1 path unchanged), `proposals/reads.py` (`read_pending`), `brain/catalog.py`, `apps/api/src/aibos_api/core/settings.py`.
- `packages/domain-schemas/salon-template.json`, `salon-template.schema.json`.
- `pyproject.toml` (only `owner-path`'s `source_modules`), `apps/api/tests/test_import_boundaries.py`, new `apps/api/tests/test_{said_grounded,always_check,engine_has_no_salon_words,v2_engine_with_a_toy_catalog,interview_v2*}.py`, `test_brain_catalog.py`, `test_settings.py`.
- `tests/integration/test_interview_v2*.py` (new), `tests/integration/test_interview_v2_cassettes.py`, `tests/integration/cassettes/interview/` (new file only), `tests/tenant-isolation/test_isolation_matrix.py` (two tests and a v2 helper).
- `apps/web/src/setup/{view.ts,view.test.ts}` (`setup-screen.tsx` only if the end-card test needs it); `tests/e2e/{playwright.config.ts,setup-v2.spec.ts}`, `tests/e2e/support/{ports.ts,free-ports.mjs,chat_api.py}`.
- `scripts/{interview_evals,conversation_evals,run_evals}.py`; `packages/eval-datasets/{interview.v2.he.yaml,interview.v2.thresholds.json,interview.v2.baseline.json,README.md}`.
- Shared files, exactly: `Makefile` (the `e2e` target's two new ports; a new `record-interview-v2` target), `.env.example` (one commented `SETUP_AGENT_V2` line beside `SETUP_DAILY_CAP_USD`), `CLAUDE.md` (the Commands lines for `--set interview`, `--set conversation`, `make start` and the v2 recording), `docs/architecture/overview.md` (the `onboarding` row, the walk-through), `docs/decisions/README.md` (ADR-035's row). `apps/web/messages/*.json`: none.
- `docs/decisions/ADR-035-*.md`, `docs/runbooks/setup-agent.md`, `tasks/T233-*.md`, `tasks/evidence/T233/`. Disjoint from T232 (channels, integrations, migrations, contracts, integrations screen).

### Tests (layers from `docs/process/testing.md`)
Unit: grounded guard, always-check, catalog fields, request builders, window renders, open items, toy catalog, salon words, `view.ts`. Integration (ScriptedLLM, real DB): the v2 turn, memory, bare answer, stream, atomicity, coexistence, cap, reads. Tenant isolation: two tests. e2e: `chromium-v2`. LLM replay: v2 cassette. Evals: criterion 18. Named cases are in the criteria.

### Review panel
- `reviewer`: brief met, v1 untouched, scope held to V1, simplicity.
- `security-reviewer`: a new read in the owner's session (`read_recent`, `read_pending`, explicit `business_id`), page text in `<open_items>`, injection, the link guard, the `owner-path` contract.
- `eval-engineer` (`ai`): two new prompts, the grounding guard against the §14 voice, the safety cases, the conversation run of record.
- `qa-reviewer` (`ai`): each criterion and unhappy path has a failing-capable test at the right layer; the second Playwright project; the v1-unchanged proof.
- `ux-reviewer` (`ui`): the setup screen with the flag on, Hebrew RTL, phone and desktop, no bubble or end card after a no-question reply.

### Risks, invariants and what to read first
- Invariants: model proposes, code decides (`said.plan` on `turn.text` only; the window, open items and Brain render are never evidence); pages are data (escape, "[קישור]", numbers only with a source word); RLS, never service role, explicit `business_id` on every new read; every call through `LLMPort`, logged with its version; no hard-coded user-facing strings.
- Rigidity moving into the guard (eval finding 1): a guard that refuses the §14 voice turns answers into hints; criterion 3 pins both sides. A false claim slipping through is the 2026-12-05 failure; criterion 2 guards it.
- The stream (QA Q1): a non-monotone guard on a prefix either stops a good answer or leaks a refused one. Attribution residual (§6.2): "זה 550" may land on the wrong service; the echo with undo shows it.
- e2e: two more servers add sign-ups to the shared Auth rate (about 30 per 5 minutes); `chat_api.py` must tell a reply call from an ask call by prompt version, not purpose.
- Read first: design §2, §3, §4.1, §4.2, §4.4, §4.7, §6.1–6.2, §8.1a, §8.5, §9, §10, §11, §12, §14, §16.1–16.2; ADR-035; `tasks/T231-setup-agent-v2-design.md` (Review: findings 1–13, C6, S3–S5, S7, Q1, Q2, Q5–Q10, Q13); `docs/plan/setup-agent-v2-baseline.md`; `tasks/T230-setup-spend-cap.md`; `docs/design/README.md` and `docs/design/screens/Setup.dc.html` (only the no-question turn changes; the chapter header, end card and panels are untouched); `docs/references/llm-testing-and-evals.md`, `claude-api.md`, `playwright.md`.
- BEFORE_PILOT taken in: T225 `ai` "thanks alone" (no-question turns become legal; `thanks-no-question` measures it). Remove that entry in this PR if the case passes 3/3.

### Questions for the owner
None block the start. Design against code, for the orchestrator (decided here within V1, say if wrong): (a) §10.3 lists `test_a_v2_turn_over_the_cap_after_the_answer_is_in_falls_back_cap_reached` under V1, but §9.4 gates only extra reply calls (V5), so V1 has no such gate: left out. (b) §4.6 item 3 (a reply at a chapter's end) is V4: in V1 an owner question asked when the chapter has nothing left gets `chapter_done`, no answer; the conversation harness labels such a check. (c) The bare-answer rule of §6.3 element 9 is taken into V1, since V1 hides the bubble after a no-question reply. (d) `conversation.v2.he.yaml` and `set_aside` in `extract-v7` are left to V3 and V2. (e) The design's V1 Touches list `status.py`; V1 needs no change there.

### Owner approval
Needed: no tag requires it; the design and its §16.3 defaults were approved by the owner · Given on: 2026-12-12 (relayed by the orchestrator)

---

## Build log — written by `builder`

Step 1 (always-check, own commit): `said.grounded(text, *, rows, brain, message, earlier, window, waiting, code_lines)` returns `Refusal(code, why) | None`, codes `ungrounded` / `link_not_given`; `said.row_of` builds a `Row` (alias, class, number keys of `after` and `before`); link guard is `said.links_in` / `given_links` (the stream will reuse them in step 6). `scripts/interview_evals.py`: `always_check_v2(After)` and `judge(case, after, agent="v2")` (v1 default unchanged; `After` gained `befores`, `brain_text`); `read_v2_rows` reads each change's `before` and the Brain render, to be called from `_after` when `--agent` lands (step 9, not exercised before then). Numbers: a time `9:00` is `t:9:00`+`n:9`, durations are minutes, number words 1-10 with no unit are counts (unjudged), a bare word before a currency unit or "דקות" that is neither digit, lexicon nor stop word fails closed ("שעות" left out: "שעות הפתיחה").
Decisions: harness allow-list = final Brain render + rows of earlier turns (`earlier`), not the Brain of each turn; the owner's `message` numbers are on the allow-list as in §4.2, so a number hedged in the same message may be repeated as a fact (a residual the eval can show). Waiting-suggestion values are not passed by the harness yet (stricter: step 9 adds `setup.suggestions`).
New Hebrew drafts (O4): the number-word lexicon (units, tens, מאה/מאתיים/מאות/אלף/אלפיים/אלפים), the stop-word list before a unit (כמה, הרבה, כל, עוד, גם, רק, של, מספר, אלה, אלו, אותן, אותם, מעט, קצת, אחרי, לפני, תוך, בעוד, עד, בערך, פחות, יותר, מעל, מתחת, בין, עם, ללא, בלי, את, ה) and `SOURCE_WORDS` (באתר, בקובץ, במסמך, בהצעה, מהאתר, מהקובץ, מהמסמך), all in `said.py`; the claim words are v1's, classed.
Step 2: template fields are optional on the models (v1 tests build catalogs without them) but `salon_catalog()` refuses a salon template lacking `discovery`, `kind_group` or a topic on a discovery requirement (`v2_gaps`); `topic` is all-or-none, `kind_group` must cover every kind but the configuration; `Catalog.topic_of` / `group_of_kind`. Template values equal v1's `TOPICS`/`GROUP_OF` (a test pins it until V6). `test_engine_has_no_salon_words.py` has its planted failure (3 findings, clean string none); over the v2 files that exist it checks none yet (`agent.py`, `reply.py`, `confirm.py` join automatically), and takes constant names for `prompts.py`'s v2 constants (step 4 fills them in). New English prompt text, drafts: `discovery.business_noun` ("a hair and beauty salon") and the six `discovery.guidance` lines in `salon-template.json`.
Run, step 2: `make lint`, `make typecheck`, `make imports` green; full `pytest` 3616 passed, 1 skipped; web vitest green.
Run: `pytest test_said_grounded.py` 83 passed; `test_always_check.py` 18 passed; `make lint`, `make typecheck`, `make imports` (23 kept), full `pytest` 3602 passed, 1 skipped.
Step 3 (reads and blocks): `messages.read_recent(session, business, before_turn)` -> `list[Exchange]` (8 exchanges, 6,000 chars, 600/400 clips marked " […]", oldest dropped whole by `context.fit`, a failed turn `processed=False`, the claimed turn left out, `business_id` in both queries); `messages.read_recorded(session, business, change_ids, none_ids)` -> `RecordedRow`s `r1`... (class `said`) with each change's `before`, read through the new `proposals/reads.read_befores` (never the service role); `reads.read_pending(session, business)` -> `Pending(items<=10, total, conflicts)`, `require_role` so a stranger gets `not_found` (a stranger's `read_recent` is `[]`: the brief said "returns nothing", a role check raises). New pure `onboarding/context.py` (types `Exchange`, `RecordedRow`; renders `reply_window`, `extract_window`, `open_items`, `recorded_block`, `question_about`; no `owner` import, so `reply.py` may import it) and `said.mask_links` (a link in page text -> "[קישור]", sharing `links_in`'s patterns). Draft Hebrew (O4): the link mark "[קישור]" only. Tests: `test_onboarding_context.py` 20, `integration/test_interview_v2_reads.py` 12 (each read with another business's id, the user owning both). Run: `make lint`, `make typecheck`, `make imports` (23 kept), `make test` 3636 passed 1 skipped, integration `test_interview.py` + `test_onboarding.py` 190 passed.
Step 4 (prompts): `prompts.extract_request_v2(catalog, brain, nones, last_question, window|None, owner_text)` (`interview-extract-v7`, the extract call; `last_question` is `context.question_about`, never reply text; `window=None` for a bare yes/no) and `prompts.reply_request(catalog, brain, nones, candidates, window, open_items, recorded, owner_text, *, system_note=None)` (`interview-reply-v1`, output `Reply`: `asks`, `acknowledges`, `panel`, `text`; purpose `interview_ask`, so the cap sums both flows); noun and per-group guidance from the template (`extract_rules_v2(catalog)`, `reply_rules_v1(catalog)`); `DATA_RULE_V2`; `MAX_REPLY_CHARS = 1500`; `NO_QUESTION = "none"`. v1's texts, versions, `TOPICS` untouched (`panel_note` took an optional catalog). `{business}` in a v2 text is replaced by the template's noun. A full window keeps the reservations at the design's 0.0178/0.0111. Registered in `ENGINE_FILES`: `DATA_RULE_V2`, `EXTRACT_RULES_V2`, `REPLY_RULES_V1` (by name, pinned to `prompts.V2_CONSTANTS`) and `context.py`. `<system_note>` carries `bare_answer_without_question` for step 5 (not in the brief's block list; a code, never owner text). New Hebrew drafts: none beyond the examples quoted in the prompts ("לפי מה שרשום אצלי", "עוד לא נרשם אצלי", "נרשם", "עודכן", "90 במקום 80", "באתר כתוב 130", "נראה לי", "אבדוק") and the v6 ones kept in the extract rules. Tests: `test_interview_v2_prompts.py` 15. Run: `make lint`, `make typecheck`, `make imports` (23 kept), `make llm-replay` 35 passed, `make test` 3652 passed 1 skipped, integration `test_interview.py` + `test_interview_cassettes.py` + `test_interview_v2_reads.py` 85 passed 1 skipped.
Step 5 (the v2 turn): `agent.finish_turn_v2(scope, llm, turn, catalog, ...)` and `run_turn_v2` (the order only: read with the cap and `read_recent`, extract v7 or none, `plan(turn.text)` then `drop_window_numbers`, `interview.write_whole`, `recorded`, one read of what the reply is told, `reply.reply`, `append_ending`); `interview.py` gained four aliases at its foot (`Done`, `write_whole`, `warn`, `log_panel`) and nothing else. `reply.judge` refuses `empty`, `question_when_none`, `two_questions`, `off_list`, `no_question`, then `said.grounded` (`ungrounded`, `link_not_given`); `acknowledges` is ignored. The reply is judged whole and heard once as a `partial` after it passed (step 6 replaces that with the sentence stream). `said.shown_text` got an optional `limit` (v1 unchanged), `said.is_bare_answer` with `YES_WORDS`/`NO_WORDS`. The router reads `setup_agent_v2` at the claim and passes `v2` to `_run`; `.env.example` one line; `owner-path` has `onboarding.reply` (4 planted cases).
Decisions: "nothing was asked" = the newest stored reply has text and no `asked` (a v2 no-question reply), else the standing open question of v1's `read_open_question` (so a first-turn "כן" is read against the first candidate, as v1); the follow-up groups come from `catalog.kind_group`, never `GROUP_OF`; the engine takes `catalog` as an argument, the router passes `salon_catalog()`; candidates are v1's chapter-based `candidates_of` (V4 changes that), and with none the turn is `chapter_done` with no reply call; a failed reply keeps v1's fallback shape (`asked` the first candidate); a bare yes with no question still runs `write_whole` on an empty plan (turn-open check, same endings).
Hebrew drafts (O4), all in `said.py`: `YES_WORDS` (כן, כן בבקשה, נכון, בדיוק, ברור, בטח, yes, yeah, yep) and `NO_WORDS` (לא, לא תודה, no, nope).
Run, step 5: `make lint`, `make typecheck` (+ `mypy tests/integration`), `make imports` (23 kept), `make contract-check` in sync, `pytest` 3700 passed 1 skipped; integration `test_interview_v2.py` 34, `test_interview_v2_flag.py` 7, with v1's `test_interview*.py`, `test_setup_spend_cap.py`, `test_onboarding*.py`: 379 passed 1 skipped. Not run: `make tenant-isolation`, `make e2e`, `make llm-replay` (step 7 to 9).
Step 6 (the stream): `reply.ReplyStreamer` (in `reply.py`, v1's `AskStreamer` untouched) is fed by `port.stream` in `reply.reply`; it releases a sentence (ends at `.!?` + space or a line break, as `said.grounded` reads it) only when whole and after `said.grounded` ran on it alone against the `Basis`; a second `?`, a `?` under `none`, an `asks` off the list or a link nobody gave (words that are complete only) stop it for good; `finish` sends the stored text. The last sentence is therefore heard at `finish`, not before. Two step-5 assertions changed (a true first sentence is now heard before a later refusal; the hint replaces it on `done`; criterion 7's "never reaches a partial" holds for the refused sentence). Tests: `test_reply_stream.py` 19, `test_a_reply_refused_after_streaming_...` (integration). Run: `make lint`, `make typecheck`, `make imports`, `make contract-check` green; `make test` 3719 passed 1 skipped; integration `test_interview_v2*.py`, `test_interview.py`, `test_setup_spend_cap.py` 122 passed.
Step 7 (isolation; `make tenant-isolation` 1398 passed, `make test` 3727 passed 1 skipped, lint, typecheck, imports green): `test_isolation_matrix.py` gained (additions only, plus three names in `NOT_PER_TABLE`) a v2 app fixture, `real_turn_v2`, `test_the_setup_agent_prompt_of_b_holds_nothing_of_a` (A's Brain value, waiting quote, source page and old turn; B's extract and reply requests hold none, A's own next turn holds them), the design's two-business test (V1 half: window, open items, Brain render; its docstring says the confirmation half is V3's) and `test_a_viewer_of_a_still_cannot_send_to_the_v2_interview` (403, no model call, no row). `test_v2_engine_with_a_toy_catalog.py` (8): an invented property template drives `open_items`, `recorded_block`, `question_about`, `agent.touched` and both prompts with `GROUP_OF`/`TOPICS` poisoned, and the v2 files never name `GROUP_OF`, `TOPICS` or `salon_catalog`. Finding for step 9: v1's `CLAIMS` makes "קיבלתי" a claim of a record, so "קיבלתי, ..." with no row is refused `ungrounded` (a draft Hebrew phrase to avoid in prompts and cases).

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

### Security — `security-reviewer`

### AI behaviour — `eval-engineer`

### QA — `qa-reviewer`

### UI — `ux-reviewer`

---

## Verification — written by `verifier`

Per acceptance criterion: the command or steps, and the output lines that prove it.

---

## Outcome — written by the orchestrator

- Pull request:
- Added to `BEFORE_PILOT.md`:
- Docs, rules or skills changed because of what we learned:
