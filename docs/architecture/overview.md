# Architecture overview (v1.2)

For agents who need the system shape fast. Decisions and rationale are in `docs/decisions/`
(ADR numbers are cited as ADR-0NN). Product scope: `docs/product/product_plan.md`; accepted
changes from v1.0: `docs/product/plan_review_v1.0.md`.

Scope: M0 Foundation, M1 Brain demo, M2 Receptionist that books, on WhatsApp (M1 + M2 = MVP) run
locally and free except LLM usage. M3 Pilot and M4 Voice are paid and not built yet. Channels:
ADR-011 and ADR-021 (WhatsApp first; voice is a later channel on the same core).
Details marked "to be confirmed in Phase 0" are decided by spikes at the start of the project.
Where the platform is heading (a shared core, domain modules a business turns on, entitlements) and what of it a
task keeps today: `docs/architecture/modular-business-os.md`. That page is direction, not scope.

## 1. Runtime diagram

```text
  Owner (browser)                     Customer (WhatsApp, M2)
        |                                       |
        v                                       v  provider webhook (HTTPS, signed)
+----------------------------+        to apps/api `channels`; replies go out
|  apps/web  Next.js         |        through MessagingPort from the worker
|  he (RTL) default, en      |        (section 5 f)
+------+---------------+-----+        the browser PUTs a document straight to
       |               |              file storage by a signed address (section 5 h)
       | sign-in       | HTTPS + SSE (Supabase JWT, or conversation token)
       v               v
+-------------+  +--------------------------------------------------------+
| Supabase    |  | apps/api  FastAPI (1 or more copies, 15 modules)            |
| Auth        |  |                                                        |
+-------------+  |  identity   brain      proposals   sources             |
                 |  onboarding snapshots  receptionist tools              |
                 |  integrations simulation audit      llm                |
                 |  channels   billing    diary                           |
                 |                                                        |
                 |  ports: LLMPort StoragePort JobQueuePort CalendarPort  |
                 +--+------------+--------------+------------+-----------+
                    | SQL (RLS)  | enqueue      | LLMPort    | CalendarPort
                    v            v              v            v
   +-----------------------------------+   +-------------+  +------------------+
   | Supabase local (Docker)           |   | Claude API  |  | Google Calendar  |
   |  Postgres  (data, job queue, RLS) |   | (Anthropic) |  | free/busy,       |
   |  Auth      (JWT issuer)           |   +------^------+  | create event     |
   +----------------^------------------+          |         +--------^---------+
                    | jobs                        |                  |
          +---------+------------+----------------+------------------+
          | apps/workers         |   (worker calls API module services,
          | job queue worker     |    LLMPort, StoragePort, CalendarPort)
          +---------+------------+
                    | StoragePort: read, delete (the API only signs uploads)
                    v
          +----------------------+
          | File storage         |   any S3-compatible server (ADR-049);
          | (uploaded documents) |   Versity S3 Gateway under `make up`
          +----------------------+

  - - - - - - - - - - - - - - - - M4 (not built) - - - - - - - - - - - - - - - -
  :  Caller --> Israeli phone number --> TelephonyPort --> LiveKit runtime      :
  :                                       apps/voice-agent (STTPort, TTSPort)   :
  :                                       |  authenticated HTTPS, one call/turn :
  :                                       v                                     :
  :                           apps/api  receptionist module (same core)        :
  - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - -
```

## 2. Runtime boundaries

| Process | May | May not |
|---|---|---|
| `apps/web` | Render UI; sign in through Supabase Auth; call the API with the user's JWT; stream replies over SSE; receive the browser's return from Google (`/auth/google-calendar`, T303) and hand its `code` and `state` to the API with the user's own token; send a chosen document from the browser straight to file storage with the address the API signed (T378). | Hold provider secrets; query Postgres tables directly; decide permissions. |
| `apps/api` | Verify JWTs; set auth context per transaction (ADR-003); enforce roles; run business rules; call `LLMPort` and other ports; enqueue jobs; serve tools; receive provider webhooks after verifying their signature (M2, ADR-021); exchange the Google authorization code, seal the refresh token (ADR-033) and refresh access tokens in memory (T303, ADR-034); sign the upload of a document with a key of its own (T378, ADR-049); run as one or more copies behind a load balancer, which share every user's and salon's limit through the database (T383, ADR-050). | Receive, read or hold a document's bytes; load the worker's storage key; use the service-role key for user requests; let a module read another module's tables; let model output write data. |
| `apps/workers` | Run queued jobs (crawl, extract, simulate, WhatsApp turns and sends, the billing close, the charge and the card save) under a business-scoped context, in two lanes, one process each: `customers` (WhatsApp turns, several at once, a few of one business) and `background` (the rest; T379, ADR-047); call module services and ports, a business's Google Calendar included (it reads the sealed token under the job principal and keeps its own access token in memory, T303); fetch an uploaded document from file storage with its own key, read it in a process of its own, and delete a refused one (T378). It logs in as `aibos_worker` (`WORKER_DATABASE_URL`); `aibos_api` cannot become the job or queue role (T043, ADR-044). Every serving worker also keeps the watch (T381, ADR-051, `runbooks/alerts.md`): one look every half minute through bounded functions on its login, alerts behind `AlertPort`, and a waiting message's job queued again. The background one also looks at each salon once a day for old data (`retention.clean`, T384, ADR-053, `runbooks/keeping-data.md`): it counts, and deletes only once the database's owner wrote the switch (`private.retention_switch`; the last look is in `private.retention_runs`); the same job first deletes the waiting requests that are over, with that switch on or off (T394). A booking may then have no `conversation_id`, and a source a `file_deleted_at`. | Serve HTTP to users; hold logic the API lacks; run without a `business_id`, except the billing ticks' id-only lookups of the businesses whose period ended or whose collection is due (`worker.billing_tick`, `worker.collect_tick`, ADR-040, ADR-041), on the login, before a job per business is enqueued. |
| `apps/voice-agent` (M4) | Handle audio, STT, TTS, turn-taking; call the API once per turn. | Access the database; contain business rules; call booking systems directly. |
| Supabase local | Store data, enforce RLS, issue JWTs. | Run application logic beyond RLS and constraints (no triggers, no business rules in functions). |
| File storage (T378) | Keep uploaded documents; take the one upload a signed address allows; give a file to the worker's key. | Decide who may upload (the API does); be trusted for a file's size or type; hand out an address for reading. |
| Claude API | Return text or schema-constrained output when asked. | Be authoritative; execute anything; see data from other businesses. |
| Google Calendar | Answer free/busy on the business's `primary` calendar; create the event with the id the booking key makes; confirm it by id. | Be treated as the source of business hours, services or durations; be sent the customer's contact details or an invitation (no attendees, `sendUpdates=none`). |
| WhatsApp provider (M2) | Deliver customer messages to the webhook; send replies; report delivery status. | Choose the business (only the channel connection does); be trusted without a valid signature. |

## 3. Module map: `apps/api`

