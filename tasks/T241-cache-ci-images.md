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
- **Built.** `scripts/ci-images.sh` (`key`, `save DIR`, `load DIR`); `.github/workflows/ci-images.yml`, the only writer
  (push to `main` touching package.json, pnpm-lock.yaml, supabase/config.jsonc, the script or itself;
  `workflow_dispatch`; Mondays 03:17 UTC): `pnpm install`, key, `actions/cache/restore` `lookup-only` (an existing key
  ends the job), else `make up`, `save`, `actions/cache/save`. `ci.yml`: `cache-mode: read` at the top, and in the
  stack legs before `make up` the key, `actions/cache/restore` (v6.1.0, by SHA) and `load`, which prints
  `restored N images from cache (entry <key>)`, `restored N of M ...; make up pulls the rest`, `cache miss, pulling` or
  `cache load failed, pulling`, and always exits 0.
- **Images and registry.** From the CLI's source at v3.4.0 and the running stack: five images (postgres, gotrue,
  storage-api, kong, mailpit) from `public.ecr.aws/supabase`; the CLI pulls only what `docker image inspect` does not
  find. `supabase services` cannot give the list (no kong/mailpit, ignores the config), so `save` takes the images of
  the containers labelled `com.supabase.cli.project=<project_id>` after `make up`.
- **Key** `supabase-images-v1-<OS>-<arch>-cli<version>-<sha256(config.jsonc)[:16]>`; restore-keys = the prefix up to
  the CLI version, so a PR that edits the config loads main's newest entry for the same CLI. The cache compresses
  with zstd itself; the script does not compress twice.
- **Deviation.** Key is CLI version + config hash, not a hash of the image list: a PR leg must know the key before
  anything is pulled, and only a running stack can list the images. Same effect: a CLI bump or a service switched on
  makes a new entry. Added `cache-mode: read` (documented on github.com, 2026-12-14) so the platform enforces "PR legs
  never save"; if GitHub rejects the key, the run fails at once and the line can go.
- **Local proof (Docker Desktop 29.8.0, owner's stack untouched).** `save`: "saved 5 images (643 MB ...)" in 6 s;
  `zstd -T0 --long=30`: 663,433,975 bytes; `load` of that archive: "restored 5 images from cache (entry local-proof)"
  in 9 s (layers already present); empty dir: "cache miss, pulling", exit 0; junk tar: "cache load failed, pulling /
  unexpected EOF", exit 0. `key`: `...-Darwin-arm64-cli3.4.0-69e552655d1c91ae`.
- **Before (AC3).** `make up` per stack leg, runs 49343160574 and 49341388806: 32 to 61 s (pull included).
  After: only CI shows it. The runner's tar will be larger (Docker on Ubuntu saves uncompressed layers; 3.4 GB raw).
- **Commands.** `uv run --locked --all-packages pytest apps/api/tests/test_ci_workflow.py
  apps/api/tests/test_import_boundaries.py -q`: 148 passed. `make lint`: pass. No `make verify`, no paid call, no push.
- **Only CI can prove:** AC1 (the writer run; `gh workflow run ci-images.yml --ref task/T241-cache-ci-images` may be
  refused because the file has never run, then the entry appears on merge), AC2 (hit/miss lines), the runner's size
  and restore + load time, `cache-mode` being accepted, and whether `lookup-only` refreshes the 7-day clock.

## Review — reviewer

## Outcome (10 lines at most)
