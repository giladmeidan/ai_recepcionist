# This project on a Claude Code cloud machine

What a cloud session can do, tried on 2026-12-28 (T336) on the "Default" environment: 4 CPU, 15 GB memory, default ("trusted") network access.
The script never runs on the Mac or in CI.

## Use it

At the start of **every** session, from the repository (about half a minute the first time, 2 s when all is there; it stops by itself after about 4 minutes):

```bash
sh scripts/cloud-setup.sh
```

It also pulls the two S3 servers' images of `scripts/storage-images.txt` (T378): `make up` runs one (its `files` line),
and the storage tests start both and fail, not skip, without Docker or an image.

It must end with `CLOUD SETUP: ready`; a `FAIL` line names what is missing. Run it once more then; if Docker is what fails, read `/var/log/dockerd.log`. Then:

```bash
make setup && make up
```

- Why every session: files can be kept between sessions, but a running Docker and the reserved ports (54320 to 54329, so that no outgoing connection takes
  a port of the stack, T335) live in memory. Both must be there before `make up`.
- **Not tried yet:** having the images ready when a session starts, through the environment's settings, **Setup script**. The guide built into cloud sessions says the
  script starts one folder above the repository; if that is wrong, this line does nothing and says nothing. The script above is still needed in every session:

```bash
if [ -f ai_recepcionist/scripts/cloud-setup.sh ]; then sh ai_recepcionist/scripts/cloud-setup.sh --cloud; fi
```

- The clone is shallow and `make secrets` refuses that: run `git fetch --unshallow origin` once (3 s).
- A new Supabase CLI: `apps/api/tests/test_cloud_setup.py` fails until the script lists the new images, each with its digest on Docker Hub.
- The machine is temporary. Push after every step. Its database is its own and empty: no shared-stack rules, no slot to take.

## Landing from a cloud machine

Done with T337 (#188) and, up to the merge, T340 (#199). `<N>` is the pull request, `<sha>` the full head commit. `gh pr` is refused, so everything goes through `gh api`:

```bash
gh api repos/giladmeidan/ai_recepcionist/pulls -f title="T###: ..." -f head=task/T###-slug -f base=main -F body=@body.md --jq .number
```

```bash
gh api "repos/giladmeidan/ai_recepcionist/commits/<sha>/check-runs?per_page=50" --jq '.check_runs[]|[.name,.status,.conclusion]|@tsv'
```

```bash
python3 scripts/flow.py land <N>
```

- These three worked. Open it ready for review: a draft was not tried. A session can subscribe to the pull request's events, so it is woken when CI ends.
- **A thread of the Claude Project merged its own Green task** (T340, #199, 2026-12-30, on the owner's word that it merged by itself), 12 minutes after CI was green. T337 was
  Guarded (it changes a `conftest.py`), so it stopped at `the coordinator reads the diff`. The merge:

```bash
gh api -X PUT repos/giladmeidan/ai_recepcionist/pulls/<N>/merge -f merge_method=squash -f sha=<sha>
```

- The branch stays: the machine's GitHub proxy refuses to delete one (T337). A session on the Mac deletes it.

**A Guarded one was landed from the owner's computer**, as #188 was; a thread of the project that did not build it may do it too (not tried; who reads what:
[project-coordinator.md](../process/project-coordinator.md)). `flow.py land` reads the task file from a checkout of the branch, and a branch built in the
cloud has none there: the script says so and prints the command that makes one (T338). Then run it again from the main checkout, merge, and remove that worktree.

## The trial

**In short: go for building a task there, no-go for the whole gate there.** Run the tests of what you changed, push, and let CI be the gate, as
`docs/process/testing.md` already says. The processor is slow (starting the API's code takes 5 to 7 s), and that is behind most of the no-go.

| Item | Command | Result | Time |
|---|---|---|---|
| Setup script, first run | `sh scripts/cloud-setup.sh` | **go**: `CLOUD SETUP: ready` (on a machine cleaned by hand after an earlier attempt) | 35 s |
| Setup script, second run | the same | **go** | 1.2 s |
| Script as the environment's Setup script | the line above | **not tried**: a session cannot start another one to test it | |
| Dependencies | `make setup` | **go with a workaround** (in the Makefile): no Playwright download, `cdn.playwright.dev` is blocked | 12 s |
| Stack | `make up` | **go**: `STACK: up`, all migrations applied | 22 s |
| `make doctor`, `imports`, `secrets-guard` | each | **go** | 1 s each |
| `make lint` | | **go** | 46 s |
| `make typecheck` | | **go** | 71 s |
| `make test` | | **go** since T337: 0 failed, 7,076 Python tests and all web tests passed (before it 3 Python tests failed) | 10 min 56 s |
| `make secrets` | after `git fetch --unshallow origin` | **go with a workaround** | 6 s |
| `make integration` | | **go**, but slow: 3,672 passed, 8 skipped | 54 min |
| `make tenant-isolation` | | **go**: 2,014 passed | 6 min 16 s |
| `make contract-check`, `make llm-replay` | | **go** | 9 s, 10 s |
| `make build` | | **go**: Google Fonts is reachable | 38 s |
| `make verify` as one command | not run; its stages were, one by one | **not tried** since `make test` passes; the stages add up to over 70 minutes, so leave it to CI | |
| `make e2e` | | **no-go**: 107 passed, 2 failed, 5 skipped; with `--trace off` 106 and 2 (1 and 2 below) | 6 min 49 s |
| Some browser tests | `E2E_WORKERS=1 make e2e E2E_ARGS='--trace off publish.spec.ts'` | **go with a workaround**, except the documents test (2 below) | 1 to 2 min |
| Commit through the hooks | `git commit` | **go**: a lint error stopped the commit, the fixed one passed | 3 s |
| Push of a task branch | `git push` | **go** | 1 s |
| GitHub | `gh api repos/...` | **go** for reading runs, checks and pull requests; `gh pr` is refused (403, no GraphQL) | 1 s |
| CI of this branch | `gh api .../check-runs` | answers, with 0 checks: CI starts only when there is a pull request | |
| `python3 scripts/flow.py flow` | | **go** | 1.4 s |
| Hooks of `.claude/settings.json` | | **go**: the session start text and the `sleep` warning came by themselves. The refusal of `make down` was checked by calling the hook by hand; the Stop hook left no trace either way | |

What fails, and passes in CI:

1. `publish.spec.ts` and `suggestions.spec.ts`: the 30 s limit of a test. Both pass with one worker (23 s and 25 s), so there is little room. Since T376 the second is
   two tests of about 8 s each (the old one took 12.9 s on that machine).
2. `documents.spec.ts:101`: the file dialog does not always open. It is the machine's browser: on a bare page with one button, 23 of 160 presses of Enter
   opened nothing and 160 of 160 mouse clicks worked, with our Playwright and with the machine's own. No workaround; CI covers it.

Also seen: `public.ecr.aws` refused the one pull tried ("Data limit exceeded"), which is why the script uses Docker Hub. Every `uv` command prints a harmless
warning about `UV_NATIVE_TLS`. The Supabase CLI's usage reports to `eu.i.posthog.com` are blocked by the network.