Rule: a module's tables are private. Other modules use its service interface (public functions and
Pydantic schemas) only. Imports are checked by `make imports` (import-linter contracts in the root
`pyproject.toml`, a stage of `make verify`, so CI runs it too; its tests keep this table and the
contracts equal and the table acyclic); "brain (read)" is checked (the contract `brain-writes`), the
other "(read)" and "(status)" qualifiers are reviewed by hand. The contract `owner-path` keeps `sources`,
the worker, `proposals/suggest.py` (the one file they use) and `onboarding/inferred.py` (where an interview fact that was
not heard verbatim goes, T203) from reaching `proposals/owner.py`, `proposals/review.py` or `brain/writes.py`, even
through another file. Since T235 a protected contract, `review-importers`, names the only importers of
`proposals/review.py` (the approval of a suggestion): `proposals` itself and `onboarding/confirm.py`, rule C of the setup agent, which approves only on the owner's bare "yes" and never passes an edit (ADR-024, ADR-035); the v2 reply stage (`onboarding/reply.py`) is in `owner-path`'s sources, so it cannot import `review` or `confirm`. Two contracts of T206 close the rest: `sources-proposals` (`sources` and the worker use
`proposals/suggest.py` and no other file of `proposals`) and `routers` (a module's `router.py` is imported by
`aibos_api.app` only).
`make imports` also analyses the worker (`apps/workers`): `aibos_api` never imports `aibos_workers`, and the worker cannot import a module's private `_` files (ADR-001). The dependency graph is acyclic: a module may import
only the modules in its right-hand column. Modules live in `aibos_api.modules`; `aibos_api.core` is shared platform code that imports no module (since T203 it also holds the turn runner, `core/turns.py`, and the event stream, `core/streams.py`, which the receptionist and the setup interview share; since T378 the file storage port and its fake, `core/storage.py`, the one file that imports the signing library, `core/storage_s3.py`, and its settings, one class per key pair, `core/storage_settings.py`, ADR-049; since T383 the shared limits' port, `core/rate_limit.py`, and its fake, `core/rate_limit_fake.py`, ADR-050; since T303 also the connection credentials scheme, `core/credentials.py`, AES-256-GCM bound to its business, connection and purpose, which `integrations`, `channels` and `billing` use, ADR-033; `billing` seals the card's token and a card setup's attempt with it). Table names follow the product plan (section 9.1) as a baseline; merged migrations are authoritative.

| Module | Responsibility | Key tables it owns | May import |
|---|---|---|---|
| identity | JWT verification, auth context, businesses (including profile), membership, roles | `businesses`, `business_members` | audit |
| audit | Append-only record of security and change events | `audit_events` | (none) |
| llm | Runs `LLMPort` calls; logs every call; prompt versions; no budget in a process (T323, ADR-039): `platform_cap.py` reads the platform's spend from `llm_calls` through one definer function and refuses past `LLM_PLATFORM_DAILY_CAP_USD` (the script-run `Budget` stays for recordings and evals); `spent_since` and `SpendCap` (T230, T323) sum a business's recent spend by purpose for a caller's cap, in the caller's RLS session | `llm_calls` | (none) |
| brain | Typed canonical business data: `service.py` reads, `writes.py` changes and only `proposals` may import it (ADR-024). A row is approved by definition: no `status` column (ADR-022); `proposals` (T201) carries `proposed` and `rejected`. The vertical's requirement catalog (`catalog.py`, loading `packages/domain-schemas/salon-template.json`) and `coverage.py`, pure and never stored: readiness, what is missing, the next question's candidates (ADR-025). `nones.py` reads what the owner said there is none of | `business_locations`, `business_hours`, `services`, `employees`, `policies`, `faqs`, `preferences` (T101); `brain_nones`, what the owner said there is none of (T203, outside the snapshot, written only through `proposals/owner.py`, ADR-025); `knowledge_facts` is Later (D8), not Phase 2 | identity, audit |
| proposals | The only writer of the brain: the owner's saves and their undo (`owner.py`, which also records and takes back what the owner said there is none of, and the facts said in the interview, T203), what was suggested (`suggest.py`, no route) and a person's decision on it (`review.py`); `rules.py` says what a suggestion would change | `proposals` (T201, ADR-024) | identity, audit, brain |
| sources | Source registration, safe crawl, file intake, text extraction, extraction proposals. A document (T378, ADR-049): the API writes it `uploading` and signs the upload (`router.py`, `service.py`); the worker measures, hashes and stores its pages (`intake.py`), parsing in a limited process (`parse_process.py`, `parsing.py`) | `knowledge_sources`, `documents` | identity, audit, llm, brain (read), proposals |
| onboarding | Setup session, states, chapters (`sessions.py`, `states.py`, `chapters.py`: `created → sources → discovery → review → ready`; the stored `chapter` agrees with the state; a chapter move is a compare-and-set that carries questions passed (`onboarding.passed`, forward only) and a requirement opened, read back from `audit_events`; the sources step writes `has_sources`); readiness (`status.py`); the interview turn (`interview.py`, `messages.py`, `prompts.py`): two model calls, said to the owner's path, inferred to suggestions (ADR-025). Behind `SETUP_AGENT_V2` (T233, ADR-035, off by default) the turn is `agent.py` (the order of its steps) and `reply.py` (one streamed reply and the guards that judge it): the same claim, lock, cap and write, but the calls see the last 8 exchanges, a bare yes or no skips the extract call, and a reply may answer from the Brain, say what the rows recorded this turn, or ask nothing; answer panels (T225: the catalog's per-requirement `panel`, the model's `Asked.panel` checked by `panels.py`, stored on the reply row, drawn from `question.py`'s `OpenQuestion.panel`; a panel's answer is plain text through the same path) | `onboarding_sessions`, `onboarding_messages` (T203) | identity, audit, llm, brain (read), proposals, sources (status) |
| snapshots | Compile, validate, publish, roll back; active pointer. Its document types live here, so `receptionist` reads a snapshot without importing `brain`. The publish view and the release gates (`gates.py`, an ordered server-side list; `changes.py`, what changes from the live version): the draft is the compiled Brain named by its hash; stored only as a version-less row when a simulation or a practice chat pins it (`store_draft`, T306 and T368, ADR-036), and never listed, numbered or made live. The gate `calendar` asks, through a protocol of its own (`DiaryReader`, handed in by `app.py`), whether the business books in our diary, where a Google connection stops nothing (T354). Of `proposals` it reads `reads.py` only, the open suggestions and their conflicts (contract `snapshots-proposals`) | `snapshots`, `active_snapshots` (T101) | identity, audit, brain (read), proposals (read), integrations (read) |
| integrations | Provider connections and the calendar a turn books in (T303, ADR-033, ADR-034): the `CalendarPort` and its two adapters, the demo calendar and Google (`calendar_port.py`, `demo_calendar.py`, `google_calendar.py` over an injected `httpx` client, `fake_google.py` for every test); the Google OAuth flow and the connection's life, connect, check, disconnect, mark `needs_reconnect` (`google_oauth.py`, `connections.py`, `router.py`); the per-turn `CalendarDirectory` (`calendars.py`), which in the API and in the worker asks, under the caller's own scope, for a `connected` Google connection, else the demo calendar when `CALENDAR_DEMO` is on, else none, and caches nothing across turns. A calendar that knows people is `PeopleCalendarPort`, beside `CalendarPort` (T352, ADR-046): our diary implements it, so `integrations` imports no `diary`; the directory asks the business's mode first, and in mode `own` it gives a turn the diary or no calendar (none while the diary is paused for a copy back to Google, T354), never Google or the demo one. Two small protocols keep `diary` and `tools` apart for the switch (T354): `calendar_choice.py` (does the business still book in the calendar this turn holds, and what does our diary have of an appointment?) and `own_bookings.py` (her bookings ahead, and the bookings' lock). Secrets are sealed with `core/credentials.py` | `integrations`, `integration_credentials` (owner and administrator members and the job principal only), `integration_connect_attempts` (owner and administrator members only) (T303) | identity, audit |
| tools | Typed tool contracts, validation, execution, idempotency; the booking's own claim on a slot while a calendar that does not refuse overlaps is called (`tools/booking.py`, T303), and the worker's reconciler of what a dead booking leaves in Google: it removes an orphan event, never records one, and sweeps old claims (`tools/claims.py`, the job `calendar.reconcile`, T331, ADR-030 note); a returning customer's upcoming bookings, read by the conversation and its own contact, and their read-back from the calendar in use, also after a switch between Google and our diary (T354), called by the core's code, never a tool (`tools/contact_bookings.py`, T324, ADR-037); where the calendar knows people, the diary's shapes of `check_availability` and `create_booking` (`tools/diary_booking.py`, T352: one person per free start picked by code, only a start and person a look of the chat returned, the read-back names the person, an answer only in the customer's own words, the same create path with no `booking_claims` row), on any other calendar the summary code writes and the yes that books its stored values (`tools/booking_summary.py`, T386, ADR-030 note), and the move or cancellation of an appointment this contact booked (`tools/diary_change.py`, T353: `propose_change` changes nothing, code writes the summary, reads the yes and calls the diary; `bookings` rows are not changed; `tools/appointment_choices.py` names whose each is where her choices ask which one); `tools/switch_reads.py` gives the switch to our diary her bookings ahead and the bookings' lock (T354); it reads `receptionist`'s `conversations` only to hold a booking's contact equal to its chat's (the read and `create_booking`'s insert, as since T306) | `tool_invocations`, `messages_taken`, `handoffs` (T105); `bookings`, `leads` (T301); `booking_claims` (T303: every member reads, an owner, an administrator or the job principal takes and settles; T331: only the job principal deletes, the calendar reconciler's and sweep's claims, `tools/claims_store.py`) | identity, audit, snapshots (read), integrations, billing (usage) |
| receptionist | Conversation core: turns, pinned snapshot, tool loop, escalation; the chat routes and their event stream (`router.py`, `events.py`); what she may do, from the pinned configuration, as a fixed-sentence block (`configuration.py`, ADR-030); the language code chose, which every finished reply is read for before it is sent or streamed (`language_check.py`, `language_lines.py`, T386: asked for again once, then code's own line); what a turn on a calendar that knows no people has to sum up (`summary_turn.py`, T386); a returning contact's earlier bookings in the turn's last message, read once per chat and kept with it (`earlier.py`, T324, ADR-037; on our diary asked on every turn, and there a change's "כן" is answered by code with no model call, T353); the four outcomes that need a row (`message_taken`, `handed_off`, `booked`, `lead_captured`); a second receptionist under trial behind `RECEPTIONIST_V2` (`simple.py`, `simple_prompt.py`, `simple_texts.py`; T344, ADR-045) | `conversations`, `conversation_events` (T105, ADR-023); `contacts`, `contact_identities` (T315, `contacts.py`: found by the channel's user id, a phone verified only when the channel sent it, ADR-021 decision 5) | identity, audit, llm, snapshots (read), tools, billing (usage) |
| channels | Messaging providers behind `MessagingPort` (T315, ADR-021 decision 7, ADR-031): the port with its capability metadata, its fake and the signature checks (`port.py`, `fake.py`, `signature.py`); the webhook's one lookup from a provider account to a business (`connections.py`, ADR-032); the public webhook itself (`router.py`: signature, size cap and handshake; `door.py`: the lookup on the API login, then one job-principal transaction per business; `webhook.py`, `store.py`, `updates.py`: store once, statuses forward only, wake one `channels.whatsapp_turn` per contact) the signed-payload builder the simulator and the tests use (`builder.py`), the worker turn (`inbox.py`, `render.py`, `outbox.py`, `turn.py`) and the owner's inbox "שיחות" (T309, ADR-042): `chat_state.py` (the one reading of "paused" and "window open"), `inbox_reads.py` (the list, one row per contact, and the detail), `staff.py` (reply, resume, take-over; owner and administrator only), `phone_reveal.py` (T367: a customer's full WhatsApp number, one at a time, owner and administrator only, one `contact.phone_viewed` audit event each; the list, a search and a chat hold its last four digits only), `blocks.py` and `block_actions.py` (T321, ADR-043: a blocked contact. `blocks.py` is the reads the webhook, the worker's claim and the staff round make, so a blocked contact's messages are stored and held and nothing is answered or sent to her; `block_actions.py` is the owner's block and unblock, one `contact_blocks` row per period with no trigger, under the contact's lock, owner and administrator only; reply and take-over answer 409 `contact_blocked`) and `inbox_routes.py` (`GET /v1/businesses/{id}/conversations` with the filter `blocked`, `GET .../conversations/waiting/count` (T380: how many wait, a number alone, any member; one user reads at most three pages of the list or a search at once, `inbox_gate.py`), `GET .../conversations/{chat}/inbox`, `POST .../replies`, `.../resume`, `.../take-over`, `.../block`, `.../unblock`, and T367's `POST .../conversations/search` and `.../conversations/{chat}/phone`; the `routers` contract names this file, as `receptionist` cannot import channel code), with the worker's staff round (`turn._staff_round`, `outbox.send_staff_replies`) and the simulator's local-only adapter (`simulator.py`, on only with `WHATSAPP_SIM=1` and an explicit `APP_ENV=local`) with `ensure_simulated_connection` (the demo salon's connection, made as its owner; it sees only `simulated` connections). T318 adds the business's own number: the Graph adapter (`graph.py`: text, buttons and list to Meta's `/<number id>/messages` with that connection's token, opened per send by `token.py` under the job principal, at most once, outcome by `error.code`; its fake is `fake_graph.py`; the worker picks the adapter per job by `channel_connections.simulated`), the owner's connect, check and disconnect (`whatsapp_connect.py`, `connect_routes.py`, `/v1/businesses/{id}/channels/whatsapp`: Meta is asked about the number before anything is written, the token sealed in `channel_credentials`, ADR-033) and the reader of the publish gate `whatsapp` (`WhatsappGateReader`, the Protocol `snapshots.gates` defines). The tunnel of `make whatsapp-tunnel` reaches only a listener of its own (`core/webhook_only.py`, `create_webhook_listener` in `app.py`, port 8011 under `make start-live`), which forwards the webhook's GET and POST and answers 404 to every other path and method. `channels` reads the tools' tables (`handoffs`, `bookings`, `leads`, `messages_taken`, `tool_invocations`) only through `tools/inbox_reads.py` (T309 review M2): read functions for the detail and for the owner's dashboard (T366: `overview_reads.py`, `GET /v1/businesses/{id}/overview`, any member, read only, no phone number or message text, the last 7 local days by the business's clock beside the 7 before), and named SQL fragments for the one aggregate query of the customers' list (the chat has a handoff; the five counts of a chat; T367: the newest name a contact gave, and whether a search's words or digits match a name or a number she left), which cannot be split without a round trip per chat; it writes a handoff through `tools.record_code_handoff`. The window is `scripts/whatsapp_sim.py` (`make whatsapp-sim`); the eval set (`scripts/whatsapp_evals.py`, `make eval EVAL_ARGS="--set whatsapp"`) plays a customer's batches through `store.py` and `turn.py` on the fake port. `receptionist` never imports it, so the core stays channel-agnostic by contract. Contacts are the receptionist's | `channel_connections`, `channel_messages` (T315), `staff_replies`, `conversation_resumes` (T309; append-only), `contact_blocks` (T321: one row per block period, no trigger, deleted only with its contact when that one is old or erased, T384; owner and administrator insert and unblock, every member reads, the job role reads only), `channel_credentials` (T318: the sealed Meta token; owner and administrator, and the job principal SELECT only) | identity, audit, integrations, receptionist, tools, billing (usage; entitlements) |
| billing | The commercial engine (B1, ADR-038; `docs/plan/billing-foundation-plan.md`): money as whole minor units with a currency and one rounding rule (`money.py`); billing periods in the business's zone, pure (`periods.py`); the price catalog, a checked-in file `packages/domain-schemas/billing-catalog.v1.json` whose price ids are locked by fingerprint (`catalog.py`, `billing-catalog.lock.json`); B2 (T452): the buyer's tax-invoice details and one live subscription with its state machine and items (`accounts.py`, `subscriptions.py`, `zone.py`, routes under `/v1/businesses/{id}/billing`); the `PaymentPort` and its in-memory fake (`payment_port.py`, `fake_payments.py`, T456; the charge job `billing.collect` that calls it is T457, below); the rating engine (`rating.py`, T454); B3 (T453): the usage ledger, `usage.py`, the one writer of `usage_events` and the only file of `billing` that `channels`, `receptionist` and `tools` may import (contract `billing-usage`): a part sent (`outbox.py`), a turn the model answered (`receptionist`'s `finish_turn`, any channel; a fixed reply written with no model call is not a turn) and a booking confirmed (`tools/booking.py`), each recorded in the transaction of the event and once per source (a booking and a part in a savepoint, so a ledger fault never loses them); the playground and a simulation record nothing; B5 (T455, ADR-040): the preview and the period close (`statements.py`: one computation for both; a closed period is an immutable statement), append-only adjustments (`adjustments.py`, pending until a statement lists them), `next_close_at` on the subscription, a count-only reconciliation against two readers the worker hands it (`tools.confirmed_booking_keys`, `channels.sent_part_ids`; billing imports neither), and `private.billing_due_businesses` (ids only, `aibos_api` only), which the worker's tick calls before enqueuing `billing.close_period` per business; money is read by an owner or an administrator only; B6b (T457, ADR-041): the card on file (`payment_methods.py`, the token sealed, ADR-033), the charge job `billing.collect` (`charges.py`: a `pending` row committed before the `PaymentPort` call, unknown results looked up under the same key, dunning at +1/+3/+7/+14 days then `suspended`, an unusual bill held until released), `private.billing_collect_due` (ids only, `aibos_api` only) behind the worker's second tick, and the demo gateway (`demo_payments.py`, a fake driven by the demo card). B6c (T458, ADR-038 note): the limits in shadow (`entitlements.py`): one read of the subscription, its items and the period's usage, then a pure decision on the rating engine's own `limits_exceeded`; with `BILLING_ENFORCEMENT=shadow` the worker asks it once, after the job's last reply is delivered (`channels/turn.py`, transactions of their own under one deadline for the whole job, `core.db.transaction_deadline`, a fault only logged) and records one `billing_entitlement.would_limit` audit event (no phone, contact id or text); `channels` is the only module that may import it, beside `usage.py` (contract `billing-usage`). Nothing is refused: `enforce` is not built. The owner adds or replaces the card (T460, ADR-041 note): `card_setup.py` (the consent, the sealed attempt no table holds, where an attempt stands) behind `POST .../billing/card/setup` and `.../card/finish`, `GET .../card/setup/{attempt_id}` and, with the demo gateway only, `POST .../card/test`; the job `billing.save_card` (`jobs.py`), queued by the API and run by the worker. No real provider yet | `billing_accounts`, `billing_subscriptions`, `billing_subscription_items`; `usage_events` (T453, append-only, the job principal inserts); `billing_adjustments`, `billing_statements`, `billing_statement_lines` (T455, owner and administrator read; the job principal inserts, nothing updates); `billing_payment_methods`, `billing_charges` (T457, owner and administrator read; the job principal writes, a settled charge never changes) | identity, audit |
| diary | Our own appointment diary, an add-on beside Google Calendar (T347, ADR-046, ADR-014 for Google): a business's mode and booking rules, staff with treatments, weekly hours and time off (`staff.py`), when one person is free (`free.py`, pure, over `integrations/availability.py`), and every change to an appointment (`appointments.py`: one write lock per business, one statement per change; the database's exclusion constraint refuses two booked appointments of one person). For a customer (T352): `customer.py` looks, and checks every rule again under the write lock at the create (members keep the desk's role check, the worker's job role enters on its own, reads the six tables and inserts appointments; since T353 it also moves or cancels, one UPDATE under a narrowed policy, a future appointment the receptionist booked, which the desk sees as `customer_change`); `calendar_adapter.py` puts the diary behind `PeopleCalendarPort`, each call a short transaction of its own. `templates.py` reads the four booking templates (T350, data in `packages/domain-schemas/`), listed by `GET /v1/diary/templates`; the screen applies one through the diary's and the Brain's routes. `draft.py` (T351, `draft_view.py` for the read) keeps the draft the setup offers, one a business, and the remembered no: its confirm writes staff, hours and rules through `staff.py` in one transaction, and the switch to `own` is refused while an item of an open draft is to check. `draft_read.py` reads the team's notes and the cancellation policy with one Haiku call through `llm` before the draft is made; `draft_words.py` computes the days, times and limits from the words themselves and keeps only what agrees (`core/quotes.py` finds the words). The regular customer's gift (T373): `gift.py` counts visits by phone and local day on every read, nothing stored but the "given" mark (pure); `gift_desk.py` is the rule, the marks beside a day's appointments and the press, under the write lock; `gift_terms.py` (pure) suggests a number from the history and checks a model's answer (a number and the gift's words, no reason) whole; `gift_read.py` is that one Haiku call (`diary_gift_terms`, its own daily cap), which saves nothing. `switch.py` (T354) moves a salon here from Google: the list of what is ahead, then one transaction for the appointments, the blocks and the mode, with no Google call open in it. `switch_back.py` is the way back: a pause in which nothing in the diary can be booked or changed, small batches that bring each appointment ahead to Google once, and the mode only after Google was read and has them all, or "stay", which takes this attempt's copies back; `switch_routes.py` is the only way the mode changes, and `app.py` hands it the bookings port (`app.state.own_bookings`, which `tools/switch_reads.py` implements); `copies.py` keeps which event, in which Google account, stands for which appointment. The salon's waiting list (T394): `waitlist.py` keeps the open requests and compares them with the diary on every read, nothing of a match stored; `waitlist_match.py` (pure) says who fits which free time and whether a start is inside what was asked for; `waitlist_end.py` ends a request in the transaction of the booking or move that answers it, a member by their own rights and the worker by two functions bound to the appointment it made; `waitlist_routes.py` has the routes, and `waitlist_gate.py` lets one user look at two lists at once | `diary_settings`, `diary_staff`, `diary_staff_services`, `diary_staff_hours`, `diary_time_off`, `diary_appointments`, `diary_drafts`, `diary_copies` (T354: owner and administrator members only), `diary_waitlist` (T394: no right on it for the job role, which has three functions) | identity, audit, llm, brain (read), integrations |
| simulation | As built (T306, ADR-036): `scenarios.py` makes 30-odd scenarios for the demo salon by code from the pinned document, the run's clock and a versioned data file (`packages/domain-schemas/simulation-lines.v1.json`), never a model and never stored, so no `scenarios` table; `runner.py` plays one in a chat of its own on the run's snapshot (a stored draft or a version) with the scenario's own in-memory calendar; `whatsapp.py` is the one place that calls channel code (fold, render) for the WhatsApp mode; `small.py` and `short.py` decide when a small change may have a short run and what it plays (T369), at hours someone of the team works when the business is on our diary (T385, and since T387 the full run's booking too: the port `integrations/team_hours.py`, which `diary/team_hours.py` implements and `app.py` hands over); `checks.py` judges what the chat left, by code, with safety checks flagged; `jobs.py` is the chain (one scenario per job as the job principal, the result and the next job in one transaction, a failure is a result); `service.py` starts and reads runs (rolling cost cap `SIMULATION_DAILY_CAP_USD` over `LLM_SPEND_WINDOW_SECONDS`) and implements the `SimulationReader` protocol `snapshots` defines for its gate | `simulation_runs`, `simulation_results` (T306, append-only; results are written by the job role only) | identity, audit, llm, snapshots, receptionist, tools, integrations, channels |

`scripts/demo_salon.py` (T101, `make demo-salon` and `make demo-versions`; T201, `make demo-proposals`) is not a module and is not in
this table or analysed by `make imports`: it calls the `identity`, `brain`, `proposals` and `snapshots` services as the
demo user, through `user_session_scope`, like a route would, and only on a local stack. Its data is
`packages/domain-schemas/demo-salon.he.json`, and `demo-suggestions.he.json` for the sample suggestions.

**Imports are checked; SQL is not** (audit of 2026-12-18). `make imports` holds the rule above for imports. No check
reads the table names inside SQL strings, and code reads another module's tables there in 58 places in 19 files. No
write across modules was found. This is the list as built; do not add to it (call the owning module's service, or a
named read file such as `tools/inbox_reads.py`; `docs/architecture/modular-business-os.md`, section 4, rule 4):

- `channels` reads the receptionist's `conversations`, `conversation_events`, `contacts` and `contact_identities`
  (`chat_state.py`, `inbox.py`, `inbox_reads.py`, `outbox.py`, `overview_reads.py`, `turn.py`, `usage_reads.py`), `llm_calls`
  (`inbox_reads.py`, `turn.py`) and `snapshots` (`inbox_reads.py`).
- `tools` reads `conversations` (`booking.py`, `contact_bookings.py`, `diary_change.py`, `inbox_reads.py`,
  `usage_reads.py`) and `conversation_events` (`booking.py`, `diary_summary.py`, `diary_change.py`).
- `billing` reads `conversations` (`usage.py`, `entitlements.py`: the chat's channel) and `businesses`
  (`subscriptions.py`). Its import contract allows `identity` and `audit` only, so the first is a dependency no
  contract shows.
- `simulation` reads the tools' `bookings`, `handoffs`, `leads` and `messages_taken` (`runner.py`), `llm_calls`
  (`jobs.py`, `runner.py`), `conversations` (`jobs.py`) and `snapshots` (`service.py`).
- `receptionist` reads `llm_calls` (`spend.py`).
- `sources` (`service.py`), `onboarding` (`preferences.py`) and `integrations` (`connections.py`) read `businesses`;
  `sources` also counts rows of `audit_events`.

Tables of different modules are tied by composite foreign keys on `(business_id, id)` (a booking to its chat and its
contact, a chat to its snapshot, a channel message to its contact), so a row cannot point across businesses.

## 4. Ports

| Port | Purpose | First adapter | Fake used in tests |
|---|---|---|---|
| `LLMPort` | Schema-constrained generation and tool-call requests | Claude via the Anthropic API | Replay adapter (recorded calls) and a scripted fake (ADR-013) |
| `StoragePort` (T378, ADR-049) | Uploaded documents in private file storage: sign one upload (one path, type and size, 10 minutes), a file's size, read in pieces, delete. No address for reading | `S3Storage`, any S3-compatible server (`botocore`); locally Versity S3 Gateway | `FakeStorage`, in memory, with a clock and the browser's side of a signed address |
| `FetchPort` | Read one public web page for an owner-given address: one GET, no redirect followed, 2 MB, 10 s, no proxy or cookie; the guarded adapter checks every address a name resolves to at connect time (T207, ADR-027) | `GuardedFetcher` (httpcore, `core/fetch.py`) | `FakeFetcher`: URL to canned answer, records every request |
| `JobQueuePort` | Enqueue and run jobs in a lane, with a priority and a place per business, all from the job's definition (T379, ADR-047) | Procrastinate 3.12 (ADR-016), in `aibos_api.core.jobs` | Synchronous in-process runner |
| `CalendarPort` | Free/busy query, create event, read an event back by id; for the reconciler alone (T331) the read of an event's state (version, times, created, updated, series) and a conditional delete (`If-Match`, a changed event is refused); capability metadata (`provider`, `refuses_overlap`, T303) | Google Calendar on `primary` (T303, ADR-034): free/busy, `events.insert` with the id of the booking key, `sendUpdates=none`, an IANA `timeZone` on every call; 409 is `DUPLICATE_ID`, rate limits back off within ADR-030's bound, `invalid_grant` marks the connection `needs_reconnect`; the demo calendar (`CALENDAR_DEMO=1`, local only) | In-memory calendar with scripted busy times and failures; `fake_google.py`, an httpx transport that plays Google's token, free/busy, insert, get and revoke endpoints with scripted `invalid_grant`, 409, 429, 5xx, timeouts and a partial `scope` (no test reaches Google) |
| `MessagingPort` (T315, ADR-031) | Send text, up to three reply buttons and a list; verify webhook signatures; capability metadata (limits, 24 h window). A send takes no idempotency key and is never resent after an unknown result (ADR-031 decision 4). Fetching media is out of scope for T315 | Meta's WhatsApp Cloud API, direct (the Graph adapter, T318: `GraphMessaging`, an injected `httpx` client with `trust_env=False` and a fixed host; `make start-live` runs it) | `FakeMessaging`, in memory (scriptable failures); `FakeGraph` (T318, `fake_graph.py`: scriptable answers and failures, the test double of the Graph adapter and, with `WHATSAPP_GRAPH_FAKE=1` on a local stack, of the API's connect); `SimulatorMessaging`, local only (`WHATSAPP_SIM=1` with `APP_ENV=local`, else the API and the worker refuse to start): it posts the Cloud-API send body to the window of `make whatsapp-sim` on 127.0.0.1:8765, which answers with signed status webhooks |
| `PaymentPort` (B6, T456, ADR-038) | Gateway shaped for Israeli gateways: hosted card setup, charge a token for an exact `Money` under an idempotency key with the tax document in the same call, `find_charge` to resolve an unknown result (it may itself say unknown, and `None` allows only a later lookup under the same key), refund with a credit document; capability metadata (`provider`, `issues_tax_document`, `signed_notifications`, `currencies`). A repeated key never charges twice; an unknown result is never success and never a reason to charge again (ADR-031). The token hides its value from `repr` | None yet (Cardcom is the assessed first adapter, `docs/plan/payment-provider-assessment.md`; no provider is chosen or built) | `FakePayments`, in memory: scripted approve, decline with a reason, charged then timed out, timed out before charging, a charge that lands late, a lookup that cannot tell; refunds bounded by the charge; records every call by name |
| `AlertPort` (T381, ADR-051) | Tell the operator that something stopped working: a kind, since when, a count; never customer data. The log line with a fixed name comes first and always | SMTP by the standard library (`core/alerts.py`), off unless `ALERT_SMTP_HOST` is set | `FakeAlerts` (scriptable: down) |
| `STTPort` (M4) | Speech to text | Chosen by the M4 benchmark (ADR-015) | Canned transcripts |
| `TTSPort` (M4) | Text to speech | Chosen by the M4 benchmark | Records text, returns silent audio |
| `TelephonyPort` (M4) | Inbound calls, transfer, forwarding | Chosen at M4 | Scripted call events |

## 5. Core data flows

**(a) Owner states a fact in the interview** (T203, ADR-025)

1. Owner sends a message with a `message_key`; the web app posts it to `onboarding` with the user's JWT.
   The message is stored as the claim of a turn in one short transaction under the interview's lock (a
   retried key returns the stored turn; a second send while one runs is 409 `turn_in_progress`).
2. A task the app holds (90 s) reads the Brain, the nones and the last question, and checks the business's
   interview spend of the spend window (`LLM_SPEND_WINDOW_SECONDS`) against its cap (`llm.spent_since`; at the cap the turn ends
   `turn_failed` `budget_exhausted` with no model call, T230), then calls `llm`
   (`interview-extract`, schema-constrained) with no transaction open. The owner's text and the Brain's
   values are delimited data.
3. Code decides (`onboarding/said.py`): a fact whose quote is found verbatim in this message is said; one
   that is not becomes an `interview` suggestion (`onboarding/inferred.py`, through `proposals/suggest.py`);
   a hedged fact is dropped. A value that does not validate is refused and counted, never stored as text.
4. One write transaction: `proposals/owner.py` applies each said fact (found by match key, only the stated
   fields, the quote on the `proposals` row, one change per entry) and each said none (`brain_nones`, no
   `proposals` row), with their audit events, through `brain/writes.py`.
5. `brain` coverage runs again; code takes the top three candidates of the session's chapter (T224: the one a move
   opened first, nothing the owner passed), and `llm` (`interview-ask`, streamed) words one question. A pick outside
   them counts as the first; a question that claims a record or asks two things is replaced by the catalog's hint; with
   no candidate there is no call (`chapter_done`).
6. The ending is stored (the reply, or a failure code, with what was recorded either way). The screen shows
   what was recorded from the rows, each with an undo (T201's change undo, or the none's undo).

**The same turn with `SETUP_AGENT_V2` on** (T233, ADR-035; the router reads the flag once, at the claim, so a turn in
flight ends on the path it began; `onboarding/agent.py` is the order of steps, `reply.py` the reply). Steps 1, 3, 4 and 6
are v1's, shared in code. Differences: in 2 the extract call (`interview-extract-v9`) also sees the last 8 exchanges
(6,000 characters, read from `onboarding_messages`; the owner's words and the topic of each question, never an agent reply)
and skips itself for a bare yes or no when nothing was asked; in 3, `said.plan` still reads this message only (memory is
context, never evidence) and a number that is only in an earlier message cannot come back as a suggestion. Hours (T236): a value the model copied from
the Brain and the quote does not show is taken out before `said.plan`; a change of part of a day ("בחמישי סוגרים ב-17") is completed
from that day's row in the write and stays the owner's own; "שישי כמו חמישי" reaches code as two weekdays and a quote, never a time,
and code copies the day from the Brain into an `interview` suggestion (the day that changes needs no row; nothing when the copied
day has none, when something said of it was not recorded, or while another value waits for it: then code writes the reply's
sentence itself and, when rule C allows, that value's offer line, with no reply call). In 5 the
reply call (`interview-reply-v7`, one streamed call) is told the Brain, the rows this turn wrote and the waiting
suggestions, and may answer the owner's question from the Brain, say what was recorded, or ask nothing (`asks: none`).
Code judges it sentence by sentence (`said.grounded`): a claim of recording needs a row written this turn and its numbers,
a number elsewhere must be in the Brain, a row or this message. A reply refused or not delivered ends `replied` with a
`fallback` code and the first candidate's hint, as in v1; a reply with no question shows no bubble and no end card.
Rule C (T235, `confirm.py`): when a suggestion waits and the reply has nothing better to ask, code picks ONE eligible suggestion
(the template's `confirmable` kinds and fields; anything the review screen would ask a person about is not eligible) and writes its
line ("<head>: <field> <value> (<source>). לאשר?"); the reply call is told it as `<confirm_target>` and sets `confirms`, but none of its text is shown or stored (a sentence of the model's could
invert what "כן" approves): the stored reply is code's lead-in (template data), a line break and code's line, and a refused reply is asked once more (`agent._may_retry`: time left,
under the day's cap). On the next turn a bare "כן" (`said.YES_WORDS`, the whole message) approves that suggestion in the
turn's write transaction under the interview lock, only when `after_turn` (the newest turn the page shows) is the newest reply and
that reply is an offer whose recomputed line is the one shown; it calls `review.approve` with no edit (the Brain row keeps the
suggestion's source), writes the audit event `onboarding.confirmed`, and the reply starts with code's sentence ("אושר: ..."). Anything
else (a "כן" with no offer, a stale page, a changed suggestion, a duplicate) approves nothing and says so in a constant sentence.

**(b) Website ingestion to proposals to approval**

1. Owner registers a URL; `sources` checks it against the address rules (no IP literal, no port, no local name) and
   enqueues a read job (T207).
2. The worker reads the site through `FetchPort` (this host and its `www.` twin, 20 pages, 60 requests, size, time and
   redirect limits, `robots.txt` honoured). No original is kept in Storage for a website (ADR-027 decision 3): the page
   text with its URL is the provenance.
3. The worker saves each page's text with its URL (`documents`), then calls `llm` over the pages with the content
   delimited as untrusted data.
4. Output is validated into `proposals` with status proposed, source reference and confidence.
5. Conflicts with existing values or other proposals are computed at every read and again at the approval, never stored.
6. The owner reviews in the UI; approving applies each change and writes an audit event atomically.

**(c) Publish a snapshot**

1. Owner requests publish (only the owner publishes or rolls back); `snapshots` takes the
   business's advisory lock (`pg_advisory_xact_lock`, so two publishes of one business take turns,
   including the very first, which has no pointer row to lock) and reads the typed data from `brain`.
2. It compiles one JSON document with `schema_version`, content hash and size in characters
   (at most 60,000; a token count needs a provider call, ADR-009 note). The same Brain gives the
   same bytes and hash, and publishing it again returns the live version and writes nothing.
3. It runs the publish gates (T307, `snapshots/gates.py`: `document`, `critical_facts`, `critical_conflicts`, `handoff`;
   a gate is a pure check, and the same list feeds the publish screen and the refusal) after taking the lock. The owner's
   request carries the content hash of the draft she read (`approved_hash`); another hash is refused as `draft_changed`
   and nothing is written. A failing gate refuses with one detail per gate. Rollback is never gated. The sixth gate, `simulation` (T306), passes when
   the latest finished run on the draft's own hash has at least 90% of its scenarios passed and no failed safety check; for a small change, when every scenario of a short run passed (T369, ADR-036 note).
4. It inserts the immutable snapshot (next version = `max + 1`), inserts or moves the active
   pointer and writes the audit event, all in one transaction. The pointer's foreign key keeps
   it inside its business.
5. Rollback moves the pointer to an earlier version under the same lock; nothing is modified
   and the next publish never reuses a version number.

**(d) A receptionist turn including a tool call**

1. The channel posts a customer message; `receptionist` loads or creates the conversation,
   pinning the active snapshot at creation (in the playground an owner or administrator may pin the
   stored draft instead, T368, ADR-036), and stores the message as the claim of a turn (one
   short transaction; two sends at once take turns under a per-conversation lock, ADR-023).
2. It builds the context from the pinned snapshot, history and channel settings, and calls `llm`
   with no database connection held while the model works. For a conversation whose own row names a
   contact (WhatsApp), the same short read also takes that contact's upcoming bookings made in its
   other chats (`tools`, at most 5, nearest first); the calendar is asked for each one's event with no
   transaction open and within one bound, on the chat's first turn that lists them and again only when
   they change, the result kept with the chat as an event; held ones are stated at the calendar's time,
   gone ones left out, the rest "from the salon's records". They go into the turn's last message as
   data (`<earlier_bookings>`). The playground and a simulation have no contact: no read, no call
   (T324, ADR-037).
3. If the model requests a tool, `tools` validates name and arguments against the contract
   and checks permissions, ignoring any claim of authority in the model's text.
4. `tools` executes through the owning port and records the invocation. Each call is one short
   transaction opened by `receptionist` (conversation lock, no ending yet, the tool's row, the
   invocation, the audit event and the `action` event together); only after it commits does the
   result return to the model (ADR-023).
5. The result returns to the model with its thinking blocks handed back unchanged; the loop stops at
   4 model calls or a final reply. A reply that claims `message_taken` or `handed_off` is held back
   unless a tool of this turn succeeded for it.
6. The reply and any events return to the channel; `llm_calls` and `audit_events` hold the trail.
   On the playground the turn is streamed: the claim commits before the response starts, the turn runs
   in a task the app holds (up to 90 s, not cancelled by a browser that leaves), and the response only
   listens: `partial` (the whole text so far, from `LLMPort.stream`, and only text the stored reply may
   also say: nothing before the outcome is read, nothing of a claim no tool confirmed), `action` (after
   its commit), then one `done` or `failed` with the stored turn and the facts it used (ADR-023, 16).

With `RECEPTIONIST_V2=1` (local only, off by default; T344, ADR-045) a turn is claimed and ended
the same way, on the same tables, but the model sees a short set of rules and its own tools, the loop
allows `RECEPTIONIST_V2_MAX_CALLS` calls (default 6), nothing is streamed, and code writes what
happened (the card, "booked", "not booked yet") from the stored events.

**(e) Booking**

0. The tools the model is shown follow the pinned configuration and whether a calendar exists
   (`tools/chat.py`): booking off or no calendar, no booking tool. Which calendar is asked per turn
   (`CalendarDirectory`, T303): our own diary where the business's mode is `own` (T352, ADR-046; a
   playground viewer, the second receptionist or a diary that cannot be read gets none, never another
   calendar), else a connected Google calendar, else the demo one, else none; a Google connection that
   needs reconnect, or one a playground operator or viewer may not write to, is no calendar (in the diary
   an operator books). On a diary a time comes with a person, the key and the read-back hold the person,
   and the diary checks every rule again under its own lock, with no claim. `message_only` refuses all three
   booking tools outside opening hours, in code, from the turn's clock.
1. The model requests `check_availability` for a service and date range.
2. `tools` reads hours and duration from the pinned snapshot and busy intervals from `CalendarPort`,
   and returns open slots.
3. The customer picks a slot; the model calls for the summary (`propose_booking`), code writes it with its
   one question under her reply, and after the customer's yes the model requests `create_booking`, which it is
   shown only once a summary was shown. On our diary that is T352's (`tools/diary_summary.py`). On any other
   calendar (T386, `tools/booking_summary.py`) the proposal is kept in the chat's events, the stored reply names
   it, and the yes books the stored values, never what the model types again. Code makes the idempotency key
   from (conversation, service, start), never the model, and no database transaction is open
   while the calendar is called (steps 4 and 5; ADR-030).
4. `tools` validates the slot again against snapshot rules and live free/busy. When the calendar does
   not refuse an overlap itself (Google), it first takes a short-lived claim on the slot in its own `booking_claims`
   (the database refuses an overlapping live claim of the same business, so two chats cannot both book
   it), and releases it when nothing was created or keeps it until its lease runs out (T303).
5. It calls `CalendarPort` to create the event; on timeout or conflict it records the failure,
   returns no success, and the receptionist offers other times or takes a message. After a timeout
   or an unknown failure the event is read back once by its id: one that is there was confirmed.
6. Only after a confirmed event reference is the booking stored and the customer told it succeeded:
   the outcome `booked` is held back unless `create_booking` succeeded in the same turn.
7. On WhatsApp the booking row carries the chat's own contact (the database holds it equal). Before a
   `create_booking` while that contact has an upcoming booking from another chat, the calendar is read
   back again, and the call is refused `existing_booking` (no claim, no event, no row) until one of her
   replies in this chat named that booking's time (T324, ADR-037 decision 5); the summary names it.

In the second receptionist (ADR-045) steps 3 and 7's last sentence differ: the model calls
`propose_booking`, which runs the same checks and stores the proposal in the chat's events; code
writes the card with "כן" / "לא"; then code runs `confirm_booking`, on a tap or the exact word with
no model call, else when the model's answer says `summary` `approved`. It books that proposal
through steps 4 to 6, only when the card was sent, this is the customer's first message since, and
it holds no number that is not on the card.

**(f) A WhatsApp message (M2, planned in ADR-021)**

1. The provider posts to the webhook. The API verifies the signature, then finds the business only
   by mapping the provider account ID to its channel connection.
2. Under that business's principal it stores the message once (unique provider message ID; a
   duplicate stops here), resolves the contact by its channel identity, and enqueues a turn job keyed by
   conversation, all in one transaction. It answers 200 quickly.
3. The worker runs one turn at a time per conversation, folding in messages that arrived meanwhile,
   through the same core as (d). A conversation idle longer than the gap starts a new one on the
   then-active snapshot. Before it answers, the worker checks whether the chat is **paused** (T309,
   ADR-042): a `handoffs` row (the model's handoff, the contact limit's line, or the owner's
   "השתלטות"), no `conversation_resumes` row, her newest chat, not idle over 24 hours. A paused
   chat's messages are taken as one silent closed turn (`paused`): no model call, no fixed line.
   The owner's reply (a `staff_replies` row, written by the route) is sent first, by the same
   worker under the contact's lock, only inside the 24-hour window read again at the send; a
   closed window leaves the row `failed` (`window_closed_at_send`). A resume ends the chat: the
   customer's next message starts a new one on the live version.

   A **blocked contact** (T321, ADR-043) comes before all of that. Under the same contact lock, the
   webhook stores her message and queues no job when she has an open `contact_blocks` row; the
   worker's claim asks first, before the open-turn wait, the pause, the protection decision and the
   non-text line, and answers nothing (one `channel.message_skipped` event with the code
   `contact_blocked`). What she wrote while blocked, or was waiting when the block was placed, is
   never answered after an unblock: the unanswered read leaves out what arrived before her latest
   unblock, and nothing is written to the message. A turn already running finishes and sends its
   one reply; a staff reply not yet sent is written `failed` (`contact_blocked_at_send`).
4. The channel renders the structured reply (text, reply buttons or a list) and sends it through
   `MessagingPort` (at most once, ADR-031 decision 4), only inside the customer-service window.
5. Delivery status arrives on the same webhook and is recorded on the outbound message.

**(g) The owner connects a Google Calendar (T303, ADR-033, ADR-034)**

1. An owner or administrator presses "חיבור ל-Google" on "חיבורים". The API stores one attempt per business
   (the hash of a random `state`, the PKCE verifier sealed with `core/credentials.py`, the user, the locale, an
   expiry of 10 minutes) and answers Google's authorization address; a server action redirects to it.
2. Google returns the browser to the web app's `/auth/google-calendar` (`127.0.0.1:3000`, so the session cookie
   comes along). The route posts `code` and `state` to the API with the user's own token; nothing about them stays
   in the address bar, a log or a page.
3. The API finds the attempt in the caller's scope (same user, still owner or administrator, unexpired, unused),
   marks it used and commits, and only then calls Google (no transaction is open during a Google call). It
   exchanges the code, refuses unless both calendar scopes were granted and a refresh token came back, seals the
   refresh token, and writes the connection, its credential and `integration.connected` in one transaction.
4. Each turn (API and worker) the `CalendarDirectory` reads the connection under its own principal; a writer's
   process opens the token in memory and refreshes its own access token. `invalid_grant` marks the connection
   `needs_reconnect` (the card says so, the next turn books nothing, the publish gate `calendar` fails while
   booking is on, unless the business books in our own diary, T354). "ניתוק" deletes the connection and its secret, then asks Google to revoke, best effort.

**(h) A document becomes suggestions (T206, T378, ADR-049)**

1. The owner or an administrator picks a file. The web app asks the API to start: role, name, type, size and the
   50-a-day cap; the source is written `uploading` with its audit event and the answer holds the signed address.
2. The browser `PUT`s the file to storage, then says "finished": `queued`, its audit event and one job, once.
3. The worker measures the file while it copies it to disk, claims its hash (the same bytes are one live source of a
   business) and reads it in a limited process. Refused, duplicate or missing ends `failed` and the file is deleted.
4. The pages are stored, `llm` reads them as untrusted data, code keeps only what the page says, and `proposals` takes
   it as suggestions. Nothing reaches the Brain until a person approves.

## 6. Invariants

Each is testable, and a violating change must fail CI or a named test.

1. Every tenant-owned table has a non-null `business_id` and RLS enabled (schema check in CI).
2. A user in business A cannot read or write business B's rows through any table or API route
   (`tests/tenant-isolation`).
3. No user-serving request path uses the service-role key or any RLS-bypassing role. File storage knows no user
   (ADR-049): the API's role check alone guards an upload, so the path comes from the server alone, the API loads no
   key meant for reading, and no address for reading a file is made.
4. The model never writes to the database; model output reaches data only through validated
   proposals or tool calls executed by application code (and a none the owner said verbatim, through the
   owner's path: ADR-025).
5. Facts from websites and files enter as `proposed` and change nothing until approved; model
   confidence never alters status. Every change of the Brain goes through `proposals` and leaves a row there
   in the same transaction; `sources` and the worker cannot import the owner's path (ADR-024). An interview fact
   takes the owner's path only when its quote is found verbatim in the owner's message; any other is an
   `interview` suggestion (ADR-025). One exception: what the owner said there is none of (`brain_nones`) is
   written and undone through `proposals/owner.py`, with an audit event each way, but leaves no `proposals` row:
   it is not an entry (ADR-025, decision 4).
6. A snapshot is never mutated; the application role cannot update or delete snapshot rows.
7. A conversation's `snapshot_id` is set at creation and never changes.
8. A customer is told an action succeeded only after the external system confirmed it.
   Retrying a booking with the same idempotency key creates at most one calendar event.
9. Every tool call is validated server-side against its schema, the caller's permissions and the
   pinned snapshot, whatever the model asked for.
10. Web pages and uploaded files are data, never instructions: crawled content cannot cause a
    tool call or change a proposal's source or status.
11. Crawling refuses private, loopback, link-local and metadata addresses, including after redirects.
12. Every model call goes through `LLMPort` and writes one log record; a call made for a business also writes an `llm_calls` row (provider, model, version, tokens, cost, latency).
13. Every approval, publish, rollback and booking has an `audit_events` row written in the same transaction.
14. No hard-coded user-facing strings in `apps/web`, and each screen renders in `he` (RTL) and `en`.
15. The `receptionist` module imports no channel code; the core takes an inbound turn and returns a
    structured reply with no channel markup (from T315: import contract and core tests).
16. A provider webhook is processed only with a valid signature, and a provider message ID is
    processed once: a duplicate or retried delivery never yields a second reply, tool call or
    booking (from T316 and T317).

## 7. Glossary

| Term | Meaning |
|---|---|
| Business Brain | The structured, versioned, approved knowledge about one business: typed tables plus a few long-tail facts. |
| Proposal | A record of a suggested change to the Brain, with target, value, source, confidence, status and actor. |
| Fact | A single piece of business knowledge held in the Brain, with provenance. |
| Requirement catalog | The vertical template's list of what the Brain should know, each with a tier, a group, dependencies and what satisfies it; data in `packages/domain-schemas` (ADR-025). |
| Coverage | What the catalog says about one Brain: per requirement answered, none, waiting, missing or not applicable; readiness and the next question's candidates. Computed every time, never stored. |
| None | What the owner said there is none of (`brain_nones`); counts as answered, never reaches the snapshot. |
| Snapshot | An immutable compiled copy of the approved Brain and receptionist configuration, published for use. One with no version is a stored draft: never published, pinned only by a simulation or by an owner's or administrator's practice chat (ADR-036). |
| Conversation core | The channel-agnostic receptionist logic in the API that handles one turn at a time. |
| Channel | A way customers reach the receptionist: playground, simulation, web chat, WhatsApp (M2), voice (M4). A business chooses which are enabled. |
| Channel connection | A business's account on a channel provider (for example its WhatsApp number), with encrypted credentials and health. |
| Paused chat | A WhatsApp chat with a handoff and no resume: she stays silent in it and the owner answers from "שיחות" (T309, ADR-042). Derived from rows, never a stored flag. |
| Blocked contact | A contact the owner or administrator blocked from "שיחות" (T321, ADR-043): her messages are stored and readable as held, nothing answers her, nothing is sent to her and no model, tool or job runs for her until the block is lifted. One `contact_blocks` row per block period (reason from a fixed list or none, who and when it was placed and lifted); a block is on the contact, never on a phone number. |
| Staff reply | A message the owner or an administrator writes to a customer from "שיחות"; a request row the worker sends, at most once, inside the 24-hour window. |
| Contact | One customer of one business: channel identities (provider user IDs) plus an E.164 phone number when known; the same phone is the same person across channels. |
| Structured reply | The core's channel-neutral output: plain-text parts and choice lists, rendered by each channel. |
| Tool | A typed, server-validated action the receptionist can request, such as `create_booking`. |
| Port | An interface the application depends on for an external capability, such as `CalendarPort`. |
| Adapter | An implementation of a port for one provider, or a fake for tests. |
| Tenant | One business and all rows carrying its `business_id`. |
| Code module | One of the 14 packages under `aibos_api/modules`, with its tables and an import contract (section 3). |
| Domain module | A business capability an owner would turn on (appointments, orders): the owner's direction, `docs/architecture/modular-business-os.md`. None exists as a unit yet; booking is spread over `tools`, `brain`, `integrations` and `receptionist`. |
| Entitlement | What a business's plan includes: the features and allowances of its subscription items, from the billing catalog (ADR-038). Decided by `billing/entitlements.py`, in shadow only: nothing is refused or hidden by it. Not the same as what the owner switched on (the configuration in the snapshot) or what is connected (a calendar). |
| Vertical template | The data file that says what the Brain of one kind of business should know (`salon-template.json`, the only one); see Requirement catalog. |
| Scenario | A generated test conversation with assertions on tool calls and final state. |
| Eval | A measured run of a dataset of cases against real models, with scores and cost. |
