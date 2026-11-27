---
name: verify
description: Run the project's single quality gate (make verify) and report the result as evidence. Use before claiming any task is finished, and whenever asked to check that things pass.
---
1. Make sure the local stack is up: `make up` (idempotent).
2. Run `make verify` from the repo root. It runs lint, type checks, unit tests, integration tests,
   the tenant-isolation suite, the contract check and LLM replay tests, stopping at the first failure.
3. On failure: read the first error, fix the cause, run again. Do not skip, delete or loosen a
   test, and do not add ignore comments to silence a linter, without saying so explicitly.
4. Report in this shape, with the real output:

```
$ make verify
<the summary lines of each stage>
RESULT: pass | fail at <stage>
```

If `make verify` does not exist yet (before task T001 is merged), say so plainly and run whatever
checks do exist; do not report a pass.

`make verify` does not run browser tests or real-model evals. Use `make e2e` for a `ui` task and
the `run-evals` skill for an `ai` task.
