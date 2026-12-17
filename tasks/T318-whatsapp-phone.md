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

**Step 1 (references), 2026-12-17.** Meta's pages opened (fetch tool, which summarises); answers, sources and dates are in
`docs/references/whatsapp-cloud-api.md`, section "Connecting the test number". Only the reference changed; no code, no network call to Graph.
- Verified: send answer and error body; code 190 (token) and 10/200-299 (permission); phone-number read and its fields; a list's section `title` is **required** even for one section; dashboard steps; BSUID send rules.
- Surprises for later steps: (1) Meta says to handle errors by `error.code`, not HTTP status, and documents no status for send errors, so the adapter keys on the code (4xx/5xx is a class only). (2) A one-section list needs a section title: the renderer must always set one (at most 24). (3) The read of a number ID the token cannot use is code 100 (subcode 33) per forum threads only; it cannot tell "no such number" from "no permission", so `number_not_found` covers both and 190/10/200-299 are `token_refused`. (4) The card's fields: `display_phone_number` (digits, unformatted) and `verified_name`; the proof must also check the returned `id` equals the one asked for. (5) The Graph version "v27.0" in the old reference could not be reproduced (v27.0 changelog 404; versions page lists v26.0 newest, v25.0 expires 2028-07-29): the setting defaults to v25.0.
- Not on any page (left for the owner's phone run, no blocker): whether the test number accepts `recipient`; the permission `subscribed_apps` needs. Real webhooks' `from_user_id` is documented as always present (T315 note, rechecked on the BSUID page).
- No blocker named in the brief was hit.

**Step 2 (migration, policies, isolation, pins), 2026-12-17.** `20261217130000_whatsapp_connection.sql` (+ `..._job_policy.sql`). Applied to throwaway databases only; the shared database was not touched (its migrations equal `main`'s 44 files).
- `channel_credentials` (sealed token, PK `(business_id, connection_id, purpose)`, FK to the connection `on delete cascade`): owner/administrator, all four verbs, role in the policy; job SELECT only. `channel_connections` gains `display_phone_number`, `verified_name`, `last_checked_at`, `last_check_code` (time and code as a pair); INSERT narrowed to owner/administrator; new UPDATE policy with column grants `status`, the four, `updated_at`. No DELETE; the webhook lookup and the job's write grants are untouched.
- Decision: `updated_at` is in the UPDATE grant (no trigger sets it). No `(business_id, provider) where active` unique index: the simulator's `sim.` connection and a real one share a provider, so "a second number" stays the service's check (step 4; a race there is a point for its reviewer).
- Harness edits, each forced by the change: `ColumnGrant.insert=None` (table-level INSERT, column-level UPDATE) and `PINS_NEED_FLAG` so `real` (old shape) passes until the window; `IsolationEntry.grants_until` (the entry holds the old grants where `channel_credentials` is absent); the id-rekey case skips a column-UPDATE table; `T206_SUFFIXES`, `_OWN_TABLES`, `JOB_HOLDS`, `JOB_GRANTS_T318`; the file names `aibos_job` in a comment so the planted-role build skips it, as T309's does.
- New tests: matrix `test_only_an_owner_or_an_administrator_writes_a_whatsapp_connection` (viewer, operator, administrator), a job test (reads its own sealed row, writes nothing), three `test_channel_tables` cases (shapes, cascade, lookup unchanged). Mutations that fail at the right layer: token SELECT without role, INSERT back to any member, a grant on `provider_account_id`.
- Amendment (orchestrator, same migration): `channel_connections.simulated`, generated stored from `provider_account_id like 'sim.%'`, is the one sign of a real connection (a sealed row is invisible to operators and viewers); nobody writes it (428C9 on insert and update, in no grant). Partial unique index `channel_connections_one_active_real_key (business_id) where status = 'active' and not simulated`: the database refuses a second active real number (step 4 maps `23505` on it to the refusal code); the simulator's and a disabled row do not count. Tests: the `sim.` row reads true, a number id false, nobody sets it, a second active real is refused, a disabled one can come back only after the active one is gone. Two older tests insert a second real connection per business and now insert a `sim.`/disabled one.
- OPEN, STEP 6 (must be gone BEFORE the branch is pushed): the temporary tolerances for the shared database, which lacks the migration: `absent_on=frozenset({"real"})` on `public.channel_credentials` and on `channel_connections`'s registry entries, `IsolationEntry.grants_until` (and `grants_of` in the matrix), `PINS_NEED_FLAG` in `test_schema_self_check.py`, and the `pytest.skip` on `real` in the three T318 tests (`...writes_a_whatsapp_connection`, the job token test, the matrix entries). Delete them in the same change that applies the migration to the shared stack (merge window). Kept for good: `ColumnGrant.insert=None`, the id-rekey skip.
- Commands: `make tenant-isolation` 1901 passed, 19 skipped (after the amendment) (the skips are `channel_credentials` declared absent on `real`); `uv run pytest tests/integration/test_channel_tables.py test_job_role.py test_whatsapp_sim.py test_whatsapp_webhook.py test_whatsapp_turn.py` 134 passed; `make lint` ok; `uv run mypy tests/integration` ok.

**Step 3 (Graph adapter, fake Graph, worker wiring), 2026-12-17.** `channels/graph.py`, `fake_graph.py`, `token.py`; the worker picks the adapter per job.
- Outcomes by `error.code` (REFUSED and UNKNOWN tables in `graph.py`), status class only as fallback; a 3xx is never followed (UNKNOWN). Choices for the reviewers: `httpx.ConnectError` (no byte left) is REFUSED, as the simulator's adapter; a list's section title is its `button_text` (no new string, at most 20); the whole send is under `asyncio.timeout(whatsapp_graph_send_seconds)` beside httpx's phases; the client must have `trust_env=False` (the constructor refuses one that has not); the number id must be digits before it joins the path.
- Port change: `phone: str | None = None` (keyword) on the three sends; `Destination.phone` is the contact's VERIFIED phone, from the three places `turn.py` builds it; Graph sends `to=phone`, else `recipient=<BSUID>`. The two test ports that wrapped `send_*` take the keyword.
- Worker: one side-transaction read of `channel_connections.simulated` per job (`connection_is_simulated`); `simulated` gets `config.messaging` (never Graph, no token opened), the rest `config.graph(token_source)`; a gone connection returns, a missing adapter is `PermanentJobError` as before. The token is opened by each send (`open_whatsapp_token`, job principal, in memory), never held by the adapter. `ensure_simulated_connection` sees only `simulated` ones.
- New settings (bounded, in `.env.example`, `test_settings.py`): `WHATSAPP_GRAPH_VERSION` (v25.0), `..._SEND_SECONDS` (10, max 15, under `RECOVER_AFTER_SECONDS`, pinned), `..._CONNECT_SECONDS` (3, at most the send's), `WHATSAPP_GRAPH_FAKE` (local only; worker and, step 4, the API).
- `tests/integration/test_whatsapp_sim.py`: its `chat` fixture now has a `sim.` account (the window used to reuse any active connection, `acc-a`); that was the cause of 3 failures after the `ensure_simulated_connection` fix.
- Gate: `t318_required()` (`CI` or `REQUIRE_T318=1`) in `tests/support/migration_window.py`; under it the older grants, the older pins (a finding), the job-ACL older shape, the two `skip`s and the declared-absent skips FAIL (shown with `REQUIRE_T318=1` on `real`). The tolerances stay until the window.
- Commands: `uv run pytest apps/api/tests/test_channels_graph.py apps/api/tests/test_settings.py apps/workers/tests/test_whatsapp_turn_job.py` 671 passed; `tests/integration/test_whatsapp_graph.py` + 10 touched receptionist/channel/job-role files 281 passed (92 s); `test_whatsapp_sim.py` 9 passed; `make tenant-isolation` 1901 passed, 19 skipped (`real` declared absent); `make test` ok; `make lint`, `make typecheck`, `make imports` ok (26 kept). Mutations seen failing: the adapter chosen without `simulated`, `phone=` not passed, the list without a title.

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
