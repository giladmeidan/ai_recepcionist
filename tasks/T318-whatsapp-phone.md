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

**Step 1 (references).** Reference only: `docs/references/whatsapp-cloud-api.md`, "Connecting the test number". Verified: send answer and error body; codes 190 (token), 10 and 200-299 (permission); the number read and its fields; a one-section list needs a `title`; dashboard steps. Surprises: Meta says to key on `error.code`, not the status; code 100 (subcode 33, forum threads only) cannot tell "no number" from "no permission"; the proof must check the returned `id`; "v27.0" could not be reproduced, so the Graph version defaults to v25.0. Left for the owner's phone: whether the test number takes `recipient`; the permission `subscribed_apps` needs. No blocker.

**Step 2 (migration).** `20261217130000_whatsapp_connection.sql` (+ `..._job_policy.sql`), applied to throwaway databases only; the shared one is untouched.
- `channel_credentials` (sealed token, cascade with the connection; owner/administrator all verbs, job SELECT only). `channel_connections` gains the card columns (time and code as a pair), INSERT narrowed to owner/administrator, UPDATE by column grant. Orchestrator amendment: generated `simulated` (`sim.%`) and unique index `channel_connections_one_active_real_key`.
- Harness edits forced by it: `ColumnGrant.insert=None`, `PINS_NEED_FLAG`, `IsolationEntry.grants_until`, the id-rekey skip, `JOB_GRANTS_T318`. Tests: the matrix role test, a job test, three `test_channel_tables` cases.
- OPEN, STEP 6 (gone BEFORE the branch is pushed): the tolerances for the shared database, which lacks the migration: `absent_on={"real"}` on `channel_credentials` and `channel_connections`, `grants_until`/`grants_of`, `PINS_NEED_FLAG`, the `skip` on `real` in the three T318 tests. Under `CI` or `REQUIRE_T318=1` (`t318_required()`) they FAIL, so CI cannot pass on them. Kept for good: `ColumnGrant.insert=None`, the id-rekey skip.

**Step 3 (Graph adapter).** `channels/graph.py`, `fake_graph.py`, `token.py`; the worker picks the adapter per job by `channel_connections.simulated`.
- Outcome by `error.code`, status class only as fallback; a 3xx is never followed; `ConnectError` is REFUSED; a list's section title is its `button_text`; the send is under `asyncio.timeout`; the client must have `trust_env=False`. The sends take `phone=` (the contact's verified phone, else `recipient=<BSUID>`). The token is opened by each send under the job principal, never held. Settings `WHATSAPP_GRAPH_VERSION`, `_SEND_SECONDS` (max 15, under recover), `_CONNECT_SECONDS`, `WHATSAPP_GRAPH_FAKE` (local only).
- `ensure_simulated_connection` sees only `simulated` rows; `test_whatsapp_sim.py`'s `chat` now uses a `sim.` account.

