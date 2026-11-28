# GitHub Actions (CI for this repo)

Last verified: 2026-11-28 (task T005; sources read through `gh api` on the `github/docs` source,
the action repositories and this repo's own runs)

## Use this when
Changing `.github/workflows/ci.yml`, adding a job or step (T013 adds `make e2e`), re-pinning an
action, or reasoning about what CI costs and what it can enforce on this plan.

## This account and repository
- **Plan: GitHub Free, private repository.** The owner confirmed on 2026-11-28 that **there is no
  payment method on the GitHub account.** So nothing can be billed: once the included compute is
  used up, jobs are blocked until the next billing cycle. Do not add a payment method, a budget or
  a paid runner without the owner's explicit yes.
- **Observed 2026-11-28, first ever run of this workflow (PR #13):** the job did not start. Its
  annotation: "The job was not started because recent account payments have failed or your
  spending limit needs to be increased. Please check the 'Billing & plans' section in your
  settings". The job lasted 2-3 s, had no steps and no runner. A re-run gave the same result. This
  is the "usage is blocked" state, seen before this repo had used any minute. Its cause (included
  compute already used by other repositories of the account, or an account billing flag) can only
  be read in Settings → Billing by the owner; the billing usage API needs the `user` token scope,
  which this session's token does not have.
- Repository Actions settings (read by the T005 planner from the API, 2026-11-28): Actions
  enabled, all actions allowed, default `GITHUB_TOKEN` permissions `read`, workflows cannot
  approve pull requests, fork pull request workflows off. `sha_pinning_required` is `false`; the
  workflow pins by SHA anyway.
- `GET /repos/<owner>/<repo>/branches/main/protection` and `/rulesets` answer 403 "Upgrade to
  GitHub Pro or make this repository public" (T005 planner, 2026-11-28).

## Verified facts
- **Included compute, Free plan: $12 USD per month**, Pro $18. It is a money amount, not
  minutes, and resets each billing cycle. Cache storage is a separate 10 GB per repository.
  Artifact storage on Free is 500 MB. [`data/reusables/billing/actions-included-quotas.md`](https://github.com/github/docs/blob/main/data/reusables/billing/actions-included-quotas.md)
- **"If your account does not have a valid payment method on file, usage is blocked once you
  consume the included compute usage."** With a payment method, overage is billed at the
  standard rates. Email alerts at 90% and 100% of included usage.
  [Actions billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions)
  (source page last changed 2026-10-28)
- **Standard runner rates:** Linux 2-core x64 $0.006 per minute (so $12 is 2,000 minutes),
  Linux 2-core arm64 $0.005, Linux 1-core $0.002, Windows 2-core $0.010, macOS $0.062.
  **Each job is rounded up to the next whole minute.** A failed run's minutes count too.
  [Runner pricing](https://docs.github.com/en/billing/reference/actions-runner-pricing),
  [`actions-standard-runner-prices.md`](https://github.com/github/docs/blob/main/data/reusables/billing/actions-standard-runner-prices.md)
- **Runner, private repos:** Linux x64 standard runner is 2 CPU, 8 GB RAM, 14 GB SSD.
  [`supported-github-runners.md`](https://github.com/github/docs/blob/main/data/reusables/actions/supported-github-runners.md)
- **`ubuntu-latest` is moving to 26.04.** The runner-images README lists `ubuntu-latest` next to
  Ubuntu 26.04, while the docs' runner table still links it to the 24.04 image. The two disagree,
  so this repo pins `ubuntu-24.04`. [runner-images README](https://github.com/actions/runner-images#available-images)
- **Protected branches and rulesets are not available on Free for private repos** ("available in
  public repositories with GitHub Free … and in public and private repositories with GitHub Pro,
  Team …"). So there are no required status checks: the merge gate is a process gate (the
  orchestrator checks `gh pr checks <N>`).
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
  only on that branch (after one `pull_request` run).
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
  `require-checksums: true`. The repo has no uv `required-version`, so the version is set in the
  workflow.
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

Resolved with `git ls-remote` on 2026-11-28 (all three are lightweight tags: no `^{}` line).
To re-pin, read the new tag's release notes, then:

```sh
git ls-remote https://github.com/<owner>/<repo>.git "refs/tags/<tag>" "refs/tags/<tag>^{}"
```

Use the `^{}` line's SHA when there is one (annotated tag), and write `@<sha> # <tag>` in the
workflow. For a new gitleaks, take the SHA-256 from the release's `checksums.txt` and compare it
with the release API's asset `digest` before writing it in.

## Recommended approach for this project
- One job; it installs tools and calls `make` only, so CI adds no logic the laptop does not run.
- Every `uses:` pinned by full SHA with a `# vX.Y.Z` comment; no third-party action that is not
  needed (pnpm and gitleaks are installed without one).
- `permissions: contents: read` at the top; no secrets; no artifacts; no `github.event.*` inside
  `run:` (titles, bodies and branch names are attacker-controllable data).
- No caches until measured minutes say otherwise.

## Gotchas
- The scan with `fetch-depth: 0` covers every branch on GitHub, not only the pull request. A leak
  pushed on any branch turns every pull request red until it is removed.
- On the Linux runner Docker publishes the stack's ports on `0.0.0.0`, so `make up` prints a
  `WARN exposed` line. The VM is ephemeral and has no inbound access; the line is expected there.
- A job blocked by billing fails in about 2 s with no steps. `gh run view <id> --log-failed`
  then says "log not found"; the reason is in the run's annotations (`gh run view <id>`).
- `gh run view --log` needs the run to be finished.

## Cost
See the T005 build log for the measured per-step minutes of a green run. Planning numbers from
the brief: about 8 billed minutes per run (no caches), so roughly 250 runs a month fit in the
$12 allowance.

## Not verified
- Why the first run was blocked (see "This account and repository"); only the owner can read the
  billing page.
- The measured minutes of a full run, the Linux behaviour of `scripts/stack.sh` (dash, mawk) and
  the disk headroom on the 14 GB runner: no job has run yet.
- Whether a dispatched run on a branch gets past the job start. `gh workflow run ci.yml --ref
  task/T005-ci` before the workflow is on `main` was accepted and created run 46137161058
  (2026-11-28), whose job was blocked by billing like the others.
- The repository settings and the 403 on branch protection were read by the planner, not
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
- https://pnpm.io/continuous-integration · https://pnpm.io/installation
- https://github.com/supabase/cli/blob/v3.4.0/apps/cli/src/shared/telemetry/consent.ts
