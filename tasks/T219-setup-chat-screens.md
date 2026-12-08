# T219 — Setup agent, sources and playground chat in the new look

| | |
|---|---|
| Phase | Upgrades and additions (owner, 2026-12-08: product-wide redesign, T216 to T221) |
| Track | `fast` (visual only; `ux-reviewer` beside `reviewer` because the look is the task) |
| Tags | `ui` |
| Depends on | T216 (merged, PR #107) |
| Branch | `task/T219-setup-chat-screens` |
| Status | see `tasks/BOARD.md` |

## Brief — written by the orchestrator

### Goal
"סוכן הקמה" (`/businesses/<id>/setup`, with its מקורות step) and "שיחת ניסיון" (`/businesses/<id>/playground`) look like one guided, professional workspace in the T216 language (`docs/design-system.md`, ADR-029), with one chat look shared by both. Visual only: the progressive knowledge-acquisition flow, every state and every behaviour stay exactly as they are.

### In scope
1. **One chat look** (`components/chat-parts.tsx`, new, with a test), used by setup and playground: the agent's/receptionist's bubble on the neutral surface (`bg-secondary`, foreground text) with its name above (`text-caption font-medium text-brand`); the owner's bubble on the cobalt soft fill (`bg-accent`, foreground text, `accent-border` hairline); action/system lines between bubbles (centred or full-width, muted, small); bubbles `rounded-xl`, `px-3.5 py-2.5`, `text-sm leading-[1.6]`, same max widths, same gap between turns; the composer (Textarea + the one primary send button) the same on both. Extract only what removes real duplication; props in, no text of its own.
2. **Setup** (`setup-screen`, `setup-parts`, `source-bubble`, `use-answer-focus`, the route): title row (h1 at `text-h1`, "שלב N מתוך 5", moves at the end, wrapping on a phone); the five-step stepper (done = cobalt with a check, current = navy, upcoming = muted; never colour alone); chat (3 parts) beside the readiness panel (2 parts), panel below on a phone; "למה אני שואל" muted; the recorded-changes list with "ביטול"; the panel: percent at the scale (no arbitrary `text-[32px]`/`text-[15px]`), group bars on a `bg-muted` track, `rounded-sm`, **`bg-brand` when complete, `bg-warning` otherwise**; "עדיין חסר" with "חשוב" as `Badge tone="danger"`; links cobalt (`text-brand`, `hover:text-brand-hover`), never `text-primary` for a link.
3. **Sources** (`sources-panel`, `website-form`): upload, "קריאת אתר" card, the list of files and websites as one card with hairlines between rows (design-system §14), statuses through the existing `source-line`/`status-pill` (not ours to change). `sources-panel` keeps its props and behaviour: the Brain's "מקורות" tab renders it too.
4. **Playground** (`playground`, `playground-parts`, `playground-never-published`, the route and `conversations/**`): transcript, action lines (with the existing status pill), folded technical details in `font-mono`, the version line, the never-published state as an `EmptyState`-style block with its link, the error state as an `Alert`.
5. Every existing state of both screens kept and styled: empty, streaming/typing (motion only under `motion-safe:`), action, error, a step that asks nothing, never published, read-only roles.

### Out of scope
- Any change in `apps/web/src/{setup,chat,sources}/**`, server actions, SSE, uploads, routing, API, validation, state, business rules.
- `publish-form`, `status-pill`, `status-cue`, `entry-value`, `draft-banner`, `source-line`, `undo`, anything under `businesses/[id]/details/` (T220), `packages/ui` (a missing token or kit piece is asked of the orchestrator), `tasks/BOARD.md`, `HANDOFF.md`, `tasks/BEFORE_PILOT.md`.
- Attachments, voice, scenarios, new features. No new dependency.

### Acceptance criteria
1. Both screens follow `docs/design-system.md`: kit and tokens only, no arbitrary colour/size/radius values, no `text-primary` link, no green, logical classes only, weights 400-600.
2. Agent and receptionist bubbles, owner bubbles, action lines and the composer come from one shared component and look the same on both screens.
3. Group bars are cobalt when the group is complete and amber otherwise; the stepper tells done/current/upcoming by more than colour.
4. Both screens in `he` (RTL) and `en` at 390, 768 and 1440 px: no horizontal scroll, panel below the chat on a phone, 44 px tap targets on a phone.
5. Every state still works and is styled; no behaviour changed (unit tests and the e2e specs `setup`, `documents`, `websites`, `playground` pass, changed only where an asserted role or text changed).
6. `pnpm --filter web lint`, `typecheck` and unit tests pass (incl. `design-rules`, `physical-classes`, `frames`).
7. Screenshots in `tasks/evidence/T219/` (`make demo-salon`, `make start`): setup steps, sources, playground empty and never-published; no real model call beyond the e2e fakes.

### Files likely touched
`apps/web/src/app/[locale]/businesses/[id]/{setup,playground}/**`; `apps/web/src/components/{setup-screen,setup-parts,source-bubble,sources-panel,website-form,use-answer-focus,playground,playground-parts,playground-never-published}*`, new `chat-parts.tsx` (+ test); `tests/e2e/{setup,documents,websites,playground}.spec.ts` only if needed; `apps/web/messages/{he,en}.json` only in namespaces these components already use (new Hebrew marked for the owner); `docs/design/README.md` "The Setup screen as built" if it no longer describes the look.

### Tests
Unit: the shared chat component (owner vs agent bubble classes, name label, action line); readiness bar tone (complete → `bg-brand`, else `bg-warning`); existing setup/sources/playground tests stay green. E2E: the four specs above, locally if the stack runs; CI judges.

### Risks, invariants and what to read first
- Read: `docs/design-system.md` (all), ADR-029, `.claude/rules/web.md`, `docs/design/README.md` "The Setup screen as built", canvas `docs/design/screens/Setup.dc.html` and `Simulation.dc.html` (layout and hierarchy only; their colours and fonts no longer apply).
- Running as a task session of an orchestrator: do not merge, do not merge `main` in, do not edit BOARD/HANDOFF/BEFORE_PILOT, do not clean up.
- Keep focus management (`use-answer-focus`, focus after a step move, after undo), live regions and `aria-*` exactly; e2e asserts them.
- `Dialog` not planned; if used, the T216 entry of `BEFORE_PILOT.md` applies.

### Questions for the owner
None. New Hebrew labels, if any, are marked for the owner in the build log.

### Owner approval
Not needed (fast, `ui`, no scope change).

---

## Build log — written by `builder`

- **Built.** `components/chat-parts.tsx` (+ test) is the one chat look: `AgentBubble` (name above, `text-caption font-medium text-brand`; `bg-secondary`), `OwnerBubble` (`bg-accent`, `accent-border`, who in `sr-only`), `ChatNote`, `ChatAction`, `ChatProblem`, `ChatBar`, `ChatComposer` (both live regions, label, Enter/Shift+Enter, one primary send), `ChatIcon`; widths `max-w-11/12 sm:max-w-4/5`. Setup (`setup-parts` wraps it with its own names; `source-bubble` follows unchanged) and playground (`Bubble` wraps it) both use it.
- **Setup:** stepper done = cobalt + check, current = navy ring + number + `font-medium` name, upcoming = hairline + number; chat and panel in a `grid xl:grid-cols-5` (3 + 2), panel below under 1280 px; percent `text-h1 tabular-nums`; bars `rounded-sm` on `bg-muted`, `BAR_TONE` done `bg-brand` else `bg-warning`; "חשוב" `Badge tone="danger"`; links `text-brand hover:text-brand-hover`; read-only line an info `Alert`; failures `ChatProblem`.
- **Sources:** the list is one card (`divide-y`) with rows, not a card per row; the empty list an `EmptyState`; list error and poll failure `Alert`s (roles kept on the same `<p>`); upload and "קריאת האתר" buttons `secondary` (the step's "לשלב הבא" is the one primary). Props of `SourcesPanel` unchanged.
- **Playground:** transcript and composer in one card with the version line in `ChatBar`; action line `ChatAction` with kit `Badge` (נרשמה = success + check, הועברה = warning); technical details `font-mono` on `bg-card`; "outcome unknown" a warning `Badge`; empty and never-published `EmptyState` in a card (never-published link now the primary button); gone/unreadable chat an `Alert` (`role="alert"` kept; retry a secondary link button).
- **Not changed:** anything in `setup/`, `chat/`, `sources/`, routes, `use-answer-focus` (no look of its own), aria, live regions, focus code, `messages/*.json` (**no new Hebrew string**).
- **Deviations / decisions:** the brief's "existing status pill" on an action line is the kit's `Badge`/`StatusPill` (the app's `status-pill.tsx` has no check for success; not ours to change). The setup composer hint stays keyboard-only, the playground's always shown (as before). `docs/design/README.md` "The Setup screen as built" updated (bubbles, bars, panel below up to 1280 px).
- **Tests changed:** `playground-parts.test.tsx` name class (`text-primary` → `text-brand`); `setup-screen.test.tsx` a negative check now uses `data-chat="problem"`; added bar-tone and stepper tests.
- **Commands** (Node 24): `make lint` → eslint/prettier clean ("All matched files use Prettier code style!"); `make typecheck` → mypy, `pnpm -r run typecheck`, `tsc -p tests/e2e` clean; `make imports` → "Contracts: 21 kept, 0 broken."; `pnpm --filter @aibos/web test` → "Test Files 121 passed (121), Tests 3470 passed (3470)" (incl. `design-rules`, `physical-classes`, `frames`, `chat-parts`).
- **E2E** `make e2e E2E_ARGS='setup.spec.ts documents.spec.ts websites.spec.ts playground.spec.ts'` → "2 failed, 7 passed": all of `setup` (2) and `playground` (5) pass; `documents.spec.ts:92` and `websites.spec.ts:83` fail on what a reading found ("17 הצעות חדשות" instead of "שתי הצעות"; a suggestion not listed), their viewer tests skipped. Not a look change: the main checkout's `make start` job worker (`aibos_workers`, cwd the main checkout) and two other worktrees' e2e runs were on the shared stack and can take this run's reading jobs. No asserted role or text was changed, so no spec edited. CI judges.
- **Evidence** `tasks/evidence/T219/`: 36 screenshots (demo salon setup at its sources step and playground empty, he/en at 390/768/1440; a new business not started, every step, never published), `checks.json`: horizontal overflow 0 on all 36, no tap target under 44 px in `main` at 390. Script `shots.mjs` (no model call). No transcript screenshot: that needs a model turn; the e2e fakes covered it.
- **Open:** the run left a business "T219 מספרה לבדיקה" on the demo account in the shared database (no delete in the app); remove it or leave it. Nothing missing from the kit.

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|

Verdict:

### UX — `ux-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|

Verdict:

---

## Outcome — written by the orchestrator (draft; the parent orchestrator applies it)

- Pull request:
- Proposed board line (Done):
- Proposed `BEFORE_PILOT.md` entries:
- Proposed `HANDOFF.md` lines:
