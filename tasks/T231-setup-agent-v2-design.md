# T231 — Setup Agent v2: technical design and ADR-035

| | |
|---|---|
| Phase | Outside the phases: Setup Agent v2 (audit `docs/plan/setup-agent-v2-audit.md` §6, its "T2") |
| Track | `full` |
| Tags | `ai` (docs only: no production code, no prompt, no migration) |
| Depends on | T229 (#135, the baseline), T230 (#134, the setup spend cap) |
| Branch | `task/T231-setup-agent-v2-design` |
| Status | see `tasks/BOARD.md` |

## Brief — written by `planner`
### Goal
The owner reads one repo-grounded design for Setup Agent v2 (Hebrew examples, ADR-035), approves it or names changes, and it becomes build rows. It shows how
T229's gaps (retention 47 %, owner questions 0/21, unnecessary questions 15 %, re-ask streaks) get fixed with the trust layer unchanged. **Binding:**
`tasks/evidence/T231/owner-request-2026-12-12.md` (read first, then all it lists, and the owner's brief `/Users/giladmeidan/Downloads/setup-agent-v2-claude-code-plan.md`, read-only).
### In scope (the deliverables)
- `docs/plan/setup-agent-v2-design.md` (new): the owner request's "The design must cover" list, in the order of the criteria below.
- `docs/decisions/ADR-035-setup-agent-v2-plain-code-no-framework.md` (new; named for what it decides, not the planner's first guess "…on-a-shared-bounded-loop"; `docs/decisions/TEMPLATE.md`), Status **Proposed** (Accepted when the owner
  approves the design; the orchestrator marks it), and its row in `docs/decisions/README.md`.
- Dated pointer notes naming ADR-035, a few lines each, never a rewrite: ADR-025 (decision 6 and the T224 amendment), ADR-007 ("confirmed, not superseded":
  trigger tested, not met). Only if adopted: ADR-010 and ADR-025 decision 5 (D5 widens "owner-stated"); ADR-009 (it rejected keyword search over chunks for
  the receptionist: say why a setup-time search over `documents` differs, or drop the tool); ADR-024 (an approval reached from the interview path).
- Build rows in this file's Build log, in the board's columns (ID · what the owner can do · Track · Tags · Depends on · Touches · Status), ids `V1…`.
### Out of scope
- Code, tests, prompt text, migrations, `salon-template.json`, locale strings, eval case files: the design says what a prompt must require, it does not write
  it. `tasks/BOARD.md`, `HANDOFF.md`, `tasks/BEFORE_PILOT.md` (orchestrator's). A second vertical. LangGraph spike code. Real model calls (none planned; if
  one seems needed, ask the orchestrator: Haiku only, with a cost). Deciding O1, O4, a larger model, spend, a migration or a Brain schema change.
- `docs/architecture/**`, `docs/runbooks/**`: not docs-only (`scripts/docs-only.sh`), and an unbuilt design makes nothing there false. Each build row names
  the overview lines it will change (§3 may-import table, the `onboarding` row's "two model calls"). A doc already false is reported, not edited here.
### Steps (one commit each; a fresh builder may take a step, the design doc is the handoff)
1. Inspect the code again (criterion 2's files first); component table, D1–D7, trust/evidence (criteria 1–4). 2. Read tools, limits and cost, persistence
and rollback, eval plan, frontend and contracts, the paper test (6–11). 3. T229 map, Hebrew examples, ADR-035, notes, non-goals, build rows, questions (5, 12–15).
### Acceptance criteria (by reading and grep; the verifier resolves every reference)
1. **Grounded.** Every component has a repo path (and function or line where it backs a claim) that exists at the PR head and shows what the text says.
2. **Component table.** Each part of the v2 turn is `reuse unchanged` / `extend` / `new` with files, at least: `onboarding/` said, inferred, interview, messages,
   prompts, status (`candidates_of`), chapters, question, panels, events, sessions; `brain/` catalog, coverage, nones, service; `proposals/` owner, suggest,
   review, reads, rules; `receptionist/loop.py`; `llm/` runner, budget, spend; `core/turns.py`; `sources/verify.py`; criterion 10's web files. `new` says why.
3. **D1–D7**, each confirmed, changed or rejected, with reasons and code refs. D1: recent turns from `onboarding_messages`, K and its size bound, what the
   code-built open-items block holds and where each item comes from; a new table or stored summary only with the alternative's failure shown. D3: how code
   still refuses to re-ask an answered, none, passed or declined requirement across all groups, and how a decline ("תדלגו על זה") is kept. D6: both O1
   answers. D7: flag name, scope, default off.
4. **Trust boundary unchanged.** Per item of owner requirement 1 (verbatim quote, provenance, suggestions and approval, undo, `brain_nones`, RLS, idempotent
   turns, interview lock, safe persistence): how v2 keeps it, with code refs. Recent turns, open items, tool results and excerpts are never evidence (no quote
   is matched against them). D5 is a separate named rule: what code must have shown in the previous stored reply, which words count as yes, which value kinds,
   what is written by which function with which `source` and role, what the proposal and audit rows record; unhappy paths: value changed or undone since
   shown, two values shown, ambiguous yes, "כן" inside an excerpt, a viewer, a retried `message_key`. `thursday-early`, `same-as-women-minus-50`: by
   confirmation, never by relaxing the digits rule.
5. **T229 map.** All 17 failed checks of `packages/eval-datasets/conversation.baseline.json` (owner_question `answers-with-the-corrected-price`,
   `answers-the-cancellation`, `says-an-unknown-price-is-unknown`, `answers-the-late-policy`, `reads-the-phone-back`, `street-not-known-yet`,
   `saturday-not-known`; memory `resolved-price`, `pronoun-duration`, `same-as-women-minus-50`, `friday-like-thursday`; correction `thursday-early`; deferral
   `friday-not-pushed`, `cancellation-not-pushed`; follow_up `deposit-amount-asked`, `next-after-prices`; redundant `email-not-asked-after-skip`) and the
   metrics unanswered re-ask (b) and naturalness, each mapped to a design change, a build row and the check or metric that proves it. One not expected to pass
   says why (`deposit-amount-asked` is `architecture:catalog`: a catalog row, perhaps a Brain field, is the owner's call).
6. **Read tools** (Brain; pending suggestions and conflicts; source search over `documents`): input/output schema; the session (owner's RLS, never service
   role) and roles; size and time bounds; how returned text is fenced as data so an excerpt cannot choose a tool, an approval or a write; what it reuses
   (`brain/service.py`, `proposals/reads.py`, `sources/*`); where it lives under `pyproject.toml` `[tool.importlinter]` (`onboarding` may not import
   `receptionist`; `owner-path`, `sources-proposals`); its relation to the snapshot-enabled `tools` module (`.claude/rules/ai.md`); its entries for
   `tests/tenant-isolation/test_isolation_matrix.py`; whether search needs an index or migration. Write tools: none, or through existing write paths only.
7. **Limits and cost.** Per turn: model calls, tool calls, output tokens, deadline, against `TURN_DEADLINE_SECONDS` (90 s), the lock's stale window,
   `core/turns.py` caps, the runner's reservations. Haiku cost per turn from the baseline's token means (arithmetic shown), turns a day under T230's 0.50 USD,
   T230's overshoot bound restated for the new call count. What the owner sees at each limit; nothing claimed as recorded.
8. **Persistence, recovery, rollback.** What a v2 turn stores (existing columns, or a migration flagged for the owner); `message_key` idempotency; a turn cut
   mid-loop or mid-tool, a retry, two tabs; the flag flipped back mid-session; v1 untouched until a removal row.
9. **Eval plan.** T229 targets (retention ≥ 95 %, true unnecessary ≤ 10 %, owner questions answered, naturalness ≥ 4.3 human) per build row. The 55
   `interview.he.yaml` cases kept or re-scoped in writing case by case (incl. `no_question` in `RULE_FALLBACKS`, `scripts/interview_evals.py`), none
   loosened, safety 3/3. New cases per behaviour (confirmation, owner question, decline, excerpt injection, read-tool scope). Which row takes BEFORE_PILOT
   "Conversation evals"; when `conversation` joins `--set all`. Opus only after the core row, `--estimate` first, owner's yes. Each paid run with an estimate.
10. **Frontend and contracts.** `OnboardingSession`, `InterviewView`, `InterviewTurn`, `OpenQuestion`, `RecordedChange` (`packages/api-contracts/openapi.json`)
    and the SSE events (`onboarding/events.py`, `apps/web/src/setup/state.ts`): unchanged, additive or breaking per field, under both O1 answers; changes to
    `apps/web/src/components/setup-screen.tsx`, `setup-chapter-parts.tsx`, `setup-panel.tsx`, `apps/web/src/setup/*`; e2e affected (`tests/e2e/setup*.spec.ts`).
11. **Paper test, property management.** What it needs (Brain kinds and snapshot, catalog requirements, `Check`/`Predicate` lines, terminology, panels, source
    guidance, eval set), then "no orchestration change" checked file by file against the v2 engine. Where it fails (e.g. `EntryKind`, `said.py`'s per-field
    rules, `salon_catalog()` callers, salon wording in `prompts.py`, panels, nones): path, and whether v2 fixes it or it stays later. No parallel plugin system.
12. **Hebrew examples.** 4–6 conversations, natural Israeli Hebrew, the owner in the plural as today, each turn annotated with what code recorded or showed.
    Together: an ack of only what code recorded; an owner question answered from the Brain (and one "not known yet"); an earlier-turn reference resolved; a
    deferral not pushed; a correction; a confirmation of a source value; a topic change. Marked drafts for O4.
13. **ADR-035:** setup agent on a bounded loop shared with the receptionist (where it lives, what stays receptionist-only, receptionist evals unchanged);
    LangGraph not adopted, ADR-007's trigger tested against the v2 flow; amendments; alternatives (LangGraph, stored summary, context table, one call vs loop);
    revisit triggers. **Non-goals** (owner brief §18, the audit's "Not now") one line each.
14. **Build rows**, each one thing the owner can try: track, tags, depends, files, which writes a migration (one at a time), paid runs and estimates, and a
    flag where the owner decides (O1, scope, cost, migration, Brain schema). They wait for the owner's approval of the design.
15. **Docs only.** `git diff --stat origin/main` lists only `docs/plan/`, `docs/decisions/`, `tasks/`; `git diff --name-only origin/main | sh
    scripts/docs-only.sh; echo $?` prints 0; CI `verify` green on the docs fast path.
### Files likely touched
`docs/plan/setup-agent-v2-design.md`, `docs/decisions/ADR-035-setup-agent-v2-plain-code-no-framework.md` (new); `docs/decisions/README.md`; notes in `docs/decisions/ADR-025-*.md`, `ADR-007-*.md`,
maybe `ADR-009/010/024-*.md`; `tasks/T231-setup-agent-v2-design.md`; `tasks/evidence/T231/`.
### Tests
None run (no code): criteria 1 and 15 are the checks (grep, `ls`, `scripts/docs-only.sh`), then CI's docs fast path.
### Review panel (one round; each gets the owner request's §13.5 challenge list)
- `reviewer`: brief met, claims grounded, scope, simplicity, no duplicated state or service, rigidity fixed not moved. `security-reviewer` (owner's
  choice): trust boundary, D5, read tools' scope and isolation, source text as injection, rollback. `eval-engineer` (owner's choice, `ai`): T229 map,
  interview re-scoping, new cases, targets, eval cost.
- `qa-reviewer`: workflow.md's table requires it for `ai`; the owner named three. Angle: each build row's criteria and unhappy paths get a test at the right
  layer. On the panel (orchestrator, 2026-12-12: the table requires it; a specialist is never dropped).
- **Verifier:** every path and `file:line` in the design and ADR resolves and says what is claimed; each criterion has its section; criterion 15's commands.
### Risks, invariants and what to read first
- Read first: criterion 2's files under `apps/api/src/aibos_api/` (T230's cap: `SetupCapReached` in `onboarding/interview.py`), criterion 10's web files and
  `apps/web/src/app/[locale]/businesses/[id]/setup/*`, `scripts/interview_evals.py`, `scripts/conversation_evals.py`, `packages/eval-datasets/{interview,conversation}.he.yaml`.
- Invariants at stake: model proposes, code decides; RLS, no service role; pages and files are data; every call through `LLMPort`, logged.
  `receptionist` and `onboarding` cannot import each other: a shared loop sits where both may (e.g. `llm`, which imports no module), carries no receptionist
  rule, and its extraction changes no receptionist behaviour. D5 is the riskiest idea, a path into the owner's tier: model output never picks what is
  approved. Also: context becoming evidence; the candidate gate moved, not removed; a loop that outspends T230's bound.
- BEFORE_PILOT entries the build rows take: "Conversation evals" (trigger T4); T223/T224 `ui` unused locale keys (with the O1 row); T225 `ai` "thanks alone"
  (no-question turns become legal); T209 `ui` conflict choice buttons in the setup chat (D5, only if the owner asks); T080 and "Phase 2 security pass" (2)
  (interview turns share `core/turns.py`'s pool) in criterion 7.
### Questions for the owner
- **O1:** chapters as a progress display only (no server gate, no forced "ממשיכים")? Partly reverses 2026-12-09 decision 3. **O4:** the examples' Hebrew voice
  (builder drafts). Plus every scope, cost, migration or Brain-schema item the design lists; work goes around them; no build row starts before approval.
### Owner approval
Not needed for this brief (tag `ai`, docs only, no scope change); the design waits for the owner's approval before any build task · Given on: —

---

## Build log — written by `builder`

**Step 1 of 3 (docs only; criteria 1 to 4).**
- Wrote `docs/plan/setup-agent-v2-design.md` sections 1 to 6 (behaviour, turn, components, D1 to D7, engine/domain boundary, trust boundary with D5 as "rule C"); sections 7 to 16 are placeholders for steps 2 and 3. Every path and line was re-read at the head of the branch.
- D1 changed: K = 8 exchanges within 6,000 characters (clipped), and the open items hold only what rows can say (hedged answers are never stored). D3: declines kept through `onboarding_sessions.passed`/`skipped` (no none, no migration) plus a 3-turn re-ask cooldown the audit lacked. D5 narrowed: an approval of an existing suggestion by `review.approve`, source unchanged, never tier 1. D7: `SETUP_AGENT_V2`, process-wide, default off.
- Audit corrections are in design section 4.8 (hedge items, "Brain read tool", 7 `salon_catalog()` callers in `apps/api/src`, the stale overview line 137).
- Owner decisions raised, none decided: O1 (chapters), OD-2 (D5 columns), OD-3 (keep hedges), OD-4 (per-business flag), OD-5 (share two receptionist loop helpers), O4 (Hebrew yes list).
- Open: the Hebrew weekday table and the closed "yes" list are drafts; the baseline does not say whether `thursday-early` ends as a suggestion or is refused (a build row pins it).
- No code, test, prompt, migration or model call was made; no command beyond reading and `grep`.

**Step 2 of 3 (docs only; criteria 6 to 11).**
- Wrote design sections 8 to 13 (read tools, limits and cost, persistence, eval plan, contracts, paper test) and folded in step 1's review: rule C's `approve` call (no `edited`, empty `settle`, no conflict), `after_turn` for two tabs, the status line.
- Decisions: no tool in the first rows; `search_sources` is specified in full, built last, on the owner's yes (OD-6, an `ai.md` amendment). Pending suggestions and conflicts are context, not a tool. v2 bound is `cap + 0.029` (0.041 with a 50 KB Brain) because each extra reply call is gated by `spent_since`; v2 costs 0.00061 USD a turn typical, 0.00173 heavy (v1 0.000301, from the baseline).
- Corrected step 1: the server's open question stays after a no-question reply (null would draw the end card, `setup-screen.tsx:894`); the web hides the bubble. Skipped requirements go last, they are not excluded. Rule C must not name salon kinds: `requirements[].confirmable`.
- Findings: the web relay accepts exactly two body keys (`chat/relay.ts:133-146`), so `after_turn` touches it, API first; e2e needs a second Playwright project for the flag (OD-4 would avoid it). Paper test: orchestration passes once `catalog_for`, `kind_group`, `progress`, `confirmable` exist; kinds, `Check`/`Predicate`, per-field rules stay domain code.
- New Owner decisions: OD-6, OD-7 (targets for owner-question and re-ask), OD-8 (pass marks, `--set all`). No command beyond reading, `grep` and arithmetic; no model call.

**Step 3 of 3 (docs only; criteria 5, 12 to 15).**
- Wrote design sections 7, 14, 15, 16 and the ADR (`ADR-035-setup-agent-v2-plain-code-no-framework.md`, Proposed, 87 lines); dated notes in ADR-007, 009, 010, 024, 025 and a row in the README. Renamed the planner's guessed ADR file everywhere in this task and the design.
- §7 maps all 17 checks and the metrics to a change, a row and a proof. Not expected to pass: `deposit-amount-asked` (OD-9: leave it, a catalog row, or a Brain field; default leave it). `thursday-early` has a named risk; `next-after-prices` is measured, not promised.
- First rows have **no loop**: one extract call and one reply call. The bounded tool round is built only in V5 (`search_sources`, owner's yes). Brain and suggestions are context blocks; §8.1a gives the facts a tool would have (OD-10).
- Rows (migration: none by default; one at a time if OD-3, OD-2 opt. 2, OD-9 opt. 3, OD-4 are taken): V1 remembers and answers (flag, second Playwright project, harness `setup.suggestions`/`setup.history`); V2 lets things go (D3); V3 "yes" confirms (D5, `after_turn` API first; owns BEFORE_PILOT "Conversation evals" part 1, then Opus after an estimate and the owner's yes); V4 chapters as progress (O1); V5 `search_sources` (OD-6); V6 remove v1; V7 per-business flag (OD-4, migration). Full rows in design §16.
- Deviation: the core row is V1 to V3, closed by V3, because 95 % retention needs D5 (§11.6 updated). Commit trailer is Sonnet 5.5, per the session's attribution reminder, not the Opus line in the step message.
- Checks: `git diff --stat origin/main` lists only `docs/decisions`, `docs/plan`, `tasks`; `git diff --name-only origin/main | sh scripts/docs-only.sh; echo $?` printed 0; the path:line checker over the design and the ADR: 468 references, none beyond its file's length; the only unresolved are files the rows create. No model call, no code.

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

### Security — `security-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

### AI behaviour — `eval-engineer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

---

## Verification — written by `verifier`

---

## Outcome — written by the orchestrator

- Pull request:
- Added to `BEFORE_PILOT.md`:
- Docs, rules or skills changed because of what we learned:
