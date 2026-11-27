# AI Business OS

A Hebrew-first platform that takes a business owner from zero setup to a tested AI receptionist.
A setup agent builds a structured, approved **Business Brain**; the receptionist answers customers
from it and books appointments. First vertical: salons and beauty.

**Status:** planning complete; repo tooling is in place, application code starts with T002 to T004. See [HANDOFF.md](HANDOFF.md).

## Start here

| If you want to… | Open |
|---|---|
| Know what is being built | [Product plan v1.1](docs/product/product_plan.md) |
| See the route to the MVP | [MVP dev plan](docs/plan/mvp_dev_plan.md) |
| See what is in progress | [Task board](tasks/BOARD.md) |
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
| M2 | Text receptionist that books — **the MVP** | LLM usage |
| M3 | Voice: Hebrew phone calls | Paid |
| M4 | Pilot: cloud, monitoring, legal review, real salons | Paid |

## Layout

```
apps/        web (Next.js) · api (FastAPI) · workers (job queue) · voice-agent (Phase 4)
packages/    api-contracts · domain-schemas · ui · eval-datasets
supabase/    local stack config, migrations, seed (created in T002)
tests/       integration · tenant-isolation · e2e · load
tasks/       BOARD.md, one file per task
docs/        product · plan · architecture · decisions · process · references · runbooks · security
.claude/     agents · skills · rules
```

## Running it

Needs `uv`, Node 24 (see `.nvmrc`; `nvm use`), `pnpm` 12 and `gitleaks`. `make doctor` checks them.

| Command | State |
|---|---|
| `make setup` | Works. Installs Python and JS dependencies and the git pre-commit hook. Safe to repeat. |
| `make verify` | Works. Doctor, lint, type checks, unit tests and secret scan. Integration, tenant isolation, contract and LLM replay stages print `SKIP` until T003, T009, T012 and T104 deliver them. |
| `make lint` · `make typecheck` · `make test` · `make secrets` · `make doctor` | Work. Each is one stage of `make verify`. |
| `make format` | Works. Applies ruff and prettier fixes; not part of `make verify`. |
| `make up` · `make down` | Stubs. Exit 0 and say the local stack arrives in T002. |
| `make e2e` · `make eval` · `make demo` | Not implemented. They print which task delivers them and exit 2. |

Run `make` to list every target. Configuration lives in one git-ignored `.env` at the repo root;
copy `.env.example` to create it.
