# AI Business OS

A Hebrew-first platform that takes a business owner from zero setup to a tested AI receptionist.
A setup agent builds a structured, approved **Business Brain**; the receptionist answers customers
from it and books appointments. First vertical: salons and beauty.

**Status:** see [HANDOFF.md](HANDOFF.md).

## Start here

| If you want to… | Open |
|---|---|
| Know what is being built | [Product plan v1.1](docs/product/product_plan.md) |
| See the route to the MVP | [MVP dev plan](docs/plan/mvp_dev_plan.md) |
| See what is in progress | `make flow`, `make inbox`, `make board` ([task board](tasks/BOARD.md)) |
| Understand the system | [Architecture overview](docs/architecture/overview.md) · [Decisions](docs/decisions/README.md) |
| Understand how agents work here | [Workflow](docs/process/workflow.md) · [Agents and skills](docs/process/agents.md) · [Testing](docs/process/testing.md) |
| Look up a third-party API | [References](docs/references/README.md) |
| See every document | [docs/README.md](docs/README.md) |

Agents: read [CLAUDE.md](CLAUDE.md) first.

## Milestones

| | Milestone | Cost |
|---|---|---|
| M0 | Foundation: local stack, auth, business workspace, tenant isolation | Free |
| M1 | Brain demo: interview + ingestion → approved Business Brain | LLM usage |
| M2 | Receptionist that books, for customers on WhatsApp — **the MVP** | LLM usage |
| M3 | Pilot: cloud, monitoring, legal review, real salons on WhatsApp | Paid |
| M4 | Voice: Hebrew phone calls, as a second channel on the same Brain | Paid |

## Layout

```
apps/        web (Next.js) · api (FastAPI) · workers (job queue) · voice-agent (Phase 5)
packages/    api-contracts · domain-schemas · ui · eval-datasets
supabase/    local stack config (config.jsonc), migrations, seed
tests/       integration · tenant-isolation · e2e · load
tasks/       one file per task, inbox/, BOARD.md
docs/        product · plan · architecture · decisions · process · references · runbooks · security
.claude/     agents · skills · rules
```

## Running it

Needs `uv` at exactly the version pinned by `required-version` in `pyproject.toml` (the one CI
installs; `make doctor` prints the installer command; Homebrew installs the latest uv, which
fails the pin), Node 24 (see `.nvmrc`; `nvm use`), `pnpm` 12 and `gitleaks`. `make doctor`
checks them.
`make up` also needs Docker Desktop running.

| Command | State |
|---|---|
| `make setup` | Works. Installs Python and JS dependencies (including the pinned Supabase CLI), Playwright's Chromium (about 280 MB the first time) and the git pre-commit hook. Safe to repeat. |
| `make up` | Works. Starts the local Supabase stack (Postgres, Auth, Storage, a mail catcher; no Studio, no Data API), makes this machine's own secrets in `~/.config/aibos` on the first run, fills the four Supabase lines of `.env`, and prints one health line per service ending in `STACK: up`. Safe to repeat. The first run downloads a few GB of Docker images. |
| `make start` | Works. Runs `make up`, then the API (`http://127.0.0.1:8010`) and the web app in dev mode (`http://127.0.0.1:3000`) in this terminal. Ctrl-C stops both servers; the stack keeps running. It refuses to start when either port is taken, and picks Node 24 through nvm if needed. Web changes reload by themselves; restart it after API changes. |
| `make status` | Works. The health report of `make up`, without starting anything. |
| `make down` | Works. Stops the stack. Your local data is kept; `make up` brings it back. |
| `make verify` | Works. Doctor, lint, type checks, the import-boundary check, unit tests, the secret-scan guard check and the secret scan, the integration tests, the tenant-isolation suite, the contract check and the production build of the web app. The LLM replay stage (`make llm-replay`) replays recorded model responses through the real adapter, with no key and no network. It needs the stack: run `make up` first, or it fails at integration. |
| `make contracts` · `make contract-check` | Work. `make contracts` regenerates `packages/api-contracts` (the OpenAPI document and the TypeScript types) from the API; it needs no stack or `.env`. `make contract-check` fails when the committed files are stale and is a stage of `make verify`. |
| `make lint` · `make typecheck` · `make imports` · `make test` · `make secrets-guard` · `make secrets` · `make integration` · `make tenant-isolation` · `make doctor` | Work. Each is one stage of `make verify`; `make integration` and `make tenant-isolation` need the stack (`make up`). `make doctor` fails unless uv is exactly the version pinned in `pyproject.toml`. |
| `make build` | Works. The production build of the web app (`next build`); the last stage of `make verify`. CI runs the same stages as ten parallel legs on every pull request to `main`; the required `verify` check passes when all ten did (`.github/workflows/ci.yml`). |
| `make format` | Works. Applies ruff and prettier fixes; not part of `make verify`. |
| `make e2e` | Works. Builds the web app, then runs the Playwright suite in a real Chromium against its own API and web servers on free ports and the local stack. Needs `make up` and `make setup`. Creates and deletes its own `e2e-` users. `make e2e E2E_ARGS='-g journey'` runs one test. CI runs it in the `e2e` leg. |
| `make eval` | Works (T108). The receptionist's Hebrew cases on the real model (Haiku only), three runs each, judged by code, on a throwaway copy of the demo salon. **Costs money**: it refuses without `EVAL_BUDGET_USD` (at most 1.00) and needs `ANTHROPIC_API_KEY` in `.env` and `make up`. `make eval EVAL_ARGS="--case known-fixed-price"` runs one case. Results go to `eval-results/`. |
| `make demo` | Works (T108). Makes the Hebrew demo salon and publishes it when there is no live version; with a live version it writes nothing and says if the Brain has unpublished edits. Prints the sign-in, whether `ANTHROPIC_API_KEY` is set (never its value), `make start` and the playground address. Needs `make setup` and `make up`. The guide for the owner's ten conversations: `docs/runbooks/demo-phase-1.md`. |

