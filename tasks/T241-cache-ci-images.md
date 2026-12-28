---
id: T241
title: CI keeps the five Supabase images in GitHub's Actions cache: `ci-images.yml` (push to `main` on image changes, dispatch, Mondays) saves them once, the nine stack legs load them before `make up` and pull only on a miss; pull requests may only read the cache (`cache-mode: read`); `details` e2e gets a 90 s budget under parallel files
group: upgrades
track: fast
tags:
depends: T240 (#148, merged)
touches:
status: done
lane:
branch: task/T241-cache-ci-images
pr: 149
done: 2026-12-14
waits:
spend:
---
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
0 blockers, 0 majors, 2 minors. Verdict: ready.
- **minor** `scripts/ci-images.sh:42`, `.github/workflows/ci-images.yml:13-19`: the writer re-runs when the script
  or workflow changes ("or how the entry is made"), but the key does not change with them, so `lookup-only` hits and
  the job ends before `make up`. A fix to `save` (say, a different image filter) never reaches the cache until the
  `v1` in the prefix is bumped, and nothing says so. Seen: edit `cmd_save`, merge → writer log "cache hit", old
  entry kept. Fix: a comment at the prefix and a line in `github-actions.md` ("change `save` → bump `v1`").
- **minor** AC2 hit path and AC3 "after" are unproven until merge (writer cannot be dispatched before; this PR's legs
  can only show "cache miss, pulling"). After merge: dispatch `ci-images.yml`, re-run one stack leg of a PR, and put
  restore + load + `make up` seconds and the writer's tar size in the Outcome. Also look at the runner's disk then:
  the restored tar (about 3.4 GB raw) and the loaded layers coexist until `load` deletes the tar.

Checked, no finding: (1) poisoning — ci.yml has only `pull_request`/`workflow_dispatch`, `cache-mode: read`
(accepted: run 49349780880 started its jobs), one `actions/cache/restore` and no save; the writer has only
`push: main`, `workflow_dispatch`, `schedule`, `contents: read`, no secrets, `persist-credentials: false`; a fork
PR can at most write its own merge-ref scope; the archive only ever holds what main's `make up` pulled from ECR.
(2) fallback — restore errors are warnings; `load` exits 0 on miss, empty files, failed/partial load (tar removed,
`make up` pulls the rest); 3-min segment timeout set. (3) key — installed CLI version from
`node_modules/supabase/package.json` plus config hash; no committed `supabase/.temp` overrides; prefix ends in `-`,
so a restore-key match only costs pulls. (4) script — quoting fine, empty list dies in `save`, `docker ps`
failure caught by the count. (5) SHA `55cc8345…` = `refs/tags/v6.1.0` and `v6` (`git ls-remote`); no `${{` in
`run`; `make up` works without `make setup` (needs node, CLI, `.env.example`). (6) tests fail on a combined
`actions/cache`, a missing `cache-mode`, a nonzero `load`, a wrong trigger; 39 passed locally. (7) docs match the
code. Ran `key` and `load` on an empty dir locally: correct key, "cache miss, pulling", exit 0. No shellcheck here.
Track: CI tooling, not on the full-track list.

## Outcome (10 lines at most)
Merged as pull request #149. `ci-images.yml` (push to `main` touching the images' inputs, dispatch, Mondays 03:17 UTC) runs
`make up` once and saves the five images (`scripts/ci-images.sh save`) under key CLI version + config hash; the nine stack
legs restore and `docker load` them before `make up`, and pull only on a miss. `ci.yml` has `cache-mode: read`.
On the PR (runs 49349780880, 49351692186) every stack leg printed "cache miss, pulling" and passed (the writer cannot run
before merge); CI 6.8 min. The hit path is proven on `main` after the merge (writer dispatch, then `ci.yml` dispatch).
Also: `details.spec.ts` timed out at 30 s on one run under T240's three workers (22-24 s before); it now has 90 s.
Review: 2 minors (bump `v1` when `save` changes: comment and doc; the after-merge proof).
