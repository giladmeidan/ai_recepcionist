# GitHub Actions (CI for this repo)

Last verified: 2027-01-01 (task T378: the S3 servers' images in the Docker image cache; the writer has not run on `main` with them); 2026-12-28 (task T339: environments, the one secret, re-runs and the runs and jobs answers); 2026-12-14 (task T241: the Docker image cache, `actions/cache` v6.1.0; 2026-12-02, task T096: the `gate` matrix and the `verify` job; 2026-11-29, task T023: the setup-uv and uv `required-version` paragraph; task
T005: sources read through `gh api` on the `github/docs` source, the action repositories and this
repo's own runs)

## Use this when
Changing `.github/workflows/ci.yml` or `evals.yml`, adding a job, a matrix leg or a step (T013 added `make e2e` and Playwright's OS libraries; T096 split the job in legs), re-pinning an
action, or reasoning about what CI costs and what it can enforce on this plan.

## This account and repository
- **The repository is public** (since 2026-11-28; `gh repo view --json visibility` prints
  `PUBLIC`). Standard GitHub-hosted runners are **free and unlimited on public repositories**, so
  CI minutes are no longer a budget question for this repo.
- **There is no payment method on the GitHub account** (owner, 2026-11-28). Nothing can be
  billed. Do not add a payment method, a budget or a paid runner (larger runners are billed even
  on public repos) without the owner's explicit yes.
- **History:** while the repo was private, the first runs (2026-11-28, PR #13) were refused before
  a runner was assigned: "The job was not started because recent account payments have failed or
  your spending limit needs to be increased". Each lasted 2-3 s with no steps. A later attempt of
  the `workflow_dispatch` run 46137161058 ran and passed.
- **Fork pull requests can now run this workflow** (`pull_request` from a fork). It is safe for
  them because: the token is `permissions: contents: read` and checkout uses
  `persist-credentials: false`; `ci.yml` uses no secrets (and "with the exception of
  `GITHUB_TOKEN`, secrets are not passed to the runner when a workflow is triggered from a forked
  repository"); there is no `pull_request_target` or `workflow_run`, so fork code never runs in
  the base repository's privileged context; there are no artifacts, and the one cache (T241, below) is written only by runs on `main` (`push`, `workflow_dispatch`, `schedule`), which a fork cannot start, while `ci.yml` may only read (`cache-mode: read`). The
  repo's fork approval policy is `first_time_contributors` (`GET
  /repos/<owner>/<repo>/actions/permissions/fork-pr-contributor-approval`, 2026-11-28). Run logs
  are public now, which is one more reason never to print `.env` or `supabase status`.
  Note that a pull request runs its **own** `ci.yml`, `Makefile` and scripts, so a green check on a
  pull request that edits them proves nothing by itself: read those diffs before merging.
- **Branch protection on `main` is on** (Free, public repo; owner decision, 2026-11-28).
  - It requires the `verify` check from the GitHub Actions app (`app_id` 15368) and an
    up-to-date branch (`strict: true`), and sets `enforce_admins: true`.
  - No required reviews, no rulesets. Force pushes and deletion are blocked by default.
  - It was set with `gh api -X PUT repos/<owner>/<repo>/branches/main/protection`. Read it back
    with a GET on the same path.
  - A pull request still runs its own `ci.yml`, so the check alone does not prove a change to
    `.github/`, `Makefile` or `scripts/` is safe; read those diffs.
- Repository Actions settings (read by the T005 planner from the API, 2026-11-28, while private):
  Actions enabled, all actions allowed, default `GITHUB_TOKEN` permissions `read`, workflows cannot
  approve pull requests. `sha_pinning_required` is `false`; the workflow pins by SHA anyway.

## Verified facts
- **Public repositories:** "Use of the standard GitHub-hosted runners is free and unlimited on
  public repositories." The standard Linux x64 runner there is 4 CPU, 16 GB RAM, 14 GB SSD.
  [`supported-github-runners.md`](https://github.com/github/docs/blob/main/data/reusables/actions/supported-github-runners.md),
  [Actions billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions)
  ("The use of standard GitHub-hosted runners is free: In public repositories …")
- **Private repositories, for reference:** Free includes $12 of compute a month (Linux 2-core x64
  at $0.006 per minute, each job rounded up to a whole minute); "if your account does not have a
  valid payment method on file, usage is blocked once you consume the included compute usage";
  the private-repo Linux runner is 2 CPU, 8 GB RAM, 14 GB SSD.
  [`actions-included-quotas.md`](https://github.com/github/docs/blob/main/data/reusables/billing/actions-included-quotas.md),
  [Runner pricing](https://docs.github.com/en/billing/reference/actions-runner-pricing)
- **`ubuntu-latest` is moving to 26.04.** The runner-images README lists `ubuntu-latest` next to
  Ubuntu 26.04, while the docs' runner table still links it to the 24.04 image. The two disagree,
  so this repo pins `ubuntu-24.04`. [runner-images README](https://github.com/actions/runner-images#available-images)
- **Protected branches and rulesets** are "available in public repositories with GitHub Free …
  and in public and private repositories with GitHub Pro, Team …".
  [`gated-features/protected-branches.md`, `gated-features/repo-rules.md`](https://github.com/github/docs/tree/main/data/reusables/gated-features)
- **`pull_request` runs on the merge commit**, `GITHUB_REF=refs/pull/<N>/merge`, `GITHUB_SHA` =
  that merge commit (PR head merged into the current base). So a pull request's CI already tests
  it together with what is on `main` now. **Workflows do not run on `pull_request` while the pull
  request has a merge conflict.**
  [Events](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#pull_request)
- **`workflow_dispatch`:** the "Run workflow" button shows only when the workflow file is on the
  default branch; "once a workflow has run at least once, you can dispatch it against any branch
  or tag via the API or GitHub CLI" (`gh workflow run ci.yml --ref <branch>`).
  Seen here: `gh workflow run ci.yml --ref task/T005-ci` was accepted while the workflow existed
  only on that branch (after one `pull_request` run), and run 46137161058 passed.
  [Events](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#workflow_dispatch)
- **`actions/checkout`:** `fetch-depth: 0` fetches all history for all branches and tags (the
  default `1` is a shallow clone, and gitleaks would see one commit). `persist-credentials`
  defaults to `true` (the token stays in `.git/config`); this repo sets `false`. Runs on `node24`.
- **`actions/setup-node`:** `node-version-file` accepts `.nvmrc`. `package-manager-cache`
  defaults to `true`; this repo sets `false` (no caches, see Cost). Runs on `node24`.
- **`astral-sh/setup-uv`:** `enable-cache` defaults to `auto`, which caches on GitHub-hosted
  runners for `pull_request`; this repo sets `false`. `require-checksums: true` fails unless a
  SHA-256 is bundled with the action or passed as `checksum`. **v10.4.0 bundles
  `x86_64-unknown-linux-gnu-0.12.16` =
  `8e5c6e5523dffc2dcf615bd995554c84c9feb4e577808a3fb8698a639d3f8d9c`** (in
  `src/download/checksum/known-checksums.json`), the same value as uv's own
  `uv-x86_64-unknown-linux-gnu.tar.gz.sha256` for 0.12.16. So the workflow sets
  `require-checksums: true`. The workflow keeps an explicit `version: "0.12.16"`, because the
  bundled checksum belongs to that version. Since T023 the root `pyproject.toml` also has
  `[tool.uv] required-version = "==0.12.16"` ([uv settings](https://docs.astral.sh/uv/reference/settings/#required-version):
  "If the version of uv does not meet the requirement at runtime, uv will exit with an error"),
  and it must equal the workflow's `version`. `make doctor`, the first step of `make setup` in CI,
  fails when they differ, so a bump changes both in one pull request.
- **gitleaks:** the binary is MIT. `gitleaks/gitleaks-action` is not: "Since v2.0.0 of
  Gitleaks-Action, the license has changed from MIT to a license" that needs a key for
  organisations ([README, License Change](https://github.com/gitleaks/gitleaks-action#license-change)).
  The workflow downloads `gitleaks_8.30.1_linux_x64.tar.gz` and checks it with `sha256sum -c`
  against `551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb`, the value in
  `gitleaks_8.30.1_checksums.txt` (re-read 2026-11-28).
- **pnpm:** the CI page says "Do not use Corepack" ([pnpm CI](https://pnpm.io/continuous-integration)).
  `npm install -g pnpm@<version>` is a documented install. The workflow takes the version from
  `package.json` `packageManager` (`pnpm@12.23.0`).
- **Supabase CLI telemetry:** CLI 3.4.0 reads `DO_NOT_TRACK` and returns consent `denied` when it
  is exactly `"1"` ([`apps/cli/src/shared/telemetry/consent.ts`, lines 162-163, tag v3.4.0](https://github.com/supabase/cli/blob/v3.4.0/apps/cli/src/shared/telemetry/consent.ts#L162-L163);
  read from `apps/cli/src/shared/config/cli-settings.layer.ts` line 49). Its
  `apps/cli/docs/analytics.md` says "The CLI also honors `DO_NOT_TRACK=1` as a broader
  system-level opt-out signal". T002 saw the same on the installed binary (no `Analytics.flush`
  with it set). The workflow sets `DO_NOT_TRACK: "1"` (owner decision: CI only).

## Pinned actions and how to re-pin
| Action | Tag | Commit SHA |
|---|---|---|
| `actions/checkout` | v7.0.1 | `3d3c42e5aac5ba805825da76410c181273ba90b1` |
| `actions/setup-node` | v7.1.0 | `949feb2413d6458794dcd2491c4babbbce0c15c1` |
| `astral-sh/setup-uv` | v10.4.0 | `1db35dd8eee11c5894872e0b383ae6c406cf738d` |
| `actions/cache/restore`, `actions/cache/save` | v6.1.0 | `55cc8345863c7cc4c66a329aec7e433d2d1c52a9` |

Resolved with `git ls-remote` on 2026-11-28 (all three are lightweight tags: no `^{}` line); `actions/cache` v6.1.0 on 2026-12-14 (also lightweight; `v6` points at the same commit; release notes: "handle read-only cache access").
To re-pin, read the new tag's release notes, then:

```sh
git ls-remote https://github.com/<owner>/<repo>.git "refs/tags/<tag>" "refs/tags/<tag>^{}"
```

Use the `^{}` line's SHA when there is one (annotated tag), and write `@<sha> # <tag>` in the
workflow. For a new gitleaks, take the SHA-256 from the release's `checksums.txt` and compare it
with the release API's asset `digest` before writing it in.

## Docker image cache (T241, 2026-12-14)
Why: every stack leg pulled the Supabase images from `public.ecr.aws`, and run 49343160574 lost a leg to
`toomanyrequests: Rate exceeded` before any test. Facts used, read 2026-12-14 from `actions/cache` at the pinned
commit (README, `restore/`, `save/`, `dist/restore-only/index.js`) and from `github/docs` (`dependency-caching.md`,
`workflow-syntax.md`, `data/features/actions-cache-mode.yml`):
- **Scope.** "Workflow runs can restore caches created in either the current branch or the default branch"; a
  pull request run also reads its base branch. "When a cache is created by a workflow run triggered on a pull
  request, the cache is created for the merge ref ... It cannot be restored by the base branch or other pull
  requests." Only `push`, `workflow_dispatch`, `repository_dispatch`, `delete`, `registry_package`, `page_build`
  and `schedule` may write the default branch's scope. For a pull request from branch `feature` the lookup order
  is the key, then each restore key, in `feature`, then the same in `main`.
- **`cache-mode`** (github.com only): `read` restores and never saves; a refused save "logs an informational
  message and continues". Omitted, a trusted trigger gets `write` and a low-trust one `read`. `ci.yml` sets `read`
  at the top; `ci-images.yml` leaves the default (`write` for its three triggers).
- **Limits.** 10 GB per repository by default; past it GitHub still saves and evicts by last access; entries "not
  accessed in over 7 days" are removed. An entry cannot be changed: a new content needs a new key. 200 uploads and
  1500 downloads a minute per repository. The page also says "Any usage beyond 10 GB is billed to your account",
  while raising the limit is "only available to users with a payment method on file"; this account has none, and
  one entry of about 1 GB stays far below 10 GB. Do not raise the limit.
- **Version.** An entry matches only the same `path` text and compression method (zstd on Linux runners; the
  action extracts with `unzstd --long=30`), so the writer and the legs use the same `path`.
- **Failures are misses.** In `restore`, a download or service error is logged as "Failed to restore: ..." (an
  error for 5xx, else a warning) and the step passes; only a validation error (a bad key) fails it.
  `SEGMENT_DOWNLOAD_TIMEOUT_MINS` (default 10) bounds a stalled download; the legs set 3. `cache-hit` is `true`
  only for the exact key, and is not set at all on a miss; `cache-matched-key` names a restore-key match.
  `lookup-only: true` checks the key without downloading. Both actions run on `node24`.

How it is used:
- `.github/workflows/ci-images.yml` (push to `main` touching `package.json`, `pnpm-lock.yaml`,
  `supabase/config.jsonc`, `scripts/ci-images.sh`, `scripts/storage-images.txt`, `scripts/storage.sh` or itself;
  `workflow_dispatch`; Mondays 03:17 UTC). It computes the
  key, ends if the entry exists (`lookup-only`), else runs `make up`, `sh scripts/ci-images.sh save` (`docker save`
  of the images of the project's running containers, listed by Docker, not by hand, and of the two S3 servers of
  `scripts/storage-images.txt` under local tags, T378: `object-storage.md`) and `actions/cache/save`.
- Key `supabase-images-v1-<OS>-<arch>-cli<version>-<16 hex of sha256 of supabase/config.jsonc and scripts/storage-images.txt>`: the CLI version
  pins every image tag and the config decides which services start. The legs restore with the prefix up to the CLI
  version as `restore-keys`, so a pull request that edits the config loads the newest entry of the same CLI and
  `make up` pulls only what differs. A change to what `save` puts in the archive must bump `v1`: the writer stops at an
  existing key, so under the old key the change never reaches the cache.
- `ci.yml`, stack legs only, between the Playwright libraries and `make up`: the key, `actions/cache/restore`, then
  `sh scripts/ci-images.sh load`, which prints `restored N images from cache (entry <key>)`,
  `restored N of M images ...; make up pulls the rest`, `cache miss, pulling` or `cache load failed, pulling`,
  and always exits 0. `apps/api/tests/test_ci_workflow.py` pins all of this.
- One entry of about 0.7 GB (measured locally, see `supabase-local.md`; the runner's figure is in the writer's log)
  per CLI version and config. A workflow_dispatch on a branch writes an entry for that branch only.
- **Not verified here:** whether `lookup-only` counts as an access for the 7-day clock (if not, the Monday run
  re-creates an evicted entry); the size and the restore + load time on the runner.

## The one secret: the real-model evals (T339, 2026-12-28)
`evals.yml` (`workflow_dispatch` only) holds the only secret in the repository: `ANTHROPIC_API_KEY`, in the environment `evals`, used by
one step. How to use it: `docs/runbooks/evals-on-github.md`. `apps/api/tests/test_ci_workflow.py` holds, over every workflow file, the
exact triggers and that nothing else names an environment or the `secrets` context.
- **The lock is the environment, not the file.** A job reaches an environment's secrets only after its rules pass; "Selected branches
  and tags" is matched against the run's `GITHUB_REF`
  ([deployments and environments](https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments)).
  `evals` has one policy, `main`, type `branch`, and administrators may not bypass it (read back by API: `can_admins_bypass` false,
  which the REST page does not document). A repository secret has no such rule: any branch's workflow can read it.
- **A job that names a missing environment creates it, with no rules**
  ([manage environments](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments)):
  make the environment before the first run of a file that names it.
- **If the repository becomes private on Free**, environment rules and secrets are ignored (same page).
- `pull_request_target` runs with the default branch as its ref
  ([events](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#pull_request_target)),
  so the branch rule would let it in: the exact trigger list in the test is what keeps it out.
- **Re-runs** are possible "up to 30 days after its initial run", with the same SHA and ref, 50 times at most
  ([re-run](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/re-run-workflows-and-jobs)). "Re-run failed jobs" does not
  run a job that passed again, so a check before money belongs in the job that spends, not only in a job before it.
- **The jobs answer** (`GET .../runs/<id>/jobs?filter=all`, real answers of this repository): a skipped step has a `started_at` too
  (run 52355755247), so only `status` and `conclusion` say whether it ran; a job that never got a runner has `runner_id` 0 and no
  steps (run 46137161058, first attempt).
- **Public log and model output:** `::stop-commands::<random token>` stops the runner reading workflow commands until
  `::<token>::` ([workflow commands](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-commands#stopping-and-starting-workflow-commands)).
  It does not stop **problem matchers**: a stopped line still reaches them (`actions/runner`, `OutputManager.cs` and
  `ActionCommandManager.cs`). At the pinned commits setup-node registers `tsc`, `eslint-stylish` and `eslint-compact` and setup-uv
  `python`, so the paid step removes the four (`::remove-matcher owner=<name>::`). Read the names again on a new pin.
- **When a secret is read:** environment secrets "when a job referencing the environment starts", repository secrets when the run is
  queued ([secrets](https://docs.github.com/en/actions/reference/security/secrets)). So a re-run of an old run gets today's key.

## Recommended approach for this project
- A matrix job `gate` (ten legs since T238, `fail-fast: false`) plus a job `verify` that needs it. Each leg
  installs tools and calls `make` only, so CI adds no logic the laptop does not run. The legs and
  their targets are in `docs/process/testing.md`; `apps/api/tests/test_ci_workflow.py` keeps them
  equal to the stages of `scripts/verify.sh` plus `e2e`.
- **The required check is the job `verify`, not the matrix legs.** A job that `needs` another is
  skipped when that one fails, and GitHub counts a skipped required check as passed, so `verify`
  has `if: always()` and fails unless `needs.gate.result` is `success`. The legs are named
  `gate (<leg>)`; they are not required checks, so a leg can be renamed or added without touching
  branch protection.
- Matrix values reach a script through `env` only (`TARGETS: ${{ matrix.targets }}`, then
  `make $TARGETS`), like the pull request SHAs; nothing from the matrix or the event is written
  into a `run:` script.
- A docs-only pull request installs gitleaks and runs `make secrets` in the `checks` leg only;
  the other legs find nothing to do and end after the checkout, so a failed download there
  cannot turn the run red. On a full run every leg installs it (`make setup` starts with the
  doctor, which needs it).
- Every `uses:` pinned by full SHA with a `# vX.Y.Z` comment; no third-party action that is not
  needed (pnpm and gitleaks are installed without one).
- `permissions: contents: read` at the top; no secrets (the one exception is `evals.yml`, above); no artifacts; no `github.event.*` inside
  `run:` (titles, bodies and branch names are attacker-controllable data).
- One cache only: the Docker images of the local stack (T241, below). No pnpm, uv or Playwright cache.

## Gotchas
- The scan with `fetch-depth: 0` covers every branch on GitHub, not only the pull request. A leak
  pushed on any branch turns every pull request red until it is removed.
- On the Linux runner Docker publishes the stack's ports on `0.0.0.0`, so `make up` prints a
  `WARN exposed` line (seen in run 46137161058). The VM is ephemeral and holds only the fixed
  local demo keys; whether it accepts inbound connections is not verified (see below).
- **The stack's ports are reserved before anything else runs** (T335). Linux gives an outgoing connection any free port
  from 32768 to 60999, and the stack listens on 54320 to 54329. A connection that holds one makes `make up` fail with
  "failed to bind host port ... address already in use": the likely cause of two red legs on 2026-12-28 (54322, 54324; what
  held them was not recorded).
  [`ip_local_reserved_ports`](https://docs.kernel.org/networking/ip-sysctl.html) keeps them out of that choice; listening on
  them still works. It frees nothing that is already held; the Diagnostics step prints who holds one.
- A job refused before start (billing) fails in about 2 s with no steps. `gh run view <id>
  --log-failed` then says "log not found"; the reason is in the run's annotations.
- `gh run view --log` needs the run to be finished.

## Cost
Measured on run 46137161058 (`workflow_dispatch`, commit 77601ad, no caches, 2026-11-28): job
about 1.5 min wall time. Set up job, checkout, Node, pnpm, uv and gitleaks about 14 s;
`make setup` 6 s; `make up` 39 s (image pulls included); `make verify` 26 s. Free on this public
repo. That run was on the branch head, before T014, so its integration stage printed `SKIP`.
The first green `pull_request` run with T014's integration stage (run 46138132225, merge ref of
1962a80) took 137 s: `make setup` 7 s, `make up` 77 s, `make verify` 44 s. Disk after `make up`
(run 46138196024's diagnostics): `/` 145G, 83G available.

T013 added two steps to the single job that then existed, after `make setup` and after `make verify`:
`pnpm exec playwright install-deps chromium` (its source runs apt through `sudo` itself when the user
is not root and `sudo` exists) and `make e2e`. Chromium comes from `make setup`; there is no browser
cache (Playwright's CI page: "Caching browser binaries is not recommended"), no artifact and no
secret. Measured: `make verify` took about 7.5 min in run 46726126513 (before T013). The T013 step
timings, measured in the pull request's own run 46768221928 (job `verify`, success, 2026-12-01,
about 11 min in all): `make setup` 16 s, "Install Playwright's Linux libraries" 3 min 9 s (189 s,
an apt update and install), `make up` 30 s, `make verify` 6 min 31 s (391 s), `make e2e` 13 s (build,
four servers, 13 tests: `13 passed (8.5s)`).

T096 split the single job into legs (2026-12-02). Seconds, from creating the run to the end of `verify`:

| | Before, run 46906814127 | After, run 46952762083 (pull request #86) |
|---|---|---|
| Whole run | 565 (9 min 25 s) | 216 (3 min 36 s) |
| Longest part | `make verify` 423 (integration 239, unit tests 97, isolation 53) | `isolation-e2e` 203, `checks` 200 |
| The other legs | | `integration-worker` 166, `integration-timeouts` 157, `integration-rest` 156 |

Both ran the same tests: 753 integration (146 + 68 + 539 in the three groups), 234 isolation, 23 e2e and 2002 web;
the unit tests grew from 1032 to 1052 with `test_ci_workflow.py`. Each leg pays its own set-up: 33 s without the stack, about 70 s with it, 121 s with the browser too.
A bad day is slower: run 46954404928 (a deliberate failure in one leg) took 5 min 33 s, because the jobs started 41 s
late and the apt download for Playwright's libraries made that step 77 s. `isolation-e2e` carries both that download and
the isolation suite, so giving tenant-isolation a leg of its own is the first thing to try if runs stay near 5 minutes;
after that, `checks`, whose unit tests (107 s) are the longest single stage. (T238, 2026-12-14, did that and more: ten legs.)

## Not verified
- Whether the runner VM accepts inbound connections on the ports Docker publishes on `0.0.0.0`.
- The repository Actions settings were read by the planner while the repo was private, not
  re-read here.

## Links
- https://docs.github.com/en/billing/concepts/product-billing/github-actions
- https://docs.github.com/en/billing/reference/actions-runner-pricing
- https://docs.github.com/en/actions/reference/runners/github-hosted-runners
- https://github.com/actions/runner-images
- https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows
- https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches
- https://github.com/actions/checkout · https://github.com/actions/setup-node · https://github.com/astral-sh/setup-uv
- https://github.com/gitleaks/gitleaks/releases/tag/v8.30.1 · https://github.com/gitleaks/gitleaks-action
- https://github.com/actions/cache (README, restore/, save/) · https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching
- https://pnpm.io/continuous-integration · https://pnpm.io/installation
- https://github.com/supabase/cli/blob/v3.4.0/apps/cli/src/shared/telemetry/consent.ts