**Step 4 (connect, check, disconnect), 2026-12-17.** `channels/whatsapp_connect.py` (`WhatsappConnections`, on `app.state.whatsapp`), `connect_routes.py` (`/v1/businesses/{id}/channels/whatsapp`: GET card; POST connect, check; DELETE), `graph.read_number`.
- Proof first, no transaction open during the Meta call (a test reads `pg_stat_activity` from the fake's hook); then one short transaction. A refusal is HTTP 200 with `outcome` (T303's callback pattern), nothing written: `not_set_up`, `token_refused`, `number_not_found`, `unavailable`, `number_taken` (the provider/account unique), `second_number` (checked first, and the unique index maps a race). Same number again is `reconnected` (re-seal, same row); after "ניתוק" the `disabled` row of the same number comes back `active`.
- Check stores `ok`, `token_refused`, `number_not_found`, `unreadable` (the sealed token does not open: no Meta call); `unavailable` stores nothing. The card's `needs_reconnect` is derived from the last code (status stays `active`); `channel.needs_reconnect` is audited once per change. Disconnect deletes the sealed row, sets `disabled`, clears the check pair; the token is not revoked at Meta (no call exists). Audit: ids and codes; new `channel.disconnected`, `channel.needs_reconnect`, target `channel_connection`.
- `WHATSAPP_GRAPH_FAKE` gives the API a PERMISSIVE fake Graph (the token types the outcome: `fake-token` proves any number, `fake-token-refused`, `-permission`, `-down`, `-garbage`; ids starting `999` are not found), so step 5's e2e needs no shared state. Response models are `Whatsapp*` (a `CheckResult` of T303 exists).
- Matrix: 4 route cases (A has a connection and no sealed token), `test_b_connecting_a_number_a_holds_...`. The database's refusal of an operator's or a viewer's INSERT/UPDATE is step 2's matrix test.
- Commands: `uv run pytest tests/integration/test_whatsapp_connect.py` 34 passed; with `test_whatsapp_graph`, `_webhook`, `test_channel_tables`, `test_audit_events`, `test_integrations_routes` 172 passed; `apps/api/tests/test_channels_graph.py test_audit.py test_user_routes.py test_settings.py` pass; `make tenant-isolation` 1906 passed, 24 skipped; `make test`, `lint`, `typecheck`, `imports` (26 kept), `contract-check` ok. Mutation: a connect that skips the proof fails 7 tests.

**Step 5 (card, gate, strings), 2026-12-17.** `integrations-whatsapp-card.tsx` beside the calendar's (four states; the token a `new-password` field that React empties after every action, only the number id kept; the number through `phone-format.ts`; a `sim.` card is dropped in `api/whatsapp.ts`; its own read, so a failed read is the card's error, not the page's); `api/whatsapp.ts`, `business/whatsapp-actions.ts`.
- Gate `whatsapp` (after `calendar`): `snapshots.gates.WhatsappReader` Protocol, `channels.whatsapp_connect.WhatsappGateReader` (the active real row's `last_check_code` in `NEEDS_RECONNECT_CODES`; none, the simulator's, never checked or `disabled` pass), wired as `app.state.whatsapp_reader`; `publish_view`/`publish` take it as a keyword (default None reads no number; the router always passes it; the local script tool passes none). Page line and link in `publish-gates.tsx`.
- Tests: 17 gate unit; `test_publish_view.py` (every code, simulator-only, disabled, refusal body, rollback); vitest card (both locales, 4 states, roles, each of the 8 outcomes and 5 codes, pending); e2e `integrations.spec.ts` (2 tests: connect/refusals/check/reconnect/disconnect, he and en; operator) with `WHATSAPP_GRAPH_FAKE=1` on the first e2e API.
- NOT RUN: `make e2e`: the shared database lacks the migration (checked: no `simulated` column), so the e2e API cannot serve the page; CI runs it. Screenshots in `tasks/evidence/T318/` are the card's five states at 390 and 1280 (he; two en) from a throwaway page with made-up data (deleted, never committed), not the e2e. No sideways scroll at either width. The e2e's screenshots (`E2E_SHOTS=tasks/evidence/T318 make e2e`) wait for a stack with the migration.
- Deviations: the calendar card's test now mocks the WhatsApp card out and drops "WhatsApp" from its "left out" list (T303's scope line, true no longer); fixed step 4's `test_import_boundaries.py` (`connect_routes` was in `pyproject.toml` but not in the test's expected list; it failed `make test`).
- Hebrew for the owner to approve: `Integrations.whatsapp.*` (state texts "Meta לא מקבלת את האסימון או את המספר...", "מה המזכירה עושה בוואטסאפ", "מה היא עוד לא עושה", the three limits, the form labels "מזהה מספר הטלפון" / "אסימון גישה", the eight connect and five check sentences, the disconnect dialog) and `Publish.gates.whatsapp.*` ("מספר הוואטסאפ לא דורש חיבור מחדש").
- Commands: `make lint`, `typecheck`, `imports` (26 kept), `contract-check` ok; web vitest 4793 passed; `make test` 5264 passed after the one fix above; `pytest` of `test_publish_view`, `test_snapshots`, `test_simulation_gate`, `test_simulation_safety_gate`, `test_snapshot_drafts`, `test_whatsapp_connect` 97 passed (throwaway databases).

