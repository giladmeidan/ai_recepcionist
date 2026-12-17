# T321 — Block a contact in "שיחות"

| | |
|---|---|
| Phase | 4 — Pilot (written early: before the first real salon, after T309 and T318) |
| Track | `full` |
| Tags | `schema` `security` `ui` |
| Depends on | T309 (the screen, merged), T320 (the claim's decision, merged); T325, T318 merged |
| Branch | `task/T321-block-contact` |
| Status | see `tasks/BOARD.md` |

## Brief — written by `planner`

### Goal
On "שיחות" an owner or administrator blocks a customer who abuses the salon's WhatsApp: her messages are still stored and readable, but nothing answers her, nothing is sent to her and no model, tool or job runs for her, until they unblock her; every block period is kept with its reason, times and actors. It ends the two open holes T309 and T320 left for it (a paused or stopped flood that grows turns for hours) before the pilot's exit criterion puts real customers on the number. Source of scope: [protection plan](../docs/plan/whatsapp-protection-plan.md) §2.2, §2.4, §3 check 1, §4 (row, "Block history", T321 criteria 1–8), O4.

### Questions for the owner (work starts on every recommendation; each changes one rule or one criterion)
- **Q1 S3 and the playground.** Narrowing the `handoffs` insert policy to owner, administrator and the job role (agreed) also refuses a handoff an operator or viewer triggers in "שיחת ניסיון": the playground's tool writes as the signed-in user, and every role may chat there (`test_every_member_role_can_chat_over_http`). **Rec:** narrow it for WhatsApp chats only (the only handoffs that pause anyone); a playground chat keeps any member. Alternative: narrow everywhere, and an operator's test handoff becomes a refused tool.
- **Q2 Where a blocked customer is listed.** **Rec:** only under the new filter "חסומים" (with the badge), out of "הכול", "ממתינות לך", "שאלה ללא מענה" and their counts, so a spammer never climbs your list; her chat shows the badge. Alternative: stay in "הכול" with the badge, moving up with each message.
- **Q3 What is in flight when you block.** **Rec:** a turn already running finishes and its one reply is sent; from then on nothing: a queued job, a T320 throttle wait, a staff-reply job and a paused chat all answer nothing and write no silent record; messages waiting unanswered when you block are never answered (you read them as "held"). Alternative: also stop a running turn's reply before its first part.
- **Q4 Your own replies to a blocked customer.** **Rec:** refused while blocked (reply and "השתלטות" answer 409 `contact_blocked`; "החזרת השיחה למזכירה" still works); a reply written before the block and not yet sent is not sent (`failed`, `contact_blocked_at_send`, shown as such). Alternative: you may still write to her.
- **Q5 The reasons (optional, a fixed list, no free text).** **Rec:** `spam` "ספאם או הודעות חוזרות", `abuse` "הטרדה או שפה פוגענית", `not_a_customer` "לא לקוח של העסק", `other` "אחר"; none chosen is allowed. Unblocking asks no confirmation and no reason.
- **Q6 The rest stays as it is.** **Rec:** blocking cancels no booking and removes no handoff (cancel is not built); after an unblock today's rules apply (a chat still paused stays paused). Any member reads the badge, the history and the held messages (today's read rule, BEFORE_PILOT "Who may read chats"). Already settled, not asked again: block by contact, never by phone (plan §2.2), and the claim re-checks for jobs queued before the block (plan criterion 3).
- **Hebrew drafts** (approve or edit; `en` is the builder's): "חסימת איש קשר"; dialog "לחסום את איש הקשר?" / "ההודעות יישמרו ותוכלו לקרוא אותן, אבל המזכירה לא תענה ולא יישלח שום דבר למספר הזה. לא תישלח הודעה על החסימה." / "סיבה (לא חובה)" + Q5's four + "בלי סיבה" / "חסימה" / "ביטול"; badge "חסום"; "ביטול חסימה"; filter "חסומים", empty "אין אנשי קשר חסומים."; "היסטוריית חסימות", "נחסם {date} · {who} · {reason}", "החסימה בוטלה {date} · {who}", "חסימה פעילה" ({who}: "אתם", else "משתמש אחר בעסק": no member names exist); "הודעות שהתקבלו בזמן חסימה", "לא נענתה: איש הקשר חסום"; "לא נשלחה: איש הקשר חסום"; refusal "איש הקשר חסום. כדי לכתוב לו צריך לבטל את החסימה."; "רק בעלים או מנהל יכולים לחסום"; status "איש הקשר נחסם" / "החסימה בוטלה".

### In scope
- **One migration** (after `20261217130001`): `contact_blocks`, one row per block period, never deleted (plan "Block history"): key `(business_id, id)`, the contact by `(business_id, contact_id)` FK, `reason` (null or Q5's codes), `source` (`manual` only), `blocked_at`/`blocked_by` set by the database (a writer cannot choose them), `unblocked_at`/`unblocked_by` both null or both set, unblock not before block; a partial unique index: one open block per contact. RLS forced; every member SELECTs; INSERT owner/administrator naming themselves; UPDATE of the two unblock columns only, only on an open row, only by owner/administrator naming themselves at the transaction's time; no DELETE for any role (rows go with the business by cascade); `aibos_job` SELECT only. **No trigger:** the plan's "a trigger refuses any other update" cannot pass self-check rule T6 (no trigger on a tenant table) or `.claude/rules/database.md`; a column UPDATE grant plus an UPDATE policy that sees only open rows (the `booking_claims` and `billing_subscriptions` pattern) gives the same guarantees. Rejected, simpler-looking: a second append-only `contact_unblocks` table (it cannot hold "one open block" in the database). Also **S3**: the `handoffs` INSERT policy for `authenticated` narrowed per Q1.
- **Hold, not answer** (one rule, under the contact's advisory lock): the webhook still stores every message of a blocked contact but queues no job (plan §2.4; `Outcome` counts them, nothing else is logged); the claim (`turn._claim`) checks the block first, before the open-turn wait, the pause, `protect` and the non-text line, and answers nothing (one `channel.message_skipped` audit, reason `contact_blocked`, ids only); after an unblock, a message that arrived while blocked or was waiting when the block was placed is never answered, also through a retry or `recover`. A derived rule, no write to `channel_messages` (ADR-032 decision 3): e.g. the claim reads only messages received after the contact's latest unblock. The staff round sends nothing to a blocked contact (Q4).
- **Service and routes** (in `channels`, a new `blocks.py`; routes in `inbox_routes.py`, already in `app.py`): block (optional reason) and unblock from a WhatsApp chat the caller can read, under `/v1/businesses/{business_id}/conversations/{conversation_id}/…` like T309's, so a playground or simulation chat is 404. Owner and administrator only (service and database). Both take the contact's lock; a repeat changes nothing and answers 200 with `repeat: true` (no idempotency key needed); each real change writes `contact.blocked` / `contact.unblocked` (block id, contact id, reason code). Reply and take-over refuse 409 `contact_blocked` (Q4).
- **Reads:** the list row says `blocked`; a filter `blocked` and a `blocked` total (Q2). The detail returns the current block, the contact's block history newest first, and her held messages (time, kind, text), each bounded by `INBOX_DETAIL_LIMIT`. `make contracts`.
- **Screen** (no canvas exists for blocking; it follows "שיחות as built"): "חסימת איש קשר" in "פרטי שיחה" (customer fold; the dialog below 1360 px), keeping the chat header's one control; the confirmation dialog with the reason list; the badge on the list row and the chat header; "ביטול חסימה"; the filter "חסומים" with its count; the history fold; the held messages in the chat's timeline, marked; the reply box and "השתלטות" hidden while blocked; the refusal words. `he` and `en`; owner/administrator controls only.
- **Docs:** ADR-043 (one row per block period without a trigger; checks at the webhook and the claim; held messages are never answered late), overview §3 channels row, §5 (f), glossary "Blocked contact"; design README "שיחות as built"; runbook `whatsapp-simulator.md` (the owner's try); plan §4 note (trigger replaced, T6).

### Out of scope
Blocking by a typed phone number, or a contact that never wrote; a reputation across businesses; automatic or temporary blocks; Meta's own block API (a call that tells WhatsApp, and needs `docs/references` first); any message telling the customer; deleting or exporting messages (retention, pilot); owner notifications (T407); cancelling bookings; staff_replies' other policy gaps and the per-chat reply cap (BEFORE_PILOT T309 `security` N1, N3, R5); usage and cost (T322); any prompt, tool, eval or cassette change; `scripts/`, `Makefile`, `.env.example`, settings (none needed).

### Steps (each a commit; the touched checks green; integration, tenant-isolation and e2e run in CI only: no Docker here)
1. Migration, S3, REGISTRY and self-check pins, schema and isolation tests (red first), ADR-043. 2. Hold in the webhook, the claim and the staff round. 3. Service, routes, reads, refusals, `make contracts`. 4. Screen, strings, vitest, e2e. 5. Docs, the owner's try in the runbook.

### Acceptance criteria (U unit · I integration · T tenant isolation · R route · W web vitest · E e2e · S owner, local)
1. I: the table as In scope says, read from the catalog; `make tenant-isolation`'s self-check passes with it (no trigger, pinned policies, `aibos_job` SELECT only).
2. R+I (plan 5): block (reason `spam`), unblock, block (no reason), unblock: two rows with their reasons, times and actors; four audit events, ids and codes only; the detail lists both periods, newest first.
3. I (plan 6): at the database, as owner: UPDATE of an unblocked row matches 0 rows; changing an open row's `contact_id`, `reason`, `blocked_at` or `blocked_by`, and any DELETE, are refused; unblocking as another user or at another time is refused; a second open row is refused. As `aibos_job` and as the `aibos_api` login: INSERT, UPDATE, DELETE refused.
4. R (plan 7): block an already blocked contact: 200 `repeat: true`, no row, no audit; unblock one not blocked: the same.
5. R+I (plan 8): operator and viewer 403 on block and unblock, and their direct INSERT/UPDATE refused by the policy; another business's member, a non-member, a playground or simulation chat: 404; an unknown reason: 422.
6. I (plan 2): a blocked contact's text, tap, voice note and picture through the signed webhook: all stored, no job queued; even if a job runs: no `llm_calls`, `tool_invocations`, `conversation_events` or outbound row.
7. I (plan 3): stored and queued, then blocked, then the job runs: nothing answered or written but the one audit; the same for a T320 throttle wait and a staff-reply job (the reply `failed`, `contact_blocked_at_send`, not sent).
8. I (plan 4): after unblock the next message is answered once, and its turn's `sources` hold no message that arrived while blocked or was waiting at the block; a job retry and `recover` answer none of them either.
9. I: a message racing a block, both orders through the contact's lock (as T309's M3): answered before the block or held, never both, never lost from the detail; a turn running at the block sends its one reply (Q3).
10. I (BEFORE_PILOT T309, T320): a paused chat, then a block, then 60 messages: no new turn or event; a T320-stopped contact flooding after a block: no new silent record.
11. T (plan 1): blocked in A, a contact of B with the same BSUID writing to B is answered; B's member reads and changes none of A's blocks (404 on the routes, nothing at the database); `REGISTRY` and the job matrix include the table.
12. R: reply and take-over on a blocked chat: 409 `contact_blocked`, nothing written; resume still works.
13. R: filter `blocked` lists only blocked contacts with `blocked: true`; per Q2 they are absent from `all`, `paused`, `unanswered` and those totals; unblocked, she is back in `all`. The detail returns the block, the history and the held messages, any member, bounded.
14. I (S3, per Q1): an operator's and a viewer's direct INSERT into `handoffs` for a WhatsApp chat is refused; owner, administrator and job allowed; an operator's playground handoff still works (or, if strict, is a refused tool); T309's take-over and the contact-limit handoff still pass.
15. I: captured logs and every new audit payload hold no customer text, phone or BSUID.
16. W: the dialog (reason optional), badge, filter with count, history, held messages, refusal and delivery words, `he` and `en`, no hard-coded string; operator and viewer see no block control.
17. E (`tests/e2e`, seeded through the webhook as T309's spec): the owner blocks with a reason, sees the badge and "חסומים"; the customer writes, the message shows as held and nothing is sent on the fake port; unblock; the history shows the period; a viewer sees no control; 1440 and 375 px (no sideways scroll).
18. `make contract-check` green; the PR's CI `verify` (all ten legs) and `e2e` green.
19. S (the one owner-local criterion): `make start`, `make whatsapp-sim`, block her in "שיחות", send three messages and a voice note: nothing arrives in the sim, all four show as held; unblock; the next message is answered. Evidence in `tasks/evidence/T321/`. Needs the migration applied locally (`pnpm exec supabase --agent no migration up`).

### Files likely touched
- `supabase/migrations/<ts>_contact_blocks.sql` (new); `docs/decisions/ADR-043-*.md` (new), `docs/decisions/README.md`
- `apps/api/src/aibos_api/modules/channels/{blocks.py (new),webhook.py,inbox.py,turn.py,outbox.py,staff.py,chat_state.py,inbox_reads.py,inbox_routes.py,__init__.py}`, `apps/api/src/aibos_api/modules/audit/service.py`; `receptionist` none expected
- **Shared, flagged:** `apps/api/src/aibos_api/core/errors.py` (two codes, additive; parallel T051 edits `core`), `apps/web/messages/{he,en}.json` (additive in `Conversations`; parallel T038 may add strings)
- `packages/api-contracts/*` (generated)
- `apps/web/src/components/conversations-{screen,details,parts,controls}.tsx`, `conversations-screen.test.tsx`, `apps/web/src/conversations/{actions,view,constants}.ts` (+ tests), `apps/web/src/chat/failure.ts` (+ test and its catalogue copies)
- `tests/integration/{test_contact_blocks.py (new),test_channel_tables.py,test_job_role.py,test_whatsapp_webhook.py,test_conversations_inbox.py,test_whatsapp_staff_delivery.py,test_receptionist_routes.py}`, `tests/tenant-isolation/{conftest.py,test_isolation_matrix.py,test_job_isolation.py,test_schema_self_check.py,test_webhook_isolation.py}`, `apps/api/tests/{test_channels_inbox.py,test_audit.py,test_import_boundaries.py}`, `tests/e2e/conversations-block.spec.ts` (new), `tests/e2e/support/*`
- `docs/architecture/overview.md`, `docs/design/README.md`, `docs/runbooks/whatsapp-simulator.md`, `docs/plan/whatsapp-protection-plan.md`

### Tests
- Unit: reason validation, the list filter and totals, the held-message rule, the web pieces. Integration (throwaway database, scripted model, fake port, rows aged as `test_whatsapp_turn.py`): 1–10, 12–15. Tenant isolation: 1, 3, 11. Routes: 2, 4, 5, 12, 13. Web: 16. E2E: 17. No eval or replay change: no prompt or model behaviour changes; the cassette replays must pass untouched.

### Review panel
- `reviewer`: brief met, scope, the hold rule's one place in the claim, the module map (`channels` owns the table), simplicity.
- `security-reviewer`: tagged `security`; a new role-gated table and policies without a trigger, S3, tenant isolation on new routes, no message to a blocked contact, no PII in audit or logs.
- `qa-reviewer`: tagged `schema` and `security`; every criterion and race (block vs. message, vs. queued job, vs. running turn) has a test that would fail.
- `ux-reviewer`: tagged `ui`; the dialog, badge, filter and history against "שיחות as built" and the design system, RTL, 375 px, focus after block/unblock, accessibility.

### Risks, invariants and what to read first
- A message held while blocked answered after the unblock (criterion 8), or a fixed line slipping out: the block must sit before every sender in the claim (T309's lesson with `_outgoing`). A worker or webhook on older code (gotchas) ignores the table until it restarts.
- The policies replace the plan's trigger: an UPDATE policy that is not limited to open rows, or a table-wide UPDATE grant, lets history be rewritten (criterion 3).
- S3 breaks the playground for non-owners if done literally (Q1); the self-check's pinned policies change.
- Invariants 1, 2, 3 (new table, role policies, no service role), 13 (audit in the same transaction), 14 (strings), 15 (`receptionist` imports no channel code), 16 (a retry never sends).
- Read first: plan §2–§4 and O4; T309's and T320's briefs and build logs; ADR-019, 020, 022, 031 (3, 4), 032 (3, 6), 042; the docstrings of `channels/{webhook,inbox,turn,chat_state,staff}.py`; `.claude/skills/db-migration/SKILL.md`, `.claude/rules/database.md`; `docs/process/gotchas.md`; `docs/design/README.md` ("שיחות as built"; no screen file covers blocking), `docs/design/screens/Calls.dc.html`, `docs/design-system.md`.

### Owner approval
Needed: tagged `schema` and `security`; Q1 changes the agreed S3 wording and Q2–Q4 set policy · Given on: 2026-12-17 (relayed by the orchestrator): approved as written with every recommendation (Q1 WhatsApp chats only, the playground keeps any member; Q2 only under "חסומים"; Q3–Q6 as recommended), every Hebrew draft as written, the trigger deviation (column grant + policy, ADR-043) accepted, the additive edits to `core/errors.py` and `messages/{he,en}.json` accepted (T051 also edits the messages files; the orchestrator merges both sides).

---

## Build log — written by `builder`

### Step 1 — migration, S3, pins, isolation tests, ADR-043 (builder, 2026-12-17)
- **Built:** `supabase/migrations/20261217140000_contact_blocks.sql` (one file, as T309's, so the job role's SELECT is in it): `contact_blocks` (key `(business_id, id)`, FK `(business_id, contact_id)` to `contacts`, reason null or the four codes, `source` = `manual`, pair and order checks, `isfinite`), a partial unique index (one open per contact), INSERT grant on `business_id, contact_id, reason` only, UPDATE grant on `unblocked_at, unblocked_by` only, no DELETE, policies select (member) / insert (owner or administrator, `blocked_by = auth.uid()`) / update (open rows only; check: `unblocked_by = auth.uid()` and `unblocked_at = now()`), `aibos_job` SELECT only. **No trigger** (T6; ADR-043 decision 3). S3 per Q1: `handoffs_insert` now asks owner or administrator when the chat's channel is `whatsapp`; any member elsewhere.
- **Tests:** REGISTRY entry + `IsolationEntry` fields `bump`, `own_split`, `own_prepare` (a block names a contact no user can make: the insert's positive control commits the business, `postgres` makes the contact, then the block). Self-check pins (`COLUMN_GRANT_TABLES`, `PINNED_POLICIES`/`_SETS` for `contact_blocks` and the new `handoffs_insert`, `JOB_GRANTS_T321`, fact `blocks`), `JOB_HOLDS`, `test_job_role.py` (`_OWN_TABLES`, the file in `T206_SUFFIXES`, the narrowed `handoffs_insert` left out of the baseline comparison, `T321_SELECT`). New: `tests/integration/test_contact_blocks.py` (catalog read, checks, one open per contact, cascade) and `test_only_an_owner_or_an_administrator_blocks_or_unblocks_a_contact` in the matrix (criteria 3, 5 at the database, 14: every role, column grant, closed row final, wrong user or time, delete, S3 on a WhatsApp and a playground chat). Covers criteria 1, 3, 5 (database half), 11 (table half), 14.
- **Decisions:** migration dated 20261217140000 (after `...130001`). `ADR-043` written. The brief's "one migration" holds (S3 and the table are one file).
- **Deviations:** none from the brief. Plan section 4's "trigger refuses any other update" is replaced as the brief says (plan note is step 5).
- **Ran (no Docker here):** the harness was pointed at a plain Postgres 16 started by hand (all 47 migrations apply; a fake `docker` and two patched fixtures, outside the repo). On throwaway databases: `test_contact_blocks.py` 5 passed (5 failed with the migration removed: red first, shown once); matrix `-k "throwaway and (contact_blocks or blocks_or_unblocks)"` 12 passed; `test_job_isolation.py -k throwaway` and the self-check `-k throwaway` all pass but two that fail on that Postgres only (Supabase's `extensions` schema, S1); `test_job_role.py` baseline and ACL tests pass. `ruff check`, `ruff format --check` (whole repo), `mypy` on the new test file, `lint-imports` (26 kept) green.
- **Not run:** `make tenant-isolation`, `make integration`, `make verify`, the HTTP route cases (need Supabase Auth), the `real` target, eslint/prettier/web (nothing changed there). CI runs them.
- **Open:** the `real` database needs the migration in the merge window (`absent_on={"real"}` is on the entry; remove it then).

### Step 2 — the hold in the webhook, the claim and the staff round (builder, 2026-12-17)
- **Built:** `channels/blocks.py` (reads only: `is_blocked`, `open_block_sql`, `received_after_unblock_sql`; step 3 adds the service). **Webhook:** under the contact's lock, a contact with an open block is stored and woken never (`Outcome.held`). **Claim:** the block is read first (after the lock, before `_LOAD`, the open-turn wait, the pause, `protect` and the non-text line); it returns nothing, writes no event and writes ONE `channel.message_skipped` (`contact_blocked`, keys `channel, contact_id, reason`) when something waited. **Staff round:** `_claim_staff` writes the reply's row `failed` with `contact_blocked_at_send` and one audit event, sends nothing. **`recover`** sends nothing to a blocked contact.
- **Decisions:** the held rule is derived: `inbox.read_unanswered` leaves out what was received before the contact's latest `unblocked_at` (no write to `channel_messages`, ADR-032), so an unblock, a job retry and `recover` answer none of it. A turn claimed before the block finishes and its one reply is sent (Q3); `recover` of a lost send does not (nothing is sent after a block). The audit is written only when messages were waiting, so an empty job leaves no noise.
- **Tests (written before the code, red without it, shown once):** `tests/integration/test_whatsapp_blocks.py`, 16 cases, each with an unblocked control: criteria 6 (webhook: text, tap, voice note, picture stored, no job, B with the same user id still woken; claim: no model, tool, event or send), 7 (queued-then-blocked, T320 wait, staff reply, `recover`), 8 (one answer after the unblock, sources hold only her new message, retry and `recover` skip the held ones, two block cycles), 9 (a turn running at the block sends its one reply; a message racing a block in both orders under the contact's lock), 10 (60 messages to a paused chat; a limit-stopped contact's flood), 15 (no text, phone or user id in the audit or the log). `Outcome.held` is counted.
- **Deviations:** none. Criterion 9's race against the real block ROUTE and the `contact.blocked` audit are step 3 (the block here is a row written as `postgres`, under the same lock).
- **Ran (no Docker; plain Postgres 16 as in step 1):** `test_whatsapp_blocks.py` 16 passed (12 failed with `apps/` stashed); `ruff`, `mypy apps/api/src`, `lint-imports` (26 kept) green; `pytest apps/api/tests -k "channels or webhook or inbox or turn"` 978 passed. Neighbouring suites: see the report.
- **Not run:** `make integration`, `make tenant-isolation`, `make e2e`, the route tests that need Supabase Auth. CI runs them.

### Step 3 — the service, the routes, the reads and the refusals (builder, 2026-12-17)
- **Built:** `channels/block_actions.py` (block and unblock: owner/administrator, the contact's lock, a repeat is 200 `repeat: true` and writes nothing, one `contact.blocked`/`contact.unblocked` audit event with the block id as target and `contact_id`, `conversation_id`, `reason` code in the payload), `POST .../conversations/{id}/block` (optional `{"reason"}`) and `.../unblock`, always 200. Reply and take-over: 409 `contact_blocked` first (a retry of a stored reply is still that reply); resume unchanged. Reads: `blocked` on list rows and in `totals`, filter `blocked`, blocked contacts out of `all`/`paused`/`unanswered` and their totals (Q2); the detail has `blocked`, `block`, `block_history` (newest first), `held_messages` (oldest sent first, the newest `INBOX_DETAIL_LIMIT`), derived: unanswered by `inbox.NOT_TAKEN_SQL` (extracted, the claim's own predicate) and blocked now or received before her latest unblock. New: `ErrorCode.CONTACT_BLOCKED`, two audit actions and the target `contact_block` (format-checked column, no migration). `make contracts` done (see Ran).
- **Decisions / deviations:** the service is in a new `block_actions.py`, not `blocks.py` (`blocks.py` is imported by the claim's readers that `chat_state` imports: a cycle). One error code, not two (a reason is 422 `validation_error`). `*_by_you` flags, no member names.
- **Tests (red first):** `tests/integration/test_contact_block_routes.py`, 19 cases: criteria 2, 4, 5 (route half), 9 (the race through the real route in both orders, a turn running at the block), 12, 13, 15. T309's two total assertions gained `blocked: 0`.
- **Ran (no Docker; plain Postgres 16 and a stub token check in the scratchpad, outside the repo, so the route tests DID run):** route file 19 passed; `test_conversations_inbox` 40, `test_whatsapp_blocks` 16, `test_whatsapp_turn` and `test_whatsapp_webhook` passed; `apps/api/tests` 5080 passed, 3 failed that are this machine's (an HTTPS call the proxy refuses; two read my exported `CONNECTION_CREDENTIALS_KEY`, pass without it); `ruff check`/`format`, mypy, `lint-imports` (26 kept) green. `pnpm` could not install, so `contracts.generate` ran with `openapi-typescript@7.13.0` (the pin) from `npm` in the scratchpad: `contract-check` in sync.
- **Not run:** `make integration`, `make tenant-isolation`, `make e2e`, `make verify`, eslint, prettier and web tsc (no node_modules; web fixtures cast their rows, so the new fields should not break them). CI runs them.

### Step 4 — the screen, strings, vitest, e2e (builder, 2026-12-17)
- **Built:** on "שיחות": `BlockControl` (customer fold of "פרטי שיחה", panel and phone dialog; owner/administrator only via `manage`): "חסימת איש קשר" opens a dialog with the four reasons and "בלי סיבה" chosen, then "ביטול חסימה" in the same place; a status line takes the focus (the pressed button is gone). Badge "חסום" on the row (instead of "ממתינה לך") and the chat header; fourth tab "חסומים" with its count (the tabs wrap), its empty state, and "הכול" empty with blocked contacts links to them; a blocked chat has a notice in place of the box, no "השתלטות" (resume stays), a status box with the badge instead of "הפעולה הבאה", an open customer fold; folds "היסטוריית חסימות" and "הודעות שהתקבלו בזמן חסימה"; held messages in the timeline with "לא נענתה: איש הקשר חסום"; a staff reply `contact_blocked_at_send` says "לא נשלחה: איש הקשר חסום". Server actions `blockAction`/`unblockAction`, `blockContact`/`unblockContact`, filter `blocked`.
- **`failure.ts` (shared with T051):** only `contactBlocked` in `RefusalKind` and `contact_blocked` in `CHAT_REFUSAL_OF`. `FailureCode` did not change (a staff reply's error code is a plain string). The two catalogue copies `Playground.refusal`/`Setup.refusal` got `contactBlocked` (the approved refusal line; `RefusalKind` keys are typed there), and `failure.test.ts` its mapping row.
- **Decisions:** `Fold` keeps itself open once asked to (a lifted block must not fold away its own status line); the details fold opens when blocked; `FILTERS` gained `blocked`. e2e: `whatsapp_customer.py` takes an optional `nonce` (a second message of one customer has a new id; each call is a new process).
- **Tests:** vitest 61 cases in the screen test (9 new, he and en), `view`, `actions`, `api/conversations` (block/unblock, 409 `contact_blocked`, a chat without the block fields is an error), `failure`; `tests/e2e/conversations-block.spec.ts` (criterion 17, 1440 and 375, nested dialog, viewer, held, unblock, history, answered once).
- **Ran (no Docker):** `pnpm install`; web `vitest run` 169 files, 4880 passed; `pnpm run typecheck` (web), `tsc` on `tests/e2e`, `eslint --max-warnings 0 .`, `prettier --check .`, `next build`: green; `ruff` on the touched Python. Screenshots of the static markup in headless Chrome (1440, 375; scratchpad) only.
- **Not run:** `make e2e` (the new spec has never run: CI only), `make verify`. **New `en`:** all strings of `Conversations.block.*`, `list.blocked`, `list.emptyBlockedTitle`, `delivery.contactBlockedAtSend`, `refusal.contactBlocked`, `refusal.blockForbidden`, and the two `refusal.contactBlocked` copies. **Hebrew beyond the drafts (for the owner):** only the two pending labels "חוסמים…" (block) and "מבטלים…" (unblock); "בלי סיבה" is the draft's.

---

## Review — one round

### Code — `reviewer`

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
