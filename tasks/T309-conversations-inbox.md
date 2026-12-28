---
id: T309
title: "שיחות": every WhatsApp conversation; a handoff pauses her, the owner answers and gives it back
group: phase-3
track: full
tags: schema, security, ai, ui
depends: T315 (done); built on T320, T323, T324 (merged)
touches:
status: done
lane:
branch: task/T309-conversations-inbox
pr: 165
done: 2026-12-17
waits:
spend:
---
# T309 — "שיחות": every WhatsApp conversation, and taking over after a handoff

| | |
|---|---|
| Phase | 3 — Receptionist that books, on WhatsApp (MVP) |
| Track | `full` |
| Tags | `schema` `security` `ai` `ui` |
| Depends on | T315 (done); built on T320, T323, T324 (merged) |
| Branch | `task/T309-conversations-inbox` |
| Status | see `tasks/BOARD.md` |

## Brief — written by `planner`

### Goal
On "שיחות" the owner sees every customer's WhatsApp conversations, grouped by customer, each with its outcome, messages taken, handoffs, bookings, leads, unanswered questions, failures and model cost (AN-1, AN-2). A handoff on WhatsApp pauses her on that chat; the owner answers the customer from the inbox, inside the 24-hour window, then gives the chat back (WF-3; phase plan Q5). This serves exit criterion 4 (a handoff that doesn't pause her, or a message nobody can read, is not a safe ending) and closes BEFORE_PILOT T320's "אעביר אותן לצוות" promise.

### Questions for the owner (work can start on every recommendation; Q1, Q4 and Q5 change a policy or one criterion)
- **Q1 Who may reply, resume (and take over).** **Rec:** owner and administrator only, checked by the service AND by the insert policies (as T303's credentials; T321's block is the same). Alternative: operators too.
- **Q2 What she knows after a resume.** **Rec:** the customer's next message starts a NEW chat on the version live then, so she never sees your replies or what was written during the pause (no prompt change, no re-recorded cassette). Rejected for now: the same chat with your replies in her history (a prompt version, re-recordings, eval work; a later row if you want it).
- **Q3 If you never resume.** **Rec:** the pause lasts until you resume OR until the chat ends by today's rule (24 h with no message from her); a customer who comes back after that is answered, and the old handoff stays on the list. By then WhatsApp lets no one reply anyway. Alternative: paused until you resume, however long.
- **Q4 The contact-limit line (T320, O2).** **Rec:** that line also writes a handoff (`contact_limit`) and pauses her like any handoff, so you can answer; she answers again only when you resume or the chat goes quiet for 24 h. This changes O2's "silence until the 24 h roll". Alternative: a handoff you only see, no pause.
- **Q5 "השתלטות".** The row says "take over"; WF-3 only pauses after a handoff. **Rec:** yes: one button pauses her on any WhatsApp chat whose window is open (a `handoffs` row, reason `owner_took_over`, same rules as a handoff). Criterion 11 is built only on a yes.
- **Q6 Your own test chats (שיחת ניסיון) in "שיחות"?** **Rec:** no; WhatsApp only. They stay on the playground.
- **Not blocking:** BEFORE_PILOT "Who may read chats": the inbox keeps today's rule (any member, a viewer included) until you decide, before real customers. BEFORE_PILOT T301 `ui` (the lead's "הצוות יחזור אליך אם יתפנה תור"): T309 changes no prompt; you word it later. The Hebrew drafts (Build log).

