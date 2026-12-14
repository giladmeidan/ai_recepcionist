# T241 — CI keeps the Supabase Docker images in its cache instead of pulling them in every leg

| | |
|---|---|
| Phase | 3 (Upgrades and additions) |
| Track | `fast` (CI tooling only; no product code, migration, route, prompt or secret) |
| Tags | — |
| Depends on | T240 (#148, merged) |
| Branch | `task/T241-cache-ci-images` |
| Status | see `tasks/BOARD.md` |

## Brief — written by the orchestrator

### Goal
Nine CI legs run `make up`, and each pulls the Supabase images (kong, postgres, storage-api, mailpit, gotrue, ...) from the
registry. On T240's run 49343160574 one leg failed before any test with `toomanyrequests: Rate exceeded`. With a cache, a
pull request's legs load the images from GitHub's Actions cache and hit the registry only when that is empty. Owner:
"cache the Docker images in CI" (2026-12-14). Free (Actions cache is included for a public repo); no new account or secret.

### In scope
- Read `docs/references/github-actions.md` and `supabase-local.md` first; facts used from the web go into them with dates.
- Find the exact image list `make up` needs (from the pinned Supabase CLI version and `supabase/config.*`, not hand-typed if
  the CLI can say it), and the registry it pulls from.
- Scope rule: this CI runs on `pull_request` only, and a cache saved in a PR run is visible to that PR only. So the cache is
  WRITTEN by a run on `main` (a small workflow on `push` to `main`, `workflow_dispatch`, and a weekly schedule, so the entry is
  not evicted after 7 days unused) and only READ by PR legs. PR legs never save. Key = a hash of the image list (CLI version +
  the images), so a CLI bump makes a new entry.
- In `ci.yml`, before `make up` in the stack legs: restore (`actions/cache/restore`, pinned by SHA like every other action),
  `docker load` on a hit; on a miss or a failed load, fall through to today's pull, unchanged. Say in the leg's log which
  happened.
- Keep the 10 GB repo cache limit in mind: one entry, compressed (zstd), size in the build log.
- `apps/api/tests/test_ci_workflow.py`: extend the guards (steps' `if`s per leg, actions pinned by SHA, PR legs never save).
- Docs: `docs/references/github-actions.md` (the cache), `docs/process/testing.md` if it describes the CI steps.

### Out of scope
Caching pnpm/uv/Playwright, a registry mirror or paid service, retries around tests.

### Acceptance criteria
1. The writer workflow runs on the branch through `workflow_dispatch` once (it must be on the default branch to be
   dispatched normally; if it cannot run before merge, say so and prove the save/load commands locally with Docker instead).
2. On the PR, the stack legs show "restored N images from cache" after the cache exists, or "cache miss, pulling" before —
   and stay green either way.
3. `make up` step time per leg before and after (restore + load vs pull), in the build log. Reliability is the goal; a few
   seconds slower is acceptable, minutes are not.
4. `make test` passes (it runs `test_ci_workflow.py`).

### Files likely touched
`.github/workflows/ci.yml`, a new `.github/workflows/*.yml`, maybe `scripts/` (a small load/save script), `Makefile` only if
a target helps, `apps/api/tests/test_ci_workflow.py`, `docs/references/github-actions.md`, `docs/process/testing.md`, this file.

## Build log — builder (30 lines at most)

## Review — reviewer

## Outcome (10 lines at most)
