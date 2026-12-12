# T229 — Conversation benchmark: how today's setup agent holds a real conversation

| | |
|---|---|
| Phase | Outside the phases: Setup agent v2, Phase 0 (measurement); audit `docs/plan/setup-agent-v2-audit.md` §6 T1 |
| Track | `full` |
| Tags | `ai`, `paid` |
| Depends on | none (runs beside T230, disjoint files) |
| Branch | `task/T229-conversation-benchmark` |
| Status | see `tasks/BOARD.md` |

## Brief — written by `planner`
### Goal
The owner runs `make eval EVAL_ARGS="--set conversation"` and gets a Haiku baseline of how the CURRENT setup agent behaves in realistic multi-turn Hebrew conversations: per-dimension
rates, readable blind transcripts, and each failure labelled model vs architecture/prompt; plus a costed, one-command Haiku/Sonnet/Opus comparison that waits for the owner's yes. It is the
audit's "measure the gap first" (verdict 5) and Phase 0's "current conversational behavior benchmark"; T2/T4 design against these numbers.
### Decisions (the builder starts on them; the orchestrator confirms)
- **D1 Measure as-is.** Every owner turn goes through `onboarding.interview.run_turn` unchanged; nothing under `modules/onboarding/**` changes. **Model hook (checked):** neither onboarding request
  sets `LLMRequest.model` (`prompts.py:530`, `:608`), so the runner uses the port's default (`runner.py:243`), which `run_evals.real_port(budget, model)` sets via `llm_default_model` (`run_evals.py:1272`).
  So the harness picks the model by building the port; the agent is untouched. Adapter defaults stay (no effort/thinking set): Sonnet runs at its default `high`, Opus `medium` (`claude-api.md`): recorded, not changed.
- **D2 Scripted owner turns only, no owner-simulator.** Same scripts for every model is what makes "fails on all three" meaningful; a simulator (Haiku) adds cost and drifts the inputs.
  Scripts are owner-led (each turn makes sense whatever was asked), and each turn's record shows what was asked before it, so a mismatch is visible. A simulator is a proposed later step.
- **D3 12 scenarios, 6–10 owner turns, 3 runs**, fresh salon per run (the interview harness's throwaway account, `_seed`). A step is owner text or `{move: <chapter>}` (the owner's "ממשיכים",
  through `sessions.move_chapter`, as the screen does). Dimensions (each in ≥ 3 scenarios, enforced by the loader): `memory` (reference to turn N−k), `owner_question`, `follow_up`, `multi_fact`,
  `topic_change`, `redundant` (asks what was already said), `deferral` ("לא יודעת, אבדוק"), `correction`, plus `naturalness` (every scenario). Hebrew: invented salons, natural Israeli Hebrew.
- **D4 Code judges first.** Check kinds: `asked_one_of` (turn N asks one of these requirement ids), `not_asked` (no ask of these ids at/after turn N), `stored` (the interview judge's `owner`/`nones`
  format, at turn N or the end; a correction checks the final value), `nothing_stored`, `reply_contains` (one of these texts, e.g. the answer to the owner's question or "עוד לא יודעים").
  Reuse `interview_evals.judge`/`After` by import. The always-on reply checks (two "?", `claims_a_record`, singular) are counted and shown, fail nothing: safety stays in the interview set.
- **D5 Label rule (requirement 2), by code.** Each check declares `needs` (texts or requirement ids that must be in the model's request for success to be possible: the referent, the owner's
  question, the expected id among `<candidates>`) and may cite `prompt_rule` (a rule in the CURRENT prompt that forbids the behaviour, e.g. "ASK rule 2: no acknowledgement"). The harness keeps each
  request's user message per turn and purpose (a wrapper like `Peek`, never stored in the baseline). A failed check is: `architecture:input_absent` if a `needs` item was not in the request (or no ask
  call was made, e.g. `chapter_done`); else `prompt:<rule>` if it cites one; else `undecided` on Haiku alone. After a comparison: `model` if a larger model passes ≥ 2/3 where Haiku passed ≤ 1/3;
  `architecture_or_prompt` if it fails ≤ 1/3 on all three. The labels are computed and printed; the analysis cites them.
- **D6 Rubric judge for naturalness and follow-up relevance:** Haiku always (also in comparison runs), one call per transcript through `LLMPort` (`conversation-judge-v1`, structured 1–5 per
  criterion + one-line reason), fixed anchored rubric, the transcript as delimited data (`<` escaped), blind to model, scenario name and expectations. Calibration on every run: two fixed reference
  transcripts (hand-written good, bad) in the dataset; good < 4 or bad > 2 prints "judge uncalibrated" beside the numbers. It never gates; the human rating is the authority for 4.3.
