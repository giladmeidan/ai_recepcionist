---
id: T368
title: "שיחת ניסיון" can talk to the draft, so the owner tries a change before customers get it
group: upgrades
track: full
tags: owner, ai, ui
depends: T352
touches: `apps/api` (receptionist, snapshots), `apps/web`, `docs/decisions`, `tests`
status: review
lane:
branch: task/T368-try-the-draft
pr: 236
done:
waits: #228 (T353) merges first (owner, 2027-01-01)
spend:
---
# T368 — "שיחת ניסיון" can talk to the draft

Number 9 of 12 in the order of T360 to T371 (owner, 2026-12-31).

## Brief — written by `planner`

### Goal
The owner changes a price, asks the receptionist about it in "שיחת ניסיון", and only then publishes. It serves the product plan's
journey D (test, then activate, §4) and leaves the publish conditions as they are.

### In scope
- "טיוטה" in the version picker, for an owner and an administrator, also before the first publish. The live version stays the default when there is one.
- A chat on the draft pins the draft as stored when the chat was opened. The page marks it as a draft and says that later edits need a new chat.
- When the `document` gate fails, no chat opens and the page says what is missing.
- Bookings: the same rules as in today's practice chat (T368-2). If the owner answers no: a draft chat's turn gets no calendar, and she takes a message.
- A dated note on ADR-036 decision 1: the playground may pin a stored draft too. The rest stands: never live, numbered, listed or in the history.

### Out of scope
- The publish conditions (T369), any change to the prompt or the tools, paid model runs, and migrations.
- "The draft changed since this chat opened" as a live check, comparing two chats, and deleting stored drafts.
- An edit of `docs/product/product_plan.md`. Its §8.3 says a conversation pins the *published* snapshot; simulations already differ (ADR-036). The owner decides that line.

### Steps
Built beside T353 (#228) on the owner's "Approved" (2027-01-01), which shares files with it; merged only after it, with `main` brought in then. Each step ends with its checks green.
1. API: start, read and send on a draft, the refusals, `make contracts`.
2. Web: the picker, the draft's marking, what is missing, he and en.
3. ADR-036 note, the docs below, screenshots, and the Hebrew in the inbox as one `wording` item.

### Technical decisions (already made; say in the build log if you depart from one)
- **Request:** `StartConversationRequest` gets `draft: bool = False`. `draft` together with `version` is a 422. The channel stays `playground`.
- **Answer:** `version` becomes nullable in `ConversationStart` and `ConversationView`; null means a draft, as in `SimulationTranscript`. No new column.
- **A draft with no changes:** `store_draft` returns the published row of the same hash, so the chat is on that version and is labelled as that version,
  also after a reload. At the start the page says the draft equals version N. Rejected: storing a second copy of a published document only for the label.
- **Refusals at start:** 403 `forbidden` for an operator or a viewer; 409 with a new code `draft_not_ready`, one detail per blocker as `simulation_not_ready` does it.
- **Who opens a draft that is already stored:** one helper in `conversations.py` decides for every read of a chat's snapshot (`get_conversation`, `_claim`, `read_context`,
  `greeting_to_send`). A row with no version is given only to a `playground` chat whose reader is in `DRAFT_WRITERS`, or to the job principal's `simulation` chat.
  Anyone or anything else gets the usual 404. `get_snapshot` keeps filtering drafts, and `read_simulation_chat` stays as it is.
- **That helper is also the guard on customer channels.** The database cannot refuse a WhatsApp chat pinned to a draft without a migration, so the code refuses it again at the turn.
- The send must be refused **before** the customer's message is stored, not only on a retried key (the one case where `_claim` reads the snapshot today).

### Acceptance criteria
1. Version 1 is live at one price and the Brain has another. In a draft chat the model request (fake LLM) and `facts_used` hold the new price; a live chat opened at the same time still has the old one.
2. A business that never published, with services and hours, opens a draft chat as its owner and gets a reply. With no draft asked for, the start is still 409 `not_published`.
3. A reload of a draft chat (`?chat=`) shows the same turns, marked as a draft in the chat's bar, at 390 and 1280. So does a reload after that draft was published.
4. An edit after the chat opened changes nothing in it, and the open chat says that a change needs a new chat. A new draft chat has the edit.
5. With a stored draft newer than the live version, a WhatsApp customer's new chat pins the live one; with a draft and no live version, no chat starts.
6. A WhatsApp chat planted in SQL on a draft: no model call, and nothing of the draft (greeting included) reaches the messaging port.
7. After a draft chat: `list_versions`, the publish view's history, `next_version` and the live pointer are unchanged; rollback cannot name the draft; pointing at it in SQL is 23503.
8. Another business's user gets 404 for starting, reading and sending, with the same body as for a missing chat. Nothing is stored and no model is asked.
9. An operator and a viewer do not see "טיוטה" (before the first publish they see today's empty page). The API answers 403 to a start, and 404 to reading or sending in a
   draft chat whose id they hold. An administrator who became a viewer is refused on the next message, which is not stored. Their chats on a version work as before.
10. No services or no weekly hours: the start is 409 `draft_not_ready`, no snapshot and no conversation row is written, and the page names each missing thing in the words of "פרסום".
11. `draft` with `version` is 422. A failure after the draft was stored leaves neither row. A model or network failure shows the same notices as on a version.
12. Unchanged draft: the chat opens on version N, the page says the draft equals it, and no snapshot row is added.
13. Draft chats spend the playground's daily cap: at the cap a draft chat's turn fails `budget_exhausted` with no call.
14. An owner's draft chat books in the demo calendar and in our own diary as a chat on a version does, for a never-published business too. A chat on a simulation's id is still 404 in the playground.
15. The live version is preselected; with none, "טיוטה" is. The button names what it opens. Keyboard and screen reader reach the choice, the mark and the errors, in he and en.

### Files likely touched
- `apps/api/src/aibos_api/modules/receptionist/{conversations,turn,models,router}.py`, `modules/snapshots/service.py` (docstrings, perhaps one reader), `core/errors.py`
- `packages/api-contracts/` (generated), `apps/web/messages/{he,en}.json`
- `apps/web/src/api/chat.ts`, `src/chat/{actions,load,state}.ts`, `src/components/{playground,playground-parts,playground-never-published}.tsx`, the playground's `page.tsx`, and their tests
- `tests/integration/{test_snapshot_drafts,test_receptionist_routes,test_receptionist_turn,test_whatsapp_turn}.py`, `tests/e2e/playground.spec.ts` (and `support/` if needed)
- `docs/decisions/ADR-036-*.md`, `docs/architecture/overview.md` (§3 `snapshots` row, flow (d) step 1, glossary "Snapshot"), `docs/design/README.md` (row 6), `docs/runbooks/demo-phase-1.md`
- `tasks/BEFORE_PILOT.md`, "Deleted details in old versions": each draft tried in "שיחת ניסיון" is kept too, readable by an owner or administrator through its chat

### Tests
- **Unit:** the request's validator; web `actions`, `state`, `chat.ts` guards (null version accepted, a missing one refused), and the page by role, with and without a live version.
- **Integration:** criteria 1, 2 and 4 to 14, at the route where there is one. Every "refused" case also asserts the row counts and that the fake LLM got no call.
- **Changed on purpose:** the page test and e2e of "nothing published". `test_snapshot_drafts.py` keeps "a simulation's draft chat is 404 in the playground".
- **E2E (fake model):** change a price, open a draft chat, ask, reload, live chat beside it; never published; not ready. Screenshots he 390 and 1280, en 1280, in `tasks/evidence/T368/`.
- No cassette changes: the prompt is the same. If `make llm-replay` fails, stop: something reached the prompt.

### Review panel
- `reviewer`: always. Every reader of a chat's snapshot goes through the one helper.
- `security-reviewer`: it changes who can read an unpublished Brain, and only code keeps a draft from a customer channel.
- `qa-reviewer`: tagged `ai`; the refusals need tests that fail without the guard.
- `eval-engineer`: tagged `ai`; she answers from the pinned draft only, with the same prompt and the same abstaining.
- `ux-reviewer`: tagged `ui`; which version a chat is on must be clear on a phone, in Hebrew.

### Risks, invariants and what to read first
- Invariants 2, 6, 7 and 9 of `docs/architecture/overview.md` §6. Row-Level Security lets **any member** select a snapshot row, so the role rule lives in the API only.
- A draft chat may write a real calendar event from unpublished hours and services (owner and administrator only; T368-2).
- `version` was never null here: look for every comparison with the live version and every `Number.isInteger(version)`.
- Read: ADR-036, ADR-005, ADR-023, ADR-030 (S3), ADR-039; `docs/process/testing.md` ("Running tests as an agent"), `docs/process/gotchas.md`; `.claude/rules/`.
- Design: `docs/design/README.md` and `docs/design/screens/Simulation.dc.html` (its chat only; scenarios and checks are out). No design exists for the draft choice: use the picker and chat bar that are there.

### Questions for the owner
`tasks/inbox/T368-1-*.md` (may it be built; stops the build) and `tasks/inbox/T368-2-*.md` (bookings; stops only that part).

### Owner approval
Needed? yes (`owner`, and it changes an approved decision, ADR-036 decision 1) · Given on: 2026-12-31 ("Yes, all of it", on the card in the T368 thread; T368-1, T368-2)

---

## Build log — written by `builder`

**API (2027-01-01).** `draft: true` opens a playground chat on the Brain as stored then (`version` null; the published
version and its number when unchanged). `conversations.chat_snapshot` is the one door to a chat's snapshot. New code
`draft_not_ready`. `_claim` reads the snapshot on every claim, before the lock and before anything is stored.
**Web.** "טיוטה" in the picker for owner and administrator (`canEdit`), preselected when nothing is live; the chat bar marks
a draft chat; "not ready" names each item with "פרסום"'s words and links (`useDocumentFixes`, taken out of `GateRow`).
- Decisions: "the draft equals version N" is said when the chat is opened (asked for the draft, got a number); after a
  reload it is an ordinary chat on N. Added `draftHelp` under the picker and a `forbidden` message (role changed meanwhile).
- Changed on purpose: the playground spec's "nothing published" journey (an owner now gets the picker), and the picker's
  option lists. The never-published empty page is now for operator and viewer only (page unit test, not e2e).
- API checks: `make contract-check` in sync; 294 + 165 integration passed (1 skipped each); tenant isolation `-k route` 37;
  `apps/api/tests` subset 668 passed; `make llm-replay` 35 passed; request validator unit test 5 passed.
- Web checks: `pnpm vitest related --run` over the changed files: 3586 passed. `make lint`, `make typecheck`,
  `make imports` (27 kept): exit 0. e2e `playground`, `publish`, `menu-navigation`: 13 passed; the two draft journeys
  again after a screenshot and lint fix: 2 passed. Screenshots: `tasks/evidence/T368/`.
- Not run: the whole `make test`, `make integration`, `make tenant-isolation` (CI). No paid call, migration or prompt change.
- Open: new Hebrew is a draft (inbox T368-3). No screen reader was run by hand; roles and labels are the kit's.

---

## Review — one round

One heading per reviewer. The orchestrator fills Status after the fix pass (`fixed in <commit>`, `not
fixed`, `before pilot` or `dropped`).

<!-- `flow.py land` reads rows under Severity and Status (blocker, major, minor, nit, note) or the line `No findings.`; a blocker or major closes
only as `fixed in <commit>` or `dropped (<answered decision id>)`. Full track: `AC 3: ...` for every criterion, nothing "not run" or "unverified". -->

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

---

## Verification — written by `verifier` (full track only)

Per acceptance criterion: the command or steps, and the output lines that prove it.

---

## Outcome — written by the orchestrator

- Pull request:
- Added to `BEFORE_PILOT.md`:
- Docs, rules or skills changed because of what we learned:
