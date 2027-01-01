---
id: T368
title: "שיחת ניסיון" can talk to the draft, so the owner tries a change before customers get it
group: upgrades
track: full
tags: owner, ai, ui
depends: T352
touches: `apps/api` (receptionist, snapshots), `apps/web`, `docs/decisions`, `tests`
status: done
lane:
branch: task/T368-try-the-draft
pr: 236
done: 2027-01-01
waits:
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
Built beside T353 (#228), which shares files with it, on the owner's "Approved"; merged before it on the owner's "Yes" (both 2027-01-01, passed on by the coordinator). Each step ends with its checks green.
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
**Fix pass.** A reload of a draft chat keeps "טיוטה" picked; an ended session comes back to this page; 30 draft starts
per account in 10 minutes, then 429 (two bounded settings, `DRAFT_START_RATE_*`; the words of a refused sign-in); a draft badge in the bar,
whose words now describe the composer; tests for the resend after a role change and two starts at once (both pass on the
code as it was, and fail with the fault put in); docstring and glossary corrected. Routes 48 and unit 47 passed, vitest
related 3546, playground e2e 8, `make lint typecheck imports contract-check` exit 0. Draft chat screenshots redone.

---

## Review — one round

One heading per reviewer. The orchestrator fills Status after the fix pass (`fixed in <commit>`, `not
fixed`, `before pilot` or `dropped`).

<!-- `flow.py land` reads rows under Severity and Status (blocker, major, minor, nit, note) or the line `No findings.`; a blocker or major closes
only as `fixed in <commit>` or `dropped (<answered decision id>)`. Full track: `AC 3: ...` for every criterion, nothing "not run" or "unverified". -->

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | minor | `apps/web/src/app/[locale]/businesses/[id]/playground/page.tsx:36` | `loadBusiness` now runs beside `loadPlayground`, and its sign-in redirect (`next=/businesses/<id>`) wins. A move inside the business does not run the layout (T371), so a session that ended now returns to "סקירה", not to "שיחת ניסיון" as on `main`. The page test misses it: it mocks `loadBusiness`. | In `page.test.tsx` use the real `loadBusiness` and let `requireUser` redirect with the path it is given: `next` is `/businesses/<id>`, expected `/businesses/<id>/playground` (run, he and en). Load the playground first, then the business. | fixed in 640d5e1 |
| 2 | minor | `apps/web/src/components/playground.tsx:173` | After a reload of a draft chat the picker is back on the live version, while the bar above the chat says "after a change, start a new chat". The button then opens the live version, which still has the old price. | Draft chat, change the price, return to `?chat=`, press the new-chat button: version N with the old price (`draft-chat-he-390.png` shows the two together). Start `pick` at `draft` when the open chat is a draft chat; with no chat open the live version stays the choice (criterion 15). | fixed in 640d5e1 |
| 3 | minor | `docs/architecture/overview.md` §7, "Snapshot" | The glossary still says a snapshot is "published for use"; the brief lists this row among the docs to change. | Read the row: a stored draft is a snapshot that was never published. | fixed in 11f667a |

Verdict: ready (0 blockers, 0 majors, 3 minors). Checked: every reader of a chat's snapshot (`get_conversation`, `_claim`, `read_context`,
`greeting_to_send` use `chat_snapshot`; `read_simulation_chat` and the inbox's version label are as before); draft storing beside another start or a publish;
the merge with T353 at 383edae: no conflict, and on that tree mypy, ruff and the import contracts pass, and 6 draft tests (criteria 6, 7, 9, 14).
With both guards of `chat_snapshot` removed, the tests of criteria 6, 9 and 14 (simulation id) fail, as they should. CI was still running on 35055bf.

### Security — `security-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| S1 | minor | `receptionist/router.py` `start_chat` (with `store_draft`) | The first route that writes a snapshot row with no bound. Publish has 20 per 10 minutes, a simulation has one run at a time and a daily cap; a draft start has neither and calls no model, so no cap counts it. An owner's script that edits and starts keeps one permanent row (up to 60,000 characters) per edit, held only by the 120 edits a minute, in the database every tenant shares. Nothing deletes them. Fix: with `draft: true`, take a per-account counter (`identity/limits.py`, its own window, as `diary_write_limit` has) before `store_draft`, 429 `rate_limited`, and a text for it on the page. | Temporary probe, not committed: 40 times `set_price` then `POST /conversations {"draft": true}` gave 40 × 201 and 40 draft rows; 25 `POST /snapshots` by the same account gave 20 × 409 then 5 × 429. | fixed in 5d22319 |
| S2 | note | `snapshots/service.py` `store_draft` docstring | It says "Writes no audit event: the run that pins it does", which is not true of a practice chat: none is written. Invariant 13 does not ask for one, and the rows hold who and when (`published_by`, the chat's own row). Correct the sentence. | By reading. | fixed in 5d22319 |
| S3 | note | `conversations.chat_snapshot` | The role rule hides the chat, not the facts: a viewer may still read the Brain, and a simulation's transcript on the same draft (as before). Do not treat it as a secrecy boundary inside one business; across businesses RLS is the boundary. | By reading: `brain.service.READERS`, `read_simulation_chat`. | not fixed |

Verdict: ready (no blocker or major; S1 is worth the small fix). Head 35055bf. Who can reach a stored draft:
- **Routes.** `get_conversation`, `_claim` and `read_context` all go through `chat_snapshot`; `get_snapshot`, the lists, rollback and the live readers still filter
  `version is not null`. The other reads of `public.snapshots` in `apps/api` are the inbox head (the version number only) and the simulation's. Another
  business's user gets the same 404 body everywhere. An administrator made a viewer after the claim and before the model call (my probe): `turn_failed`, 0 model calls.
- **Customer channels.** `start_contact_conversation` reads the live version only, the live pointer cannot name a draft (23503), and the greeting, the claim and the
  turn each refuse a planted WhatsApp chat. No other code in `channels` reads a snapshot's document.
- **RLS.** Any member can select a draft row, but the Data API is off (`supabase/config.jsonc`), so the API is the only way in; no policy or grant changed.
- **Spend.** A draft chat's turns count in the playground's daily cap, also before a first publish. The draft is the approved Brain: no open suggestion is in it.
- Ran: the 20 tests matching `draft` in `test_receptionist_routes`, `test_whatsapp_turn` and `test_snapshot_drafts` (20 passed), and the two probes.

### AI — `eval-engineer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | note | `receptionist/turn.py` `_usable`; `chatOnDraftHelp` in `apps/web/messages/{he,en}.json` | In a salon on our own diary, its booking questions, whether the customer chooses who, and who is free are read as they are now on every turn, not from the pinned draft. So "answers from the details as they were when it started" is not true of those. A chat on a version does the same (T352); nothing new in the model request. | Open a draft chat on a diary salon, add a booking question, send the next message: the last message of the request holds the new question. | not fixed |

Verdict: pass; no eval case and no paid run needed. Head 35055bf. `git diff --stat origin/main...HEAD` is empty for `prompt.py`, `loop.py`, `simple*.py`,
`replies.py`, `configuration.py`, `texts.py`, `modules/{tools,llm,channels,simulation}`, `apps/workers`, `packages/domain-schemas`, `packages/eval-datasets`
and `scripts`, so prompt, tools and schemas are the same bytes. A draft is compiled by the publish path's `compile_document` and reaches `build_prompt`
as the same `SnapshotDocument`; nothing in the turn or its guards reads the version or the live pointer. `make llm-replay`: 35 passed, 1 skipped (no key).
The receptionist cassettes are replayed in the integration stage: CI on 35055bf was still running when this was written.

### UX — `ux-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | major | `apps/web/src/components/playground.tsx:173` (`pick`) | A reload or browser Back on a draft chat sets the picker to the live version. The bar says "שיחה על הטיוטה … אחרי שינוי, פתחו שיחה חדשה", but the only new-chat button above it says "שיחה חדשה על גרסה 1" (on a phone the picker has no visible label, so it also reads as the open chat's version). Doing what the screen says opens a live chat with the old price. Fix: start `pick` as "draft" when the chat opened from the address is a draft and `canTryDraft`; with no chat, live stays preselected (AC 15). | 390, he: change a price, open a draft chat, reload (or go to the details and press Back), press the new-chat button: "שיחה על גרסה 1 (החיה)". `tasks/evidence/T368/review/ux-he390-draft-chat-after-reload.png`, `…-after-new-chat-button.png`. Without a reload the picker stays on "טיוטה" and is fine. | fixed in 640d5e1 |
| 2 | nit | `apps/web/src/components/playground-parts.tsx:399` (`ChatBar`) | A draft chat's bar looks like a live one (same cobalt dot and weight); only the words differ. A small kit `Badge` "טיוטה" would make it read at a glance. | Compare the two `review/` screenshots. | fixed in 640d5e1 |
| 3 | nit | `playground.tsx` (focus to the composer after a start), `playground-parts.tsx:400-415` | After opening, a screen reader lands in the composer and hears neither "chat on the draft" nor `draftSame` (asked for the draft, got version N). Both are reachable by reading back; neither is announced. | Open a chat on an unchanged draft with a screen reader (checked from focus and the ARIA tree, no screen reader run). | fixed in 640d5e1 |
| 4 | note | `Playground.empty` in `messages/he.json` (owner, wording) | A never-published owner has only "טיוטה" in the picker, and the empty card says "בחרו גרסה". It may read oddly. | `tasks/evidence/T368/draft-not-ready-he-390.png`. | not fixed |

Verdict: changes needed (1 major). Checked on 35055bf in Chromium, he and en at 390 and 1280: which chat is open is said in words in its bar; the not-ready
state names both gaps with links, is in the alert region, and Tab after it reaches the first link; focus goes to the composer after a start; RTL and LTR are
right; no sideways scroll at 390.

### Tests — `qa-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | minor | `tests/integration/test_receptionist_routes.py:1613-1620` (AC 9, retry) | The demoted member only sends a NEW message key. A resend of a key that was already answered has no test, and that path returns the stored draft reply (`_claim`, the `retried` branch). It is safe today only because `chat_snapshot` runs above that branch. | Move the `chat_snapshot` call in `_claim` to just before `write_event` (and read the snapshot again for a replied retry without the role check): every test stays green and a viewer's resend is 200 with the draft turn. Give the first send a `key=` and send it again after the role change: 404. | fixed in 5d22319 |
| 2 | minor | `apps/api/.../snapshots/service.py:807` (`store_draft`, concurrent) | No test starts two drafts of one hash at once, so the race loser's path (`on conflict ... do nothing`, then reread) never runs. T368 puts it behind a button that two tabs or two administrators can press together (before T368, only a simulation run called it). | Delete the `on conflict` clause: all tests pass, and the second of two overlapping draft starts is a 500 on the unique index. Two sessions through `asyncio.gather` on a changed Brain (as the publish race in `test_snapshots.py`): two chats, one draft row. | fixed in 5d22319 |
| 3 | note | `page.test.tsx:198`; `tests/e2e/playground.spec.ts` (the reload of a draft chat) | Nothing reads the picker after a reload of a draft chat, which is why UX 1 got through. Its fix should come with that assertion (page test: a view with `version: null` beside versions, the draft selected). | By reading. | fixed in 640d5e1 |

Verdict: ready for the tests (0 blockers, 0 majors, 2 minors, 1 note); UX 1 is a separate major. Judged by reading, no file mutated. Every criterion has a test that
goes red if it breaks, at the right layer: AC 1, 4 `test_a_draft_chat_answers_from...` (model request and `facts_used`, beside a live chat); AC 2, 12 `test_a_business_that_never_published...`;
AC 3 that API test, the page test and e2e (390, 1280, after a publish); AC 5, 6 `test_whatsapp_turn` (greeting, claim and turn each on their own); AC 7, 14
`test_snapshot_drafts` (both calendars; a simulation's chat id stays 404); AC 8, 9, 10, 11, 13 `test_receptionist_routes` (refusals also check rows and model calls; AC 9
roles also in the page test); AC 15 page test by role and the e2e (keyboard to the button, errors in `role="alert"`; no screen reader run, as the build log says).
All DB tests use a throwaway database and a fake model; no sleeps or real provider. CI on 35055bf: all ten legs and `verify` passed, and the logs show the new
tests collected and run (`test_receptionist_requests` 5, routes, `test_whatsapp_turn`, `test_snapshot_drafts`, both e2e draft journeys); none of them skipped.

---

## Verification — written by `verifier` (full track only)

By `verifier`, 2027-01-01, head ce865db, fake model only. Short names below:
`[int]` = `env -u LLM_RECORD uv run pytest tests/integration/{test_receptionist_routes,test_snapshot_drafts,test_whatsapp_turn}.py -k draft -v` → `22 passed, 68 deselected`;
`[e2e]` = `E2E_WORKERS=1 make e2e E2E_ARGS='playground.spec.ts --trace off'` → `8 passed (1.9m)`;
`[look]` = temporary Playwright scripts in the same harness, removed afterwards (`OBS` = what they printed) → `3 passed`, then `1 passed`. A first run of `[look]` failed on the script's own mistake (its "draft" was equal to version 1, so it opened as version 1); corrected and repeated.

AC 1: `[int]` `test_a_draft_chat_answers_from_the_brain_as_stored_when_it_was_opened PASSED` (model request has 180.00 and not 120.00, `facts_used` "fixed 180.00 ILS", live chat beside it has 120.00). `[look]` live 120, Brain 140: `OBS draft chat facts ... מחיר | ‏140 ‏₪`; `[e2e]` 7 shows the live chat beside it at 120.

AC 2: `[int]` `test_a_business_that_never_published_tries_its_draft PASSED` (no draft asked: 409 `not_published`, no rows; with draft: 201 and the turn ends `done`). `[look]` `OBS never: picker draft [ 'טיוטה' ]`, `OBS never published reply facts ... ‏90 ‏₪ ... bar 1 rows [ 'draft 1' ]`.

AC 3: `[look]` at 390 `OBS after reload: bar 1 turns 2 picker draft button שיחה חדשה על הטיוטה overflow 0`; `[e2e]` 7 reloads at 1280 and 390 and again after publishing the draft (mark still there, not "live") `✓ 7 ... marked as one also after a reload and a publish`.

AC 4: `[look]` price set to 150 with the chat open: `OBS open chat after edit ... ‏140 ‏₪`, then the new-chat button: `OBS new-chat button -> new chat true ... ‏150 ‏₪ ... bar 1`. The open chat's bar reads "אחרי שינוי, פתחו שיחה חדשה". `[int]` same test as AC 1.

AC 5: `[int]` `test_a_customer_s_new_chat_is_never_on_a_stored_draft[True] PASSED` (pinned to version 1), `[False] PASSED` (no live version: no chat, no model call), draft greeting in nothing received; fake messaging port.

AC 6: `[int]` `test_a_whatsapp_chat_planted_on_a_draft_is_never_answered PASSED` (404 at greeting, claim and turn; `chat.asked() == 0 and chat.port.sent == []`).

AC 7: `[int]` `test_a_draft_chat_leaves_the_versions_and_the_live_pointer_as_they_were PASSED` (versions, history, next_version, live unchanged; rollback 404; SQL `23503`); `test_a_draft_is_in_no_history_picker_list_playground_or_version_number PASSED`.

AC 8: `[int]` `test_another_business_s_user_can_do_nothing_with_a_draft PASSED` (start, read, send: 404 with one body equal to a missing chat's; rows unchanged, no model request).

AC 9: `[look]` viewer and operator: `OBS viewer options [ 'גרסה 1 (החיה)' ]`, never published `pickers 0`, `API start draft ... answered 403`, `API read owner draft ... answered 404`, `page of owner draft: gone 1 composer 0`, `version chat replies 2` (same lines for operator). Administrator made viewer with the draft chat open: `OBS demoted: notice השיחה הזאת לא קיימת יותר. ... events 8 -> 8`. `[int]` `test_only_an_owner_or_an_administrator_uses_a_draft_chat[operator] PASSED`, `[viewer] PASSED`.

AC 10: `[look]` `OBS not ready he ... צריך להוסיף לפחות שירות אחד. | צריך למלא שעות פעילות ליום אחד לפחות. | לשירותים | לשעות הפעילות`, `OBS rows [] [ '0' ]` (no snapshot, no chat); "פרסום" shows the same two sentences and links; with a service only, just the hours line; en the same. `[int]` `test_a_draft_that_cannot_be_published_opens_no_chat_and_stores_nothing[services-no_services] PASSED`, `[business_hours-no_weekly_hours] PASSED` (409 `draft_not_ready`).

AC 11: `[int]` `test_a_draft_start_that_is_wrong_or_fails_leaves_nothing PASSED` (422; failure after the draft was stored leaves no rows; `model_overloaded`). `[look]` draft and live print the same: `model failure 1 retry 1`, `network failure alert ההודעה לא נשלחה. נסו שוב בעוד רגע. ...`; a blocked start: `OBS start network failure השירות לא זמין כרגע. נסו שוב בעוד רגע.`

AC 12: `[int]` `test_a_business_that_never_published_tries_its_draft PASSED` (unchanged draft: 201 `version` 1, snapshot rows equal before and after). `[e2e]` 7: the page shows `draftSame` for version 2 and no draft mark.

AC 13: `[int]` `test_draft_chats_spend_the_playground_s_daily_cap PASSED` (`budget_exhausted`, `rig.model.requests == []`).

AC 14: `[int]` `test_an_owner_s_draft_chat_books_for_a_business_that_never_published[demo] PASSED`, `[our own diary] PASSED` (one booking each); `test_the_job_starts_a_simulation_chat_on_a_draft_the_playground_cannot_read PASSED` (playground read of it: 404). Booking through the app's routes; the booking screen on a draft chat was not a separate browser journey.

AC 15: `[look]` live preselected (`OBS picker  [ 'טיוטה', 'גרסה 1 (החיה)' ]`, button "על גרסה 1"), none live: `picker draft`. Keyboard only, he and en: `tab to picker`, `arrow up ... = draft`, `tab BUTTON שיחה חדשה על הטיוטה / New chat on the draft`, Enter, `composer focused, description: Chat on the draft Draft ... start a new chat` (he alike); errors are in `- alert:` in the accessibility tree and Tab goes to "לשירותים" / "Go to services". Screen reader: checked through the accessibility tree only; no screen reader program was used.

Also tried (not in the brief): a double click on "new chat" opens one chat (`draft` row count 1 -> 2); Back from "סקירה" returns to the draft chat with its 3 entries and "טיוטה" picked. Start in progress: button "פותחים שיחה…", picker and button disabled.
Seen: a demoted member's notice still offers "שיחה חדשה על הטיוטה" (the button was not pressed); a never-published owner's empty card says "בחרו גרסה" with only "טיוטה" to pick (UX 4).
Definition of done, open: the draft-start limit (30 per 10 minutes) is a constant in `core/rate_limit.py`, not a setting in `settings.py` and `.env.example`; CI on the pushed head 11f667a was still running (ce865db, task file only, is not pushed).

---

## Outcome — written by the orchestrator

- Pull request: #236, merged before #228 (T353) on the owner's word. No migration, no paid run, no prompt or tool change.
- Left as it is: the notice a member sees when their role is taken away in the middle of a draft chat says the chat is gone.
- In a salon on our own diary, the booking questions and who is free are read as they are now, also in a draft chat (T352).
- The product plan's §8.3 still says a conversation pins the published snapshot; the owner decides that line.
- Added to `BEFORE_PILOT.md`: kept drafts, in "Deleted details in old versions".
- Waits for the owner, stops nothing: the Hebrew (T368-3).
- Docs, rules or skills changed because of what we learned: none.
