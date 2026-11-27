# AI Business OS

A Hebrew-first platform that takes a business owner from zero setup to a tested AI receptionist.
A setup agent builds a structured, approved **Business Brain**; the receptionist answers customers
from it and books appointments. First vertical: salons and beauty.

**Status:** planning complete, no application code yet. See [HANDOFF.md](HANDOFF.md).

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

Nothing to run yet. Task T001 adds `make up`, `make verify`, `make e2e`, `make eval` and `make demo`.
