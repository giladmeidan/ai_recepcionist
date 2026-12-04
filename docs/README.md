# Documentation map

| Folder | What is in it | Changes when |
|---|---|---|
| [product/](product/) | `product_plan.md` — v1.1, the source of scope. `plan_review_v1.0.md` — the 14 accepted fixes. `archive/` — v1.0, for history only | The owner approves a scope change |
| [plan/](plan/) | `mvp_dev_plan.md` — phases, tasks, exit criteria, what the owner must provide. `phase-2-plan.md` — the owner's decisions for Phase 2 and the notes each of its briefs takes in | A phase starts or ends |
| [design/](design/) | `README.md` — the owner's screen design: style tokens, layout, screen map. `screens/` — each screen's source from the Claude Design canvas | The owner changes the canvas (re-sync) |
| [architecture/](architecture/) | `overview.md` — diagram, module map, ports, data flows, invariants, glossary. `schema-retro-phase-1.md` — what the Phase 1 data model lacked, and what the owner decided | The system's shape changes |
| [decisions/](decisions/) | ADR-001 to ADR-015, index and template | A hard-to-reverse decision is made |
| [process/](process/) | `workflow.md`, `agents.md`, `testing.md`, `definition_of_done.md`, `gotchas.md` (traps that are not visible in the code) | A phase retro finds a better way |
| [references/](references/) | Verified notes and links for each third-party tool, with a "Not verified" list per file | A task confirms or corrects a fact |
| [runbooks/](runbooks/) | Demo scripts per phase; operational runbooks from Phase 5 | A phase demo is prepared |
| [security/](security/) | Threat notes and security review results | A security review runs |

Reading order for a new agent: `/CLAUDE.md` → `architecture/overview.md` → the task file →
whatever the task file links.

If two documents disagree: the product plan wins on scope, ADRs win on how, and the task brief
wins on what this task does. Then fix the document that was wrong.