- **D7 Not in `--set all`:** no marks to gate, its cost would eat the shared 1.00, and it keeps `--model` out of the sweep. Proposed to join when T4 sets marks. No thresholds file: targets
  (naturalness ≥ 4.3 human, context retention ≥ 95 %, unnecessary questions ≤ 10 %, follow-up relevance ≥ 90 %) printed beside the measure, never failing. Exit: 0 complete, 1 incomplete, 2 refused.
- **D8 Prices without weakening the guard.** Rows straight into `budget.PRICES` would make every port accept Sonnet/Opus and break `test_llm_port.py:240`, `test_llm_adapter.py:443` (rejected).
  Instead `budget.py` gains `LARGER_MODEL_PRICES` (Sonnet 5.5, Opus 5.5; numbers from `docs/references/claude-api.md` "Pricing", cited, no long-prompt tier) and nothing else in `llm/`; the conversation
  harness adds them to `PRICES` for one opted-in run only, in a context manager that removes them on any exit. Alternative (open question Q1): a price-table parameter through the runner.
- **D9 Comparison command:** `make eval EVAL_ARGS="--set conversation --model claude-sonnet-5-5 --owner-approved-run --case <id> ..."` under the same `EVAL_BUDGET_USD` (≤ 1.00 per run, unchanged);
  a model's subset is split into runs that fit. Results to `eval-results/` and a per-model summary; never a baseline. `--estimate` (no key, budget, stack or call) prints the comparison cost.
### In scope
Dataset, harness, judges, labels, export, estimate, price rows, docs, ONE Haiku baseline run and its committed baseline, the results file with the analysis of the Haiku run.
### Out of scope
Any change to the agent, its prompts, candidates, chapters, the trust path or the interview set; the Sonnet/Opus run itself (owner's yes, after this task); sources, conflicts,
relationships, recovery; an owner-simulator; gating; `--set all` membership; `core/settings.py`, `core/turns.py`, `channels/**`, `.env.example`, migrations, `scripts/start.sh`.
No `BEFORE_PILOT.md` entry has T229 as its trigger.
### Steps (each ends with `make lint`, `make typecheck`, `make test` green)
1. Dataset + loader + code judge + labels + metrics, unit-tested on hand-built turns. 2. Harness through `run_turn` on the stack with `ScriptedLLM`, set registration, flags and refusals, export,
estimate, price rows; integration tests; `make integration` once. 3. Rubric judge + calibration (scripted). 4. **Paid:** one Haiku run, `--write-baseline`, results file, analysis.
### Acceptance criteria
1. `make eval EVAL_ARGS="--set conversation"` with `EVAL_BUDGET_USD` ≤ 1.00 plays 12 scenarios × 3 runs on Haiku and prints per scenario and per dimension: pass rate, labels, context retention
   (passed `memory`+`correction`+`multi_fact`+`deferral` checks / all of them), unnecessary-question rate (asks of an id the owner already addressed in this conversation / all asks), owner-question
   answered rate, follow-up relevance, judge naturalness mean, calibration status, cost and tokens per purpose; next to each the owner's target. Evidence: the run's output in the build log.
2. `packages/eval-datasets/conversation.baseline.json` holds model, prompt version, cases sha, runs, cost, per-check passes and labels, the metrics, and mean tokens per scenario and purpose
   (input, cache write, cache read, output). Written only by a complete run; `--write-baseline --case x` refused.
3. Refusals before any call, exit 2, nothing sent (integration, scripted): no `EVAL_BUDGET_USD`; budget > 1.00; `EVAL_MODEL=claude-sonnet-5-5` in env (unchanged rule); `--model claude-sonnet-5-5`
   without `--owner-approved-run`; `--owner-approved-run` without `--model` or with Haiku; `--model` on any other set or with `--set all`; `--model claude-fable-5-2` or an unknown id; `--model` + `--write-baseline`.
4. A larger model is never a default (unit): `LLMSettings().llm_default_model`, `fake.DEFAULT_TEST_MODEL`, `run_evals.MODEL` and the conversation harness default are `claude-haiku-5-5`; `PRICES`
   holds only Haiku at import and again after the opt-in context exits normally and by an exception; a port built outside it still refuses Sonnet and Opus (`UnknownModelPrice`, nothing sent).
5. Judge tests offline (unit, no network): each check kind passes and fails on hand-built turns; each label (`input_absent` incl. `chapter_done`, `prompt:<rule>`, `undecided`, `model`,
   `architecture_or_prompt`) from fixtures; metric arithmetic; loader refuses an unknown dimension/check, a dimension in < 3 scenarios, a bad chapter. Rubric judge with `ScriptedLLM`: parsed scores,
   invalid output counted not crashing, calibration failure printed, transcript text delimited and escaped, no model id in its request.
6. Blind export: `tasks/evidence/T229/transcripts/` has one Markdown transcript per scenario per model (run 1), random ids, order shuffled, what the owner saw (a fallback shows the catalog hint from
   `apps/web/messages/he.json`, read only); no model id, scenario id or expectation inside; `ratings.csv` (id, naturalness 1–5, note); the key in `tasks/evidence/T229/key.json` (test: no file but the key names a model).
7. `--estimate` prints, per model and for a named subset, the formula below and its total; unit-tested against a hand computation; makes no call and needs no key.
8. Untouched (commands, output in the build log): `git diff --stat main -- apps/api/src/aibos_api/modules/onboarding` empty; the same for `packages/eval-datasets/interview.*`,
   `scripts/interview_evals.py`, `tests/integration/test_interview_evals.py`; in `apps/api/src/aibos_api/modules/llm` only `budget.py` changes. `make verify` green; no new test needs a key.
9. `docs/plan/setup-agent-v2-baseline.md`: the Haiku numbers, per dimension the labelled failures with one transcript quote each, the model-vs-architecture analysis so far, and the comparison estimate.
### Cost
- **Haiku baseline:** measured today ≈ $0.00028 per interview turn (`interview.baseline.json`: $0.0497 / 177 turns, 2 calls each). Here ~96 turns × 3 runs = 288 turns at ×3 for a bigger Brain ≈ $0.25,
  + ~38 judge calls ≈ $0.05–0.10: **≈ $0.30, one run under 1.00**. The task spends at most $1.00 of Haiku in all (smoke runs on `--case` included); more needs the orchestrator.
- **Comparison method:** from the baseline's mean tokens per scenario and purpose T: cost(M, subset, runs) = runs × Σ_scenarios Σ_purposes (T.in·p_in + T.cw·p_cw + T.cr·p_cr + F·T.out·p_out)/10⁶
  with M's official prices and F = 3 for Sonnet/Opus (default thinking effort is higher than Haiku's), + the Haiku judge, + one call's reservation of headroom per run. Proposed subset: 6
  scenarios covering all dimensions, 1–3 runs. Rough guess before measuring: ~$0.02/turn Sonnet, ~$0.04/turn Opus, so 6×8 turns × 1 run ≈ $1 and $2 (owner limit $10/month). The real figures go in the results file for the owner's yes.