**Step 6 (live mode, tunnel, runbook, docs), 2026-12-17.** `make start-live` is `WHATSAPP_LIVE=1 sh scripts/start.sh`; `make whatsapp-tunnel`; `scripts/whatsapp_live.py` (`check`, `tunnel`); `core/webhook_only.py` + `create_webhook_listener` in `app.py`.
- Live mode: `check` runs first (before the stack) and refuses, naming variables and never printing a value: `WHATSAPP_SIM` or `WHATSAPP_GRAPH_FAKE` on, `WHATSAPP_APP_SECRET`, `WHATSAPP_VERIFY_TOKEN`, `CONNECTION_CREDENTIALS_KEY` or `ANTHROPIC_API_KEY` missing, the two committed test values (the shell wins over `.env`, as for the API). Live gives the API and worker `WEBHOOK_ENABLED=0 SIM=0 GRAPH_FAKE=0 CALENDAR_DEMO=0` (no demo calendar: a booking goes to Google or nowhere) and nothing on a command line; plain `make start`'s `WHATSAPP_ENV` line and both `env APP_ENV=local` lines are unchanged in effect (the demo calendar is now `$DEMO_CALENDAR`).
- Listener: the same app on 127.0.0.1:8011 behind a pure ASGI wrapper that forwards GET/POST on exactly `/v1/webhooks/whatsapp` and answers 404 to every other path, method and websocket before the app sees it (lifespan passes through). It could not live at the top of `aibos_api` (a test allows only `app.py`, `core`, `modules`), so the wrapper is in `core/` and the factory in `app.py`.
- Tunnel: `cloudflared tunnel --url http://127.0.0.1:8011`; prints only the callback URL (and `ERR` lines); `--dry-run` and the no-listener refusal start nothing. Never run against the internet here.
- Added, not in the brief: the Graph adapter logs `graph send not accepted` with Meta's numeric code and the HTTP status (nothing else), because the code (131030) was otherwise lost (only `refused` is stored); one test pins the line and that no token, header or phone is in it.
- Clean-ups: (a) the web's `sim.` prefix rule removed (the API excludes it by `simulated`; its test now says the web passes on what the API sent; the API's own test is `test_a_disconnect_leaves_the_simulators_connection...`); (b) full `make test` run, below.
- Docs: runbook `whatsapp-phone.md` (+ README line, simulator runbook pointer), reference (131030 is on the Get Started page too; tunnel note), ADR-031/032/033 notes, overview §3, design README "The WhatsApp card (T318)", `.env.example`, one `CLAUDE.md` line.
- Criterion 8: the pins in `test_whatsapp_live.py` (plain start unchanged, live opt-in, not in `verify`) and `test_the_simulators_chat_is_unchanged_beside_a_real_number` (throwaway DB: a real connection with a sealed token beside; her reply goes to the window, no Graph call, no token opened, sealed row untouched).
- Commands: `pytest apps/api/tests/test_webhook_only.py test_whatsapp_live.py` 37 + 52 passed (the live test runs the real `start.sh` for six bad starts: exit 1, nothing started, no sentinel value printed); `test_channels_graph.py` 607 passed; the new integration test and `test_whatsapp_graph.py` pass on throwaway databases; web `whatsapp.test.ts` 14 passed; `make secrets` no leaks. Final stage results are in the report.
- Not done: the e2e still waits for a database with the migration (CI runs it); the temporary migration-window tolerances stay for the merge window; criteria 9-13 are the owner's.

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