Local stack URLs once `make up` has run: API gateway `http://127.0.0.1:54321`, Postgres
`127.0.0.1:54322`, mail catcher `http://127.0.0.1:54324`. Studio and the Data API are off (how to turn Studio on:
[`docs/runbooks/local-stack.md`](docs/runbooks/local-stack.md)). These are
the addresses to use, but the ports themselves are open to your whole network by default; see
[Local network exposure](#local-network-exposure).
Use `make up` and `make down` (or `pnpm exec supabase`, the version pinned in this repo), not a
globally installed `supabase`.

Run `make` to list every target. Configuration lives in one git-ignored `.env` at the repo root;
`make up` creates it from `.env.example` when it is missing.

### Web app (T004, T028)

`apps/web` is a Next.js app: Hebrew (right-to-left) at `/`, English at `/en`, a header with a
language switch, and not-found, error and loading states. Since T028 it also has sign-in
(`/sign-in`, `/en/sign-in`), sign-out and an account page that shows who the API says you are.
Start it from the repo root with Node 24:

```sh
pnpm --filter @aibos/web dev      # http://127.0.0.1:3000 and http://127.0.0.1:3000/en
```

To try sign-in, run the stack (`make up`), the API on the port the web app expects, and the web app
(there is no sign-up page until T031; the account is made with one request to local Auth, see
[apps/web/README.md](apps/web/README.md)):

```sh
uv run --locked --all-packages uvicorn --factory aibos_api.app:create_app --host 127.0.0.1 --port 8010 --timeout-graceful-shutdown 2
pnpm --filter @aibos/web dev      # then open http://127.0.0.1:3000/sign-in
```

The web app finds the API at `API_BASE_URL` (default `http://127.0.0.1:8010`).

It listens on `127.0.0.1` only. `pnpm --filter @aibos/web build` makes the production build;
`make verify` lints, type-checks and unit-tests the web app, and its last stage builds it (`make build`). Next.js telemetry is off by owner decision: every `next` script sets `NEXT_TELEMETRY_DISABLED=1`. More in
[apps/web/README.md](apps/web/README.md).

### API

The API is a FastAPI app built by a factory. It reads the root `.env` (and real environment
variables, which win) from any working directory. Run it from the repo root:

```sh
uv run --locked --all-packages uvicorn --factory aibos_api.app:create_app --host 127.0.0.1 --port 8010 --timeout-graceful-shutdown 2
curl -si http://127.0.0.1:8010/health    # 200 {"status":"ok","database":"ok"} and an x-request-id header
```

The API needs `DATABASE_URL`, which `make up` writes to `.env`; without it the app refuses to
start and says to run `make up`. `/health` answers `503` (`database_unavailable`) when Postgres
cannot be reached. `make verify` now runs the integration tests against the local stack, so run
`make up` first.

Port 8010, not 8000, because 8000 is often taken. Errors, request IDs, logs, the database session and
the module layout are described in [`apps/api/README.md`](apps/api/README.md).

### Local network exposure

The Supabase CLI (3.4.0) publishes every local port (54321 to 54324) with no host address, so
Docker's default decides who can reach them. With Docker Desktop's default ("Open"), that is **every
network interface**: anyone on the same Wi-Fi or office network can reach Postgres, Auth, Storage and
the mail catcher. The CLI has no setting to change this, and the `"ip": "127.0.0.1"` Docker Engine
setting does **not** help (it only applies to Docker's default bridge network, and the stack runs on
its own network). `make up` and `make status` print a `WARN exposed` line while any port is published
on an address other than `127.0.0.1` or `[::1]` (the exit code does not change).

What T020 changed and what it did not:

- **Closed:** the HTTP paths. The JWT secret, the publishable and secret keys, the signing key and
  the `aibos_api` password are per machine (made by `make up`, kept in `~/.config/aibos`), not the CLI's
  public defaults, so nobody can forge a token or a `service_role` key. Studio, the Data API and the S3
  endpoint of Storage are off.
- **Not closed: local-process access, and any LAN host when Docker binds all interfaces.** `postgres`
  is **not** per machine: CLI 3.4.0 cannot change it. `postgres`, `supabase_admin` (a superuser) and
  the service roles (`supabase_auth_admin`, `supabase_storage_admin`, `authenticator`) all accept the
  password `postgres` on the Postgres port, from the host. A process on this computer can therefore become
  superuser and read the per-machine JWT secret (for example from the database container's environment)
  and the other secrets. T020 does not stop that. Keep Docker's port binding on localhost (below) and
  treat anything that runs as you on this computer as trusted.

The fix, verified on Docker Desktop 4.91.0 on 2026-11-28 ([Docker docs, networking](https://docs.docker.com/desktop/features/networking/)):

1. Docker Desktop, Settings, Resources, Network, **Port binding behavior**: choose
   **Localhost by default** (or **Localhost only**). Apply and restart.
2. Run `make down && make up`, so the containers are recreated with the new binding.
3. Check: `docker ps --format '{{.Ports}}'` shows `127.0.0.1:54321->...` and `[::1]:...`, and the
   `WARN exposed` line is gone from `make status`. From another computer on the network the four
   ports are refused.

On this machine (owner's laptop) the setting was applied and checked: all four ports answer on
`127.0.0.1` and are refused on the LAN address. If the setting is not available in your Docker
Desktop version, turn on the macOS firewall and explicitly block incoming connections for
`com.docker.backend` (signed apps are allowed by default), and use the stack only on networks you trust.
