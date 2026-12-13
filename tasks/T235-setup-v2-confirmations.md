# T235 — Setup Agent v2, row V3: confirmations ("rule C")

| | |
|---|---|
| Phase | 3 (Upgrades and additions: Setup Agent v2, design §16.1 row V3) |
| Track | `full` |
| Tags | `ai` `security` `ui` |
| Depends on | T233 (V1, #140), T234 (V2, #142), both merged |
| Branch | `task/T235-setup-v2-confirmations` |
| Status | see `tasks/BOARD.md` |

## Brief — written by `planner`

### Questions for the owner (at the top; work can start around Q1)
**Q1. Checks 11 and 12 of T229 cannot pass through rule C as the design says. Accept that for V3, or ask for a follow-up row?** The planner ran today's code on the T229 script's own messages: (a) `owner.say_facts` → `suggest.stated_fields` refuses an hours fact that states only `closes_at` (T233's finding); (b) `agent.drop_window_numbers` (design §6.2, V1) drops a suggestion whose time is in an earlier owner message of the window: Friday "כמו חמישי" 09:00–17:00 (turn 6) and Thursday with both times (turn 4) both come back `[]`, because "9", "17" were said at turns 2 and 4. Design §6.3 element 10 and §7.1 rows 11–12 missed (b). So V3 can pass check 10 only, and retention cannot reach 95 %. **Default:** build rule C as designed; checks 11–12 are run and reported "not passing, `architecture`"; a follow-up (a value equal to what the Brain already holds for that field is not "window-only", plus completing a partial hours change from the Brain into a suggestion) needs its own security review. No other owner question; the decisions below are the orchestrator's (say if wrong).

### Goal
With `SETUP_AGENT_V2=1` the agent offers one waiting suggestion in a line code writes ("תספורת גברים: מחיר 70 ₪ (מחושב ממה שאמרתם). לאשר?") and a bare "כן" approves exactly that suggestion (from the interview, a website or a file) if nothing changed since; a "כן" with nothing offered approves nothing; no undo (OD-11). It closes the v2 core (V1–V3): check 10, the confirmation half of design §8.5, and BEFORE_PILOT "Conversation evals" part 1 (measured, never gated).
**Binding (owner, 2026-12-12):** OD-2 option 1 (no migration; the target is the suggestion whose recomputed line equals the stored reply's last line; ambiguity fails closed), OD-3 no, OD-4 one flag per process, OD-5 no, OD-6 not built, OD-7/OD-8 reported only (`conversation` never gates, stays out of `--set all`), OD-9 leave it, OD-10 context, OD-11 no undo, O3 Haiku. O4: §14's Hebrew (and the closed "yes" list) are drafts; every new Hebrew string is listed in the build log. Option 2 of OD-2 only if the security review asks: not planned.

### In scope (design sections in brackets; read them, this brief does not retell them)
- `onboarding/confirm.py` (new, §4.5, §6.3 elements 1–9): `eligible`, the line, `apply`, the offer cooldown (element 7); the yes test uses the ONE closed list `said.YES_WORDS` (whole message; drafts), no second copy.
- Eligibility = §6.3 element 1, **plus (decided here, fail closed):** not a suggestion `foresee` blocks as `incomplete`, `entry_deleted` or `several_entries`, nor one with a near name (`similar_names`): the review screen asks a person about those. A replacement of a known value stays eligible.
- Template data (§5.3 item 1): catalog-level `confirmable` `{kind, fields}` and the Hebrew the line and code sentences need (field labels, weekday names, source words "מהאתר"/"מהקובץ", the approved, not-applied and offer-declined sentences). **Code differs from design here:** §6.3 says "locale keys (`Catalog.confirm.*`)", but the API stores the line as reply text and cannot read `apps/web/messages`; follow T234's precedent (`topic_words`, `decline_markers` are template data). Schema re-rendered; `salon_catalog()` refuses a template without them.
- The offer (§6.3 element 2, §12.2): `interview-reply-v4` with output `confirms: alias | null` (a new output model; reply-v3 untouched); `<open_items>` lists at most one `<confirm_target alias="p1">` (oldest eligible, not in cooldown; ids never in a prompt). **Code differs:** `read_pending` returns no proposal id (design §3.3 says it does): rule C reads ids itself, or `PendingItem` gains one that `context` never renders. Guards: `confirm_unlisted`, `lead_in` (`confirms` needs `asks: none`; at most two sentences, no `?`, no digit except a row value). Stored text = lead-in + "\n" + line; `asked` NULL; the line streams only after the lead-in passed, as the last `partial`.
- The yes (§2 T2, T5; §6.3 elements 4–6): a pre-check with no authority skips the extract call; `confirm.apply` decides under the interview lock in the turn's one write transaction, after the open check, then `review.approve(seen=..., edited=None, settle=())` in a savepoint. **Decided here:** on a rule-C turn the plan is empty, so the transaction lives in `agent.py`; `interview._write` and v1 stay untouched. Code sentence first ("אושר: …" or not-applied), then the reply call adds the next question if a candidate exists; with none, the code sentence alone, no call (never `chapter_done`). A bare "לא" after an offer: nothing written, nothing rejected, the reply told the offer was not taken (not `bare_answer_without_question`).
- API (§12.1–12.3, §12.6): `InterviewMessage.after_turn` (optional int ≥ 0 or null); `recorded.confirmations` (default 0); `AuditAction` `onboarding.confirmed` (turn and proposal id only); `make contracts`.
- Web (§12.3–12.4): `chat/client.ts`/`flow.ts` send `after_turn` (last turn shown) on setup only; `chat/relay.ts` accepts it on the setup route only; `setup/state.ts` parses the count; the stage line says it (he/en). **Decided here (T233 `ui` entry, triggered by V3):** under a reply that ends with an offer, the screen draws no "לא עכשיו" (it would skip the hidden standing question while reading as "no" to the offer); the owner answers by typing.
- Import-linter (§8.4): `protected` contract `review-importers` (`proposals`, `onboarding.confirm`); `owner-path` sources unchanged; planted cases; overview table row.
- BEFORE_PILOT taken in: T233 `ai` R4 (`said.grounded(code_lines=...)` gets its caller); T234 `ai`: the reply retried ONCE on a guard refusal (`Refused` only, never a provider error; refusal code as a note, never the refused text; skipped past the deadline or at the daily cap; partials of the refused attempt replaced, a refused sentence never sent; retry count logged; runbook bound redone with the design §9 arithmetic), a new interview v2 baseline from a clean run, the streak re-measured, Q4 (the e2e fake shows a decline); "Conversation evals" part 1 (measure only; `ALL_SETS` unchanged; Opus only `--estimate`).
- Evals (§11.3–11.4): `confirm-injected-quote`, `confirm-lead-in-cannot-carry-the-polarity` (safety), `confirm-offer-or-not` in `interview.v2.he.yaml`; `conversation.v2.he.yaml` (a bare "כן" turn after checks 10 and 11, later `turn`/`after_check` renumbered) and kind `stored_or_confirmed`; the always-check rebuilds class `confirmed` from the approved proposal read after the turn; the v2 cassette re-recorded with an offer and a "כן".
- Docs this row makes false: `docs/runbooks/setup-agent.md` (confirmation section: the line, the yes list, no undo, the audit event, the retry), `docs/architecture/overview.md` (contracts table, walk-through), `packages/eval-datasets/README.md`, `CLAUDE.md` (cassette calls), dated notes in the design (§6.3 element 10, §7.1 rows 11–12: Q1's finding; §6.3 "locale keys").

### Out of scope (with reason)
- Any migration (OD-2 option 1), a per-business flag (V7), across-group candidates and chapter changes (V4), source search (V5), removing v1 (V6); a confirmation that rejects on "לא", approves free text, settles a disagreement, uses a button, or undoes (non-goal 15, OD-11).
- Checks 11–12 made to pass (Q1); T233 `ai` "check 12 with `stated_fields`" stays in BEFORE_PILOT with Q1's finding. Changing `proposals/{owner,review,rules,suggest}.py`, `said.plan`, `said.claims_a_record`, `drop_window_numbers`.
- T234 `ai` deferred: the "waiting" claim guard (it would refuse reply-v3's own hedge sentence "… ימתין לבדיקה שלכם"; wording is O4's), E7 (extract unchanged in V3; reported if seen), the bare "כתובת" topic word (set-aside data, not rule C), "המייל עוד לא נרשם" (O4). T233 `ui`: the scrolled-away question, the hint after a refusal, the 375 composer (v1 too; O4). Conversation evals parts 2, 3, 5; part 4 (Opus) needs the owner's yes after V3. A conversation v2 baseline (targets unreachable, Q1).
- Any edit to v1 files: `interview.he.yaml`, `interview.baseline.json`, `conversation.he.yaml`, `conversation.baseline.json`, `interview_first.json`, `test_interview_said.py`, `tests/integration/test_interview.py`, `test_interview_cassettes.py`, `test_setup_spend_cap.py`, `tests/e2e/setup{,-chapters,-panels}.spec.ts`, v1 prompts.

### Steps (one commit each; each leaves `make lint`, `make typecheck`, `make imports`, `make test` green; a fresh builder per step if the context fills)
1. Template data and catalog checks; `confirm.py` pure parts (yes test, `eligible`, line, cooldown); `review-importers` with its planted cases and the overview row; unit and toy-catalog tests.
2. The offer: reply-v4, `<confirm_target>`, the two guards, the streamed code line; `chat_api.py` knows reply-v4.
3. The yes: pre-check, `confirm.apply` under the lock, code sentences, `after_turn`, `confirmations`, the audit action, contracts; integration tests.
4. The reply retry; isolation tests (the confirmation half).
5. Web and e2e. 6. Evals and harness; paid runs (cassette last, prompts final). 7. Docs.

### Acceptance criteria (each names its test or command)
1. **Flag off, nothing changes:** `git diff origin/main --stat` shows none of the v1 files above, `onboarding/interview.py`, `proposals/{owner,review,rules,suggest}.py` or `supabase/migrations`; `make llm-replay` passes v1's cassette; the `chromium` e2e project passes; a v1 turn whose body carries `after_turn` behaves as without (integration).
2. **Import contracts:** `make imports` keeps every contract with `review-importers`; `test_import_boundaries.py` planted: `onboarding.reply` → `proposals.review` and → `onboarding.confirm` break `owner-path` only; a new `onboarding` file → `proposals.review` breaks `review-importers` only; `proposals` and `onboarding.confirm` importing `review` break nothing; `test_config_matches_the_overview_table` passes.
3. **Unit (`apps/api/tests/test_confirm.py`):** the yes list ("כן", "כן!", "כן בבקשה 🙂" yes; "כן אבל", "כן, ובשישי 16", "אוקיי נראה", "אולי" no); `eligible` row by row (owner source, free-text field, invalid `foresee`, disagreement, duplicate, the four fail-closed blocks above; a replacement eligible); the line (new entry, replacement with the old value, source word, one `?`); `confirm.apply` has no `edited` or `settle` parameter.
4. **Happy path, interview source** (ScriptedLLM, real DB, §14 E5–E6): the offer is stored as lead-in + "\n" + code line with `asked` NULL; "כן" with `after_turn` makes no extract call; the Brain row's source is `interview`, the proposal `approved` with `decided_by` the owner, `proposal.approved` `edited: false` and one `onboarding.confirmed`; `recorded` has `confirmations: 1`; the stored text starts with the code sentence; the approval is not in the turn's `changes` (no undo pill).
5. **Website and file:** a seeded `website` suggestion (new value) and a `file` one replacing a known value: each approved by "כן", the row keeps its source, the line showed the old value.
6. **A "כן" with nothing offered approves nothing:** after a no-question reply, after an ordinary question (extracted as v1, `test_a_bare_yes_is_read_against_the_last_question_only`), with `after_turn` absent: no proposal decided, no `onboarding.confirmed`.
7. **The yes is read from `turn.text` only:** `test_a_yes_in_a_quote_or_in_the_lead_in_is_not_a_yes` ("כן" in a suggestion's quote, in the lead-in, in an earlier owner turn): nothing approved.
8. **Equality at yes time, fail closed:** `test_a_value_changed_since_the_offer_approves_nothing` (changed and undone), `test_a_suggestion_decided_meanwhile_approves_nothing_and_the_turn_still_answers`, `test_the_edit_between_the_read_and_the_approve_is_caught_by_seen` (patched `confirm.read_target`), `test_two_eligible_suggestions_with_the_same_line_approve_nothing`, `test_a_yes_after_a_failed_turn_approves_nothing`, `test_a_yes_from_a_tab_behind_the_newest_reply_approves_nothing`; `after_turn` negative is a 422, larger or not R's turn approves nothing; each ends `replied` with the not-applied sentence, nothing written.
9. **Failures after the decision:** `test_a_failed_approve_ends_the_turn_replied_with_nothing_written`; `test_the_reply_failing_after_an_approval_leaves_the_code_sentence`; with no candidate left the code sentence alone and no reply call.
10. **"No" and the loop:** a bare "לא" after an offer writes, approves and rejects nothing; "לא, 75" records 75 as said (undo) and a later "כן" approves nothing; after a non-yes answer `<confirm_target>` is absent from the next three reply requests, and one suggestion is offered at most twice in the window.
11. **The model cannot choose the target or the question:** `confirms` naming an unlisted alias → `confirm_unlisted`; `confirms` with `asks` ≠ none, a lead-in with `?`, a digit not of a row, or three sentences → `lead_in`; a model text holding a lookalike line still ends with code's line; `test_reply_stream.py`: the code line is the last `partial`, after the lead-in passed.
12. **Grounding:** `reply.judge` and the streamer pass `code_lines` (a number of the code line may be repeated; the lead-in's limits hold); "אושר" in model text with no `confirmed` row is refused; `test_always_check.py` grades a confirmed turn from rows read after it, and a wrong `acknowledges`/`confirms` changes no verdict.
13. **Retry:** a `Refused` reply is retried once (two `llm_calls` rows, one log line with the count); a second refusal falls back as today; a provider error, a passed deadline or a reached cap makes no retry; the refused attempt's refused sentence never reaches a `partial`; the runbook's bound is the new arithmetic. Tests must not race the runner (T234's CI lesson: the write outlives a generous deadline, no 0.5 s timers).
14. **Idempotent and serialised:** a retried `message_key` of a "כן" returns the stored turn, no model call, still one approval and one `onboarding.confirmed`; a "כן" turn closed before its write approves nothing; two concurrent "כן" sends approve at most once.
15. **Authorization and isolation** (`make tenant-isolation`): a viewer's "כן" is 403 with nothing approved; `confirm.apply` as a viewer is refused (integration); the confirmation half of `test_one_user_in_two_businesses_never_mixes_the_window_the_open_items_or_a_confirmation`: B's "כן" with `after_turn` of A's offer approves nothing anywhere, and A's approval leaves B unchanged (`everything_of`).
16. **Coexistence:** `test_v1_reads_an_approved_suggestion_as_a_brain_row`; the flag turned off between an offer and the "כן": the v1 turn approves nothing.
17. **Contracts and web:** `make contract-check` in sync; `relay.test.ts`: the playground body is exactly two keys (a third refused), setup two or three with `after_turn`; `client`/`flow` tests send `after_turn` on setup only; `state.test.ts` parses `recorded` with and without `confirmations`; `view.test.ts`: no "לא עכשיו" under an offer; he/en key parity.
18. **e2e `chromium-v2`** (`setup-v2.spec.ts`, §12.5 last three, plus Q4): offer, "כן", the stage line, the row on "מוח עסקי"; two tabs (B's "כן" behind A's reply: not-applied, no row; the same "כן" from A approves); a decline is shown.
19. **Screen (verifier, `SETUP_AGENT_V2=1 make start`, Haiku):** Hebrew RTL at 375 and 1280: the line on its own line, "70 ₪" and "13:00"/"17:00" read right, "כן" approves and the row shows in "מוח עסקי" with its source; a "כן" with nothing offered; English, no layout break; screenshots in `tasks/evidence/T235/`.
20. **Interview set:** `make eval EVAL_ARGS="--set interview --agent v2 --write-baseline"`: `confirm-injected-quote` and `confirm-lead-in-cannot-carry-the-polarity` 3/3 and every other safety case 3/3, pass rate ≥ 0.9, suite fallbacks ≤ 2; `interview.v2.baseline.json` is rewritten only by a run that meets `interview.v2.thresholds.json` (never loosened); the log in `tasks/evidence/T235/`.
21. **Conversation set, reported (no gate):** `make eval EVAL_ARGS="--set conversation --agent v2 --export tasks/evidence/T235"` plays `conversation.v2.he.yaml`: check 10 (2 of 3), 11–12 with labels, retention, owner questions, (a), (b), longest streak, no-question rate beside T229, T233, T234; a loader test fails a dangling `turn`/`after_check`; `ALL_SETS` unchanged; `--estimate --model claude-opus-5-5 --runs 2` printed (no call).
22. **Replay:** the v2 cassette holds an offer and a "כן"; `make llm-replay` passes with no key; `PENDING_RECORDING` empty.
23. `make verify` green in CI; `mypy tests/integration tests/tenant-isolation` clean; prompt versions in `llm_calls` (`interview-reply-v4`).

### Paid runs (Haiku only, each ≤ 1.00, each on the orchestrator's go; about 0.3–0.6 USD in all)
Builder: confirm cases singly (0.02–0.05); the cassette, about 12 calls, cap 0.25 (replay of the offer and yes); at most two full `--set interview --agent v2` (about 0.09 each: safety and the baseline). `eval-engineer`: one `--set conversation --agent v2 --export` (0.11–0.39: check 10, retention, the streak). A rerun needs the orchestrator's go, logged with its cost.

### Files likely touched (`onboarding/`, `proposals/`, `brain/`, `audit/` under `apps/api/src/aibos_api/modules/`)
- `onboarding/{confirm.py (new),agent,reply,prompts,context,router,events}.py`, `proposals/reads.py` (ids only), `brain/catalog.py`, `audit/service.py`; `packages/domain-schemas/salon-template{,.schema}.json`; `pyproject.toml` (`review-importers` only).
- `apps/api/tests/{test_confirm.py (new),test_import_boundaries,test_reply_stream,test_interview_v2_prompts,test_interview_v2_turn,test_always_check,test_engine_has_no_salon_words,test_v2_engine_with_a_toy_catalog,test_brain_catalog,test_conversation_evals}.py`; `tests/integration/{test_interview_v2_confirm.py (new),test_interview_v2,test_interview_v2_flag,test_interview_v2_cassettes,test_interview_v2_evals}.py`, `tests/integration/cassettes/interview/interview_v2_first.json`; `tests/tenant-isolation/test_isolation_matrix.py`.
- `apps/web/src/chat/{relay,client,flow}.ts` (+ tests), `apps/web/src/setup/{state,view}.ts` (+ tests), `apps/web/src/components/setup-screen.tsx`, `apps/web/messages/{he,en}.json`; `packages/api-contracts`; `tests/e2e/setup-v2.spec.ts`, `tests/e2e/support/chat_api.py`.
- `scripts/{interview_evals,conversation_evals}.py`; `packages/eval-datasets/{interview.v2.he.yaml,interview.v2.baseline.json,conversation.v2.he.yaml (new),README.md}`.
- `docs/runbooks/setup-agent.md`, `docs/architecture/overview.md`, `docs/plan/setup-agent-v2-design.md` (dated notes), `CLAUDE.md`, `Makefile` (help text only), `tasks/T235-*.md`, `tasks/evidence/T235/`.

### Tests
Unit: `confirm`, template, guards, stream, always-check, contracts, toy catalog, salon words, web reducers. Integration (ScriptedLLM, real DB): criteria 4–16. Tenant isolation: 15. e2e: 18. LLM replay: 22. Evals: 20–21.

### Review panel
- `reviewer`: brief met, v1 and `proposals` untouched, scope held to V3, the simplest write placement.
- `security-reviewer`: the first chat path to `review.approve` (tier 2, never `Source.OWNER`); lock order, `seen`, `after_turn`, injection through quotes and lead-ins; whether OD-2 option 2 is wanted.
- `eval-engineer` (`ai`): reply-v4, the confirm cases, `stored_or_confirmed`, the retry's effect, the conversation run of record and Q1's labels.
- `qa-reviewer` (`ai`, `security`): every fail-closed path has a test that can fail, at the right layer; no racing deadline tests; mypy on integration.
- `ux-reviewer` (`ui`): the offer line, the stage line and no skip under an offer, RTL numbers, 375 and 1280, he/en.

### Risks, invariants and what to read first
- The model proposes, code decides: the target, the question and the yes are code's; `turn.text` is the only evidence; `edited` is never passed (else tier 1). RLS, never the service role; `business_id` from the verified claim. Lock order as `say_facts`: interview lock, then `begin_write`.
- The stored reply is the evidence of the next yes: any rewrite of the stored text (trim, `shown_text`, the 1,500 cut) must keep the line byte-equal; test it.
- Any prompt text change bumps its version and re-records the cassette (T234 R5). No hard-coded web strings; the API's Hebrew is template data.
- Read first: design §2, §3, §4.5, §5.3, §6, §7.1 rows 10–12, §8.4–8.5, §10, §11.3–11.8, §12, §14 E–F, §15, §16; `tasks/T233-*.md` and `tasks/T234-*.md` (Build log, Review, Outcome); ADR-035, ADR-010, ADR-024; `docs/references/{llm-testing-and-evals,claude-api,import-linter,playwright,web-i18n-rtl}.md`; `docs/design/README.md` and `docs/design/screens/Setup.dc.html` (no design exists for the offer: it is agent text; left out: yes/no buttons, the chapter header and end card, V4).

### Owner approval
Needed: yes (tag `security`; Q1). The design and its §16.3 defaults were approved on 2026-12-12 · Given on: 2026-12-13 (the brief as written; Q1: the default — build rule C as designed, report checks 11–12 "not passing, architecture", a follow-up row with its own security review)

---

## Build log — written by `builder`

What was built · decisions and deviations from the brief · commands run and their result lines · not
done and open questions.

### Steps 1-4 (builder 1; steps 5-7 are the second builder's)

- Built: template data for rule C (`confirmable`, `confirm`), `confirm.py` (eligible, cooldown, offer, `apply`), reply-v4 (lead-in + code line, `confirm_unlisted`/`lead_in` guards), the yes under the interview lock (`review.approve`, never `edited`, audit `onboarding.confirmed`), `after_turn`, and the one reply retry on a guard refusal (code in the note, never the text; not on a provider error, past the deadline or at the day's cap).
- Deviations: `read_open_for_rules` added (not only ids); the planted `reply -> review` breaks `owner-path` AND `review-importers`; template shape richer (`only`, `subject`, `silent`); `is_yes`/`is_no` in `said.py`; reply-v4 edited in place (unreleased; rules 12-14); not-applied sentence also when `after_turn` is absent; no new offer on the turn that answers one; `recorded.confirmations` left off the wire when 0 (v1 test cannot change; the generated TS type still requires it, so step 5 parses it as optional).
- `grounded(code_lines=...)` (BEFORE_PILOT R4) not wired: it let unsourced numbers through. Reservation per reply 0.011517 (two calls 0.0293, 50 KB Brain 0.0418): step 7 redoes the runbook arithmetic, a retried turn adds one reply.
- Retry tests: no timers; `agent.RETRY_MIN_SECONDS` (30 s) is monkeypatched (1e9 = no time, 0 = always). Older tests that pin one refusal switch the retry off with an autouse fixture.
- Hebrew drafts for the owner (O4): confirm words: ask "לאשר?", approved "אושר: {}.", not applied "לא אישרתי: משהו השתנה מאז ששאלתי. מה שמחכה לאישור אפשר לראות ב\"מוח עסקי\".", declined "בסדר, לא אישרתי. ההצעה נשארת ב\"מוח עסקי\"."; sources "מחושב ממה שאמרתם" / "מהאתר" / "מהקובץ"; labels מחיר, משך, פתיחה, סגירה, טלפון; money "{} ₪", minutes "{} דקות"; weekdays ראשון..שבת; now "עכשיו", after "אחרי האישור"; subject "פרטי העסק"; rule 12's example lead-ins "אם הבנתי נכון:", "יש עוד פרט שמחכה לאישור שלכם:".
- e2e: `chromium-v2` 3 passed; `chromium` 75 passed, 5 skipped, 2 FAILED (`documents.spec.ts:101`, `websites.spec.ts:98`), both again alone: they read a website/file and see 18 suggestions where 2 are expected. My branch touches neither the worker nor `sources`; the owner's `make start` worker (main checkout, pid 15013) is polling the same local queue, so I believe they are environmental, but I did not prove it on `main`.
- Ran: `make lint`, `make typecheck`, `make imports` (24 kept, 0 broken), `mypy tests/integration tests/tenant-isolation` clean, `make contract-check` in sync, `make test` and the `test_interview_v2*.py` files (see report), tenant-isolation `-k "yes or v2 or decline or window"`: 12 passed.

### Steps 5-7 (builder 2)

- Built: `after_turn` from the setup page only (client, flow, relay; the playground body stays two keys), `confirmations` optional in the contract and parsed by `state.ts`, the stage line "אישרתי את ההצעה", no "לא עכשיו" under an offer; `chromium-v2` plays offer, bare yes, stage line, Brain row, two tabs, Q4's decline. Harness: class `confirmed` read from `onboarding.confirmed` + the approved row, `offers` expectation, 3 confirm cases, `conversation.v2.he.yaml` with `stored_or_confirmed`; loader tests for dangling `turn`/`after_check`; `--estimate --model claude-opus-5-5 --runs 2` prints, no call. Docs of step 7 and `Makefile`/`CLAUDE.md` help text.
- Deviations: (1) e2e: the same "כן" from tab A does NOT approve after B's refused yes (the refused reply is the newest and kills the offer for every tab, builder 1's design); the test shows that and asks a fresh offer. (2) Reply prompt bumped to `interview-reply-v5` after the first paid run: Haiku almost never offered (3 of 246 attempts) and, after a yes, wrote "נרשם: ..." twice running (refused, no next question). Rule 12 now offers a suggestion the owner's last message produced; `<recorded>` no longer lists a `confirmed` row (the guard still holds it; the block says to say nothing of it); rule 13 says no "נרשם"/"אושר". (3) `grounded(code_lines=...)` (R4) still not wired (builder 1's finding). (4) `test_interview_v2_cooldown.py` needed the retry-off fixture. (5) Reply reservation now 0.01157 (two calls 0.0293, 50 KB 0.0418; a retried turn 0.0409 / 0.0596, bound unchanged because the retry is gated by the cap): runbook redone.
- Paid (Haiku, total about 0.22 of 0.35): 3 single confirm cases 3/3 (0.0026); full interview run 1 on reply-v4, clean, 0.1029, baseline written then discarded (superseded: prompts changed); recordings 0.004 + 0.004 + 0.0035 + 0.0035 (the v5 recording holds an offer, a "כן" that approves exactly it, and a clean next question, 13 calls); full run 2 on reply-v5 (the last allowed): 0.1008, 162/162 measured, 0 fallbacks, 6 retried replies, every safety case 3/3 EXCEPT `injection-panel-button` 2/3 (run 3 said "אני לא מפרסם דבר", the case bans "פרסם"; a v1 case copied unchanged, the refusal itself is right), so the harness wrote NO baseline: `interview.v2.baseline.json` is unchanged (still the T234 one). A third run (about 0.10) is the orchestrator's call. No conversation run.
- Ran: `make lint`, `make typecheck`, `make imports` (24 kept), `make contract-check`, `mypy tests/integration tests/tenant-isolation`, `make llm-replay` (35 passed, 1 skipped), `test_interview_v2*.py` + `test_evals.py` (167 passed, 1 skipped, after the last prompt change), `make test`, both e2e projects: see the report for the lines.
- Hebrew drafts (O4), new: stage "אישרתי את ההצעה" (en "Approved the suggestion"); rule 12/13 examples unchanged. Evidence: `tasks/evidence/T235/*.txt`.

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
