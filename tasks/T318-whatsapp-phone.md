---
id: T318
title: Connect the WhatsApp test number and chat from your own phone through a tunnel; the booking lands in Google Calendar
group: phase-3
track: full
tags: security, ui, owner, schema
depends: T315, T303, T309 (merged); the owner's Meta app (exists, 2026-12-11); the migration slot
touches:
status: done
lane:
branch: task/T318-whatsapp-phone
pr: 166
done: 2026-12-17
waits:
spend:
---
# T318 — Chat with her from your own phone: connect the WhatsApp test number, book into Google Calendar

| | |
|---|---|
| Phase | 3 |
| Track | `full` |
| Tags | `security` `ui` `owner` `schema` (a migration is needed; added 2026-12-17 with the owner's approval) |
| Depends on | T315, T303, T309 (merged); the owner's Meta app (exists, 2026-12-11); the migration slot |
| Branch | `task/T318-whatsapp-phone` |
| Status | see `tasks/BOARD.md` |

## Brief — written by `planner`

### Goal
On "חיבורים" the owner connects the Meta WhatsApp test number (number ID and token, proved with Meta, kept sealed), starts the app in live mode with a tunnel by a runbook, writes to the number from their own phone, books a slot from her list and sees the event in Google Calendar. Serves Phase 3 exit criterion 2's demo half ("the M2 demo does it once with a real test number and calendar", product plan 13.1, IN-6) and gives T313's demo its phone. CI proves everything up to Meta with a fake Graph; only the owner's phone proves Meta itself.

### In scope
- **Step 1, verify first** (pages opened now, recorded in `docs/references/whatsapp-cloud-api.md`): the send answer and error body; the error that means "token invalid or expired" and the one for a number ID the token cannot use; the read of a phone number ID that proves the token can use it (and its fields for the card: the number as shown, the verified name); whether a list's single section needs a title; whether sends to the test number accept `recipient` (the BSUID); the dashboard steps for callback URL, verify token and the `messages` field, and whether the app must be subscribed to the WABA (`subscribed_apps`) and with which permission. A blocker (say `recipient` refused for a contact with no phone) stops the task and goes to the orchestrator.
- **Migration (the plan expected none; one is needed).** The token sealed with `core/credentials.py` unchanged (ADR-033; purpose `whatsapp.access_token`, bound to business and connection) in its own table like `integration_credentials`: owner and administrator members only (role in the policy, every verb), the job principal SELECT only, nothing derived from the token, deleted with the connection. `channel_connections` gains what the card shows and its health (the number as Meta shows it, the verified name, last check time and code); owner and administrator may UPDATE only those columns and `status` (column grants, role in the policy); its INSERT policy narrows from any member to owner and administrator (ADR-032 decision 4 checked the role in the service only). `private.channel_connection_for_webhook` and the job's write grants do not change. RLS, isolation-matrix rows and self-check pins for all of it.
- **Connect, check, disconnect** (`channels`; owner and administrator act, any member reads the card). Connect takes the phone number ID and the token, asks Meta about that number with that token, and writes the connection and the sealed token only when Meta answered for it (BEFORE_PILOT T315 N1). Reconnect (a new token, same number) re-seals after the same proof. Refused with a code, nothing written: proof refused, number unknown, Meta unavailable, a number another business holds, a second number for this business, no credentials key (`not_set_up`). "בדיקת חיבור" reads the number again and stores `ok`, token refused, number not found or `unreadable`; Meta not answering is `unavailable` and marks nothing. "ניתוק" sets `disabled` and deletes the sealed token, so the webhook stops routing that number. No transaction open during a Meta call (ADR-030 decision 6, as T303's router). Audit events carry ids and codes only.
- **The Graph adapter** behind `MessagingPort` (ADR-031 decision 1): text, buttons and list to Meta's `/<number id>/messages` with the connection's token; at most once (decision 4: 2xx with an id is `sent`; a definite 4xx `REFUSED`; timeout, reset, 5xx or an unreadable 200 `UNKNOWN`, never resent); an injected `httpx` client with `trust_env=False` and a fixed host; the Graph version and every timeout are bounded settings (owner rule: no limit as a code constant; the send timeout stays under `RECOVER_AFTER_SECONDS`). The worker opens the token under the job principal, in memory, never cached across turns, never in a job payload, log, error or audit row; T309's staff replies go the same way. A connection with no token (the simulator's) never reaches Graph. A fake Graph (scriptable answers and failures, like `fake_google.py`) serves every test and, behind a local-only flag, the API in e2e.
- **The simulator keeps working beside a real number:** the card, the gate and `ensure_simulated_connection` each see only their own kind of connection (today the latter returns any active one, so the simulator could post as the real number).
- **The card on "חיבורים"**, beside the calendar card and after its pattern. States: connected, needs reconnect, not connected (a form: number ID and token; the token a password field, never sent back), not set up on this machine. It shows the number, the last check, what she does on WhatsApp (text, buttons, lists, booking) and what not (understand voice notes, write after 24 hours, see replies from the WhatsApp app); "בדיקת חיבור", "חיבור מחדש", "ניתוק" (ConfirmDialog). Operator and viewer read only. Hebrew is a draft for the owner.
- **Publish gate `whatsapp`** (T307): fails when the business's real connection's last check says it needs reconnecting; passes with none or only the simulator's; rollback is never gated. `snapshots` reads it through a Protocol it defines and `channels` implements, as `SimulationReader` (`snapshots` may not import `channels`).
- **Live mode and tunnel, never part of `make verify`.** One documented way to run API, worker and web with the Graph adapter, the webhook on, and the app secret and verify token from `.env`; it refuses with the simulator flag on, a value missing, or the local test values. The tunnel reaches **only** the webhook (GET handshake, POST) on a listener of its own; any other path there is 404. A make target runs `cloudflared` (TryCloudflare) to it and prints the callback URL to paste; nothing prints a secret.
- **Runbook** `docs/runbooks/whatsapp-phone.md`: the dashboard steps, a verify token made once into `.env`, connect on the card, Google Calendar connected (weekly reconnect in Testing), publish, the phone chat, the token's expiry (about 2027-02-09) and replacing it, troubleshooting (403 on signature, 131030 recipient not allowed, nothing arrives). Plus reference, ADR-031/032/033 dated notes, overview (§3 channels, ports), design README "Integrations as built", `.env.example`, one `CLAUDE.md` line.

### Out of scope
Registering the callback URL through the API (a per-number `webhook_configuration` override needs a management permission the system user may lack; one paste per run is enough for a demo: rejected as heavier); a rate limit in front of the webhook (BEFORE_PILOT N4: stays, see Risks); the worker marking a dead token itself (a new job write grant under T043; the owner's check marks it); 360dialog, Embedded Signup, coexistence (T232, T407); templates, outbound, media fetch, transcription; `biz_opaque_callback_data`; a second worker (BEFORE_PILOT T315 item 3); any prompt, tool, rendering or eval change. From the canvas, left out (not drawn disabled): the phone-line card's telephony rows (routing, recording notice, caller ID, test call, recording settings), the health table, "פרטים טכניים", "בשלב הבא", "חיבור ספק", checks "every 5 minutes".

### Steps
1 references · 2 migration, policies, isolation, pins (may be reviewed early) · 3 Graph adapter, fake Graph, worker wiring · 4 connect/check/disconnect routes and contracts · 5 card, gate, strings · 6 live mode, tunnel, runbook, docs · 7 the owner's run (criteria marked O). Each step ends with its checks green.

### Acceptance criteria
CI (fakes and Meta's documented answer shapes; no network, no real Graph call):
1. Connect as owner with a number ID and token the fake Graph accepts: a connection and one sealed row exist; no API answer, OpenAPI field, log line, audit row or job payload holds the token; the ciphertext does not open bound to another business or connection.
2. Each refusal of the connect list answers its code and writes nothing; an operator, a viewer and another business's owner are refused by the service, and the database refuses their direct INSERT and UPDATE and shows them no sealed row.
3. "בדיקת חיבור" stores each code; `unavailable` changes nothing; reconnect re-seals; after "ניתוק" the status is `disabled`, no sealed row remains, a signed webhook for that number answers 200 and stores nothing, and connecting the same number again works.
4. A signed inbound message on a real connection: the worker sends her reply through the Graph adapter with that connection's token (the fake sees the bearer and the recipient); a 4xx is `failed`, a timeout or 5xx `unknown`, neither resent; a simulator connection's turn makes no Graph call; the webhook path never reads a token.
5. Tenant isolation: the new table and columns in the matrix for users and the job; the job reads only its business's sealed row.
6. The `whatsapp` gate fails only for a real connection whose last check says reconnect, the publish page names it, a rollback passes.
7. The card's four states and roles (vitest), and e2e on the fake Graph: connect, check, disconnect; he (RTL) and en; screenshots at 390 and 1280 px in `tasks/evidence/T318/`.
8. Live mode refuses each bad start above; the webhook listener answers 404 on any other path; plain `make start` and `make whatsapp-sim` behave as before, also after a real connection exists.
Owner's phone (O), after the runbook; the verifier rehearses it up to the Meta dashboard:
9. O: the dashboard verifies the callback URL through the tunnel.
10. O: the card shows the test number connected; "בדיקת חיבור" says ok.
11. O: "שלום" from the phone gets her Hebrew reply (the signature over a real Hebrew body passes); her slot list and buttons read right to left with titles uncut (screenshots into the evidence).
12. O: booking a slot, she says it is booked only after the event exists, and the event is in Google Calendar; asking again for that slot is refused.
13. O, optional: a handoff, then a reply from "שיחות", reaches the phone.

### Files likely touched
- `supabase/migrations/` (one new file, and its job-policy file as T303 did)
- `apps/api/src/aibos_api/modules/channels/` (adapter, fake Graph, connect service and routes, `connections.py`, `outbox.py`, `turn.py`, `__init__.py`); `modules/snapshots/{gates,service,router}.py`; `modules/audit/service.py`; `core/settings.py`; `app.py`; `pyproject.toml` (routers contract)
- `apps/workers/src/aibos_workers/{worker,whatsapp}.py`
- `apps/web/src/components/integrations-*.tsx`, `publish-gates.tsx`, `src/api/`, `src/business/`, `src/app/[locale]/businesses/[id]/integrations/page.tsx`, `messages/{he,en}.json` (shared with T459: rebase)
- `packages/api-contracts`; `tests/integration/test_whatsapp_*` (receptionist group), `tests/tenant-isolation/`, `tests/e2e/{integrations.spec.ts,playwright.config.ts}`
- `scripts/start.sh`, a tunnel script, `Makefile`, `.env.example`; `docs/references/whatsapp-cloud-api.md`, `docs/runbooks/{whatsapp-phone,README}.md`, `docs/architecture/overview.md`, ADR-031/032/033, `docs/design/README.md`, `CLAUDE.md`

### Tests
- Unit: the adapter on `httpx.MockTransport` (send bodies; each outcome code; the bearer never in an exception or `caplog`; no proxy; fixed host); connect and check codes; settings bounds; live-mode refusals; the webhook-only listener's routes.
- Integration (stack): connect, reconnect, check, disconnect with the fake Graph; database refusals by role; the worker turn and a staff reply through the Graph adapter; the simulator unaffected; the gate.
- Tenant isolation: every new table, column and verb, user and job principal.
- Web: vitest for the card and the gate's line; Playwright `integrations.spec.ts`. No Haiku call is needed (the owner's run makes a few through the existing turn, cents).

### Review panel
- `reviewer`: always.
- `security-reviewer`: a third-party secret at rest and in the worker, new RLS and grants, a public endpoint opened to the internet.
- `qa-reviewer`: `security`/`schema`; every refusal, isolation case and outcome code needs a test that fails at the right layer.
- `ux-reviewer`: a full-track `ui` card with four states, roles and a form, RTL. (`eval-engineer` not needed: no prompt or tool change.)

### Risks, invariants and what to read first
- Invariants 1–3 (new table with RLS; connect runs as the user; nothing uses the service role), 16 (signature on the raw bytes before parse, stored once: now on Meta's bytes); ADR-033 decision 7 (never shown); ADR-031 decision 4 (at most once).
- The tunnel opens the laptop to the internet: only the webhook listener is reachable, the hostname is random per run and lives only while the owner runs it, Quick Tunnels cap 200 in-flight requests (Cloudflare's page). That is why N4 stays for the pilot's hosted ingress (proposed BEFORE_PILOT trigger: the first hosted deploy).
- Still unverified after this task unless the phone shows it: UTF-16 versus code points in titles (her labels are Hebrew and emoji-free; the renderer keeps its margin). The reference records what the run saw.
- If real webhooks lack `from_user_id`, T315's parser drops the message: stop and report, do not re-key contacts on the phone.
- The owner's token and app secret: no agent reads or prints `.env`'s values; the verifier works on the fake Graph.
- Read: ADR-031, ADR-032, ADR-033, ADR-042; `docs/references/whatsapp-cloud-api.md`; T303's `integrations/{router,connections}.py` and `integrations-calendar-card.tsx`; `docs/runbooks/{connect-google-calendar,whatsapp-simulator}.md`; `docs/design/README.md` and `docs/design/screens/Integrations.dc.html` (no WhatsApp card is drawn: follow the calendar card; the canvas's "בשלב הבא" WhatsApp tile is not this card).

### Questions for the owner
1. A migration is needed (the plan expected none), so the row gains `schema` and waits for the migration slot. The job role gains SELECT on the sealed WhatsApp token, under ADR-020's residual until T043, as you accepted for the calendar (T303 Q4). Accept? Step 1 and the adapter can start before the answer.
2. Where your phone run happens. Recommended: on the branch before merging, with the four `WHATSAPP_*` lines and a verify token in the task worktree's `.env` (you paste them, or allow the orchestrator to copy them). Otherwise merge on CI and the verifier, run from `main`, and any failure is a fix task.
3. Your token expires about 2027-02-09. A system-user token with no expiry avoids a reconnect before T313's demo; the runbook covers both.
Owner steps (not questions): a verify token in `.env`; paste the callback URL each run and subscribe `messages`; if nothing arrives, subscribe the app to the WABA (it may need a permission the system user lacks, added in Business Settings); the calendar connected within its 7 days.

### Owner approval
Needed: yes (`security`, `owner`, and the migration: `schema`) · Given on: 2026-12-17, the brief as written. Answers:
1. Accepted: the job role gets SELECT on the sealed WhatsApp token, as for the calendar (T303 Q4), until T043.
2. The phone run happens **from `main`, after merge** (CI and the verifier first); a failure there is a fix task. The verifier rehearses criteria 9–13 up to the Meta dashboard on the fake Graph; criteria 9–13 stay open on the board for the owner.
3. Keep the current token (expires about 2027-02-09). The runbook notes that a system-user token with no expiry can replace it; the owner will use one for testing later.

---

## Build log — written by `builder`

**Step 1 (references).** `docs/references/whatsapp-cloud-api.md` "Connecting the test number". Surprises: key on `error.code`, not the status; code 100 cannot tell "no number" from "no permission"; the proof must check the returned `id`; "v27.0" not reproducible, Graph version defaults to v25.0. Open for the owner's phone: whether the test number takes `recipient`; the permission `subscribed_apps` needs.

**Step 2 (migration).** `20261217130000_whatsapp_connection.sql` (+ `..._job_policy.sql`), throwaway databases only; the shared one is untouched. `channel_credentials` (sealed token; owner/administrator all verbs, job SELECT only); `channel_connections` gains the card columns, INSERT narrowed to owner/administrator, UPDATE by column grant, generated `simulated` (`sim.%`), unique `channel_connections_one_active_real_key`. Harness edits: `ColumnGrant.insert=None`, `PINS_NEED_FLAG`, `IsolationEntry.grants_until`, the id-rekey skip, `JOB_GRANTS_T318`.
- CLOSED (merge window, 2026-12-17): the migration is on the shared database and every tolerance and the `t318_applied`/`t318_required` gate are removed; kept for good: `ColumnGrant.insert=None`, the id-rekey skip.

**Step 3 (Graph adapter).** `channels/graph.py`, `fake_graph.py`, `token.py`; the worker picks the adapter per job by `channel_connections.simulated`. Outcome by `error.code`; a 3xx is never followed; `ConnectError` is REFUSED; send under `asyncio.timeout`; client `trust_env=False`; sends take `phone=` (verified phone, else `recipient=<BSUID>`); the token is opened per send under the job principal, never held. Settings `WHATSAPP_GRAPH_VERSION`, `_SEND_SECONDS`, `_CONNECT_SECONDS`, `WHATSAPP_GRAPH_FAKE` (local only).

**Step 4 (connect, check, disconnect).** `whatsapp_connect.py`, `connect_routes.py` (`/v1/businesses/{id}/channels/whatsapp`: GET card; POST connect, check; DELETE). Proof first, no transaction open during the Meta call; a refusal is HTTP 200 with `outcome` and nothing written; same number again is `reconnected`; after "ניתוק" the `disabled` row comes back `active`. Check stores `ok`, `token_refused`, `number_not_found`, `unreadable`; `unavailable` stores nothing; `needs_reconnect` is derived from the last code. Audit: ids and codes only. `WHATSAPP_GRAPH_FAKE` gives the API a permissive fake Graph (`fake-token*`; ids starting `999` not found).

**Step 5 (card, gate).** `integrations-whatsapp-card.tsx`, `api/whatsapp.ts`, `business/whatsapp-actions.ts`; gate `whatsapp` after `calendar` (`WhatsappReader`, `WhatsappGateReader`; the active real row's `last_check_code` in `NEEDS_RECONNECT_CODES` blocks publish). Screenshots of the five states: `tasks/evidence/T318/` was never committed (throwaway page).

**Step 6 (live mode).** `make start-live` (`scripts/whatsapp_live.py check` first, before the stack, names variables never values), `make whatsapp-tunnel` (`cloudflared`, never run here), `core/webhook_only.py` (forwards GET/POST on exactly `/v1/webhooks/whatsapp`, 404 else) + `create_webhook_listener`; runbook `docs/runbooks/whatsapp-phone.md`. Added: the Graph adapter logs `graph send not accepted` with Meta's code and the HTTP status only. Web `sim.` prefix rule removed (the API excludes by `simulated`).

**Fix pass (review panel), commit `T318 fix:`.** R1 e2e ids from `runTag()` per test, shown number derived (CI `e2e` failed on the shared id; not run here: shared database lacks the migration). U1 answer under the form's button, no empty actions row, focus moves to it (e2e `toBeFocused`; no `outline-none`, `design-rules` bans it). S1 `create_webhook_listener` refuses an empty secret/token or either test value whatever `APP_ENV`. S2 listener line blanks `CONNECTION_CREDENTIALS_KEY`, `ANTHROPIC_API_KEY`, `GOOGLE_OAUTH_CLIENT_SECRET`; test pins it and that Settings load. R2 "החלפת אסימון" on a connected card (same number, same proof). R3 `channel_connections_provider_account_key` is now partial (`where status = 'active'`, same name): a disabled number is free for another business, the webhook lookup (active only) is unchanged. R4/U3 number id read-only on reconnect, check text no longer says to edit it. U2/U4/U5/U6 no "·", `noValidate`, wording, connected-state line. Q1-Q6 administrator route test, `recover`'s verified phone (mutation fails it), `whatsapp-actions.test.ts`, `paths` asserted plus raw-path variants, oversized id/token, check with no sealed row, disconnected meanwhile, four T318 mutation plants. Also fixed CI `integration-rest`: `test_billing_shadow` used a real-kind account with the simulator's port, now `sim.`.
- Hebrew to approve: NEW `stateText.connected` "כדי שהמזכירה תענה בפועל צריך גם גרסה מפורסמת, ושכתובת ה-callback והשדה messages יהיו מוגדרים בלוח של Meta."; `form.numberIdFixed` "החיבור מחדש הוא לאותו מספר. כדי לחבר מספר אחר, נתקו קודם."; `replaceToken` "החלפת אסימון". CHANGED `result.connect.connected` "המספר חובר."; `result.checked.number_not_found` "Meta לא מוצאת את המספר. כדי לנסות מספר אחר, נתקו את הזה וחברו את המספר הנכון."; `loadError.text` "כרטיס היומן לא הושפע. רעננו את העמוד ונסו שוב." (earlier steps' Hebrew: `Integrations.whatsapp.*`, `Publish.gates.whatsapp.*`).
- Commands: `make lint`, `typecheck`, `imports` (26 kept), `contract-check` ok; web vitest 4820 passed (`make test` green); `make tenant-isolation` 1903 passed, 31 declared skips; `make integration` 3418 passed, 8 skipped, 1 failed: `test_evals.py::test_the_real_sets_all_run_on_the_shared_port...` (fails the same alone on this laptop, no model key in the worktree; not touched by T318; the CI leg that runs it passed on the pushed commit); `pytest` of the connect (41), graph (26), billing_shadow (33), `test_webhook_only` (57), `test_whatsapp_live` (52) files pass. e2e NOT run here (CI runs it). Mutation: removing `recover`'s phone fails its new test.

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| R1 | major | `tests/e2e/integrations.spec.ts` (`NUMBER_ID`, both WhatsApp tests) | Both tests connect the same number id `104000000000001` on two different businesses, and nothing frees it: test 1 ends with it connected (and a disconnected row would still hold it, `channel_connections_provider_account_key`). Test 2's connect is then `number_taken`, so criterion 7's e2e fails in CI. A second `make e2e` on the same stack fails test 1 the same way. | CI `e2e` leg: test 2 waits for `data-whatsapp-state="connected"` and gets `not_connected` with `[data-result="number_taken"]`. Fix: a number id per test and per run (digits from `runTag()` or random), and derive the expected `+1 555-…` from it. | fixed in 239baac5 |
| R2 | minor | `integrations-whatsapp-card.tsx:178` (`form` only when `not_connected`/`needs_reconnect`) | A token that still works cannot be replaced from the card. The runbook ("The token expires") and the owner's answer 3 (swap to a system-user token) expect "חיבור מחדש" before the old token fails. Today the only way is "ניתוק" and then connecting again, and the chat stops in between. | Connected card, owner: no token field and no "חיבור מחדש" button. Only "בדיקת חיבור" and "ניתוק". | fixed in 239baac5 |
| R3 | minor | `whatsapp_connect.py:26-27`, `test_a_number_another_business_disconnected_stays_theirs` | A `disabled` row keeps the number from every other business forever. The refusal says "already connected to another business", which is false after "ניתוק", and no screen frees it. Nothing is gained, because a connect needs Meta's proof with a token for that number anyway. Likely in the owner's demos (demo-salon's business, then `demo-brain`'s for T313). | Business A connects, then disconnects. Business B's owner connects the same number with a token Meta accepts and gets `number_taken`. Only hand SQL frees it. | fixed in 239baac5 |
| R4 | minor | `messages/{he,en}.json` `result.checked.number_not_found` vs `connect()` | The check's text says to check the number id and reconnect, and the reconnect form lets the id be edited. But any other id, while the old row is `active`, is refused as `second_number` ("disconnect it first"). | needs_reconnect card: change the id in the form and press "חיבור מחדש". The answer is `second_number`. | fixed in 239baac5 |
| R5 | minor | Build log | 38 lines against the 30-line limit (workflow.md). | — | fixed in 239baac5 |

Checked and found sound, so not listed above: refusals as `outcome` in a 200 body (as T303's callback; nothing is written, and the tests pin it). ConnectError gives REFUSED and ConnectTimeout gives UNKNOWN: both are never resent, and a ConnectError (TLS included) means no request byte left. The section title is `button_text` (at most 20 characters, under 24). `phone=` on the port: only `phone_verified` E.164 is used, from `wa_id`. The token is opened per send in a side job transaction, with no cache and none in a payload or log. `simulated` is the one rule for the worker, card, gate and `ensure_simulated_connection`; route-validated digits keep a real id from ever matching `sim.%`. The partial unique index, and the race test that maps it to `second_number`. Live mode refuses each bad start, and the API on 8010 has the webhook off. `WebhookOnly` forwards an exact path and GET/POST only, and answers 404 for everything else, websockets included. The `graph send not accepted` line holds only the status and Meta's code. No transaction is open during a Meta call (pinned by `pg_stat_activity`). Audit rows hold ids and codes. Invariants 1–3, 8, 13, 14 and 16 hold. The RLS and the column grants match the brief, with the job on SELECT only. `snapshots` reaches the gate through a Protocol. RTL: numbers sit in `bdi dir=ltr` and no physical CSS is used. All strings are in both locales, and the card has empty, error and not-set-up states. I ran `apps/api/tests/test_webhook_only.py` and `test_channels_graph.py`: they pass.

Verdict: changes needed (R1).

### UX — `ux-reviewer`

Looked at: the card rendered from a throwaway page with made-up data (deleted; shared database and migration untouched) at 390 and 1280 px, he and en, owner, operator-style read-only (viewer), the reconnect form submitted with no session, the disconnect dialog; the builder's screenshots in `tasks/evidence/T318/`; the code and both locale files. Checked and fine: `lang="he"`/`dir="rtl"`, the phone number and number ID in LTR isolates, logical classes only, no horizontal scroll at 390 or 1280, tap targets 44 px, labels tied to fields, hints via `aria-describedby`, visible focus ring, the dialog (native modal, labelled, focus on "ביטול", Escape closes), focus to the heading after a disconnect, all 8 connect outcomes, 5 check codes and 5 failure statuses have a key in both locales, the gate line follows the calendar's pattern, the card follows the calendar card's pattern and the design README's notes. No blocker.

| # | Severity | Where | What is wrong | How to see it | Status |
|---|---|---|---|---|---|
| U1 | major | `apps/web/src/components/integrations-whatsapp-card.tsx:326`, `:333-356` | The answer to "חיבור מחדש" / "חיבור המספר" is not where the owner is looking, and focus is lost. The result paragraph (`WhatsappResult`) is drawn after the actions row, so on a reconnect it sits below "ניתוק", out of view on a phone: measured at 390x844 after a submit, the submit button's bottom was at 860 px and the message at 936 px (viewport 844). On "not connected" the empty actions `<div>` (line 334, rendered with no child) adds a blank gap between the button and the message. The submit button is `disabled` while pending, so focus falls to `<body>` and stays there (measured: `activeElement` is BODY after the answer); on a success the form unmounts, same result. A sighted phone user pressing the button sees the token field empty itself and nothing else, which is exactly the case for the 8 refusals the task is about; a keyboard user restarts from the top of the page. | 390 px, he, owner, state needs reconnect or not connected: fill the form, press the button, no session needed (the answer is "אין חיבור" / an error): the message is below the fold, focus is on body. | fixed in 239baac5 |
| U2 | minor | `integrations-whatsapp-card.tsx:212` | The "·" separator is a separate span, so when the verified name and the number do not fit on one line the dot is left dangling ("מספרת דנה ·" then the number on the next line; also in `whatsapp-card-needs-reconnect-he-390.png`). Keep the dot with the name, or use a separator that goes away on wrap. | 390 px, he, needs reconnect, verified name of a few words. | fixed in 239baac5 |
| U3 | minor | `integrations-whatsapp-card.tsx:142`, `:301` | In "needs reconnect" the number ID is shown twice (the "מזהה המספר" row and the prefilled field) and the field is editable, but a different ID can only end in `second_number`/refusal ("reconnect = same number"). Make it read-only on a reconnect, or leave it out of the form (the API knows the number). | Needs reconnect state, owner. | fixed in 239baac5 |
| U4 | minor | `integrations-whatsapp-card.tsx:298-300`, `:318-319` | `required` and `pattern` use the browser's own validation bubble, in the browser's language (not necessarily Hebrew) and with no `title` explaining the pattern; the carefully worded `result.invalid` (digits only / no spaces) is then reached only by a script. Either let the action say it (`noValidate`, which also keeps one voice and one place for the message) or add `title` and keep both. | he, owner, not connected: type letters in "מזהה מספר הטלפון" and press the button, with the browser set to English. | fixed in 239baac5 |
| U5 | minor | `apps/web/messages/he.json:2216`, `en.json:2216` (`loadError.text`) | "The calendar above" is true on a phone only; from 1024 px the two cards are side by side (`lg:grid-cols-2`) and the calendar is beside it, not above. Wording is the owner's call (note below), but the position claim is wrong at one of the two widths. | 1280 px, force the WhatsApp read to fail. | fixed in 239baac5 |
| U6 | minor | `he.json:2141-2142`, `:2184+` (`stateText`, `result.connect.connected`, the dialog) | The card tells the owner she "answers on it from now on" / that a connected number is enough, but nothing says that a published version and Meta's callback and `messages` subscription are also needed (the runbook says it; "מחובר" only proves the token and the number). Owner and administrator land on a green pill and wait for a reply that cannot come. A one-line pointer ("הפרסום וההגדרה בלוח של Meta נדרשים"), or the wording softened, is for the owner to decide. | Connect, then write to the number before publishing. | fixed in 239baac5 |

**Notes to the owner (Hebrew, not requirements; all of `Integrations.whatsapp.*` and `Publish.gates.whatsapp.*` is the builder's draft and needs your approval):**
- "אסימון" and "מזהה מספר הטלפון" are Meta's own words and the form says where to find them; the owner decides whether a salon owner who is not technical needs one plain line ("העתיקו מהלוח של Meta") more.
- "On this machine" wording: "לא מוגדר במחשב הזה" and "האסימון לא נקרא במחשב הזה" (`stateText.not_set_up`, `checkResult.unreadable`, `result.checked.unreadable`) speak of "this machine", which is how the calendar card already reads, but a salon owner on the hosted product will not know what "this computer" is.
- The product name is written both "וואטסאפ" and "WhatsApp" ("אפליקציית WhatsApp" in `cannot.appReplies`, the card title "WhatsApp"); elsewhere in the app it is "וואטסאפ".
- The card says "המזכירה" in some lines and "היא" in others ("מה היא עוד לא עושה"), and sentences start with "Meta" (a Latin word at the start of a Hebrew sentence, which reads fine but looks abrupt).
- `dialog.description` says "המזכירה תפסיק לענות" also when the card is already at "צריך חיבור מחדש" and she is not answering.
- "בעלי העסק ומנהלים" (`readOnly`) and the imperative "חברו מחדש" shown to an operator or viewer who cannot do it: your call whether the read-only state should name who to ask.

Counts: 0 blocker, 1 major, 5 minor, notes above. Not verified: the card with the real API and e2e (blocked by the missing migration; the throwaway render used made-up data), screen reader output (read from the markup: both live regions are always in the DOM, which is right), the publish page rendered (read `publish-gates.tsx` and the strings; the vitest covers the line).

Verdict (UX): changes needed (U1).

### Security — `security-reviewer` (at c6355a75)

| # | Severity | Where | Attack | Fix direction | Status |
|---|---|---|---|---|---|
| S1 | minor | `app.py:233-245` (`create_webhook_listener`); `scripts/start.sh:135` | The internet-facing listener only refuses the repository's public test app secret and verify token through `whatsapp_live.py check`; the factory itself accepts them, because start.sh gives it `APP_ENV=local`, which turns off Settings' own refusal. Proved: with `APP_ENV=local WHATSAPP_WEBHOOK_ENABLED=1` and both `LOCAL_TEST_*` values, `create_webhook_listener()` returns a `WebhookOnly` (scratch test, 1 passed). Anyone who starts the listener another way (by hand, a later script) then accepts forged signed POSTs from the internet: paid model turns and Graph sends with the owner's token. | Make `create_webhook_listener` refuse an empty value or either `LOCAL_TEST_*` value whatever `APP_ENV` is, with a unit test. | fixed in 239baac5 |
| S2 | minor | `scripts/start.sh:134-137`; `app.py:183-196` | The listener is the full `create_app()` and loads all of `.env`, so the one process reachable from the internet holds `CONNECTION_CREDENTIALS_KEY` (opens every sealed WhatsApp and Google token), `ANTHROPIC_API_KEY` and the Google client secret. It also runs as `aibos_api`, which can switch to the job role and read any business's sealed rows (the T043 residual). A bug in the body parse or the door would expose all of them, though the webhook needs none. | Blank them on the listener's command line (set `CONNECTION_CREDENTIALS_KEY`, `ANTHROPIC_API_KEY` and the Google client secret to empty values; check that Settings loads with them empty), plus a test in `test_whatsapp_live.py` that pins the line. | fixed in 239baac5 |
| S3 | minor | `20261217130000_whatsapp_connection.sql:89-97` (with T315's `grant insert` on the whole table) | BEFORE_PILOT T315 N1 is closed in the service only. The database still lets any owner or administrator INSERT a `channel_connections` row with a number id that was never proved. While the Data API is off, no user can reach that INSERT. On a hosted project with the Data API on (`supabase-local.md`, the M4 note: not ours to toggle by migration), one PostgREST INSERT of another salon's not-yet-connected number id routes that salon's customers' messages into the attacker's tenant. The global unique index then keeps the number forever (`number_taken`). | Not for this task. Reword the BEFORE_PILOT T315 entry (the diff leaves it saying N1 is open): N1 is done in the service; the database half (revoke `authenticated` INSERT on `channel_connections` and write it only through a server path, or keep the Data API off) is due at the first hosted deploy. | not fixed here: `BEFORE_PILOT.md` (database half, first hosted deploy) |
| S4 | note | `apps/workers/src/aibos_workers/whatsapp.py:188` | Plain `make start` now gives the worker the real Graph adapter and the sealed token for a real connection, while its webhook accepts the public test secret. A local process could forge an inbound and make the owner's number send. Local only (127.0.0.1, no CORS, custom header), and such a process can read `.env` anyway. | None needed. | note, no change |
| S5 | note | BEFORE_PILOT T315 N4 | Leaving the rate limit for the first hosted deploy is acceptable for a laptop tunnel. The hostname is random and lives only during the run; quick tunnels use a wildcard certificate, so the name is not in CT logs. A missing header is refused before any read, the body is capped at about 3 MB and the signature is checked before parsing. The worst case is about 200 × 3 MB of memory, with no path to data. | None. | note, accepted (N4 stays for the first hosted deploy) |

What I checked and found sound:
- **RLS and grants.** `channel_credentials` (role in every policy, job SELECT scoped by `job_business_id`, cascade); UPDATE limited by column grant, so `provider_account_id`, `business_id` and `simulated` cannot be written; the generated `simulated` column and the partial unique index.
- **Connect, check, disconnect.** `require_role(WRITERS)` runs before any Meta call. The proof checks that the returned `id` equals the number asked for. No transaction is open during a Meta call. Unique violations map by index name. Audit rows carry ids and codes only.
- **The token.** It is a `SecretStr`. 422s do not echo input (`core/errors.py`). The web action returns no state that holds it. The worker opens it per send in a side transaction that closes before the POST, bound to business, connection and purpose. A disconnected connection makes the queued sends REFUSED.
- **Graph adapter.** The host is a constant, the number id must be digits, the version is checked by a pattern, `trust_env=False` is enforced and redirects are not followed. The new log line holds two integers only.
- **Recipient.** `phone` is only `contacts.phone` when `phone_verified`, and the destination comes from the database, not from the model.
- **The fake Graph.** `WHATSAPP_GRAPH_FAKE` is refused without an explicit `APP_ENV=local`, in both the API and the worker. Live mode sets it to 0.
- **`WebhookOnly`.** It compares the whole decoded path. HEAD, OPTIONS, a trailing slash and websockets get 404 or are closed.
- **The webhook.** The verify token is compared in constant time and the signature is checked on the raw bytes before parsing.
- **Publish gate.** It reads in the caller's session.

Counts: 0 blocker, 0 major, 3 minor, 2 notes. Verdict (security): ready. S1 and S2 are a few lines each and worth doing before merge; S3 goes to BEFORE_PILOT.

### QA — `qa-reviewer` (at c6355a75)

No blocker, no major. Six minors, three notes. The tests are sound for criteria 1 to 6 and 8; criterion 7's e2e half is unrun (CI's `e2e` leg was still pending when this was written).

| # | Severity | Where | What is missing or weak | Input that slips through |
|---|---|---|---|---|
| Q1 | minor | `tests/integration/test_whatsapp_connect.py` (every route test) | `WRITERS = {OWNER, ADMINISTRATOR}` (`whatsapp_connect.py`): the brief says owner AND administrator act, but no test connects, checks or disconnects as an administrator through a route. The database half is covered (matrix role test, parametrized with `administrator`); the service half is not. | Drop `ADMINISTRATOR` from `WRITERS`: every test stays green and an administrator gets 403 on the card. |
| Q2 | minor | `apps/api/src/aibos_api/modules/channels/turn.py:1349` (`recover`) | The verified phone was added to the destination at three sites. `test_whatsapp_graph.py` asserts `to == VERIFIED_PHONE` for the claim (line 204) and the staff reply (line 520); nothing asserts it for `recover`. | Remove the last argument of `Destination(...)` in `recover`: a recovered reply goes out as `recipient=<BSUID>` instead of the phone (the case the reference leaves unverified for the test number), and no test goes red. |
| Q3 | minor | `apps/web/src/business/whatsapp-actions.ts` (no test file) | The three server actions carry the token, and their siblings (`billing-actions`, `details-actions`, `preferences-actions`) have vitest files. Nothing pins that a bad number or token never reaches the API, that no returned state holds the token, or that a 401 redirects. The e2e (unrun) checks only that the token is absent from the page. | Return `formData`'s token in the state, or drop the `NUMBER_ID`/`TOKEN` checks: vitest stays green. |
| Q4 | minor | `apps/api/tests/test_webhook_only.py:58` | `test_the_constant_is_the_route_the_application_serves` builds `paths` and never asserts on it; it compares the constant with a literal in the same file. The POST test does reach the real app through the wrapper, so a renamed route would still fail there, but this test proves nothing. The 404 list has no raw-path variants (`//v1/webhooks/whatsapp`, `/v1/webhooks/whatsapp%2F`). S1 above (the listener factory accepting the public test values under `APP_ENV=local`) has no test either. | Rename the route: the dead test stays green. A path form the server decodes to the webhook's path while the wrapper compares another is untested. |
| Q5 | minor | `test_whatsapp_connect.py` (connect, check) | Unhappy inputs not exercised: an oversized `phone_number_id` or `access_token` (`MAX_NUMBER_ID`, `MAX_TOKEN`, `connect_routes.py:107-108`) is never sent; a check whose connection lost its sealed row (`key_id is None`, the `left join` branch of `_open`) is not tried (only a wrong key is); the "disconnected meanwhile" branch of `check` (`raise NotConnected` after the Meta call) and a check racing a disconnect have no test. | Delete the `max_length` bounds, the `left join` no-row branch, or the `status = 'active' for update` re-read in `check`: all stay green. |
| Q6 | minor | `tests/tenant-isolation/test_schema_self_check.py` (`SHAPE_PLANTS`) | `testing.md` says each self-check rule has a mutation plant. T318 adds `ColumnGrant(insert=None, ...)` with the `channel_connections` update set, the `channel_credentials` pins and `JOB_GRANTS_T318`, with no plant (T303's `integration_credentials` has none either). | `grant update (provider_account_id) on public.channel_connections to authenticated`, `grant insert (id) ...` or `grant select on public.channel_credentials to anon`: nothing proves the self-check names it. |
| Q7 | note | `tasks/evidence/T318/*.png` | Acceptance 7 says e2e screenshots at 390 and 1280; these come from a throwaway page (disclosed in the build log). The e2e writes other names (`integrations-whatsapp-*`) with `E2E_SHOTS`. The verifier should replace them from a stack with the migration before the owner relies on them. | n/a |
| Q8 | note | `apps/api/tests/test_whatsapp_live.py:161` | The six `start.sh` refusals `pytest.skip` when the shell has no Node 24. CI has it, so they run there; a laptop shell without it shows a skip, not a pass. The two other refusals (`CONNECTION_CREDENTIALS_KEY`, `ANTHROPIC_API_KEY` missing) are pinned at `live.problems` only, not through `start.sh`. | n/a |
| Q9 | note | `tests/e2e/integrations.spec.ts` | Read against `integrations-whatsapp-card.tsx`, `fake_graph.py` and `playwright.config.ts` (`data-*` hooks, labels, button order per state, the `fake-token` family, `1555` plus the last seven digits written by `formatPhone`, focus to the `h2` after a disconnect, credentials key and `APP_ENV=local` from `googleFake`): no mismatch found. Not run; CI's `e2e` leg is the first run. It will not catch U1 (a message below the fold, focus on body). | n/a |

Fix pass (orchestrator, checked against each finding): Q1–Q6 fixed in 239baac5; Q7–Q9 notes (Q7, Q9 answered by CI's e2e and its screenshots).

What I checked and ran:
- **Migration window.** On the shared database (no T318 migration) with `CI=1`: `pytest tests/tenant-isolation/test_isolation_matrix.py -k "channel_credentials and real"` skipped nine cases and the run ended "9 undeclared skip(s) fail the run" (`pytest_sessionfinish`, `t318_required()`). `test_every_tenant_table_follows_the_tenant_rules[real]` and `test_the_schema_self_check_finds_nothing[real]` pass without `CI` and FAIL with `CI=1`, naming `public.channel_connections: the T318 migration is not applied ... [T318]`. `grants_of`, the job test and the role test fail the same way in code; `test_the_t318_gate_fails_under_ci_and_the_flag...` pins `t318_applied`. So CI cannot pass by skipping or by taking the older shape. CI's `isolation-matrix` and `isolation-rest` legs were green when I looked; the integration and e2e legs were pending.
- **Connect refusals.** All six codes (`not_set_up`, `token_refused`, `number_not_found`, `unavailable`, `number_taken`, `second_number`) have a test asserting the answer and that connections, sealed rows and audit rows are unchanged; proof-first is pinned by the `pg_stat_activity` test; the race for a second number is a real `asyncio.gather` against the partial unique index. 422s do not echo the token (`core/errors.py` strips `input`).
- **Check codes and Graph outcomes.** `ok`, `token_refused`, `number_not_found`, `unreadable` (no Meta call) store; `unavailable` (three scripts) changes nothing; the needs-reconnect audit is written once. The send table is tested per code and per status class (`REFUSED_CODES`, `UNKNOWN_CODES`, the class fallback, 200 without an id, redirect, timeout, `connect_error`), each with no secret in the error, chain or log; the read table likewise. Worker tests prove one attempt only, `failed` and `unknown` rows never resent, no Graph call for a simulated connection, a token that is gone, moved or altered sends nothing.
- **Roles and isolation.** The matrix role test attacks both tables as viewer, operator and administrator (owner control first, rolled-back trials, `428C9` for `simulated`, no DELETE on a connection, every other column refused); the job test reads only its business's sealed row and writes nothing on either table; four route cases are in the walk; a stranger gets 404 on every route.
- **Gate.** 17 unit cases; integration (simulator-only, never checked, `ok`, each reconnect code, disabled, refusal body, rollback passes); the publish page's vitest. Simulator beside a real number: two integration tests.
- **Not run by me:** `make e2e`, any whole stage, `make verify`. I ran only the two tenant-isolation selections above on the shared database (read-only or rolled back).

Verdict (QA): ready. The minors are for the builder's judgment; U1 (UX) is the one finding that needs a change.

---

## Verification — written by `verifier`

Commit 239baac5 (+ e3a74c8b, task-file only). Every database run was on a throwaway database; the shared database got no migration and no reset. No `cloudflared` run, no Graph or model call, no `.env` value read or printed. Not run by me: `make verify`, whole stages, the CI legs.

**Result: AC1-8 pass (7 verified directly, with the caveats below). AC9-13 owner, after merge (rehearsed to the Meta dashboard). 0 failed, 0 unverified among 1-8. Findings: V1 (below), no blocker.**

AC1-AC6, AC8 (API, worker, database), on throwaway databases with `REQUIRE_T318=1` (so no skip can pass):
```
$ uv run python tests/e2e/support/throwaway_run.py --cmd "uv run pytest tests/integration/test_whatsapp_connect.py test_whatsapp_graph.py test_whatsapp_sim.py test_whatsapp_staff_delivery.py test_whatsapp_turn_faults.py test_channel_tables.py test_job_role.py test_publish_view.py test_billing_shadow.py" REQUIRE_T318=1
236 passed, 2 failed
FAILED test_job_role.py::test_the_seam_schema_keeps_the_bracketed_prefix_check_after_switch_names
FAILED test_job_role.py::test_the_adapter_turns_a_library_task_name_into_job_rejected_and_no_row   (InvalidSchemaName: the throwaway has no queue schema)
$ uv run pytest tests/integration/test_job_role.py -k "bracketed_prefix or library_task_name"   (shared database)
2 passed
$ REQUIRE_T318=1 uv run pytest tests/tenant-isolation -k "not real"      (the suite's throwaway target, every migration)
1017 passed, 917 deselected
$ uv run pytest apps/api/tests/{test_channels_graph,test_webhook_only,test_whatsapp_live,test_publish_gates,test_settings}.py apps/workers/tests/test_whatsapp_turn_job.py
832 passed
```
The two failures are an artefact of the throwaway database (the job queue's schema is not built there), not T318: neither test is in T318's diff and both pass on the shared database. The `[real]` target of the isolation suite fails under `REQUIRE_T318=1` with "the T318 migration is not applied to this database (a skip is not a pass)" (18 cases): this is the declared merge window, and it is the proof that the suite cannot pass by skipping; it turns green only once the migration is applied after merge.
- AC1 pass: `test_whatsapp_connect.py` (connection plus one sealed row; no token in answer, OpenAPI, log, audit row or payload; ciphertext does not open bound to another business or connection) all pass.
- AC2 pass: the six refusal codes answer and write nothing; operator, viewer and a stranger refused by the service; matrix role test refuses their INSERT/UPDATE and shows no sealed row (throwaway target).
- AC3 pass: each check code stored, `unavailable` stores nothing, reconnect re-seals, disconnect leaves `disabled` with no sealed row, a signed webhook for it answers 200 and stores nothing, the same number connects again.
- AC4 pass: `test_whatsapp_graph.py` and `test_whatsapp_turn_job.py` (bearer and recipient seen by the fake; 4xx `failed`, timeout/5xx `unknown`, never resent; simulator connection makes no Graph call; webhook path reads no token).
- AC5 pass: new table and columns in the matrix, job reads only its business's sealed row (1017 passed above).
- AC6 pass: gate unit and integration cases pass; the publish page, real browser, throwaway database, a temporary spec (deleted, not committed):
```
VERIFY none       "מספר הוואטסאפ לא דורש חיבור מחדש\nעבר"
VERIFY connected  "מספר הוואטסאפ לא דורש חיבור מחדש\nעבר"
VERIFY he  "...\nלא עבר\n\nהמזכירה לא תוכל לענות ללקוחות בוואטסאפ:\n\nMeta לא מקבלת את האסימון או את המספר של וואטסאפ. צריך לחבר אותו מחדש.\nלחיבורים"
VERIFY en  "The WhatsApp number does not need reconnecting\nNot passed ... Meta no longer accepts the WhatsApp token or number. It needs to be reconnected.\nTo connections"
```
  Rollback is never gated: `test_publish_view.py` passes.
- AC7 pass: vitest `integrations-whatsapp-card`, `whatsapp-actions`, `api/whatsapp`, publish page: 4 files, 178 passed. e2e on the fake Graph, on one throwaway database, `make e2e` twice in a row (R1 fixed):
```
$ throwaway_run.py --cmd 'sh -c "make e2e E2E_ARGS=\"-g WhatsApp\" && make e2e E2E_ARGS=\"-g WhatsApp\""'
run 1: ✓ connect the WhatsApp number, each refusal, check, reconnect, disconnect (3.5s)  ✓ an operator reads ... (1.4s)  2 passed
run 2: ✓ ... (3.4s)  ✓ ... (1.4s)  2 passed   exit 0
```
  Screenshots seen by me: the answer to a refused connect is under the form's button (U1 fixed) at 390 px; connected card he/en; operator has no button.
- AC8 pass: refusals (see AC9-13 rehearsal; same script): simulator flag on, fake Graph on, each missing value, the two local test values each print a "not starting, because" line naming only the variable, rc=1; synthetic good values print "fit for the real number", rc=0; `make start-live` with the simulator flag on printed the refusals, "Nothing was started", `make: Error 1`. The listener answers 404 on any other path (below). Plain `make start` and `make whatsapp-sim` after a real connection: `test_whatsapp_sim.py` passes (simulator and real number side by side).

Real screenshots (replace the builder's throwaway-page `whatsapp-card-*.png`, which are removed): `tasks/evidence/T318/integrations-whatsapp-{not-connected,refused,connected,replace-token,needs-reconnect,operator}-he-{390,1280}.png`, `integrations-whatsapp-disconnect-dialog-he-{390,1280}.png`, `integrations-whatsapp-connected-en-1280.png`, and the publish gate `publish-whatsapp-gate-{he,en}-1280.png`. 17 files, more than the six the process asks for: the brief names both widths and both languages. Not captured as a real screenshot: the "not set up on this machine" state (vitest only), English at 390 px.

AC9-13, owner after merge, rehearsed with nothing real:
- `scripts/whatsapp_live.py check` and `make start-live`: see AC8; the repo's own `.env` has the local test values, so a plain `make start-live` today refuses (also `ANTHROPIC_API_KEY` missing in that worktree's `.env`): correct.
- `make whatsapp-tunnel WA_TUNNEL_ARGS=--dry-run`: `whatsapp-tunnel (dry run, nothing started): /opt/homebrew/bin/cloudflared tunnel --url http://127.0.0.1:8011` and `https://<random>.trycloudflare.com/v1/webhooks/whatsapp`. Without the app running: "nothing listens on 127.0.0.1:8011 ... make start-live", rc 1.
- The listener (`create_webhook_listener`, the key blanked as `start.sh` does, synthetic secret and verify token, throwaway database, port 8097):
```
GET handshake right token: (200, b'12345')      wrong token: (403 forbidden)
POST good signature (Hebrew body), unknown number: (200, {"status":"ok"})
POST bad signature: 403    POST no signature: 403
GET /health /v1/businesses /v1/webhooks/whatsapp/ /V1/webhooks/whatsapp //v1/webhooks/whatsapp /v1/webhooks/whatsapp/x /docs /openapi.json -> 404 each
PUT and DELETE on the webhook path -> 404
```
- Runbook `docs/runbooks/whatsapp-phone.md` read against the code: ports (8010, 8011, 3000), `make` targets (`start-live`, `whatsapp-tunnel`, `demo-salon`), `WA_TUNNEL_ARGS`, variable names, the log lines `whatsapp webhook` (`unknown_numbers`) and `graph send not accepted` (`http_status`, `meta_code`), the migration command (`pnpm exec supabase --agent no migration up`, as `local-stack.md`), the curl check (403 and 404) and the refusal list all match. Wording nits, no action needed: "the API terminal's line" is the `make start-live` terminal (all processes share it); the runbook says the card shows "לא מוגדר" before the migration while the page may fail to load instead (it says both).
- Still only the phone can show (AC9-13): Meta accepting the callback through the tunnel, the real Graph answer shapes, a `recipient` for the test number, `subscribed_apps` permission, UTF-16 titles, the real booking in Google Calendar.

Findings:
- V1 (note, harness): `--repeat-each` on the e2e fails every test on its second round at sign-up (the email is built from one `E2E_RUN` tag per run, so the second sign-up hits an existing account). Not T318: it is true for any spec. "Twice on the same stack" was proved with two `make e2e` runs on one throwaway database instead.

Definition of done (full track, `ui`, `security`, `schema`, `owner`):
- Criteria met: AC1-8 yes; AC9-13 owner's, open on the board by the owner's choice.
- CI green on the latest push: not checked by me (the orchestrator's).
- Tests for new behaviour: yes. Review ran with every finding fixed or placed (S3 in `BEFORE_PILOT.md`): the status column says so; not re-reviewed by me.
- Scope, no secrets, no hard-coded limits (the Graph version and timeouts are settings): nothing seen against; not audited line by line.
- Docs, bookkeeping (board row, Outcome, HANDOFF): not mine, Outcome is empty until the orchestrator.
- `schema`: migration applies on a fresh database (every throwaway above); on the current shared database it is not applied by design. Isolation tests: yes.
- `security`: wrong user and wrong business cases tested (AC2, matrix); abuse by an inbound body: signature before parse, shown on the listener.
- `ui`: ux-reviewer's U1 verified fixed on screen; Hebrew RTL and English seen; 390 and 1280 seen; empty, loading and error states exist in code and vitest; `make e2e` for the WhatsApp journey passes (twice); the Hebrew is still the owner's to approve (list in the build log).
- Not met yet: the owner's Hebrew approval and criteria 9-13.

---

## Outcome — written by the orchestrator

- Pull request: #166 (merged 2026-12-17). Criteria 1–8 verified (CI and the verifier, on a fake Graph); 9–13 are the owner's phone run from `main`, on the board.
- What works: the WhatsApp card on "חיבורים" (proved with Meta before any write, the token sealed), replies through the Graph adapter at most once, the `whatsapp` gate, `make start-live` + `make whatsapp-tunnel` with only the webhook reachable, runbook `docs/runbooks/whatsapp-phone.md`.
- Review: one round, two majors (shared e2e number ids; the answer below the fold) and all minors fixed in 239baac5; the e2e then failed on the publish spec's gate count (six → seven), fixed in 9c0382cf.
- Merge window: the migration applied to the shared database 2026-12-17; the tolerances removed in 5f3be1c0 (`make tenant-isolation` 1934 passed, no skips).
- Added to `BEFORE_PILOT.md`: the T315 N1/N4 entry re-triggered to the first hosted deploy (the database half of N1, S3); T318 · T043 (the job role reads the sealed token); T318 · the owner's phone run (what only Meta can show).
- Docs, rules or skills changed because of what we learned: a migration a brief did not expect still takes the slot (the plan said "none"); a new publish gate changes the publish e2e's count, so a verifier runs every spec that counts gates, not only the task's filter; the reference's Graph version and 131030 rows corrected from Meta's pages.
- Board cleaned on the owner's ask: T451–T458 and T325 moved to Done, two approved owner items removed, T459's unmerged review fixes named.
