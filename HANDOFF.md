# Project handoff

One page, 60 lines at most, rewritten at the end of each session (`docs/process/workflow.md`, "Session handoff").
What the project is and how to run it: `CLAUDE.md`. In flight, live: `make flow`. Waiting for the owner: `make inbox`. Open and done
tasks: `make board`. Traps: `docs/process/gotchas.md`. Last updated: 2026-12-30 (Phase 3 closed; planning Phase 4 is next).

## Where we are

**Phase 0 and Phase 1 are closed** (2026-12-02, 2026-12-04): sign-up, businesses, job queue, audit, tenant isolation, `LLMPort`; the Brain
as typed tables published as immutable versions; "שיחת ניסיון", where the receptionist answers in Hebrew from its pinned version.
**Phase 2 (the Brain) is closed** (2026-12-10; retro and security pass in `tasks/T212-judge-and-demo.md`): "מוח עסקי" with
suggestions, sources and conflicts, documents and websites read by the worker, `make eval EVAL_ARGS="--set all"` within one cap.
**"הגדרות מזכירה"** (`/businesses/<id>/receptionist`): settings (T211), a profile built by code (T226), describe her in words (T227).

**Phase 3 (receptionist that books) is closed** (2026-12-30, by the owner, **without the live demo on the current version**; criteria and retro in `tasks/T313-judge-and-demo.md`).
- **T313 (#177):** rehearsed from sign-up to a handoff (`docs/runbooks/demo-phase-3.md`); `receptionist-v9`, a guard on "booked" words, the greeting
  opens each WhatsApp chat. The WhatsApp booking mark (98%) is not met, accepted by the owner; figures in the task's Outcome.
- Booking in the playground (T301, ADR-030), a simulated WhatsApp customer (T315, `make whatsapp-sim`, ADR-031/032),
  "פרסום" with gates (T307), Google Calendar on "חיבורים" (T303, ADR-033/034; open the app at 127.0.0.1), "סימולציה" (T306,
  ADR-036), a returning customer (T324, ADR-037, `/newchat`), per-contact limits (T320), the platform AI budget (T323, ADR-039),
  "שיחות" with pause and take-over (T309, ADR-042) and as a three-panel workspace (T325, #167).
- **T318 (#166):** the WhatsApp card on "חיבורים" (number ID and token, proved with Meta before anything is written, the token
  sealed), a Graph adapter behind `MessagingPort`, a `whatsapp` publish gate, `make start-live` + `make whatsapp-tunnel` (only the webhook
  is reachable), runbook `docs/runbooks/whatsapp-phone.md`. CI proves it on a fake Graph; Meta only by the owner's phone.
- **Setup Agent v2** rows V1–V4 and T236 (#192: one end of a day, "שישי כמו חמישי") merged, off by default
  (`SETUP_AGENT_V2=1 make start`; ADR-035). Context retention 45/45; the naturalness judge says 2.0 of 5 (target 4.3).
**Billing track: T451–T458 merged 2026-12-16** (plan `docs/plan/billing-foundation-plan.md`, guide `docs/runbooks/billing.md`);
foundations only: no real gateway, no real money, nothing is ever blocked (`BILLING_ENFORCEMENT=shadow` only).

## What a new session would get wrong

- **The process changed on 2026-12-28** (T332, T333; `docs/plan/dev-process-v3-plan.md`, phase A): a session lands its own work (`land` skill), nobody edits
  the board or this page for a task, questions go to the inbox, "the window" is now the slot (`docs/process/workflow.md`, "Coordinator and lanes").
  Hooks refuse a force push and `make down` (T334) and only warn of the rest; hits: `python3 scripts/hooks/report.py`.
- **T043 (#179, ADR-044) moved the database logins:** the worker logs in as `aibos_worker` (`WORKER_DATABASE_URL`); `aibos_api` can no longer
  become the job or queue role. The local database has it, so in every checkout bring `main` in and run `make up` once before using the stack.
- **Phase B, the cloud (T336–T339):** a cloud machine builds a task, CI is the gate (`docs/runbooks/cloud-sessions.md`). Name its branch `task/T###-slug`:
  `flow.py land` reads no other (#187 became #192). Evals on GitHub (`docs/runbooks/evals-on-github.md`) test `main` only.
- **The coordinator is the owner's Claude Project since 2026-12-30**, on trial for five tasks (`docs/runbooks/project-coordinator.md`). A session in the app is a lane or does a Mac job.
- **T330 (#180):** `receptionist-v10` books only on a full read-back and a plain yes (`whatsapp.baseline.json` is still v8's).
- The demo salon's draft holds T303's verifier edits (a test service, a removed FAQ, Friday to 14:00): undo them before `make demo-versions`.
- Leave the owner's untracked files alone (`docs/audit/`, `docs/product/*.md` that git does not know, `overview/`, two evidence folders).

## Next

1. `plan-phase` 4 (Pilot). Every row there is paid or needs an owner account: plan first, build nothing without the owner's yes.
   Before the first real salon: the phone run and, apart from it, T331's cleanup against the real Google (`tasks/BEFORE_PILOT.md`, T313).
2. Setup Agent v2: V5/V6 as the owner decides (design `docs/plan/setup-agent-v2-design.md` §16).
3. Before the first real salon: T322 (WhatsApp cost), then T232 (a salon's own number, 360dialog: the owner's yes).
4. Billing, only on the owner's word: `enforce` (its own row and yes), a real gateway (paid account: the owner's yes).

## Waiting on the owner

`make inbox` is the list. First on it: who pays 360dialog (T232-1). The WhatsApp token expires about 2027-02-09 (a no-expiry system-user token is planned, runbook).

## Known issues (not blocking)

- Flaky: `test_extraction.py::test_a_rolled_back_attempt_keeps_the_cost_of_the_calls_it_made`; `make up` port clash on a runner.
- The eval-tool tests fail in a worktree whose `.env` has no `APP_ENV=local` (one also wants a model key); CI passes them.
- T223: "בטלефון" (Cyrillic in Hebrew) seen once; a not-known turn showed a sources panel; `make demo-brain FRESH=1` empties the demo account.
