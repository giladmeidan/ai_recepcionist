---
name: verify
description: Run the project's single quality gate (make verify) and report the result as evidence. Use before claiming any task is finished, and whenever asked to check that things pass.
---
1. If Docker is running, bring the local stack up: `make up` (idempotent; ends `STACK: up`).
   The gate itself needs the stack only from T003's integration stage; until then `make verify`
   passes without Docker.
2. Run `make verify` from the repo root, with Node 24 active. It runs doctor (tool versions), lint,
   type checks, unit tests and the secret scan, then integration tests, the tenant-isolation suite,
   the contract check and LLM replay tests, stopping at the first failure. Stages not built yet
   print `SKIP ... delivered by T###`; report them as skipped, never as passed.
3. On failure: read the first error, fix the cause, run again. Do not skip, delete or loosen a
   test, and do not add ignore comments to silence a linter, without saying so explicitly.
4. Report in this shape, with the real output:

```
$ make verify
<the summary lines of each stage>
RESULT: pass | fail at <stage>
```

No `make verify` stage needs the stack until T003's integration stage. Under `make -i` the outer exit code is
always 0; trust the `RESULT:` line, and never run the gate with `-i`.

`make verify` does not run browser tests or real-model evals. Use `make e2e` for a `ui` task and
the `run-evals` skill for an `ai` task.