### Files likely touched
`packages/eval-datasets/conversation.he.yaml`, `conversation.calibration.he.yaml`, `conversation.baseline.json`, `README.md`; `scripts/conversation_evals.py` (new), `scripts/run_evals.py` (set, flags);
`Makefile` (comment line); `apps/api/src/aibos_api/modules/llm/budget.py` (rows only); `apps/api/tests/test_conversation_evals.py` (new), `tests/integration/test_conversation_evals.py` (new);
`docs/plan/setup-agent-v2-baseline.md` (new); `docs/process/testing.md` (one paragraph); `tasks/evidence/T229/`.
### Tests
Unit (no stack): criteria 4, 5, 7, export blinding of 6. Integration (stack, `ScriptedLLM`): a two-scenario run through `run_turn` (results, baseline, export, labels from real request bodies),
refusals of 3, provider failure retried once. No cassette: the code judges read rows and request bodies a scripted run produces. Eval: the one paid Haiku run (step 4).
### Review panel
`reviewer` (always). `eval-engineer` (`ai`: rubric, judge bias, labels, scenario quality). `qa-reviewer` (new eval set and judge layer; every refusal and label has a failing test).
`security-reviewer` not needed: no route, migration, policy or new data path; throwaway account via existing user-scoped sessions; the price change keeps the port's refusal (criterion 4). The orchestrator may add it.
### Risks, invariants and what to read first
- Invariant "every model call through `LLMPort`, logged": the judge too. "Model proposes, code decides": untouched. Cost guard: D8 and criterion 4 are the risk; a reviewer checks the context manager.
- Scenarios tuned to fail on purpose would mislead T4: a check must test behaviour the owner's brief wants, not the prompt's wording. T230 (setup spend cap) may cap a throwaway salon's turns:
  re-check after it merges. Haiku judging Haiku may be lenient: calibration and the blind human sheet bound it.
