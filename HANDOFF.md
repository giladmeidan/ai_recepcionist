# Project handoff

One page, 60 lines at most, rewritten at the end of each session (`docs/process/workflow.md`, "Session handoff").
What the project is and how to run it: `CLAUDE.md`. In flight, live: `make flow`. Waiting for the owner: `make inbox`. Open and done
tasks: `make board`. Traps: `docs/process/gotchas.md`. Last updated: 2026-12-31 (our own booking diary: the owner's screens are in).

## Where we are

**Phases 0, 1 and 2 are closed** (2026-12-02, -04, -10; `tasks/T212-judge-and-demo.md`): sign-up, businesses, job queue, tenant isolation, `LLMPort`;
the Brain ("מוח עסקי") as typed tables, filled from suggestions, documents and websites, published as immutable versions; "שיחת ניסיון", where the
receptionist answers in Hebrew from its pinned version; "הגדרות מזכירה" (T211, T226, T227).
**Phase 3 (receptionist that books) is closed** (2026-12-30, by the owner, **without the live demo on the current version**; criteria and retro in `tasks/T313-judge-and-demo.md`).
- **T313 (#177):** rehearsed from sign-up to a handoff (`docs/runbooks/demo-phase-3.md`). The WhatsApp booking mark (98%) is not met, accepted by the owner.
- Built: booking in the playground (T301), a simulated WhatsApp customer (T315, `make whatsapp-sim`), "פרסום" with gates (T307), Google Calendar on
  "חיבורים" (T303; open the app at 127.0.0.1), "סימולציה" (T306), a returning customer (T324), limits and the AI budget (T320, T323), "שיחות" (T309, T325).
- **T318 (#166):** the real WhatsApp number (`make start-live` + `make whatsapp-tunnel`, `docs/runbooks/whatsapp-phone.md`); CI proves it on a fake Graph, Meta only the owner's phone.
- **Setup Agent v2** V1–V4 and T236 merged, off by default (`SETUP_AGENT_V2=1 make start`; ADR-035); naturalness judged 2.0 of 5 (target 4.3).
**Our own booking diary** (a paid add-on; Google Calendar stays the default; `docs/plan/booking-service-plan.md`, ADR-046): T347 (tables and API) and
the screens T348 "צוות", T349 "יומן", T350 "הגדרת התורים" are merged. The switch to it is on "חיבורים", on a local setup only. No message goes to a
customer after a change, and the receptionist does not use the diary or its settings yet (T352, T353).
**Billing track: T451–T458 merged 2026-12-16** (plan `docs/plan/billing-foundation-plan.md`, guide `docs/runbooks/billing.md`);
foundations only: no real gateway, no real money, nothing is ever blocked (`BILLING_ENFORCEMENT=shadow` only).

## What a new session would get wrong

- **The process changed on 2026-12-28** (T332, T333): a session lands its own work (`land` skill), nobody edits the board or this page for a task,
  questions go to the inbox, "the window" is now the slot (`docs/process/workflow.md`, "Coordinator and lanes"). Hooks refuse a force push and
  `make down` (T334) and only warn of the rest.
- **T043 (#179, ADR-044) moved the database logins:** the worker logs in as `aibos_worker` (`WORKER_DATABASE_URL`); `aibos_api` can no longer
  become the job or queue role. The local database has it, so in every checkout bring `main` in and run `make up` once before using the stack.
- **Phase B, the cloud (T336–T339):** a cloud machine builds a task, CI is the gate (`docs/runbooks/cloud-sessions.md`). Name its branch `task/T###-slug`:
  `flow.py land` reads no other (#187 became #192). Evals on GitHub (`docs/runbooks/evals-on-github.md`) test `main` only.
- **The coordinator is the owner's Claude Project since 2026-12-30**, its five trial tasks are done (`docs/process/project-coordinator.md`). A session in the app is a lane or does a Mac job.
- **The receptionist is `receptionist-v11`** (T343, #201): told to book only what the salon can keep; that lowers the rate of mistakes, it is no guarantee.
- **T347's migration:** nobody has confirmed it ran on the Mac's database; until it has, the diary screens fail there (`make up` alone does not apply it).
- The demo salon's draft holds T303's verifier edits (a test service, a removed FAQ, Friday to 14:00): undo them before `make demo-versions`.
- Leave the owner's untracked files alone (`docs/audit/`, `docs/product/*.md` that git does not know, `overview/`, two evidence folders).

## Next

1. T344 (#206, draft): a simpler receptionist behind a switch, being built on the owner's Mac. Then T352 (she books in our diary): approved by the
   owner 2026-12-30, waits for T344; its paid runs, migration and merge need the Mac. T351 and T353 to T356 are **not approved**.
2. `plan-phase` 4 (Pilot). Every row there is paid or needs an owner account: plan first, build nothing without the owner's yes.
   Before the first real salon: the phone run and T331's cleanup against the real Google (`tasks/BEFORE_PILOT.md`, T313), T322 (WhatsApp cost),
   then T232 (a salon's own number, 360dialog: the owner's yes).
3. Setup Agent v2: V5/V6 as the owner decides (design `docs/plan/setup-agent-v2-design.md` §16).
4. Billing, only on the owner's word: `enforce` (its own row and yes), a real gateway (paid account: the owner's yes).

## Waiting on the owner

`make inbox` is the list. First on it: who pays 360dialog (T232-1). From the diary: the treatment lengths in the templates (T350-1) and the
Hebrew (T348-1, T349-1, T350-2); they stop nothing. Not in the inbox: the diary's price (₪49 a month is only a suggestion), and whether the project
stays the coordinator (`docs/plan/coordinator-trial.md`). The WhatsApp token expires about 2027-02-09 (a no-expiry system-user token is planned, runbook).

## Known issues (not blocking)

- CI on GitHub's machines: `make up` port clash (again on #207); "Install Playwright's Linux libraries" hung 14 minutes on #209 and has no time
  limit of its own in `ci.yml` (Guarded; no task yet). A re-run passed both times.
- The eval-tool tests fail in a worktree whose `.env` has no `APP_ENV=local` (one also wants a model key); CI passes them.
- T223: "בטלефון" (Cyrillic in Hebrew) seen once; a not-known turn showed a sources panel; `make demo-brain FRESH=1` empties the demo account.