### In scope
- **Pause** (one rule, server-side, in the WhatsApp turn job `channels/turn.py` `_claim`, under the contact's lock): a WhatsApp chat is paused when it has a `handoffs` row and no resume. Placed after the open-turn wait, the quiet gap and the chat choice, and before the window skip, `protect` (T320), the non-text line and `begin_turn_as_job`: the batch is taken as ONE silent closed turn, new code `paused` (in `FailureCode`, `NOT_ANSWERED`, the silent lists of `_COUNTS`; `_outgoing` and `recover` send nothing for it; web `failure.ts` maps it). No model call, no fixed line, no cap or contact line, no apology. The handoff turn's own reply still goes out: that is the one time she tells the customer. A paused chat is never left for a new one because of its 40 turns (silent records do not end it); it ends only by Q3's rule.
- **Contact-limit handoff (Q4):** a contact stop with `notify` also writes a `handoffs` row (reason `contact_limit`, a fixed summary from code, never model text) and `handoff.requested` in the same transaction; none if the chat is already paused.
- **Owner reply (WF-3, phase plan Q5):** `POST` a text (1–4,096 characters, the provider's limit from `MessagingCapabilities`, no control characters except line breaks, a client key for idempotency) to a paused chat while the contact's newest inbound message is under 24 h old by the database's clock. Stored as a `staff_replies` row with an audit event (ids only) and the contact's `channels.whatsapp_turn` job queued in the same user transaction (`enqueue_from_user_transaction`; no new job kind). The worker, under the contact's lock and before its claim, sends each unsent staff reply as one text through `MessagingPort`, oldest first, at most once (outbound `channel_messages` row first, ADR-031 decision 4; `unknown` never resent), re-checks the window (past it: not sent, `channel.message_skipped` `window_closed_at_send`), and records the part in `usage_events` as every sent part is (Meta bills it). Staff replies do not count toward the contact's T320 limits. Delivery statuses move the row forward as today.
- **Resume:** `POST` by owner/administrator writes a `conversation_resumes` row and `conversation.resumed`; a second resume changes nothing. Reply, resume and take-over take the contact's advisory lock, so every customer message is either taken silently before the resume or answered by her after it, never lost or taken twice.
- **Reads** (any member, as today: "Not blocking" above): `GET /v1/businesses/{id}/conversations` (the route the product plan names), one row per CONTACT (BEFORE_PILOT T320): her label (phone masked as the canvas does, or "no number"), newest chat's time and a preview of her last message, outcome (priority: paused, handed off, booked, message taken, lead, unanswered, failed, answered), counts of each, and the model cost of her listed chats (sum of `llm_calls.cost_usd`, in USD); paused contacts first, then newest; filters "ממתינות לך" and "שאלה ללא מענה"; cursor pages of `INBOX_PAGE_SIZE` (a bounded setting, default 25, 10–100). A detail read: the chat's turns (her texts, replies, actions, failure codes, the silent `paused` records marked), the staff replies with their delivery status, the handoff (reason, summary), the chat's messages taken and leads, the contact's non-simulated bookings (T324 plan §6; from the rows, no calendar call), the pinned version, the chat's model cost, the contact's other chats.
- **No simulated row anywhere** (BEFORE_PILOT T306): no list, count, cost or summary includes a `simulated` chat, booking, handoff or their `llm_calls`; playground chats are not listed (Q6).
- **One migration:** `staff_replies` (business_id, id, conversation_id, author default `auth.uid()`, body, client key unique per chat, created_at) and `conversation_resumes` (one per chat, resumed_by, created_at): append-only by missing privilege, RLS forced, member SELECT, INSERT policy for owner/administrator (Q1), keys and foreign keys carrying `business_id`; `aibos_job` gets SELECT on both, **no new write grant** (its INSERT on `channel_messages` and `handoffs` already covers it). `channel_messages.staff_reply_id` (FK with `business_id`, unique when set): an outbound row is either a turn's part (turn, part) or a staff reply (neither); the shape check says so. Every reader of outbound rows is checked for null `turn` (`_COUNTS`, `_LAST_REPLIES`, `_CAP_TOLD`, outbox, `store.apply_status`, `usage_reads`, billing reconciliation).
- **Screen** `/businesses/<id>/conversations` ("שיחות" in the sidebar's "תפעול יומי"), Calls canvas layout: list, transcript, outcome card; paused banner, reply box with delivery states, "החזרת השיחה למזכירה", and "השתלטות" (Q5) for owner/administrator only; a window-closed notice in place of the box; empty and error states; `he` and `en`.
- **Docs:** ADR-042 (pause from `handoffs`, staff replies sent by the worker, resume is a new chat); overview §3 (owners of the new tables, routes, contracts in `pyproject.toml`) and §5 (f); design README "שיחות as built"; runbook steps in `docs/runbooks/whatsapp-simulator.md`.

### Out of scope
Call recordings, transcript export, "הוספה לסימולציות", "סימון כבעייתית", "פתיחה ביומן", voice, durations, ₪ cost (canvas parts left out); blocking (T321); WhatsApp's own cost and Meta pricing (T322); owner notifications (T407); templates or any message outside the window; pausing in the playground or a simulation; any prompt, tool text, RULES or eval-set change (the latter would take in BEFORE_PILOT T320 "next change to the WhatsApp eval set"); cancel or move a booking; who may read chats (not blocking, above); a merge of contacts.

### Steps (each leaves its checks green)
1. Migration, its schema and isolation tests, ADR-042. 2. Pause, `paused`, the contact-limit handoff, resume-as-new-chat in the job. 3. Routes (reads, reply, resume, take-over), `make contracts`. 4. Staff-reply delivery in the worker. 5. Screen, sidebar, strings, e2e. 6. Docs and the owner's try.

### Acceptance criteria (U unit · I integration on the stack, scripted model, fake port · T tenant isolation · R route · W web test · E e2e · S simulator, by the owner)
1. I: a customer asks for a person, the model calls `handoff_to_human`: its reply is sent once; three later batches make no model call, no `llm_calls` row and no outbound row; each message is in exactly one silent `paused` turn's `sources`.
2. I: while paused, a voice note, a repeated text, a message past the window and a flood past every T320 limit send nothing (no fixed, cap, contact or apology line), also through `recover` and a job retry; 60 batches stay in the paused chat.
3. I: after a resume, her next message starts a new chat on the live version and is answered; nothing written during the pause is ever answered by her.
4. I: a paused chat idle 24 h: the next message starts a new chat and is answered (Q3); the old handoff is still listed.
5. I: a contact stop with `notify`: one contact line, one `contact_limit` handoff with its audit event, the chat paused (Q4).
6. I: a handoff in the playground or a simulation pauses nothing (regression); the three cassette replays pass with no new recording.
7. R+I: an owner's reply to a paused chat: one `staff_replies` row, one audit event, one text on the fake port to the contact's id, its row `pending` → `sent` → `delivered`; the same client key again returns the same reply and sends nothing; a job retry after the send sends nothing; replies go in the order written, never between an automatic reply's parts.
8. R: reply refused 409 `not_paused` (active or resumed chat), 409 `window_closed` (newest inbound over 24 h), 422 (empty, over 4,096, control characters); 403 for operator and viewer (Q1); 404 for another business's chat, a playground or simulation chat, or a non-member. I: a window that closes between the write and the send: nothing sent, audited.
9. I: staff replies are not counted by T320's counts and are recorded once each in `usage_events`.
10. R: resume by owner/administrator writes one row and one audit event; again: no change; not paused 409; operator/viewer 403; another business 404. I: a message racing a resume is taken once, before or after.
11. R+I (only on Q5 yes): "השתלטות" writes a `owner_took_over` handoff and audit; the next batch is silent; a turn already running finishes and is sent.
12. R: the list has one row per contact, paused first, the counts and cost right for a seeded mix (booked, message, lead, unknown, refused tool, failed turn); filters and cursor pages work; a page size outside its bounds fails at load.
13. R: the detail returns everything listed under Reads, with the contact's other chats.
14. I: a simulated chat, booking, handoff and their `llm_calls` change no list, count, cost or detail; a playground chat is not listed.
15. T: the two tables in `REGISTRY` and the job matrix (SELECT only); B's member reads none of A's rows and cannot reply, resume or take over in A (404); a contact of B with A's BSUID never appears in A's list.
16. I: the self-check lists both tables as `APPEND_ONLY`; no UPDATE, DELETE or grant to `anon`, `service_role`; the insert policies refuse an operator and a viewer at the database.
17. I: captured logs and every new audit payload hold no customer or owner text, phone or BSUID.
18. W: the screen in `he` (RTL) and `en`, at 375 px and 1440 px; no hard-coded string; a viewer sees no reply box, resume or take-over.
19. E: on a seeded paused chat: "שיחות" lists it first and marked; open it; send a reply and see its status; resume and see the banner go; a viewer sees no controls.
20. S: `make start`, `make whatsapp-sim`, "אני רוצה לדבר עם בן אדם", then two more messages (silence); reply from "שיחות" (it shows in the sim window); resume; the next message is answered. Evidence in `tasks/evidence/T309/`.
21. `make contract-check` and `make verify` green; `make e2e` green.

### Files likely touched
- `supabase/migrations/<new, after 20261216170001>_conversations_inbox.sql`
- `apps/api/src/aibos_api/modules/channels/{turn.py,outbox.py,protect.py,jobs.py,router.py,__init__.py}` and new `channels/{staff.py,inbox.py or inbox_routes.py}`; `apps/api/src/aibos_api/modules/receptionist/{conversations.py,models.py,__init__.py}` and a new read module; `apps/api/src/aibos_api/modules/tools/{service.py,__init__.py}` (code-made handoff); `apps/api/src/aibos_api/modules/audit/service.py`; `apps/api/src/aibos_api/core/settings.py`; `.env.example`; `pyproject.toml` (contracts); `apps/workers/src/aibos_workers/whatsapp.py`
- `packages/api-contracts/*` (generated)
- `apps/web/src/app/[locale]/businesses/[id]/conversations/page.tsx` (new), `apps/web/src/components/{sidebar-items.tsx,conversations-*.tsx (new)}`, `apps/web/src/chat/failure.ts`, `apps/web/messages/{he,en}.json`
- `tests/integration/{test_whatsapp_pause.py,test_conversations_inbox.py}` (new), `tests/integration/{test_channel_tables.py,test_whatsapp_turn.py}`, `tests/tenant-isolation/{conftest.py,test_isolation_matrix.py,test_job_isolation.py,test_schema_self_check.py}`, `apps/api/tests/test_channels_turn.py`, `tests/e2e/conversations.spec.ts` (new), `tests/e2e/support/*`
- `docs/decisions/ADR-042-*.md` (new), `docs/architecture/overview.md`, `docs/design/README.md`, `docs/runbooks/whatsapp-simulator.md`

### Tests
- Unit: the outcome priority, the list's grouping and cursor, the page-size bounds, `_outgoing` silent for `paused`, the reply's validation.
- Integration (stack, scripted model, fake port, rows aged as `test_whatsapp_turn.py` does): 1–11, 14, 16, 17. Tenant isolation: 15. Routes: 8, 10–13. Web (vitest): 18. E2E: 19 (seed through the job path, `tests/e2e/support`). No eval run: no prompt or model behaviour changes; the replays (6) prove it.

### Review panel
- `reviewer`: brief met, scope, simplicity, the pause's place in the claim, the module map and contracts.
- `security-reviewer`: tagged `security`; a person's words now reach a customer, RLS role policies, tenant isolation on new routes and tables, the window, at-most-once send, no PII in logs or audit.
- `qa-reviewer`: tagged `schema`, `security`, `ai`; every criterion and unhappy path (lost or double message, race with resume) has a test that would fail.
- `ux-reviewer`: tagged `ui`; the new screen against the canvas and the design system, RTL, states, 375 px, accessibility.
- `eval-engineer`: tagged `ai`; no model call while paused, no prompt or tool text change, the code-made handoff's summary, cassettes untouched.

### Risks, invariants and what to read first
- A gap in the gate sends an automatic line to a paused customer: `_outgoing`'s default branch sends the apology for an unknown code, so `paused` must be handled before it (criterion 2).
- A new turn code breaks every read of its chat until it is in `FailureCode` (T320's lesson). Outbound rows with a null `turn` break any reader that assumes one.
- Residual, proposed for BEFORE_PILOT: a paused flood reaches the database's bound of 1,000 turns after about 5 hours (T321's block ends it); any member can insert a `handoffs` row at the database (existing grant; Data API off).
- Invariants 1–3 (two new tables, role policies, no service role), 8 (an owner reply is "sent" only after the port's answer), 12 (no new model call), 13 (audit), 14 (strings), 15 (`receptionist` imports no channel code: the routes that queue the job live in `channels`), 16 (a retried job never resends).
- Read first: `docs/plan/phase-3-plan.md` (Q5, row T309, §5 T309); `docs/plan/whatsapp-protection-plan.md` §3 and O2; `docs/plan/customer-context-plan.md` §6; product plan WF-3, AN-1, AN-2; ADR-019, 020, 023 (decisions 1, 4, 12), 031 (4, 5), 032 (3, 6), 037, 039; the docstrings of `channels/turn.py`, `inbox.py`, `outbox.py`; `.claude/rules/database.md`; `docs/process/gotchas.md` (migrations, a worker on older code); `docs/design/README.md` and `docs/design/screens/Calls.dc.html`; `docs/design-system.md`.

### Owner approval
Needed: tagged `schema` and `security`, and Q4 and Q5 change scope or an approved decision · Given on: 2026-12-17, all six recommendations (owner: "Approve all six"): Q1 owner and administrator only; Q2 resume starts a new chat; Q3 the pause ends with the chat after 24 h; Q4 the contact-limit line writes a handoff and pauses her (changes O2); Q5 "השתלטות" is built (criterion 11); Q6 WhatsApp chats only

---

## Build log — written by `builder`

What was built · decisions and deviations from the brief · commands run and their result lines · not
done and open questions.

### Step 1 — migration, schema and isolation tests, ADR-042 (Opus 5.5)

**Built.** `supabase/migrations/20261217120000_conversations_inbox.sql`: `staff_replies` (key `(business_id, id)`, `author_id` default `auth.uid()`, body 1-4,096 with no control character but `\n`, client key unique per chat, composite FK to `conversations`) and `conversation_resumes` (key `(business_id, conversation_id)`, `resumed_by`); both append-only by missing privilege, RLS forced, member SELECT, INSERT policy for owner/administrator naming themselves (pinned in the self-check); `aibos_job` SELECT only, no new write grant; `channel_messages.staff_reply_id` with its FK, a partial unique index and the new shape check (an outbound row is a turn's part XOR a staff reply, inbound never); indexes by conversation on `handoffs`, `messages_taken`, `llm_calls`, `staff_replies`. ADR-042 and its README row. No `handoffs` change: its reason is a code shape, so `contact_limit` and `owner_took_over` already fit.

**Deviations.** (1) The FK from `channel_messages` is `(business_id, conversation_id, staff_reply_id)`, not `(business_id, staff_reply_id)`: it also stops a row naming another chat's reply (needs `unique (business_id, conversation_id, id)` on `staff_replies`). (2) The three extra indexes (decision 8) are not in the brief; the pause reads `handoffs` in every turn, the inbox sums the other two. (3) A tab and a carriage return are refused by the body check (the brief says "no control characters except line breaks"); step 3's service must fold `\r\n` into `\n` before it writes. (4) `created_at` is not column-restricted (table-level INSERT, as `simulation_runs`): a writer can order their own replies; noted in ADR-042.

**Tests (written first, red on 42P01, then green).** `tests/integration/test_channel_tables.py` (bounds, once per client key, FK to another business or chat, the outbound shape both ways, the unique reply, the indexes); `tests/tenant-isolation`: REGISTRY entries, `JOB_HOLDS` SELECT only, self-check (`APPEND_ONLY`, `PINNED_POLICIES`, `PINNED_POLICY_SETS`, `JOB_GRANTS_T309`, facts flag `inbox`), and `test_only_an_owner_or_an_administrator_writes_a_staff_reply_or_a_resume` (operator and viewer refused by the database with the RLS message, administrator allowed, nobody writes as another user, no UPDATE or DELETE). `tests/integration/test_job_role.py`: the new file is in `T206_SUFFIXES`, its two tables in `_OWN_TABLES`, `expected_job_acl` knows `T309_SELECT`.

**Shared stack.** The migration was never applied to the shared database (still at `20261216170001`); every test builds a throwaway database. The registry entries carry `absent_on={"real"}`: remove it in the merge window's change.

**Commands.** `uv run pytest tests/integration/test_channel_tables.py -q`: 18 passed. `uv run pytest tests/integration/test_job_role.py -q`: 51 passed. `make tenant-isolation`: 1837 passed, 33 skipped (all the new tables on `real`). `uv run mypy tests/integration tests/tenant-isolation`: no issues. `make lint`: pass.

**For step 2.** Readers of outbound rows must now accept a null `turn` (`_COUNTS`, `_LAST_REPLIES`, `_CAP_TOLD`, outbox, `store.apply_status`, `usage_reads`, billing reconciliation). The job's `staff_replies` and `conversation_resumes` reads work without a new grant; the job cannot insert either.

### Step 2 — the pause, `paused`, the contact-limit handoff, resume as a new chat (Opus 5.5)

**Built.** `channels/turn.py` `_claim`: `_pause_state` (a `handoffs` row and no `conversation_resumes` row, read under the contact's lock) after the chat choice and before the window skip, `protect`, the non-text line and `begin_turn_as_job`; a paused chat's whole batch (late messages too) is ONE silent closed turn `paused`, no audit. `chat_reusable(chat, paused=, resumed=)`: a resumed chat is over, a paused one is never full (`write_closed_turn(max_turns=MAX_LOGGED_TURNS=1000)`) and ends only by the 24 h rule (Q3). `paused` is in `FailureCode`, `NOT_ANSWERED`, the `silent` list of `_COUNTS` and `_outgoing` (before the apology branch); web `failure.ts` maps it to a new `paused` word (he/en, Playground and Setup catalogues; draft wording). A contact stop with `notify` writes a `contact_limit` handoff through `tools.record_code_handoff` (re-exported by `receptionist`, since `channels` may not import `tools`): fixed Hebrew summary `CONTACT_LIMIT_SUMMARY` (draft), audit `{reason, source: code}`, same transaction. `make contracts` regenerated (new failure code).

**Decisions and deviations.** (1) `_COUNTS` and `_LAST_REPLIES` exclude staff replies with `m.turn is not null`, not `staff_reply_id is null`: same meaning by the shape check, and it reads on a database without the migration. The other readers (`_CAP_TOLD`, outbox, `store.apply_status`, `usage_reads`) already accept a null turn; `test_a_staff_reply_is_no_part...` proves all of them. (2) The existing T320 integration tests that expected her to go on after a contact stop (O2's "silence until the 24 h roll", changed by Q4) now resume the chat first, or age it 24 h: four tests in `test_whatsapp_protection.py`, same assertions otherwise. (3) `whatsapp_sim.py`'s flood summary counts distinct (chat, turn) of outbound rows: a staff reply (null turn) will count as one reply there; step 4 or 6 may want `turn is not null`. (4) Until the merge window applies the migration, a worker on the shared database fails every WhatsApp claim at `conversation_resumes` (gotchas: a worker on older/newer code).

**Tests (red first).** `apps/api/tests/test_channels_turn.py` (`_outgoing` silent for `paused`, `chat_reusable`); new `tests/integration/test_whatsapp_pause.py` (11: criteria 1 to 6, the contact-limit handoff, a silent stop writes none, the business cap writes none, the null-turn readers). Throwaway databases only; the shared one was not touched.
**Commands.** `uv run pytest tests/integration/test_whatsapp_pause.py -q`: 11 passed. Whole `test_whatsapp_{turn,protection,pause,sim,cassettes,evals}`, `test_billing_shadow`, `test_{receptionist,simulation}_cassettes`, `test_channel_tables`: 160 passed, 3 skipped, no new recording. `apps/api/tests -k "channels or tools or receptionist or ..."`: 820 passed. `make lint`, `make typecheck`, `make imports` (26 kept, 0 broken), `make contract-check`, `uv run mypy tests/integration`: pass. `vitest run src/chat/failure.test.ts`: 13 passed. Not run (last step): `make test`, `make integration`, `make tenant-isolation`.

### Step 3 — the routes: reads, reply, resume, take-over (Opus 5.5)

**Built.** In `channels` (so `receptionist` stays channel-free): `chat_state.py` (the ONE reading of "paused", "her live chat" and "window open", by the database's clock, plus the contact's lock), `inbox_reads.py` (list: one row per contact, newest chat's outcome by `outcome_of`, counts and cost over all her WhatsApp chats, paused first then newest, cursor pages of `INBOX_PAGE_SIZE`, filters `paused` / `unanswered`, totals; detail), `staff.py` (reply, resume, take-over; owner/administrator only) and `inbox_routes.py` (only `app.py` imports it; added to the `routers` contract). Routes: `GET /conversations`, `GET /conversations/{id}/inbox`, `POST /conversations/{id}/replies` (201; the same `client_key` again is 200 and the first reply), `POST .../resume` (a second one is 200 `repeat: true`), `POST .../take-over` (201). New error codes `not_paused`, `window_closed`, `already_paused`, `chat_over` (all 409); audit `staff_reply.created`, `conversation.resumed` (ids only). `INBOX_PAGE_SIZE` (10 to 100, default 25) in settings and `.env.example`. `make contracts` regenerated; web `failure.ts` maps the four codes to `unavailable` until step 5.

**Decisions and deviations.** (1) The detail is `GET /conversations/{id}/inbox`: `GET /conversations/{id}` is the playground's read (`ConversationView`) and stays. (2) The read module is in `channels`, not `receptionist` (the brief's list): it joins `channel_messages` and `staff_replies`, and `receptionist` may not import channel code. (3) "Paused" for the list and the routes also needs the chat to be her newest and not idle over 24 h (Q3), as the job's claim has it: an old handoff is `handed_off`. (4) Window = newest `handled_as turn/fixed_reply` inbound `provider_timestamp` within 24 h of the database's `now()`. (5) Outcome `failed` is a failed turn (not the silent `paused`/`duplicate`/`interrupted`) or a refused tool; both counted apart. (6) Take-over refusals: `already_paused`, `chat_over` (resumed, older than her newest, or idle over 24 h), `window_closed`. (7) The route-walk of the isolation matrix needed `RouteCase.inbox` and its own attack test; `test_import_boundaries`, `test_settings`, `test_audit` pins updated. Not here: delivery of a reply (step 4); "a turn already running finishes and is sent" is the existing handoff behaviour, not re-tested.

**Tests (written first, red on the missing module).** `apps/api/tests/test_channels_inbox.py` (27: outcome priority, cursor, page-size bounds, `.env.example`, reply validation); new `tests/integration/test_conversations_inbox.py` (33: criteria 7 R-parts, 8, 10, 11, 12, 13, 14, 17); matrix route cases for the five routes and the BSUID test (criterion 15). Throwaway databases only: the shared one is still at `20261216170001`.
**Commands.** `uv run pytest apps/api/tests/test_channels_inbox.py -q`: 27 passed. `uv run pytest tests/integration/test_conversations_inbox.py -q`: 33 passed. With `test_whatsapp_{pause,turn,webhook}`, `test_channel_tables`, `test_receptionist_routes`: 152 passed. `uv run pytest apps/api/tests packages/api-contracts -q`: all passed after the three pins above. `make tenant-isolation`: 1843 passed, 39 skipped (the new tables on `real`). `make lint`, `make typecheck`, `make imports` (26 kept), `make contract-check`, `uv run mypy tests/integration tests/tenant-isolation`: pass. `vitest run src/chat/failure.test.ts`: 13 passed. Not run (last step): `make integration`, `make e2e`.

### Step 4 — the worker sends the owner's replies (Opus 5.5)

**Built.** `turn._staff_round`, before every `_claim` of the job: under the contact's lock it reads the contact's `staff_replies` that have no `channel_messages.staff_reply_id` row, settles stale `pending` staff rows, and sends the rest through `outbox.send_staff_replies`, oldest first, one text each: row FIRST (`pending`, under the lock, `on conflict (business_id, staff_reply_id) do nothing`), port call with no transaction open, row recorded `sent` / `failed` / `unknown` (an `unknown` is never resent), `usage_events` once per `sent` row (the same `_record` as a turn's part). The window is read AGAIN at that moment by the database's clock (`inbox.newest_answerable_sql`, now the ONE definition, used by `chat_state` too). Closed: the row is written `failed` with code `window_closed_at_send`, nothing is sent, and one `channel.message_skipped` audit event (target `staff_reply`, payload `channel`, `reason`, `conversation_id`). No migration change: the job's existing INSERT and the existing status/error columns hold it. The scripts' flood summary (`CROWD_SQL`) counts `turn is not null` rows only; the window already prints any text that reaches the fake Graph port, so a staff reply shows there as a message of hers (the Graph body cannot tell who wrote it).

**Decisions and deviations.** (1) "Never between an automatic reply's parts": the step WAITS (`_Wait(poll_seconds)`, the job schedules itself again) while the chat's last turn runs (`settle_open_turn`), while that turn ended under `RECOVER_AFTER_SECONDS` ago with fewer rows than parts (or a `pending` one, none failed/unknown), and while an earlier staff row is `pending` under that age; older `pending` staff rows become `unknown` / `interrupted`. (2) A reply that fails or is `unknown` does not hold back the next one (each has its own row and status), unlike a turn's parts. (3) A reply written while paused is still sent after a resume (a person's words the customer waits for), only the window stops it. (4) `send` of a staff reply counts in `SendReport.skipped` when the window kept it back (not `TurnReport.skipped`).

**Tests (written first, red).** New `tests/integration/test_whatsapp_staff_delivery.py` (10: criteria 7 I-part, 8 I-part, 9, 17; at most once for `unknown`, a refusal and a dead `pending` row; the "between parts" case has another job run from inside the port's first send, and fails with the in-flight check removed); `test_whatsapp_sim.py` (the flood counts ignore a staff row). Throwaway databases only; the migration is still not on the shared one.
**Commands.** `uv run pytest tests/integration/test_whatsapp_staff_delivery.py -q`: 10 passed. The WhatsApp, billing, cassette and job-role integration files (18 files): 339 passed, 3 skipped (after one step-3 assertion, `queued` to `sent`, in `test_the_detail_holds_everything_the_owner_reads`: the job that took her message now sent the reply first). `apps/api/tests -k 'channels or outbox or turn or inbox or import'`: 439 passed. `make tenant-isolation`: 1843 passed, 39 skipped. `make lint`, `make typecheck`, `make imports` (26 kept), `make contract-check`: pass. Not run (last step): `make test`, `make integration`, `make e2e`.

### Step 5 — the screen "שיחות" (Opus 5.5)

**Built.** `/businesses/<id>/conversations` (sidebar "תפעול יומי", after סקירה): list (paused first and marked in words, masked `•••-NNNN` or "ללא מספר", outcome, counts, USD, filters with counts, cursor links), transcript (silent `paused` records, voice-note and late-text markers by exact equality with the fixed log lines, staff replies with delivery words), outcome card, paused banner, reply box (one client key per reply, reused on retry; 4,096), window-closed notice, "החזרת השיחה למזכירה", "השתלטות"; controls for owner and administrator only. Words for the four 409 codes: `CHAT_REFUSAL_OF` in `chat/failure.ts` (copies in the Playground and Setup catalogues, which `failure.test.ts` demands). `he` and `en`; empty, error and per-chat "gone" states.

**Decisions.** (1) Shared constants live in `conversations/constants.ts` (a client part must not import the server-only client). (2) The chat shown by default is the first row; the screen writes it into `?chat=` with `router.replace` so that a resumed chat (it leaves the top of the list) stays on screen with its "returned" banner (found by the e2e). (3) Turns and staff replies are one timeline by time. (4) A reply that is `queued` or `pending` makes the page draw again every 3 s, at most 20 times (`conversations/watch.ts`). (5) New `ConversationsIcon` in the sidebar. No route changed: `make contracts` not needed.

**e2e (criterion 19).** `tests/e2e/conversations.spec.ts`, seeded by the real path: `support/whatsapp_customer.py` posts a signed webhook (the API of `make e2e` now has the webhook on with the two committed TEST values and `CHANNEL_JOBS`); the e2e worker binds `channels.whatsapp_turn` with a FAKE messaging port and `WHATSAPP_QUIET_GAP_SECONDS=0`; its scripted receptionist hands over for "נציג". `connectWhatsapp` (admin SQL) is the one row no route writes. The spec checks 1440 (side by side) and 375 (no sideways scroll). NOT run on the shared stack (migration not applied there). Run on a THROWAWAY database with every migration: `uv run python tests/e2e/support/throwaway_run.py "-g שיחות"`: 1 passed (34.9 s); pictures in `tasks/evidence/T309`.

**Commands.** `pnpm exec vitest run` (apps/web): `make lint`, `make typecheck`, `make imports` (26 kept, 0 broken): exit 0. `make test`: 4640 passed, 1 skipped (Python); web 164 files, 4690 tests, ui 278, api-contracts 5, all passed.

**Hebrew drafts for the owner.** The whole `Conversations` namespace in `apps/web/messages/he.json` (page lead; "ממתינות לך", "שאלה ללא מענה"; the paused banner and the window-closed notice; delivery words "ממתינה לשליחה / בשליחה / נשלחה / נמסרה / נקראה / לא נשלחה / לא נשלחה: חלון ה-24 שעות נסגר / לא ברור אם נשלחה"; the reply, give-back and take-over hints; the six reasons; the four refusal words) and `Sidebar.conversations` "שיחות".

### Step 6 — the docs and the owner's try (Opus 5.5)

**Built.** ADR-042 checked against steps 2 to 5 and fixed where it had drifted: the detail route is `GET /conversations/{id}/inbox`; "paused" also needs her newest chat and under 24 h idle; a reply the window closes on at the send is a visible `failed` row (`window_closed_at_send`) plus one audit event, not a silent skip; the worker waits for a running turn so a reply never falls between her parts; a reply written during the pause is still sent after a resume; the contact-limit handoff changes O2; the module placement (`channels`, `inbox_routes` in the `routers` contract). Overview §3 (the channels row: new files, routes, the two tables), §5 (f) (pause, staff round, resume) and the glossary ("Paused chat", "Staff reply"); design README row 9 and "שיחות as built"; the simulator runbook (the owner's try for criterion 20, the migration note); `whatsapp-protection-plan.md` O2 and its contact-line note ("Changed 2026-12-17"); `book-in-playground.md` (its "no screen lists bookings" line). `CLAUDE.md`'s Commands: no command changed, left alone. `tasks/BEFORE_PILOT.md` not edited (the orchestrator's, Outcome).

**Not done, and open.** (1) The migration is on no shared database: the e2e (criterion 19) ran on a throwaway database only (`throwaway_run.py`), not `make e2e` on the shared stack; the merge window must apply it (`pnpm exec supabase migration up` from the main checkout) and remove `absent_on={"real"}` from the registry entries in the tenant-isolation tests. (2) Criterion 20 (the owner's try in the simulator, evidence in `tasks/evidence/T309/`) waits for the owner: steps are in the runbook. (3) `make integration` and `make e2e` on the whole stage, `make contract-check`, the review panel and the Hebrew approval are the merge window's and the reviewers'.
**Commands.** `make lint`: pass (ruff, eslint, prettier). `uv run pytest apps/api/tests/test_import_boundaries.py -q` (it reads the overview's module table): 124 passed. Docs only: no other stage run.

### Fix pass (Opus 5.5)

Commits: `097f0b7e` E1; `4baaabac` M1 M2 M3 M4 M6 S1 S2/R7 and the delivery QA minors; `33d51a21` R6 R8, the eval 4/5 docs and the other QA minors; `c039fdfc` M5 M7 and the UX minors; the last commit holds this log and the final checks.
- **E1** (`journey.spec.ts:150`): the real cause is the screen, not the test: with ten pages the open phone panel is taller than a 375x812 phone, so no scrim is left in view and a press "outside" lands off the page. Fix: the panel has a max height and its own scroll (`app-sidebar.tsx`), leaving a strip of the scrim. Journey spec: 1 passed on a throwaway database.
- **M1** the in-flight check returns False on a chat with no event and looks at every recent turn (`_reply_in_flight`); tests `test_a_chat_with_no_events_...` (IndexError before) and `test_a_reply_waits_for_a_handoff_turns_parts_even_after_a_silent_record` (a reply was sent between her parts before).
- **M2** `channels` may import `tools` (overview §3, contract, ADR-042); `tools/inbox_reads.py` owns every read of `handoffs`, `bookings`, `leads`, `messages_taken`, `tool_invocations` (read functions, plus two named fragments for the one aggregate query of the list); `record_code_handoff` is imported from `tools`, the `receptionist` re-export is gone. `make imports`: 26 kept, 0 broken; no SQL on those tables is left in `channels`.
- **M3** `ContactLock` holds the lock while a job and a resume (both orders) and two same-key replies are started: removing `lock_contact` fails all three (checked); each message has exactly one home. **M4** `test_a_turn_already_running_when_the_owner_takes_over_...` (model held); fails when `deliver_turn` is made to skip a paused chat (checked); ADR-042 says it. **M5** `conversations/reply-key.ts` + unit test, e2e sends a second reply (two entries, two `sent` rows, two provider ids and the two bodies); with the key never reset the e2e fails (checked). **M6** a port hook reads the row from another connection before the call (`pending|`); fails when the row is written `sent` (checked). **M7** the banner is an always-present `role="status"` region that takes the focus after a resume or take-over when the focus was lost (e2e `toBeFocused`); markup test.
- **Minors done:** S1 (surrogate: 422, was 500), S2/R7 (chat read by id; `INBOX_DETAIL_LIMIT` 20-1000 default 200 and `INBOX_BOOKINGS_LIMIT` 5-200 default 50, in settings, `.env.example`, bounds tests; the web watch's two numbers moved to `conversations/constants.ts`: the web has no setting mechanism, its limits are constants of the part that uses them), R6 and eval 4/5 (ADR and docstring), R8 (`test_the_job_the_routes_and_the_list_agree_...`: seven seeded cases, three readers; fails when the list drops its idle term), window edge at 23h59 and 24h01, the three contact-limit codes, `interrupted` in the list mix, a raising port (`unknown`/`adapter_error`, never resent), a reply written while paused sent after a resume, delivery status as a live region plus a hint when the watch stops, reply error tied to the box, the empty state names "שיחת ניסיון", filter tabs scroll.
- **Not done, disputed:** **R5** (queue the reply's job with `turn_lock_name`): the user's login has no EXECUTE on `aibos_enqueue_v2` (migration `..._enqueue_once.sql`, ADR-032: "the API login and the queue role get none"), so it needs a grant migration and pinned self-check changes; several quick replies queue several jobs, each reads what is to be done, a spare one finds nothing. Written in ADR-042 as a residual; proposed for BEFORE_PILOT. **QA "playground/simulation chat with a real contact id":** the database refuses it (`conversations_contact_channel_check`, and the bookings' foreign key ties `simulated` to the chat), so the case cannot exist; the existing test keeps the channel exclusion.
- **Commands (end of the pass):** WhatsApp, inbox, channel-table, cassette, shadow and job-role integration files: 333 passed, 3 skipped. `make tenant-isolation`: 1843 passed, 39 skipped. `make test`: 4644 passed, 1 skipped (Python); web 165 files, 4698 tests; ui 278; api-contracts 5. `make lint`, `make typecheck`, `make imports` (26 kept, 0 broken), `make contract-check` (in sync): pass. Throwaway e2e: `"-g שיחות"` 1 passed (34 s), `"-g journey:\ sign\ up"` 1 passed (12 s). `make integration` and `make e2e` on the shared stack not run (migration not there).

---

## Review — one round

One heading per reviewer. The orchestrator fills Status after the fix pass (`fixed in <commit>`, `not
fixed`, `before pilot` or `dropped`).

### Code — `reviewer` (on 45a3ea17)

| # | Severity | Where | What is wrong | Status |
|---|---|---|---|---|
| M1 | major | `turn.py` `_reply_in_flight` | crashes on a chat with no events: the contact's job is stuck for good; looks only at the last turn | fixed in 4baaabac |
| M2 | major | `channels` ↔ `tools` | `tools` reached through a `receptionist` re-export and raw SQL on tools' tables | fixed in 4baaabac (`tools/inbox_reads.py`, §3) |
| M3 | major | criterion 10 | no test races a message against a resume | fixed in 4baaabac |
| M4 | major | criterion 11 | "a turn already running finishes and is sent" untested | fixed in 4baaabac |
| R5 | minor | `staff.py` enqueue | reply job queued without the contact's queueing lock | before pilot (needs a grant migration; ADR-042 residual) |
| R6 | minor | ADR-042 | "one lock, one worker" overstated | fixed in 33d51a21 |
| R7 | minor | `inbox_reads.py` | 500 for a chat past the 200 newest; caps as constants | fixed in 4baaabac (settings) |
| R8 | minor | three "paused" readers | could drift | fixed in 33d51a21 (agreement test) |

Verdict: changes needed → met after the fix pass.

### Security — `security-reviewer`

S1 lone surrogate → 500 (minor): fixed in 4baaabac. S2 older chat → 500 (minor): fixed in 4baaabac. S3 `handoffs`
insert policy admits any member, and a handoff now pauses her (minor): before pilot. N1–N3 notes (policy checks no
window; reply from the job's connection; no per-chat reply cap): N3 before pilot, N1/N2 dropped. Verdict: ready.

### Tests — `qa-reviewer`

Three majors, all fixed: the resume race and concurrent client key (4baaabac), the web reply key with a second reply
in the e2e (c039fdfc), the `pending` row visible before the port call (4baaabac). Minors fixed (4baaabac, 33d51a21):
window edge 23h59/24h01, three contact codes, `interrupted` in the mix, `RuntimeError` send, reply sent after a resume,
take-over mid-turn. Dropped: a simulated or playground chat with a contact cannot exist (database check). Verdict:
changes needed → met.

### Screens — `ux-reviewer`

Major: focus and announcement after resume or take-over: fixed in c039fdfc. Minors fixed in c039fdfc: delivery status
live and a stalled hint, the error tied to the box, "שיחת ניסיון" in the empty state, tabs scroll. Notes for the owner
(USD cost wording, the viewer's double note, "ממתינה/ממתינות לך"): with the Hebrew drafts. Verdict: changes needed → met.

### AI — `eval-engineer`

No model call while paused, no prompt/tool/eval/cassette change, summaries fixed by code; replays 25 passed. Minors:
#1 the harness does not know `paused`: before pilot (with T320's eval-set change); #2, #3 fixed in 4baaabac; #4, #5
docs fixed in 33d51a21, the "stays paused while she writes daily" case before pilot; #6 informational; #7 with the Hebrew
drafts. Verdict: approve.

### CI on 45a3ea17

e2e leg 86 passed, 1 failed: `journey.spec.ts:150`, the phone menu taller than the screen with "שיחות" added, so no
outside tap could close it. Fixed in 097f0b7e (the panel scrolls inside the screen).

---

## Verification — written by `verifier` (full track only)

Per acceptance criterion: the command or steps, and the output lines that prove it.

Verified on `7c64326f`, local stack up, the migration NOT applied to the shared database (every run below builds its own throwaway
database). No model call, no money. Evidence in `tasks/evidence/T309/`; test names behind each line in `test-names.txt`.

Commands run (output files in the evidence folder):
- `uv run pytest tests/integration/test_whatsapp_pause.py tests/integration/test_conversations_inbox.py tests/integration/test_whatsapp_staff_delivery.py tests/integration/test_channel_tables.py -q`: **88 passed** (`pytest-integration.txt`)
- `uv run pytest apps/api/tests/test_channels_inbox.py apps/api/tests/test_channels_turn.py -q`: **65 passed** (`pytest-unit.txt`)
- `make tenant-isolation`: **1843 passed, 39 skipped** (the skips are the new tables on `real`, declared absent) (`tenant-isolation.txt`)
- regression: `test_whatsapp_turn`, `test_whatsapp_protection`, `test_receptionist_cassettes`, `test_simulation_cassettes`, `test_whatsapp_cassettes`: **79 passed, 3 skipped** (`pytest-regression.txt`)
- `uv run python tests/e2e/support/throwaway_run.py "-g שיחות"`: **1 passed** (`e2e-conversations-run.txt`); my own screen run (`verifyt309.spec.ts.txt`, English and the window-closed state, a viewer): 1 passed (`e2e-verifier-run.txt`)
- `vitest run` (conversations components, view, failure): **79 passed** (`vitest-web.txt`); `make contract-check`: in sync (`contract-check.txt`)

| # | Result | How |
|---|---|---|
| 1 | pass | `test_the_handoff_reply_goes_out_once_and_later_batches_are_silent_records` (pause file, 88 passed) |
| 2 | pass | `test_a_voice_note_a_repeat_a_late_message_and_a_flood_send_nothing`, `test_sixty_batches_stay_in_the_paused_chat` |
| 3 | pass | `test_after_a_resume_her_next_message_starts_a_new_chat_and_is_answered` |
| 4 | pass | `test_a_paused_chat_idle_for_a_day_ends_and_the_handoff_stays` (+ the no-end-while-active case) |
| 5 | pass | `test_the_contact_limit_line_writes_a_handoff_and_pauses_her` (three contact codes), silent stop and business cap write none |
| 6 | pass | `test_a_handoff_in_the_playground_or_a_simulation_pauses_nothing`; the three cassette replays pass, no new recording (regression run, 79 passed) |
| 7 | pass | `test_a_reply_is_stored_once_audited_...`, `test_a_staff_reply_is_sent_once_as_text_...statuses`, `test_a_retry_a_recovery_...`, `test_replies_go_in_the_order_...`, `test_a_reply_is_never_sent_between_the_parts_...` |
| 8 | pass | 409 `not_paused` / `window_closed`, 422 (empty, blank, over 4,096, tab, CR, NUL, ESC, lone surrogate), 403 operator and viewer, 404 other business / stranger / non-WhatsApp chat; `test_a_window_that_closes_before_the_send_sends_nothing_and_says_so`; window edge 23h59 / 24h01 |
| 9 | pass | `test_a_sent_reply_is_one_usage_row_and_no_count_of_the_limits`, `test_a_staff_reply_is_no_part_...` |
| 10 | pass | `test_a_resume_writes_one_row_and_one_event_and_again_changes_nothing`, not-paused 409, `test_a_message_racing_a_resume_is_in_exactly_one_turn[job|resume]`; role/404 via the matrix routes |
| 11 | pass | `test_a_take_over_writes_a_handoff_and_the_next_batch_is_silent`, `test_a_turn_already_running_when_the_owner_takes_over_finishes_and_is_sent` |
| 12 | pass | `test_the_list_is_one_row_per_customer_...`, `test_the_filters_and_the_cursor_pages`, page-size bounds in `test_channels_inbox.py` (65 passed) |
| 13 | pass | `test_the_detail_holds_everything_the_owner_reads`, `test_a_chat_older_than_the_newest_listed_is_read_...` |
| 14 | pass | `test_simulated_and_playground_rows_change_no_list_count_or_cost` |
| 15 | pass | `make tenant-isolation` 1843 passed: matrix for both tables, job matrix (SELECT only), five routes, the BSUID case. On the shared (`real`) target the new tables are skipped by design until the merge window |
| 16 | pass | tenant-isolation self-check (`APPEND_ONLY`, no UPDATE/DELETE/anon/service_role), operator and viewer refused by the database insert policies (`test_only_an_owner_or_an_administrator_writes_a_staff_reply_or_a_resume`), in the 1843 |
| 17 | pass | `test_no_text_phone_or_provider_id_reaches_a_log_or_an_audit_payload`, `test_the_delivery_logs_and_audits_no_text_phone_or_id_of_the_customer` |
| 18 | pass | vitest 79 passed (no hard-coded string, viewer without controls, markup) and the screens below: he RTL and en, 375 and 1440, owner and viewer |
| 19 | pass | throwaway e2e `-g שיחות`: 1 passed (list first and marked, open, two replies each `sent`, resume, banner gone and focused, viewer has no controls) |
| 20 | waits for the owner | not run. The runbook steps (`docs/runbooks/whatsapp-simulator.md` "A handoff") read correctly against the code: the sim phrase, `/newchat`, "שיחות" labels and the worker-sent reply match. Not checked: that the reply shows in the sim window and that Meta statuses reach `delivered` there (the e2e used a fake port) |
| 21 | **FAIL** | `make contract-check` in sync. CI on PR 165 (run 49942050325): `gate (integration-rest)` FAILED, so `verify` fails: `tests/integration/test_llm_calls.py::test_llm_calls_shape_row_security_and_policies` (line 227) lists the table's indexes and does not know the new `llm_calls_conversation_idx (business_id, conversation_id)` that the migration adds (decision 8). Reproduced here: `uv run pytest tests/integration/test_llm_calls.py -q -k shape_row_security` gives 1 failed (index list has one more item). All other legs pass (e2e too). Fix: add the index to that test's expected list. `make verify` not run by order |

Screens (throwaway database, Playwright, viewed by me; six kept): `conversations-paused-he-1440.png` (paused first, banner, box, side by side),
`v-paused-he-375-owner.png` (he RTL, one column, no sideways scroll), `v-paused-en-1440-owner.png`, `v-viewer-paused-en-375.png` (viewer: note
"only owners and administrators can answer", no box or buttons, reply from the team shown as Sent), `conversations-resumed-he-1440.png` (banner after
resume), `v-window-closed-he-1440-owner.png` (notice in place of the box, give-back button kept, reply already sent shown "נשלחה"). Empty state
(he, 375) viewed: "עוד לא כתבו בוואטסאפ..." and "אין שיחה לפתוח עדיין", all counts 0. A forced error state was not exercised on screen (its words are in the web test).
The window-closed state was made by ageing the customer's inbound rows 25 h in the throwaway database (a real paused chat cannot be both
under 24 h idle and past the window by any other route I found).

Two things the brief did not list:
1. A 4,100-character text put into the box with Playwright's `fill` (which ignores `maxlength`): the box has `maxlength=4096` and the counter, but the send button stayed enabled; a real keyboard is stopped by `maxlength`, and the API refuses it 422 (`..._is_422[too_long]`). Not a defect for a person typing; a paste is clipped by the browser too. Observation only.
2. The English screen with a Hebrew customer: the handoff's fixed summary ("פנייה של לקוח שביקש נציג או התלונן") shows in Hebrew inside the English card (it is written by code, not translated). Cosmetic; for the owner's wording pass.

Findings (all minor, none blocks):
- F1 English filter tab "Unanswered questions" is clipped to "Unanswered ques" at 1440 and 375 (`v-paused-en-1440-owner.png`); it scrolls sideways inside the tab row, but the cut word has no ellipsis or fade. Reproduce: `/en/businesses/<id>/conversations` with one chat.
- F2 as above (Hebrew summary in the English card).
- Not verifiable here: a real WhatsApp send, and `make e2e` on the shared stack (the migration is off until the merge window).

Definition of done: "CI green" is NOT met (`integration-rest`, above). Not yet met: criterion 20 (owner's try), the failing
`integration-rest` CI leg (criterion 21), and the merge-window steps (apply the migration, remove `absent_on={"real"}` from the registry entries, `make e2e` on the shared stack).

---

## Outcome — written by the orchestrator

- Pull request: #165, merged 2026-12-17 (squash). "שיחות" lists every WhatsApp customer; a handoff (or the contact-limit
  line, or "השתלטות") pauses her on that chat; the owner or an administrator answers inside the 24 h window, sent once by
  the worker, and gives the chat back. One migration (`staff_replies`, `conversation_resumes`, `channel_messages.staff_reply_id`), ADR-042.
- Criteria 1–19 verified, 21 green in CI; 20 (the owner's try in `make whatsapp-sim`) waits for the owner. The migration
  reaches the local database with `pnpm exec supabase migration up` after the merge (board, "Waiting on the owner").
- Review: 8 majors, all fixed (one real bug: a contact stuck after an empty chat); the CI run found the phone menu could
  not be closed with a tenth page (fixed: the panel scrolls).
- Added to `BEFORE_PILOT.md`: the `handoffs` insert policy and the reply policy's checks; the reply's job queued without the
  contact's lock; the eval harness and `paused`; a customer who writes daily to an owner who never answers.
- Docs changed: ADR-042, overview §3 (channels may import tools; `tools/inbox_reads.py`) and §5, design README, the
  WhatsApp simulator runbook, the protection plan's O2 note.
