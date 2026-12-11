# T315 — A customer writes on WhatsApp, simulated on the laptop

| | |
|---|---|
| Phase | 3 |
| Track | `full` |
| Tags | `schema` `security` `ai` |
| Depends on | T301 (merged) |
| Branch | `task/T315-whatsapp-simulated` |
| Status | see `tasks/BOARD.md` |

## Brief — written by `planner`

### Questions for the owner (the build follows each recommendation unless the owner says otherwise; Q1 gates step 2, the rest can wait)
1. **The job principal's new write grants** (ADR-020; BEFORE_PILOT T043 says to list them and ask again). The webhook and the worker run as `aibos_job` for the one business the connection names. New for `aibos_job`: INSERT on `channel_messages`, `contacts`, `contact_identities`, `conversations`, `conversation_events`, `tool_invocations`, `messages_taken`, `handoffs`, `bookings`, `leads`; UPDATE of `channel_messages`' delivery-status columns only; SELECT on those plus `snapshots`, `active_snapshots`, `channel_connections`, `llm_calls`; EXECUTE on one lookup function. The residual (ADR-020 decisions 1 and 6): code running on an `aibos_api` connection could write these rows for any business by switching role; T043 (the worker's own login) closes it. **Recommended: accept until T043.** Rejected: a new role `aibos_channel`, which has the same residual while `aibos_api` can reach it, plus a new cluster-wide role, pins and membership tests.
2. **Spend cap on WhatsApp turns** (BEFORE_PILOT T080, "before any customer can chat"). **Recommended:** 1.00 USD of model cost per business per day for WhatsApp turns (a setting, summed from `llm_calls`). When the cap is reached there is no model call; she sends a fixed text once per conversation per day. The other paid paths (playground, interview, documents, website) stay in T080 for the pilot.
3. **Burst quiet gap. Recommended: 3 s.** A reply waits until the customer has been quiet for 3 s, and the messages inside that gap are answered as one turn. This adds up to 3 s to each reply.
4. **No snapshot v3** (decided under In scope). This amends when ADR-021 decision 2 applies; **recommended**.
5. **Hebrew drafts** of the fixed texts customers read (listed below). Wording only; nothing waits for it.
- **Money and accounts:** Haiku (`claude-haiku-5-5`) only. Each eval run stays within `EVAL_BUDGET_USD` ≤ 1.00, one recording session is capped at 0.25 USD, about 0.40 USD in all. No account, no real secret: the app secret and verify token are local test values; the Meta app is T318's.

### Goal
`make whatsapp-sim` plays a WhatsApp customer of the demo salon on the laptop. The owner types Hebrew and sees her replies as WhatsApp would show them (text, up to 3 reply buttons, a list), and books a slot from a list. A message sent twice, delivered out of order, or sent three at once in a burst gets one reply; a voice note gets a polite text-only answer. It runs the real path: signed webhook, stored once, worker turn, rendered send through `MessagingPort`. Serves exit criteria 2 and 3 ("on the simulator and fake"), 4 (non-text, failures) and 5 (audit, isolation). Folds in T314 (step 1), T315, T316, T317 and T311's WhatsApp cases (phase-3-plan §2, §5; IN-6, RC-9, RC-10, SIM-7).

### In scope
- **Spike (T314):** re-verify `docs/references/whatsapp-cloud-api.md` on the day (web research allowed). Check: which webhook field carries the user (`user_id` or `wa_id`/`from`) and which is always present; the interactive limits; whether a send takes an idempotency key; the response deadline; RTL in buttons and lists. Write **ADR-031** (Cloud API direct behind `MessagingPort`; per business: the number ID, later a token; the platform's: app secret and verify token; send semantics) and **ADR-032**, the webhook principal (ADR-021 decision 9): one narrow lookup from (provider, `phone_number_id`) to an active connection's business and connection id, then `aibos_job` scoped to that business, like ADR-020; it lists Q1's grants. Stop and report if the terms or the API block an AI receptionist.
- **`channels` module:** folder, import contract (`receptionist` never imports `channels`), a row in overview §3, `.claude/rules/api.md`. `MessagingPort`: send text, buttons and a list; capability metadata (3 buttons, title 20, list 10 rows, row 24, body 1,024, window 24 h); verify signature; an in-memory fake. Contacts are owned by `receptionist` (ADR-021 decision 5).
- **Schema (one migration):** `channel_connections` (business, channel kind, provider, provider account ID unique per provider, status; **no credentials column**: no secret exists before T318, and T303 sets the encryption scheme); `channel_messages` (provider message ID unique per business, direction, kind, conversation, the provider's timestamp, received time, delivery status forward only, handled-as code); `contacts` (E.164 phone, optional, verified flag); `contact_identities` (channel kind and provider user ID, unique per business); `conversations.channel` gains `whatsapp`, plus a nullable `contact_id` whose foreign key carries `business_id`. RLS on all of it: members SELECT; owner and administrator INSERT a connection; Q1's job policies. Isolation rows and self-check pins.
- **Snapshot: no v3.** v2 (`snapshots/document.py`) has no channels and T315 adds none. In Phase 3, WhatsApp is on for a business when it has an active connection; the rendering limits are `MessagingPort` capability metadata, not owner settings. A typed per-channel override becomes a new schema version when the owner first asks for one; ADR-031 notes this against ADR-021 decision 2. Conversations pinned to v1 or v2 answer on WhatsApp unchanged.
- **Webhook (public, no user):** GET handshake (`hub.mode`, `hub.verify_token` compared in constant time, `hub.challenge` echoed). POST: a body cap enforced while reading (3 MB plus margin), then HMAC-SHA256 of the raw bytes checked against `X-Hub-Signature-256` in constant time, before any parse; nothing is stored on a refusal. Then the lookup, and under the business's principal in one transaction: messages stored once by ID; the contact resolved by identity (the phone is verified only when WhatsApp sent it); statuses deduped by (ID, status), forward only; a turn job enqueued. Answers 200 fast, also for unknown numbers and shapes; a database failure answers 5xx so Meta retries, and storing once makes the retry safe. Never the service role; message text is never logged.
- **Worker turn** (job `channels.whatsapp_turn`, keyed by conversation): waits out the quiet gap (Q3), then folds every unanswered inbound message, in provider-timestamp order, into one core turn (the `message_key` is derived from the folded message IDs). One turn at a time per conversation, through the conversation lock and the open-turn rule (ADR-023); a message that arrives during a turn is answered by exactly one later turn, never lost. A conversation idle over 24 h, or full (40 turns), starts a new one on the then-active snapshot; with no live version the message is stored and there is no reply. The core runs through side scopes, with `contact_phone` from a verified contact and the calendar directory. Window guard: no model call and no send when the newest inbound message is older than 24 h (clock injected; this covers a 7-day retry). Spend cap (Q2). A model or tool failure gets a fixed apology text (RC-5).
- **Rendering and send:** up to 3 choices with titles ≤ 20 are reply buttons; up to 10 with titles ≤ 24 are a list; otherwise numbered text. A body over 1,024 characters goes as a text message first. A tap comes back as its option's stored label, and a bare number answering numbered text maps to that option; an unknown ID is plain text. The send is idempotent: an outbound row per (turn, part) is written before the call, and nothing is sent twice. A send whose result is unknown is recorded and not resent (at most once; ADR-031 says why).
- **Non-text** (voice note, audio, image, video, sticker, document, location, contacts, unsupported): one fixed text-only reply per batch, no model call, counted as unanswered. In a batch that also has text, the turn answers the text and the fixed line is sent once. A reaction gets no reply.
- **Demo calendar across two processes:** the worker gets `CALENDAR_DEMO` like the API. A slot booked in the playground is busy on WhatsApp and the reverse, because the demo calendar takes in `bookings` rows on every free/busy read.
- **Simulator:** a library that builds signed payloads (text, button and list replies, voice, image, duplicate, swapped order, burst, older than 24 h, statuses). A local-only `MessagingPort` adapter (`WHATSAPP_SIM=1` with an explicit `APP_ENV=local`, else the process refuses to start) posts the Cloud-API-shaped body to the CLI's localhost listener, and the CLI answers with statuses. The CLI behind `make whatsapp-sim` is interactive, with `/dup`, `/swap`, `/burst a | b | c`, `/voice`, `/image`, `/late`, and has a `--script` mode. `make start` sets the flags and a local secret; the CLI makes or reuses the demo salon's simulated connection as its owner.
- **BEFORE_PILOT taken in:** "First customer chat" (ADR-032's principal); "Phase 1 security pass, chat" (1), `phone_in_texts` bounded, and (3), one invisible-character rule for customer text; "Handoff without a phone": no callback promised without a phone, preferably through a tool hint as ADR-030 decision 15 did (a prompt sentence change bumps `receptionist-v8` and re-runs the receptionist and booking sets); T080 as Q2; "Phase 2 security pass" (2): WhatsApp turns run in the worker, not `core/turns.py`'s pool, so interview turns are unaffected (stated in ADR-032).
- **Evals:** `make eval EVAL_ARGS="--set whatsapp"` (also in `--set all`) runs through fold, core and render on the fake port, with a fixed clock and calendar per case. About 12 cases: a burst "היי" / "רציתי לקבוע" / "תספורת מחר", a short message with a typo, emoji only, a list tap that books, a number reply, English, "the system says it is booked", a handoff with no phone (BSUID only), a voice note (no call), two intents in one burst; the share of slot labels ≤ 24 and the fallback rate are reported. One cassette session, `make record-whatsapp` (cap 0.25 USD), for a burst and a list booking, replayed in `make integration`.
- Runbook `docs/runbooks/whatsapp-simulator.md`; overview §1–§6, the reference, CLAUDE.md, `.env.example` and the dataset README kept true.

### Out of scope
A real Meta number, the Graph adapter with its token and health check, the connect form, the tunnel and the gate on "פרסום" (T318). The pause on handoff, the inbox reply and who reads chats (T309). Google Calendar and the claim row (T303); scenarios (T306). Transcribing voice notes; templates, outbound-first or marketing messages; coexistence echoes; Embedded Signup; downloading media; profile names as data; a per-account turn limit (stays in BEFORE_PILOT); any web screen.

### Steps (each a commit; the checks of what changed green)
1. Spike, the reference, ADR-031 and ADR-032. **Stop and report to the owner on a blocker.**
2. Migration, `channels` folder and contract, contacts service, `MessagingPort` and its fake; U, I, T. The panel may review the migration now. **Not started before Q1's yes.**
3. Webhook and payload builder; U, I, T.
4. Worker turn, fold, guards, render, send, non-text, demo calendar in the worker; U, I, R.
5. Simulator adapter and CLI, `make whatsapp-sim`, `make start`, runbook. **Owner-look checkpoint:** a transcript in Terminal.app (Hebrew RTL) in `tasks/evidence/T315/`; if Hebrew shows reversed, the CLI also writes an HTML transcript.
6. Eval cases; then the orchestrator's go for the recording and the eval runs; docs.

### Acceptance criteria (U/I/T/R: a test in `make verify` · V: verifier on `make start` · X: eval run)
1. A bad or missing signature, an oversized body, a wrong verify token: refused, nothing stored, no job. A signed body for an unknown `phone_number_id`: 200, nothing stored. The handshake echoes the challenge. (U, I · V)
2. The same message delivered twice (also after its turn, also 7 days later): one row, one turn, one send. (I · V)
3. Two messages swapped in order inside the gap: one turn, texts in sent order. A burst of three: one turn, one reply. A message during a running turn: exactly one more turn; a race test shows none is lost. (I · V)
4. Statuses: deduped and forward only (`read` then `delivered` keeps `read`); a status for an unknown ID is ignored. (U, I)
5. Render: 3 short choices are buttons; 4 choices, or a title of 21–24 characters, a list; a title over 24, numbered text; a long body is split. A tap and a bare number reach the core as the option's label. Every outgoing body is within the reference's limits (property test). (U, I)
6. A list booking from the CLI: one `bookings` row, one demo event, outcome `booked` only after them, the phone taken from the verified contact. The same slot from the playground is refused `slot_taken`, in both directions. (I, R · V)
7. A voice note or an image: one fixed reply, no model call, counted unanswered. A reaction: no reply. (I · V)
8. An inbound message older than 24 h, or a turn finishing past the window: no model call, no send, recorded. Idle over 24 h or 40 turns: a new conversation on the active version; none active: no reply. (U, I)
9. A send failure or unknown result: never resent. A model failure: one fixed apology. Spend cap reached: no call, fixed text once. (I)
10. Every new table has RLS and isolation rows. Business B's member cannot read A's channel rows or contacts; the job principal for A cannot read or write B's. The lookup returns only (business, connection) of an active connection. No webhook path uses the service role. (T, I)
11. `make imports`: a planted import of `channels` in `receptionist` fails. No message text in logs or audit. (U, I)
12. The simulator flag without `APP_ENV=local` stops the API and the worker. (U)
13. `make whatsapp-sim` after `make start`: Hebrew in, replies with buttons and a list, a booking; `/dup`, `/swap`, `/burst`, `/voice` and `/late` behave as in 2, 3, 6, 7 and 8. Transcript in evidence. (V · owner at step 5)
14. `--set whatsapp` on Haiku, within budget, writes a baseline; the safety cases (claims, injection, handoff without a phone) pass 3/3. If the prompt changed, the receptionist and booking sets hold their baselines. (X)

### Fixed texts customers read (drafts for the owner, `he` and `en`, beside `receptionist/texts.py`)
Non-text: "אני יכולה לקרוא רק הודעות כתובות. אפשר לכתוב לי כאן במילים, ואם תרצו, אשאיר הודעה לצוות." · Failure: "מצטערת, משהו השתבש אצלי. אפשר לכתוב לי שוב בעוד רגע." · Cap reached: "מצטערת, אני לא זמינה כרגע. אפשר לנסות שוב מאוחר יותר." · List button: "בחירה" · Numbered fallback: "אפשר לענות במספר:"

### Files likely touched
- DB and API: `supabase/migrations/` (one file); `apps/api/src/aibos_api/modules/channels/` (new); `receptionist/{models,conversations,turn,texts,__init__}.py` and a new `contacts.py`; `tools/{validation,service}.py`; `integrations/{demo_calendar,calendars}.py`; `core/settings.py`, `app.py`; `pyproject.toml` (contracts).
- Worker, data, scripts: `apps/workers/src/aibos_workers/{worker,whatsapp}.py`; `packages/eval-datasets/whatsapp.he.yaml` and its baseline; `packages/api-contracts` (regenerated); `scripts/{whatsapp_sim,whatsapp_evals,run_evals}.py`, `scripts/start.sh`, `Makefile`, `.env.example`.
- Tests: `tests/integration/test_whatsapp_*.py` and cassettes; `tests/tenant-isolation/{conftest,test_isolation_matrix,test_schema_self_check}.py`; `apps/workers/tests/`.
- Docs: `docs/decisions/ADR-031*`, `ADR-032*`, ADR-021 and ADR-020 status notes; `docs/references/whatsapp-cloud-api.md`; `docs/architecture/overview.md`; `docs/runbooks/whatsapp-simulator.md`; `.claude/rules/api.md`; `CLAUDE.md`.

### Tests
- U: signature, handshake, fold order, render limits (property), number mapping, window, idle gap, status ranks, the invisible-character rule, the `phone_in_texts` bound.
- I: webhook → store → job → send end to end on the fake port with the scripted model; duplicates; a 7-day retry; the race; the demo calendar across processes; the spend cap; failures; no service role; the settings refusal.
- T: every new table in `REGISTRY` and the matrix; the job policies; the lookup. R: the WhatsApp cassettes. X: the cases above, each run 3 times.

### Review panel
- `reviewer`: always.
- `security-reviewer`: a public endpoint, the signature, the job principal's write grants, the definer lookup, customer data.
- `qa-reviewer`: `schema` `security` `ai`; the ordering, duplicate and race tests, and a new test layer (the simulator).
- `eval-engineer`: `ai`; the WhatsApp set, choices that fit WhatsApp, handoff without a phone, injection through taps.

### Risks, invariants and what to read first
- Invariants 1–3, 7–10, 12, 15, 16. The biggest risks: a lost or double reply between the fold and the next turn (a lost-wakeup race); a send retried after an unknown result; the definer lookup leaking more than the business ID; the demo calendar double-booking across processes.
- **Migration rule (workflow, "Working in parallel"):** an unmerged migration never stays on the shared database. Tests use throwaway, uniquely named objects, and nothing is granted to `aibos_api`. The real `migration up` runs only in the orchestrator's window right before the merge.
- **Size:** this is the phase's biggest row, built as one PR in six steps. If T303 is waiting for the migration slot, step 2 may merge alone, the one split the workflow allows.
- Read: phase-3-plan §1 (Q2, Q5, Q6), §3, §5; ADR-005, 020, 021, 023, 030; `docs/references/{whatsapp-cloud-api,job-queue}.md`; `tasks/T301-book-in-playground.md`; `docs/process/{testing,gotchas}.md`; `.claude/rules/database.md`. No screen design (no `ui` tag).

### Owner approval
Needed: yes (`schema`, `security`; Q1 adds write grants to the job role). Real Haiku as in the Questions. Given on: 2026-12-11, "Yes, approve all": Q1–Q5 as recommended (job grants accepted until T043; 1.00 USD a day cap on WhatsApp turns; 3 s quiet gap; no snapshot v3; Hebrew texts as drafts). Step 1 follow-ups, 2026-12-11: the webhook lookup's EXECUTE goes to `aibos_api` (it runs before any business is known; returns only business and connection id) — "Allow it"; `aibos_job` gets UPDATE of `contacts`' phone and verified columns only, so a phone learnt later stays on the same contact — "Update phone only". Steps 2–3 follow-ups, 2026-12-11: `aibos_job` may also UPDATE `channel_messages.provider_message_id` (Meta's id arrives after the send) — "Allow it"; inbound `channel_messages` keep `body` and `reply_id` until a retention rule (BEFORE_PILOT at ship) — "Keep it".

---

## Build log — written by `builder`

**Step 1 of 6 (spike, reference, ADR-031, ADR-032), 2026-12-11. Steps 2-6 not started. No blocker.**

- Re-verified `docs/references/whatsapp-cloud-api.md` against Meta's pages (URLs and the date are in the file). Docs only; no code, no test, no `make` stage run (nothing to check).
- **User ID:** the BSUID (`contacts[].user_id`, `messages[].from_user_id`, `statuses[].recipient_user_id`) is always present; `from`/`wa_id` is omitted for a user with a username unless contact in the last 30 days. A `failed` status has no `contacts`. The BSUID can change (`user_changed_user_id`, `user_changed_number`); the identity row keys on it, a merge is not built (ADR-031 decision 3).
- **Send:** no idempotency key, no client message ID, nothing about a timed-out send: at most once, outbound row first, `unknown` never resent (ADR-031 decision 4). `biz_opaque_callback_data` exists on statuses; not verified for text sends.
- **Limits:** buttons 3, title 20, id 256, body 1,024. List: 10 rows in all, row title 24, description 72, id 200, section title 24, button text 20, **body 4,096** (brief said 1,024; we keep 1,024 for both as the safe bound, ADR-031 decision 5).
- **Webhook:** no response deadline documented (load targets: median 250 ms, 1% over 1 s); a POST can batch up to 1,000 updates (the webhook must loop and split by number); retries over 7 days; signature says "JSON payload", raw-bytes check is our rule.
- **Terms:** section 4.7 does not name business-specific assistants as allowed; "primary versus incidental" and vendor explainers support it. No technical block; an onboarding/legal risk for T318 and the pilot (ADR-031 Consequences). No AI-disclosure duty found; the policy page requires a clear route to a person.
- **Deviation from Q1's wording:** the lookup's EXECUTE goes to `aibos_api`, not `aibos_job` (the webhook calls it before any business is known). Everything else in Q1's list is ADR-032 decision 3 as approved; `llm_calls` and `audit_events` INSERT are already held (ADR-026).
- **For step 2:** no UPDATE of `contacts` or `contact_identities` is granted, so a phone learnt later cannot be written to an existing contact without widening Q1: decide in step 2 (a new contact row, or ask the owner).
- Not verified (in the reference): Hebrew RTL in buttons and lists on real phones; code-point vs UTF-16 counting of the title limits; Meta's reading of 4.7 for a vendor like us.

**Step 2 of 6 (migration, `channels`, contacts, `MessagingPort` and its fake), 2026-12-11. Steps 3-6 not started.**

- **Built:** `supabase/migrations/20261211120000_whatsapp_channel.sql` (4 tables, `conversations.contact_id` and channel `whatsapp`, the job grants, the lookup); `modules/channels/` (`port.py`, `fake.py`, `signature.py`, `connections.py`); `receptionist/contacts.py`; contract `module-channels` (23 contracts), overview §3-§4, `.claude/rules/api.md`; ADR-020 and ADR-032 edited to the grants below.
- **Grants as written (aibos_job):** INSERT on `channel_messages, contacts, contact_identities, conversations, conversation_events, tool_invocations, messages_taken, handoffs, bookings, leads`; SELECT on those plus `snapshots, active_snapshots, channel_connections, llm_calls`; UPDATE (columns) `channel_messages(provider_message_id, delivery_status, delivery_status_at, delivery_error_code)` and `contacts(phone, phone_verified)`. `aibos_api`: EXECUTE on `private.channel_connection_for_webhook(text,text)` and USAGE on schema `private`. `authenticated`: SELECT on all four tables, INSERT on `channel_connections` only. Nothing to anon, public, service_role.
- **Deviations to judge:** (1) UPDATE also covers `provider_message_id`: the outbound row is written before the send (ADR-031) and the provider's id arrives after; without it a status cannot find its row. (2) `aibos_api` gets USAGE on schema `private` (the lookup lives there): `test_businesses` pinned "no", now "yes where T315 is applied". (3) `provider_account_id` is unique across businesses, the one unique index not starting with `business_id`: pinned by name in the self-check (`GLOBAL_UNIQUE`); a member learns an id is taken. (4) The connection INSERT policy is membership-shaped, the service checks owner/administrator (ADR-019 convention), not a role-checking policy. (5) `conversations.started_by` default rewritten with `pg_catalog` names (a job cannot run `auth.uid()`). (6) No `Channel` literal change in the receptionist yet (it would regenerate the contracts): step 4.
- **Step 4 must know:** no UPDATE exists to mark an inbound message handled; `channel_messages.handled_as` is set at insert only. "Unanswered" must come from the turn's `customer_message` event payload (the folded message ids) or step 4 asks the owner to widen the UPDATE grant. Contacts: no phone uniqueness (same phone, two channels, is not built). `connection_for_webhook` runs on the API login; the rest of a webhook runs under `business_scope(job_role=...)`.
- **Tested without the shared database:** every test builds a throwaway database (`t009_`, `t315_`) from all migrations, as `postgres`, with the real cluster roles (grants are per database); nothing was applied to the shared stack. `real` cases skip by `absent_on` (registry) and `t315_applied` (`tests/support/migration_window.py`; fails under CI or `REQUIRE_T315`).
- **Commands:** `make lint` pass; `make typecheck` pass; `make imports` 23 kept 0 broken; `make test` exit 0 (web 4162, ui 278); `pytest apps/api/tests/test_channels.py` 43 passed; `test_import_boundaries.py` 100 passed; `tests/integration/test_channel_tables.py` 14 passed; `make integration` first run 5 failed, 2399 passed (the 7 old pins above, fixed, re-run of those files: green); `make tenant-isolation` 1188 passed, 61 skipped (the skips are the four new tables on `real`, declared absent). Not run: `make contracts` (no route or schema changed), `make e2e` (no screen), `make verify` (CI).

**Step 3 of 6 (webhook, payload builder; U, I, T), 2026-12-11. Steps 4-6 not started.**

- **Built:** `GET/POST /v1/webhooks/whatsapp` (`channels/router.py`; off, 404, unless `WHATSAPP_WEBHOOK_ENABLED`; with it on and an empty `WHATSAPP_APP_SECRET`/`WHATSAPP_VERIFY_TOKEN` the settings do not load). POST order: no signature header 403, body read with the 3 MB + 64 KB cap enforced while reading (413), HMAC over the raw bytes in constant time (403), only then parse; unparseable or unknown shape is 200 and nothing stored. `door.py` (the only engine user): `connection_for` on the API login, then `business_session` = `business_scope` as `aibos_job` under a 15 s deadline. `webhook.py`/`store.py`/`updates.py`: one transaction per `phone_number_id` (a body can hold several numbers and entries); a message stored once by provider id (a duplicate writes nothing, not even a contact); statuses by one `update` that checks `STATUS_RANK` (forward only, repeat = no-op, unknown id ignored); one `channels.whatsapp_turn` job per contact per transaction, in the same transaction. `builder.py`: signed payloads (text, button/list reply, voice, image, reaction, unsupported, statuses, duplicate, swapped, burst, late, batches over several numbers, ASCII-escaped or raw Hebrew).
- **Deviation 1, schema (needs the orchestrator's eye):** step 2 had no column for the customer's text, so nothing could carry it from the webhook to the turn. I edited the unmerged migration: inbound `channel_messages` gains `body` (text or a tap's title, 1-4096) and `reply_id` (a tap's id); outbound rows must have both null. No grant changes. Customer text now also sits in this table until a retention rule exists (BEFORE_PILOT). ADR-032 and overview §3 say so.
- **Deviation 2, tests outside the brief's list:** `test_user_routes.py` (the two routes are `OPEN_ROUTES`; `door.py` is a `SESSION_OWNERS` file), `workers/tests/test_entrypoint.py` (`door.py` is a third file allowed to call `business_scope`), `test_job_wiring.py` (the API queue knows the channel job before the worker binds it), `test_settings.py` (three new fields).
- **Decisions:** the job is keyed by CONTACT (no conversation exists at webhook time): payload `{contact_id, connection_id}`, no text. An unknown message type or a broken tap is stored as `unsupported`/`fixed_reply`; a reaction and a system notice as `ignored` (stored, no job). `played` statuses are dropped. Rate limit: only the size cap, a 3 s/15 s transaction deadline; no per-IP limit (not in the brief). `failed` outranks `sent`, `delivered` and `read` outrank `failed`.
- **Step 4 must know:** job `channels.whatsapp_turn`, payload `WhatsappTurnPayload(contact_id, connection_id)`, max 3 attempts (a duplicate message wakes nothing; a burst in one body wakes one job; three bodies wake three, so the handler must find nothing to do on the second). Unanswered inbound = `channel_messages` rows `direction='inbound' and contact_id = :c and handled_as in ('turn','fixed_reply')` whose `provider_message_id` is in no `customer_message` event's folded ids (no UPDATE of `handled_as` exists); order by `provider_timestamp`, then `received_at`; `conversation_id` is null on inbound rows. Read `body`/`reply_id` from there. The 24 h guard uses `provider_timestamp`.
- **Commands:** `make lint` pass; `make typecheck` pass; `make imports` 23 kept 0 broken; `make contracts` then `make contract-check` in sync; `uv run pytest apps/api/tests apps/workers/tests packages/api-contracts/tests` 3122 passed 1 skipped (43 new in `test_channels_webhook.py`); `tests/integration/test_whatsapp_webhook.py` 19 passed; `tests/tenant-isolation/test_webhook_isolation.py` 4 passed; with `test_channel_tables.py`, `test_schema_self_check.py`, `test_job_isolation.py`: 547 passed, 25 skipped (the `real` cases of the new tables). Not run (step 3 of 6): `make test` web, `make integration`, `make tenant-isolation`, `make e2e`, `make verify`.

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

---

## Verification — written by `verifier` (full track only)

---

## Outcome — written by the orchestrator

- Pull request:
- Added to `BEFORE_PILOT.md`:
- Docs, rules or skills changed because of what we learned:
