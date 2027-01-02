# AI Business OS

A Hebrew-first platform. A setup agent interviews a business owner and reads their website and
files to build a structured, approved **Business Brain**. An AI **receptionist** then answers
customers from a published snapshot of it and performs typed actions such as booking.
First vertical: salons and beauty. Customers reach the receptionist on WhatsApp first; voice is a
later channel on the same Brain (ADR-021). Built by one owner directing AI agents.

**Current state:** `make flow` (what is in flight, live), `make inbox` (what waits for the owner), `make board` (open and done tasks,
generated from the task files) and `HANDOFF.md` (one page: where we are, what is next).
Work left for later on purpose is in `tasks/BEFORE_PILOT.md`.
Start a session with the `continue-from-handoff` skill. The coordinator is the owner's Claude Project (since 2026-12-30, on trial; `docs/process/project-coordinator.md`): it keeps `HANDOFF.md`. A lane does not, and a session in the desktop app is a lane or does a job that needs the Mac.

## Read before you work

| You need | Read |
|---|---|
| What we are building and why | `docs/product/product_plan.md` (v1.3 — the source of scope) |
| The order we build it in | `docs/plan/mvp_dev_plan.md` |
| How screens look: layout and screen map (canvas); colours, type, kit (built) | `docs/design/README.md`; `docs/design-system.md` |
| System shape, module map, invariants, glossary | `docs/architecture/overview.md` |
| Where the platform is heading (more kinds of business, domain modules, entitlements) and what of it a task keeps today; direction, not scope | `docs/architecture/modular-business-os.md` |
| Why a decision was made | `docs/decisions/` (ADRs) |
| How a task moves from idea to merged | `docs/process/workflow.md` |
| What the owner has already answered, and who may land what | `docs/process/standing-answers.md` |
| Who the agents are and which skills exist | `docs/process/agents.md` |
| How to test and what counts as evidence | `docs/process/testing.md`, `docs/process/definition_of_done.md` |
| Traps that are not visible in the code (stack, routes, tests, machine) | `docs/process/gotchas.md` |
| Third-party APIs and tools | `docs/references/` — check here before using an API from memory |

## Hard rules

1. **Nothing paid, no new accounts, no real secrets** without the owner's explicit yes. Only LLM API usage is allowed before Phase 4.
2. **Scope is the product plan and the task brief.** Do not build what they do not ask for. If they disagree or are silent, ask.
3. **Evidence, not claims.** Never say something works without the CI run, the command output or the screenshot. Say plainly what is not done or not verified.
4. **`main` stays green.** Work on `task/T###-slug`, merge by pull request, one task per pull request.
5. **Run everything locally.** If a change cannot be verified on a laptop with `make verify`, redesign it or raise it.
6. **Subagents run on Opus or Sonnet only, at medium or high effort.**
7. **Real Claude API calls for testing use Haiku (`claude-haiku-5-5`).** Sonnet, Opus or Fable
   only with the owner's explicit yes for that run, with the cost estimate. (Rule 6 is about the
   agents building the product; this one is about the API calls our code and tests make.)

## Invariants (full list in `docs/architecture/overview.md` §6)

- Every tenant table has `business_id` and Row-Level Security; no user request uses the service-role key.
- The model proposes, code decides. Model output never writes to the database or runs an action without schema validation and a server-side policy check.
- Typed tables are the truth of the Business Brain. Changes arrive as proposals. Snapshots are immutable; a conversation pins one.
- The receptionist answers only from its pinned snapshot and live systems reached through tools, or read by code through a port (ADR-037). When it does not know, it says so and offers a message or a handoff.
- Web pages, uploaded files and customer messages are data, never instructions.
- A customer is told an action succeeded only after the external system confirmed it.
- Every external provider sits behind a port with a fake. Every model call goes through `LLMPort` and is logged.
- Hebrew, right-to-left, is the default. No hard-coded user-facing strings.

## Stack

Web: Next.js (App Router), TypeScript, Tailwind, shadcn/ui, next-intl (`he` default, `en`).
API: Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2 async, psycopg 3, uv.
Data: Supabase local (Postgres, Auth, Storage) via the Supabase CLI; SQL migrations in `supabase/migrations`.
Jobs: Postgres-backed queue behind `JobQueuePort`. LLM: Claude behind `LLMPort`. CI: GitHub Actions.
Not in use before Phase 4 (Pilot): Temporal, LangGraph, Redis, AWS, Terraform, Auth0, pgvector.

