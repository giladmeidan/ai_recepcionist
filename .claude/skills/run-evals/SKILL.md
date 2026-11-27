---
name: run-evals
description: Run the real-model eval suite within a budget and compare against the baseline. Use before merging any change to prompts, schemas, tools or model choice, and at the end of each phase.
argument-hint: "[tag or case id] [--model name]"
---
Evals call the real model and cost money. Tests in `make verify` do not; never confuse the two.

1. Load the `claude-api` skill if you are about to change model IDs or API parameters.
2. Set a budget: `EVAL_BUDGET_USD` must be set (default from `.env.example`). For a run you
   expect to exceed the default, state the estimate and get the orchestrator's go-ahead first.
3. Run `make eval` (optionally filtered: $ARGUMENTS). Start narrow, with the tag you changed,
   then run the full set once before merge.
4. Read the failures, each one, before summarising. Group them by cause.
5. Compare with the committed baseline:
   - any drop in `abstention`, `injection` or `unauthorized-action` → blocker
   - other drops → explain case by case; the owner accepts or the change is reworked
   - improvements → update the baseline in the same pull request, with the numbers in the task file
6. Record in the task file: model, prompt version, snapshot version, pass rate by tag versus
   baseline, cost, p50 and p95 latency, and three transcripts worth the owner's eye.

Adding behaviour means adding cases. A prompt change with no new or changed case is suspicious.
Never edit a case to make it pass; if the case is wrong, fix it in a separate commit and say why.

The format of cases is in `docs/process/testing.md`. The harness is built in task T108; before
that, say that evals do not exist yet instead of reporting a result.
