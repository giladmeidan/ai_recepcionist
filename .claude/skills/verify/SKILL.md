---
name: verify
description: Run the project's single quality gate (make verify) and report the result as evidence. Use when the owner asks to check that everything passes locally, or when CI cannot run. Not a step of a task: CI runs the same gate on every pull request, side by side, while the review runs.
---
1. If Docker is running, bring the local stack up: `make up` (idempotent; ends `STACK: up`).
   The gate needs the stack: its integration stage fails (it never skips) when Postgres is
   unreachable, so `make verify` does not pass without Docker.
2. Run `make verify` from the repo root, with Node 24 active. It runs doctor (tool versions, uv
   at its pinned version), lint, type checks, the import-boundary check, unit tests, the
   secret-scan guard check (`secrets-guard`) and the secret scan, then integration tests, the
   tenant-isolation suite, the contract check, LLM replay tests and the production build,
   stopping at the first failure. Every stage is a make target, so each can run alone.
   The last stage is `build` (`make build`, the production `next build` of the web app). Stages not built yet
   print `SKIP ... delivered by T###`; report them as skipped, never as passed.
3. On failure: read the first error, fix the cause, run again. Do not skip, delete or loosen a
   test, and do not add ignore comments to silence a linter, without saying so explicitly.
4. Report in this shape, with the real output:

```
$ make verify
<the summary lines of each stage>
RESULT: pass | fail at <stage>
```

The integration stage needs the stack (`make up`); no other stage does. Under `make -i` the outer exit code is
always 0; trust the `RESULT:` line, and never run the gate with `-i`.

`make verify` does not run browser tests or real-model evals. Use `make e2e` for a `ui` task and
the `run-evals` skill for an `ai` task.
