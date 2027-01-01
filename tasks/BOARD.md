# Task board

What is open, and what is done. This page changes rarely: the tables are filled from the status block on top of each
`tasks/T###-*.md` into `tasks/BOARD.generated.md` (`make board`, not in git). `make flow` shows the lanes.
Route and exit criteria: [dev plan](../docs/plan/mvp_dev_plan.md) · Rules: [workflow](../docs/process/workflow.md) ·
Work we chose to leave for later: [BEFORE_PILOT](BEFORE_PILOT.md)

States: `todo` → `planned` → `building` → `review` → `verifying` → `done` · `blocked` (say why) · `dropped` (say why)
Track: `fast` or `full` (workflow, "Two tracks") · Tags: `schema` `security` `ai` `ui` `owner` `paid` `spike`

**Current phase: 3 — Receptionist that books, on WhatsApp (MVP).** Planned on 2026-12-10 (owner: "approve all"). Phase 0 closed on 2026-12-02. Phase 1 (Walking skeleton) closed on 2026-12-04. Phase 2 (Setup agent and knowledge) closed on 2026-12-10: the owner said the demo went well (retro in `tasks/T212-judge-and-demo.md`).
**Order of work so far.** Setup Agent v2: T229 (#135), T230 (#134), T231 (#136, the design) merged 2026-12-12; the owner approved the design with its §16.3 defaults on 2026-12-12; T233 (#140, row V1) and T234 (#142, row V2), behind `SETUP_AGENT_V2`, T235 (#143, row V3) merged 2026-12-13, T237 (#144, row V4) merged 2026-12-14; next T236, or V5/V6 as the owner decides. Phase 3: T306 (#145) merged 2026-12-14; T324 (#153) merged 2026-12-15; T320 (#155, WhatsApp protection) and T323 (#158, spend caps, gate G1) merged 2026-12-16; T309 (#165, "שיחות", pause and take over), T325 (#167, "שיחות" as a workspace) and T318 (#166, the WhatsApp test number and the phone) merged 2026-12-17; next T313 (T318's phone run first); T321 (block a contact) merged 2026-12-17 (#169); T322 is briefed before the first real salon.

## Waiting on the owner

Each question is one file in `tasks/inbox/`; `make inbox` lists them, what stops work first.
What the owner has decided: [DECIDED](DECIDED.md).

## Phase 1 — Walking skeleton

Closed on 2026-12-04. Every task is done.

Regrouped on 2026-12-02 (owner): one task is one thing the owner can try. The eight core tasks that were left are four.

<!-- rows: phase-1 -->

Who holds the migration slot: `python3 scripts/flow.py slot show migration`.

Dropped: T110, the free-tier voice sanity check (2026-12-01, ADR-021: WhatsApp first, voice moves to Phase 5).

## Phase 2 — Setup agent and knowledge

Closed on 2026-12-10. Every task is done; `knowledge_facts` (BB-3) stays in Later (D8, the owner's call).

Planned on 2026-12-04 (owner): the dev plan's twelve sketched tasks are seven, each one thing the owner can try. The owner's
decisions for the phase, why the tasks were merged this way, and **the notes each brief must take in**:
[Phase 2 plan](../docs/plan/phase-2-plan.md), section 2.

<!-- rows: phase-2 -->

Order: T201 (done) → T203 (done) → T206 (done) → T207 (done) → T209 (done), T211 (done) → T212 (done). T211 may run beside T206 or T207, and T209 beside T211, when their briefs
list disjoint files. T201, T203 and T206 each write a migration, one at a time.

## Upgrades and additions

Work the owner adds outside the phases (owner, 2026-12-07). Rows here follow the same tracks and rules; they never take the
migration slot from a phase task without the owner's word.

<!-- rows: upgrades -->

Screens and daily use (owner, 2026-12-31): T360 to T371, in that order. T360 and T361 can run side by side now; they share only
`messages/{he,en}.json`. T362 follows T360; T363 waits for T228; T364, T365 and T370 change the setup, one after another, after T351; T366 waits
for T352, T351, T360 and T365; T368 waits for T352, and T369 for T363 and T368; T367 follows T362; T371 is last. T353 to T356 are the booking plan's.

Built for production (owner, 2027-01-01): T379 to T384, in that order, from a review of the whole app; no hosting vendor is chosen or assumed. T379 to T382 come
before the first real salon, and so does T384's rule on how long data is kept; T383 and the rest of T384 come later. T379 and T380 are planned first and can run side by side.
T378 (file uploads) fits together with T379. T381 to T384 are listed under "Later phases"; T381 and T382 take in the dev plan's T401 to T403 and the backups of T404.

Setup Agent v2 (owner, 2026-12-12): Phase 0 audit `docs/plan/setup-agent-v2-audit.md` (lands with T229). T229 (benchmark, baseline `docs/plan/setup-agent-v2-baseline.md`), T230 (spend cap) and T231 (design `docs/plan/setup-agent-v2-design.md`, ADR-035 Proposed) done; its build rows V1–V7 (design §16) replace the audit's T4–T9; the owner approved them on 2026-12-12. V1 is T233 (done, #140); V2 is T234 (done, #142); V3 is T235 (done, #143); V4 is T237 (done, #144); T236 is V3's follow-up (owner's Q1).

Setup UX (owner, 2026-12-09): spec in [`docs/plan/setup-ux-plan.md`](../docs/plan/setup-ux-plan.md). T223 → T224 → T225, one
after another (each writes a migration and builds on the screen before it). T226 is the receptionist-settings upgrade's
(another session); it shares only `messages/{he,en}.json` and `Receptionist.setupCard` (spec O3).

Redesign (owner, 2026-12-08): done; T216 to T221 merged. No migration, no API change.

Order: T214 → T215. They touch the same screens and auth code, so they never run side by side. Both may run beside a phase
task whose files are disjoint (only `messages/{he,en}.json` is shared, which needs a rebase).

## Phase 3 — Receptionist that books, on WhatsApp (MVP)

Planned on 2026-12-10 (owner: "approve all"): the dev plan's nineteen sketched tasks are eight rows. The owner's seven
decisions, why the tasks were merged, the exit-criteria check and **the notes each brief must take in**:
[Phase 3 plan](../docs/plan/phase-3-plan.md). Cut: T308 web chat link (Later), T310 improvement loop (pilot), T311's
model comparison (start of Phase 4). Every row is on the full track; the owner sees each new screen before the next row
builds on it.

<!-- rows: phase-3 -->

Order: T301 beside T307 → T315 → T303 → T306 → T309, one migration at a time; T318 beside any of them once T303 and
T315 are merged and the Meta app exists; T313 last. Added 2026-12-14 (owner, [WhatsApp protection plan](../docs/plan/whatsapp-protection-plan.md)):
T320, then T323, neither with a migration; each brief takes in the plan's sections 3 to 6 and its acceptance criteria.
Added 2026-12-14 (owner, [customer context plan](../docs/plan/customer-context-plan.md)): T324 first, before T320 (both change the
worker's turn) and T309 (one migration at a time); its brief takes in the plan's sections 3 to 7.

## Billing track (owner's go 2026-12-16)

Plan: [billing foundation](../docs/plan/billing-foundation-plan.md), from the [payment provider assessment](../docs/plan/payment-provider-assessment.md). Engine only: the fake provider, nothing paid. Built on `claude/beautiful-archimedes-r9cpcu`; each row on a local `task/` branch the orchestrator merges.

<!-- rows: billing -->

## Later phases

Phases 4 and 5 are sketched in the dev plan and get their rows here when each phase starts (`plan-phase` skill), merged to the
same size as Phase 1's. New IDs outside a phase's own numbers take the next free number (T214 on, 2026-12-07).

Written early, for Phase 4 (owner, 2026-12-12: connecting a salon's number must be as simple as it can be). Taken out of
T407, which keeps owner notifications. The owner has no registered business (2026-12-13), so we cannot be a Meta Tech
Provider: T232 is planned through 360dialog, where the salon is the client (the fee waits for the owner's yes) (research in `docs/references/whatsapp-cloud-api.md`).
Planned and briefed when Phase 4 starts. T321 and T322 (2026-12-14, the [WhatsApp protection plan](../docs/plan/whatsapp-protection-plan.md))
are written early the same way: before the first real salon, after T309 and T318.

<!-- rows: later -->

## Process

How the work itself is run ([plan](../docs/plan/dev-process-v3-plan.md), approved by the owner on 2026-12-28).

<!-- rows: process -->

## Done

How each task went is in its task file and pull request.

<!-- done -->