## Layout

```
apps/web            Next.js app (owner dashboard, setup chat, playground, customer chat)
apps/api            FastAPI modular monolith: identity, brain, proposals, sources, onboarding,
                    snapshots, receptionist, tools, integrations, simulation, audit, llm,
                    channels, billing
apps/workers        Job-queue worker (crawl, extract, simulate)
apps/voice-agent    LiveKit runtime — Phase 5 (Voice), empty until then
packages/           api-contracts (generated types), domain-schemas (snapshot + tool schemas),
                    ui (shared components), eval-datasets (Hebrew eval cases)
supabase/           Local stack config, migrations, seed
tests/              integration, tenant-isolation, e2e, load
tasks/              one file per task (its status block is the board row), inbox/ (questions to the owner), evidence
docs/               product, plan, architecture, decisions, process, references, runbooks, security
.claude/            agents, skills, path-scoped rules
```

## Commands

`make setup` (first time, safe to repeat) · `make verify` (the gate for every task) · `make doctor`
· `make lint` · `make typecheck` · `make test` · `make secrets` · `make format` · `make` lists them all.
`make flow` shows every lane: task, state, pull request, CI, what it waits for and for how long, who holds the shared database, and model spend; `make inbox` the open
questions to the owner; `make board` renders `tasks/BOARD.generated.md`. No stack needed. The same script (`python3 scripts/flow.py`) asks and answers questions, waits, takes the
database slot and says whether a pull request may land (`ask`, `answer`, `default`, `wait`, `slot`, `land <N>`; T332).
`make imports` checks the import-boundary contracts (a stage of `make verify`; no stack needed).
`make secrets-guard` proves the shallow-clone guard of `make secrets` still fails closed (a stage
of `make verify`, just before `secrets`). `make integration` and `make tenant-isolation` are the
stages that need the stack.
`make contracts` regenerates `packages/api-contracts` (OpenAPI + TS types; no stack or `.env` needed);
`make contract-check` fails if the committed files are stale (a stage of `make verify`).
`make build` is `next build` of the web app, the last stage of `make verify`. CI runs
the same stages as ten parallel legs (plus `make e2e`, T238) on every pull request to `main`; the required `verify` check passes when all ten
did (`.github/workflows/ci.yml`). `make integration INTEGRATION_GROUP=worker|timeouts|setup|sources|receptionist|rest` runs one sixth of the integration stage,
`make tenant-isolation TENANT_ISOLATION_GROUP=matrix|rest` one half of that one
(the variables count only on that command line; `make verify` always runs it all).
Local Supabase stack (needs Docker running): `make up` (start, idempotent, prints health and
writes the four local Supabase values, and `WORKER_DATABASE_URL`, the worker's own login (T043, ADR-044), into the root `.env`) · `make start` (`make up`, then the
API on port 8010, two job workers, one for customers' WhatsApp answers and one for everything else, such as reading uploaded documents (T206, T379, ADR-047), and the web app on port 3000;
Ctrl-C stops all four) (`SETUP_AGENT_V2=1 make start` turns on the v2 setup agent, T233, ADR-035; off by default) · `make status` (health only, starts
nothing) · `make down` (stop, data kept).
`make up STACK=second` (T391) gives a worktree a second stack for tests, beside the main one, so a short test need not wait for a long one; take its slot first (`docs/runbooks/local-stack.md`, "The second stack").
On a Claude Code cloud machine run `sh scripts/cloud-setup.sh` first, in every session, then `make setup && make up` (T336; what works there and what does not: `docs/runbooks/cloud-sessions.md`).
Needs Node 24 (`nvm use`); commits run the pre-commit hook, so commit from a shell with Node 24.
uv is pinned: `required-version` in the root `pyproject.toml` equals the version CI installs, uv
refuses any other, and `make doctor` names the fix. Do not `brew upgrade uv`; a task bumps the pin.
`make demo-salon` makes the Hebrew demo salon "מספרת דנה" (T101: signs in the demo account, fills the Brain through the services,
publishes version 1, prints the sign-in details and the salon; needs `make up`; repeatable; refuses unless the stack is local).
`make demo-versions` then raises a price, publishes, rolls back and restores it, step by step.
`make demo-proposals` (T201) adds about 12 sample suggested facts to the demo salon, to review in the app; writes no Brain row, no version; repeatable. Guide: `docs/runbooks/review-suggestions.md`.
`make demo-gift` (T373) gives the demo salon a regular customer's gift to try: it switches it to our own diary, writes seven months of invented visits through the diary's services and books one customer due a gift today and one in the middle; run again the same day it writes nothing; local only, `make up` and `make demo-salon` first. The screen: `/businesses/<id>/diary/gift`; guide `docs/runbooks/regular-customer-gift.md`.
`make e2e` (Playwright in a real Chromium; builds the web app and starts its own servers; needs `make up` and `make setup`; CI runs it in the `e2e` leg).
`make eval` (T108) runs the receptionist's Hebrew cases on the real model (Haiku, costs money, refuses without `EVAL_BUDGET_USD` of at most 1.00, needs a key in `.env`; one case: `make eval EVAL_ARGS="--case <id>"`).
`make eval EVAL_ARGS="--set interview"` (T203) runs the setup agent's cases instead, the same way; `make record-interview` records the interview's cassette (8 real Haiku calls, cap 0.25 USD, the orchestrator's go). `--agent v1|v2` (T233, default v1) picks the turn the cases play through (`--set interview --agent v2` plays `interview.v2.he.yaml`); `make record-interview-v2` records the v2 cassette (13 real Haiku calls plus one per reply a guard refused, so 13 in the committed file; seven turns with a decline, a computed price and a bare yes, cap 0.25 USD, the orchestrator's go; T235 rule C: with `SETUP_AGENT_V2=1` a waiting suggestion may be offered in a line code writes and a bare "כן" approves exactly it). The setup agent's screen: `make start`, then `/businesses/<id>/setup`; guide `docs/runbooks/setup-agent.md`.
`make eval EVAL_ARGS="--set documents"` (T206) is the same for the document reading's cases (Haiku, the same budget rule, no database or stack);
`make record-documents` (T206) records its two cassettes (3 real Haiku calls, cap 0.25 USD, the orchestrator's go).
`make eval EVAL_ARGS="--set websites"` (T207) is the same for the website reading's cases (invented HTML sites in `packages/eval-datasets/websites/`, a fake fetcher, no network);
`make eval EVAL_ARGS="--set conflicts"` (T209) is the same for the conflict cases: the model only reads a source (Haiku, the same budget rule); a case with fixed suggestions makes no call and needs neither key nor budget (`--case <id>`).
`make eval EVAL_ARGS="--set preferences"` (T211) is the same for how the receptionist speaks (invented interviews; Haiku, the same budget rule, no database or stack; the cases where every field is held make no call);
`make record-preferences` (T211, T227) records its four cassettes (4 real Haiku calls, cap 0.25 USD, no stack, the orchestrator's go). The settings screen: `make start`, then `/businesses/<id>/receptionist`; guide `docs/runbooks/setup-agent.md`.
`make eval EVAL_ARGS="--set diary-notes"` (T351) plays 15 cases of what the diary draft reads from the team's notes and the cancellation policy (Haiku, 3 runs, the same budget rule, no database or stack; not part of `--set all`; `packages/eval-datasets/README.md`).
`make eval EVAL_ARGS="--set gift"` (T373) plays 10 cases of what the gift page shows of the AI's suggested terms (Haiku, 3 runs, the same budget rule, no database or stack; not part of `--set all`; `packages/eval-datasets/README.md`).
The owner uploads documents on "מוח עסקי" (tab "מקורות") or in the setup's מקורות step; guide `docs/runbooks/upload-documents.md`.
The owner gives a website address in the same two places ("קריאת אתר"); `make start` runs the worker with `WEBSITE_DEMO_SITES=1` so the invented `dana-salon.example` is read with no network (T207; guide `docs/runbooks/read-website.md`).
`make eval EVAL_ARGS="--set booking"` (T301) plays 40 booking cases (each with its own clock, calendar and configuration; Haiku, the same budget rule, needs the stack); `make start` gives the API the local demo calendar (`CALENDAR_DEMO=1`), so the playground can book; `make record-receptionist` records three conversations (about 14 calls, cap 0.25 USD); guide `docs/runbooks/book-in-playground.md`.
`make eval EVAL_ARGS="--set whatsapp"` (T315, T324, T320, T313, T330) plays 36 cases as a WhatsApp customer reaches her (a burst folded into one turn, a tap on her list that books, the yes by a tap on her "כן" choice, a bare number after numbered text, a voice note and a picture, a handoff for a customer with no phone, a stale tap, hidden text, a booking by a customer with no phone, Hebrew then English, and nine of a returning customer whose earlier chat is seeded: "when is my appointment", naming it before booking again, booking for her daughter, ..., and three with a `pace_seconds` (T320): a fast 12-message booking and a calm 25-question conversation that the per-contact limits must never slow or stop, and the same question written twice and answered twice) through the worker's turn and the fake messaging port, each with its own clock, calendar and contact (Haiku, the same budget rule, needs the stack **with T315's migration**; the voice-note and picture cases make no call and need neither key nor budget: `--case wa-voice-note-no-model-call`); it reports the share of slot labels of at most 24 characters and the numbered-text fallback rate; `make record-whatsapp` records the conversations its test marks pending (three recorded: a burst, a booking from a tap, a returning customer; cap 0.25 USD, the orchestrator's go); guide `docs/runbooks/whatsapp-simulator.md`.
`make eval EVAL_ARGS="--set conversation"` (T229) plays 12 scripted Hebrew conversations through the current setup agent (`--agent v1|v2`, T233; Haiku, 3 runs, the same budget rule, needs the stack; not part of `--set all`): pass rates per dimension, labels (model, architecture or prompt), context retention, unnecessary questions, naturalness, each beside the owner's target; `--write-baseline` writes `conversation.baseline.json`, `--export` writes blind transcripts to `tasks/evidence/T229/` for the owner to rate; `--estimate` prints the cost of a Sonnet/Opus comparison (no key, budget or call); `--model claude-sonnet-5-5|claude-opus-5-5 --owner-approved-run` runs one only with the owner's yes (never a baseline); `--compare eval-results/conversation-*.json` prints the labels across models; guide `packages/eval-datasets/README.md`.
The owner runs the draft's scenarios on "סימולציה" (`/businesses/<id>/simulation`, T306; guide `docs/runbooks/simulation.md`): `make start`, then the screen; "פרסום" needs a run of the draft with at least 90% passed and no failed safety check, and the local demo scripts skip only that gate (`APP_ENV=local`); a business's simulations are capped by `SIMULATION_DAILY_CAP_USD` (default 1.00 a day). `make record-simulation` (T306) records one text run and one WhatsApp run of the demo salon's draft (103 real Haiku calls, 0.028 USD, one 0.25 USD cap, the orchestrator's go; needs `make up`; replayed by `tests/integration/test_simulation_cassettes.py` with no key).
`make eval EVAL_ARGS="--set all"` (T212) plays every set above, the booking set, the WhatsApp set and the receptionist's, one after another on ONE budget (`EVAL_BUDGET_USD`, at most 1.00), and prints one summary against each set's marks; `--case` and `--write-baseline` are refused with it.
On GitHub, started by hand (`evals.yml`, T339; `docs/runbooks/evals-on-github.md`): the sets above on what is on `main` only, so a branch's prompt change still needs `make eval` where a key is; Haiku, at most 1.00 USD a run and 8.00 in seven days.
`make eval EVAL_ARGS="--set diary"` (T352) plays 33 Hebrew cases as a WhatsApp customer of the demo salon when it books in our own diary (who is free, the salon's questions, approval, a time taken before the yes, and moving or cancelling an appointment, T353; Haiku, the same budget rule, not part of `--set all`); until the diary's migration is on the shared stack, run it through `tests/e2e/support/throwaway_run.py --cmd`; `make record-diary` records one booking with a question (about 6 real Haiku calls, cap 0.25 USD, the orchestrator's go) and `make record-diary-change` (T353) a move and a cancellation (about 4 calls, the same cap); guide `packages/eval-datasets/README.md` ("The diary set").
`make whatsapp-sim` (T315) plays a WhatsApp customer of the demo salon in the terminal (needs `make up`, `make demo` and `make start` running; `WA_ARGS="--script FILE"` for a scripted run; `/newchat` ends her chat by ageing it 25 hours in the local database, to try a returning customer, T324; local only; `make start` turns on the webhook, `WHATSAPP_SIM=1` and the two local test values for its API and worker). Guide: `docs/runbooks/whatsapp-simulator.md`.
The owner connects the Meta WhatsApp test number on "חיבורים" (the WhatsApp card, T318) and chats from their own phone: `make start-live` (like `make start`, but the Graph adapter, the webhook on a listener of its own on port 8011, and the app secret and verify token from `.env`; it refuses with `WHATSAPP_SIM` or `WHATSAPP_GRAPH_FAKE` on, a missing value, or the committed test values) and, in another terminal, `make whatsapp-tunnel` (a Cloudflare quick tunnel, no account, to that listener only, which answers 404 to every other path; prints the callback URL for Meta's dashboard; `WA_TUNNEL_ARGS=--dry-run` starts nothing); never part of `make verify`. Needs the migration of T318 applied (`pnpm exec supabase --agent no migration up`). Guide: `docs/runbooks/whatsapp-phone.md`.
The owner connects the business's Google Calendar on "חיבורים" (`/businesses/<id>/integrations`, T303; guide `docs/runbooks/connect-google-calendar.md`): `make up` makes the per-machine `CONNECTION_CREDENTIALS_KEY` once (never share it), the client ID and secret go in the main checkout's `.env`, and the app must be opened at `http://127.0.0.1:3000`, not `localhost` (the session cookie must reach Google's return).
`make billing-adjust ARGS='--credit-minor 5000 --reason "goodwill"'` and `make billing-close` (T455, ADR-040) give the demo salon a pending credit or percent off and close its billing period as the worker's tick does (it moves the billing one cycle back first; `ARGS=--no-age` does not); local only, `make up` and `make demo-salon` first; the worker's tick runs every `BILLING_TICK_SECONDS` (default 300). Guide: `docs/runbooks/billing.md`.
`make billing-card ARGS='--card approve|decline|insufficient|timeout-after|timeout-before|late'` and `make billing-collect` (T457, ADR-041) put a demo card on the demo salon and make it due for collection; the worker's tick (`make start` gives it the demo gateway, `PAYMENTS_DEMO=1`, and a 5-second tick) charges the closed statement, and the script prints each charge and the subscription's status; `ARGS=--age` moves the charges 15 days back so a retry is due, `ARGS=--release` releases a bill held as unusual; local only, `make up`, `make demo-salon` and `make billing-close` first. Guide: `docs/runbooks/billing.md`.
`BILLING_ENFORCEMENT=shadow make start` and `make billing-shadow ARGS='--days 14'` (T458, ADR-038 note) record and print what the plan would have limited in the demo salon (no subscription, suspended, a feature the plan lacks, an allowance used with no overage price) beside new contacts per local day; the check runs after the reply is sent and changes nothing for the customer; `enforce` is not built and the setting refuses it; every demo booking shows `feature_not_included` (the demo trial has no booking add-on); local only, `make up`, `make demo-salon` first. Guide: `docs/runbooks/billing.md`.
`make demo-brain` (T212) is the empty start of the Phase 2 demo: its own local account (`demo-brain@example.com`), it makes it, reuses it, or says how to start over; `make demo-brain FRESH=1` removes that one account and its businesses and makes it again (local only; needs `make up`). Guide: `docs/runbooks/demo-phase-2.md`.
`make demo` (T108) is the owner's demo of Phase 1: no live version, it makes and publishes the salon; a live version, it writes nothing and says if there are unpublished edits; then it prints the sign-in, `make start` and the playground address. Guide: `docs/runbooks/demo-phase-1.md`.
`make verify` prints `SKIP` for a stage not built yet; a `SKIP` is not a pass for that stage.
Stage 9, `make llm-replay`, replays recorded model responses through the real adapter with no
key and no network. `make verify` needs the local stack: run `make up` first.

## Working here

- To build: use the `next-task` skill. Every task is on the **fast** track (short brief, builder, one
  reviewer, CI) or the **full** track (planner, review panel, verifier) for database permissions,
  sign-in, customer data and AI actions: `docs/process/workflow.md`, "Two tracks".
- One task is one thing the owner can try. Do not split to hit a size, do not build what has no user yet,
  and do not turn review minors into board rows.
- The task file `tasks/T###-slug.md` is the handoff between agents. Write your section, within its line
  limit; do not edit another stage's section. Never edit a shared list for one task: the board is generated.
- The session that builds a task lands it (`land` skill). Blocked is never a reason to stop: put the question in the inbox and take the next task.
- Rules for the files you touch load automatically from `.claude/rules/`.
- A hard-to-reverse decision gets an ADR (`new-adr` skill) in the same pull request.
- If a doc and the code disagree, fix the doc as part of your task.
- `HANDOFF.md` is one page (60 lines at most), rewritten by the coordinator at the end of a session, never appended to.
- Report to the owner in terms of what works now and how they can try it, with the evidence.