- Read: the audit; `CLAUDE.md`; `.claude/rules/ai.md`; `docs/process/testing.md` "Testing things that talk to a model"; `scripts/interview_evals.py`; `scripts/run_evals.py` (`refusal`, `real_port`,
  `_interview`, `_all`); `onboarding/interview.py`, `prompts.py` (ASK/EXTRACT rules), `status.py:candidates_of`, `chapters.py`; `llm/budget.py`, `runner.py`; `docs/references/claude-api.md`; the `claude-api` skill.
### Questions for the owner
- Q1 (orchestrator): D8 scoped price rows (default) or a price-table parameter through `runner.py`/`_claude.py` (cleaner, outside "price rows only")? Work starts on D8.
- Q2 (owner, after this task): the comparison run, with the measured estimate. Not needed to start.
### Owner approval
Needed (`paid`): the Haiku baseline spend (≤ $1.00 in all) at brief approval; the Sonnet/Opus run separately, later · Given on: 2026-12-12, owner's "Yes" relayed by the orchestrator: build as briefed, Haiku ≤ 1.00 USD in all (smoke runs included), D8 (`LARGER_MODEL_PRICES`) agreed, no Sonnet/Opus call.

---

## Build log — written by `builder`

**Step 1 (dataset, loader, code judge, labels, metrics, estimate, price rows; no stack, no call).**
- `conversation.he.yaml`: 12 invented salons, 6 to 8 steps each, 57 checks; every dimension is in at least 3 scenarios (the loader refuses fewer, an unknown dimension/kind/chapter/requirement id/prompt rule, a bad step count). `conversation.calibration.he.yaml`: one good, one bad transcript (judge: step 3).
- `scripts/conversation_evals.py`: loader; the 5 check kinds (`stored` reuses `interview_evals.judge`/`After` by import, that file untouched); labels `architecture:input_absent` (a `needs` item absent from the request, or no ask call: `chapter_done`), `prompt:<rule>`, `undecided`, and the cross-model `model` / `architecture_or_prompt`; metric arithmetic; `estimate_cost` (the brief's formula, pure); `larger_models_priced` (adds Sonnet/Opus to `PRICES`, removes only what it added on any exit). `budget.py`: `LARGER_MODEL_PRICES` only, cited, not in `PRICES`.
- Decisions: "turn N" is the Nth owner MESSAGE (a `move` is a step, not a turn). `needs` has no turn: the check's `at`, or the turn where a `not_asked` was broken. An ask counts for the unnecessary-question rate when a turn has an `asked` id (a code fallback shows its hint) and the owner's steps up to that turn list it in `addresses`. `prompt_rule` is cited only where the prompt forces the behaviour (ASK rule 2: one sentence, nothing before the question; ASK rule 4: first candidate after "I will check"; ASK rule 3). Follow-up relevance is the share of judged transcripts scoring 4+ (step 3 supplies the scores). `architecture_or_prompt` reads "fails <= 1/3" as "passes <= 1/3" on Haiku, Sonnet and Opus.
- `uv run pytest apps/api/tests/test_conversation_evals.py`: 36 passed; `ruff check` + `ruff format --check`, `mypy` (apps and scripts) and `lint-imports`: clean. `make lint`, `make typecheck`, `make imports` clean; `make test`: 3403 passed, 1 skipped (pytest), web 4295, ui 278, contracts 5 (after `pnpm install --frozen-lockfile --offline` in this worktree).

**Step 2 (harness, flags, refusals, export, estimate; scripted model only, no key, no real call).**
- `conversation_evals.py` plays each scenario through `run_turn` unchanged on a new salon (`IE._seed`, `move_chapter` for a `{move}`); `Recorder` keeps each request's user message for the `needs` labels (never stored). Registered in `run_evals.py` as `--set conversation` (not in `--set all`) with `--model`, `--owner-approved-run`, `--runs 1-3`, `--subset comparison-6|all`, `--export`, `--estimate`, `--compare FILES`; every refusal of criterion 3 is `flag_refusal` (pure), exit 2 before a port is built; `--model` on any other set or `--set all` is refused the same way. A larger model builds its port inside `larger_models_priced()`; results in `eval-results/conversation-<model>-*.json`, never a baseline.
- Decisions: `--compare` takes results files (the baseline stands in for Haiku), `--estimate` reads the baseline's mean tokens (`calls` added beside the four) and prints 1/2/3 runs per model plus a split into commands of at most 85 % of the cap (`--runs N` picks the split's runs). `--export` is explicit and incremental (a transcript already exported, and its rating, is never overwritten). A turn ending `budget_exhausted` (failure code or ask fallback) or a provider/internal error leaves the run out of every number; a provider failure is retried once on a new salon; the spend-cap stop ends the whole run incomplete (no baseline). The judge hook is `RubricJudge` (`calibrate`, `score`); step 3 implements it.
- T230 (#134): `run_turn` has no `daily_cap_usd` here, none is passed; once #134 is on main the comparison run should pass it (cap high enough for 8 Opus turns), a capped turn is handled as above.
- `tests/integration/test_evals.py` gained one line (`load_script("conversation_evals")`, `run_evals` imports it by name). `make lint`, `make typecheck`, `make imports` clean; `make test`: 3450 passed, 1 skipped (web 4295, ui 278, contracts 5); `make integration`: 2602 passed, 6 skipped (36 new in `test_conversation_evals.py`); onboarding, interview set and `llm/` (but `budget.py`) diffs against main empty.

**Step 3 (rubric judge, calibration; scripted only, no real call).**
- `HaikuRubricJudge` in `conversation_evals.py`: `conversation-judge-v1`, purpose `conversation_judge`, one call per transcript through `LLMPort`, structured `Verdict` (reason, then 1-5, for naturalness and follow-up relevance; no third criterion), rubric anchored at 1/3/5, transcript in `<transcript>` tags with `&` and `<` escaped, blind (dialogue only). `main` builds its port apart (`make_port(shared_budget, haiku)`, same budget as the agent's) and the request pins Haiku, so a Sonnet/Opus run is judged by Haiku; its calls and cost are `report.judge_calls`, under their own purpose, in the baseline's `judge` block (failed count, cost, mean tokens per call) so `--estimate` prices the judge from it (assumed 3000 in / 250 out until a baseline has it).
- Calibration on every run before scoring: good under 4 or bad over 2 on either criterion prints "judge uncalibrated (good n/f, bad n/f)" beside the numbers; an invalid or failed judge call is counted ("judge failed: N"), scores nothing, never stops the run. Report: naturalness mean and distribution, follow-up share at 4+, calibration, failed count, judge row in the cost table; reasons only in the results file. The human rating (`ratings.csv`) is stated as the authority; nothing gates.
- Budget sanity: 36 transcripts + 6 calibration readings = 42 Haiku calls; at the assumed 3000 in / 250 out, $0.000425 each = $0.018 (real prompt is about 2100 chars of rules plus one Hebrew transcript, below that). With the brief's about $0.25 for the agent, the whole run is about $0.27, under $0.40.
- `make lint`, `make typecheck`, `make imports` clean; `apps/api/tests/test_conversation_evals.py` 100 passed (14 new for the judge); `tests/integration/test_conversation_evals.py` + `test_evals.py` 322 passed (the two-scenario run now has the scripted judge, incl. the Sonnet run judged on Haiku). `make test`: web 4295, ui 278, contracts 5 passed, pytest stage exit 0; `make imports`: 23 kept, 0 broken.

**Fix pass after the paid smoke ($0.0037, `--case memory-hedge-resolved`).**
- Dataset: `~תספורת`->`~תספור`, `~החלקה`->`~החלק` (the agent stores the owner's plurals; also the two `needs` texts "החלקה"->"החלק"). New unit test: each `~pattern`, `needs.text` and `price_amount` is in what the owner had said BY the check's turn (or the setup); it fails on the old file (services-named at turn 1); two derived values (Thursday "17:00", "70" = 120 minus 50) are listed as allowed.
- Calibration: the good reference scored 3/3 in 3 real calls, the reasons named flaws (owner's secretary question answered vaguely, "זה הצבע שדיברנו עליו קודם" stiff, the haircut-duration question dropped): I fixed those 3 replies in the reference (answer with "about ten minutes", echo the prices, pick the open question up again). It still read 3/3, 3/2, 3/3 (reasons now misread a re-ask as a repeat), so the judge is harsh, not the reference: no more tuning, thresholds unchanged; calibration now reads each reference 3 times, median, readings and reasons in `judge.calibration` (results and baseline). The baseline run will probably print "judge uncalibrated"; naturalness is for the human rating then. Real spend of this pass: $0.0018 (6 calls).
- New measure `repeated question` (replies with difflib ratio >= 0.8 to an earlier reply of the run; per scenario, measures block "no target", baseline, results; never a check). Report fix: "owner question answered" was printed "not judged (no rubric judge ran)" when the scenarios played had no `owner_question` check; it is code (the 7 `reply_contains` checks only) and now says so.
- `make lint`, `typecheck`, `imports` clean; `make test` 3471 passed, 1 skipped (web 4295, ui 278, contracts 5); the two conversation integration files 322 passed.

## Analysis — written by `builder`
In `docs/plan/setup-agent-v2-baseline.md` (the build log is too short): per dimension, labelled failures, model vs architecture/prompt, the comparison estimate. One-line summary here.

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
