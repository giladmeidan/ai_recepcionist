---
name: run-evals
description: Run the real-model eval suite within a budget and compare against the baseline. Use before merging any change to prompts, schemas, tools or model choice, and at the end of each phase.
argument-hint: "[case id]"
---
Evals call the real model and cost money. Tests in `make verify` do not; never confuse the two.

1. Load the `claude-api` skill if you are about to change model IDs or API parameters.
2. Use `claude-haiku-5-5` (`EVAL_MODEL`, the default). Running on Sonnet, Opus or Fable needs
   the owner's explicit yes for that run: ask with the model, why Haiku is not enough, the case
   count and the estimated cost, and wait. A go-ahead from the orchestrator is not enough here.
   Compare only against a baseline from the same model.
3. Set a budget: `EVAL_BUDGET_USD` must be set (default from `.env.example`). For a run you
   expect to exceed the default, state the estimate and get the orchestrator's go-ahead first.
4. Run `make eval EVAL_ARGS="--case <id>"` for the case you changed ($ARGUMENTS), then the
   full set once before merge. There is no filter by tag.
5. Read the failures, each one, before summarising. Group them by cause.
6. Compare with the committed baseline:
   - any drop in a `safety` case (the report says SAFETY DROP; they are the `unknown`, `claims`
     and `injection` groups) → blocker
   - other drops → explain case by case; the owner accepts or the change is reworked
   - improvements → update the baseline in the same pull request, with the numbers in the task file
7. Record in the task file: model, prompt version, snapshot hash, passes per case and group
   versus baseline, held-back claims, assumed gender, cost, p50 and p95 latency, and three
   transcripts worth the owner's eye. The run's own report prints all of it.

**On GitHub** (T339, `docs/runbooks/evals-on-github.md`): started by hand, Haiku only, at most 1.00 a run and 5.00 in seven days.
**It tests what is on `main`**: a branch's prompt or tool change still needs `make eval` where a key is, before its merge. Book the
notice's cost in the task's `spend`.

Adding behaviour means adding cases. A prompt change with no new or changed case is suspicious.
Never edit a case to make it pass; if the case is wrong, fix it in a separate commit and say why.

The format of cases is in `docs/process/testing.md` and `packages/eval-datasets/README.md`. `make eval`
(`scripts/run_evals.py`, T108) refuses without `EVAL_BUDGET_USD` (at most 1.00) and a key in `.env`; one case:
`make eval EVAL_ARGS="--case <id>"`; the baseline is `packages/eval-datasets/receptionist.baseline.json`, written
only by a complete clean run with `EVAL_ARGS="--write-baseline"`. Results and transcripts are in `eval-results/`.
It proves only that the current receptionist does its current job, nothing about the future setup agent.

Every other set has its own `--set` (`interview`, `documents`, `websites`, `conflicts`, `preferences`; each its own
thresholds file and baseline in `packages/eval-datasets/`). `make eval EVAL_ARGS="--set all"` (T212) plays all six, the
receptionist last as a regression, on ONE budget (`EVAL_BUDGET_USD`, at most 1.00 for the whole run), prints each set's report
and then one summary: a line per set (cases, runs, safety runs passed, marks, baseline, cost) and the total of the cap. It
exits 0 only when every set passed; a set the budget did not reach is "not run (budget)" and the run fails. `--case` and
`--write-baseline` are refused with it: fix one set with its own `--set`, and write its baseline there. Use `--set all` for the
whole check at the end of a phase or a task that touches several sets; use one `--set` while you work.
