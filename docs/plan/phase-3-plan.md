# Phase 3 plan

**Closed 2026-12-30** by the owner, without the live demo on the current version (criteria table and retro: `tasks/T313-judge-and-demo.md`).

**Status: approved, 2026-12-10.** The owner approved the eight rows and every recommendation of section 1 ("Yes, approve
all"). The rows are on [the board](../../tasks/BOARD.md); the dev plan is v1.4 and the product plan v1.8. Whoever writes a
Phase 3 brief reads its row's entry in section 5.

Read for this plan: dev plan v1.3 (Phase 3), the Phase 2 retro (T212's task file, last section) and the new sizing rule
("the owner sees a screen before deeper work builds on it"), product plan v1.6 (5.4 to 5.8, 6.6, 8.2 to 8.4, 9, 12, 13.1),
the architecture overview, ADR-005, ADR-014, ADR-021, ADR-025, `docs/references/{whatsapp-cloud-api,google-calendar}.md`,
`tasks/BEFORE_PILOT.md`, the canvas screens Config, Integrations, Simulation, Publish and Calls, and the code of
`snapshots`, `tools`, `receptionist`, the T211/T226/T227 settings and the empty `integrations` and `simulation` modules.

What exists that Phase 3 builds on: the receptionist returns a structured reply (text parts and choice lists, no
markup; T105); `take_message` and `handoff_to_human` with idempotency and audit; `conversations.channel` already allows
`simulation`; "הגדרות מזכירה" holds tone, length, greeting, languages, topics to avoid and handoff text (T211, T226,
T227), compiled into snapshot v1's `preferences`; publish and rollback with versions (T101, T102) and a publish warning for
missing critical facts (T203). Nothing of T301's typed configuration exists yet: no workflows, permitted actions or
outside-hours behaviour, no calendar, contacts or channels.

## 1. Owner decisions (2026-12-10: every recommendation approved)

| # | Question | Recommendation |
|---|---|---|
| Q1 | Keep the public web chat link (T308, RC-6) in the MVP beside WhatsApp, or move it to Later? | **Move it to Later.** No exit criterion needs it; ADR-021 found a web link "validates little" for salon customers; it is a second public surface (customer principal, rate limits, abuse) to secure twice. Trigger to bring it back: a pilot salon asks for a website chat, or the Meta test number cannot be set up for the demo (then it is the demo's customer channel). Product plan: RC-6 → Later |
| Q2 | Run the WhatsApp spike (T314) as its own row first, or fold it into the first WhatsApp row? | **Fold it in** as T315's first step. The 2026-12-01 research already answers the MVP's questions (terms 4.7 allow a business assistant; test number, 5 recipients, free tier; webhook signature; window). Step 1 re-checks the reference on that day, writes the provider ADR (Cloud API direct behind `MessagingPort`) and stops for the owner if it finds a blocker. The pilot's questions (keeping a salon's number by coexistence, Embedded Signup, Tech Provider review, Israel rates) move to Phase 4's T407, which already says "the path T314 chose" |
| Q3 | The improvement loop (T310, AN-3, tagged M2): build it now? | **Move it to the pilot (M3).** No exit criterion needs it, and "repeated unanswered questions" have no input until real customers write. The inbox (T309) still lists unanswered questions (AN-2). Product plan: AN-3 M2 → M3 |
| Q4 | The two-model comparison of T311 (Sonnet or Opus beside Haiku) | **Not in Phase 3.** Product plan 6.4 puts it before the pilot; run it at the start of Phase 4 with its own cost estimate for your yes. Phase 3's evals stay on Haiku (hard rule 7) |
| Q5 | After a handoff on WhatsApp the AI pauses (WF-3). How does a person answer the customer? The test number is on the Cloud API, so nobody can reply from the WhatsApp app on it (that is coexistence, a pilot question) | **A reply box in the inbox:** the owner types a text reply, sent through `MessagingPort` inside the 24-hour window while the AI is paused, then resumes the AI. Small on top of T315's send path. Rejected, simpler: the inbox only shows the customer's number and the owner writes from a personal phone, because WhatsApp may omit the number (business-scoped user IDs) and the customer hears back from another number. This adds scope: your yes |
| Q6 | Exit criterion 1 says "no developer help". Does that include connecting WhatsApp? | **No, for the MVP.** In Phase 3 connecting a number is a form for Meta's IDs and a token, which you fill once for the demo. The criterion covers sign-up, setup, settings, calendar, simulation and publish. A salon connecting its own number unaided is Embedded Signup, Phase 4 (T407) |
| Q7 | PP-3 (M2): outside-hours behaviour, the list of actions the AI may perform, upselling permission, transcript retention setting | **The first three in T301; the retention setting moves to the pilot** with the retention and deletion controls of section 11. A setting with no deletion behind it promises what is not done. Product plan: PP-3 split |

Q1, Q3, Q6 and Q7 change product plan text (RC-6, AN-3, 13.1 wording, PP-3); the orchestrator makes those edits in one
docs pull request with the board rows, with a version bump. Q2 changes the dev plan only.

## 2. Rows: nineteen sketched tasks, eight rows

One row is one thing the owner can try. All eight are full track: each adds a migration, a prompt or tool, a webhook,
OAuth tokens or customer data, or a route that reads a business's data.

| ID | What the owner can do when it is done | Was | Track | Tags | Depends on | Touches |
|---|---|---|---|---|---|---|
| T301 | **Book an appointment in the playground.** On "הגדרות מזכירה" choose what she may do (take a message, hand off, capture a lead, book), what happens outside hours, and typed handoff rules; publish. In "שיחת ניסיון" ask for a haircut on Tuesday: she offers free slots as choices, books one after confirming, and says "booked" only after the calendar confirms. A taken slot is refused; booking off, she takes a message. `make start` runs a local demo calendar with busy times | T301, T302, T304, T305, booking cases of T311 | full | `schema` `security` `ai` `ui` | Phase 2 | `supabase/migrations`, `apps/api` (brain, proposals, snapshots, tools, receptionist, integrations), `apps/web`, `packages/{domain-schemas,api-contracts,eval-datasets}`, `tests`, `scripts`, `Makefile` |
| T307 | **Publish through the gates and roll back.** "פרסום" lists each gate (critical facts answered, no open conflict on a critical fact, a way to hand off set, connections healthy, approval), what changes from the live version, the history with who published, and rollback. Publishing asks for "קראתי את השינויים ואני מאשר/ת" on the changes shown | T307 | full | `security` `ui` | none (gates for T303, T306, T318 are added by them) | `apps/api` (snapshots), `apps/web`, `packages/api-contracts`, `tests` |
| T315 | **A customer writes on WhatsApp, simulated on the laptop.** `make whatsapp-sim` plays a customer: type Hebrew, see her replies rendered as WhatsApp would (text, up to 3 reply buttons, a list), book a slot from a list. A message sent twice, out of order, or three in a burst gets one reply; a voice note gets a polite text-only answer | T314 (step 1), T315, T316, T317, WhatsApp cases of T311 | full | `schema` `security` `ai` | T301 | `supabase/migrations`, `apps/api` (new `channels`, receptionist, tools, core), `apps/workers`, `pyproject.toml`, `.claude/rules`, `docs/{architecture,decisions,references}`, `packages/eval-datasets`, `scripts`, `Makefile`, `tests` |
| T303 | **Connect your Google Calendar.** "חיבורים" shows a calendar card: connect with Google, see it healthy and what it can do; bookings from the playground and the simulator now appear in the real calendar. Disconnect; an expired connection says "reconnect" and she takes a message instead of booking | T303 | full | `schema` `security` `ui` `owner` | T301 | `supabase/migrations`, `apps/api` (integrations, tools), `apps/web`, `packages/api-contracts`, `pyproject.toml`, `.env.example`, `docs/{decisions,runbooks}`, `tests` |
| T306 | **Test with scenarios before publishing.** "סימולציה" runs scenarios made from your Brain (each service, each policy, each handoff rule, an unknown question, an out-of-policy request, a language switch, booking with and without free slots), as text or through the WhatsApp simulator. Each shows pass or fail with the reason in plain Hebrew, what she did and the version it ran on; rerun. "פרסום" gains the gate "mandatory scenarios ≥ 90%" | T306 | full | `schema` `ai` `ui` | T301, T315, T307 | `supabase/migrations`, `apps/api` (simulation, snapshots), `apps/workers`, `apps/web`, `packages/{api-contracts,eval-datasets}`, `tests` |
| T309 | **See every conversation and take over.** "שיחות": each customer conversation with its channel, contact, outcome, messages taken, handoffs, bookings, leads and unanswered questions, failed tools and its model cost. A handoff on WhatsApp pauses her on that conversation and tells the customer a person will reply; you answer from the inbox (Q5) and resume her | T309, T319 | full | `schema` `security` `ai` `ui` | T315 (T301 for bookings) | `supabase/migrations`, `apps/api` (receptionist, channels), `apps/workers`, `apps/web`, `packages/api-contracts`, `tests` |
| T318 | **Chat with her from your own phone.** On "חיבורים" connect the WhatsApp test number (IDs and token, stored encrypted, health shown); with a tunnel running, message it from your phone and book a slot that lands in your Google Calendar | T318 | full | `security` `ui` `owner` | T315, T303, the owner's Meta app | `apps/api` (channels), `apps/web`, `packages/api-contracts`, `.env.example`, `docs/runbooks`, `scripts`, `Makefile`, `tests` |
| T313 | **Judge it and run the MVP demo.** `make eval EVAL_ARGS="--set all"` with the booking and WhatsApp sets against their marks (booking ≥ 98%); the screen review and the phase security review; `docs/runbooks/demo-phase-3.md`; the demo from sign-up to a booking made from your phone, and your acceptance | T311 (marks), T312 (what an exit criterion needs), T313 | full | `ai` `security` `owner` | all | `packages/eval-datasets`, `scripts`, `Makefile`, `docs/runbooks`, `apps/web` (review fixes), `tasks/evidence` |

Cut: T308 (Q1), T310 (Q3), T311's model comparison (Q4). T312's other hardening (rate limits on owner routes, a full
accessibility audit beyond the screen review) goes to `BEFORE_PILOT.md`; the public webhook's own limits are in T315.

### Why merged this way

- **T301 + T302 + T304 + T305.** A configuration nobody sees used, a pure availability function, tools no conversation
  calls and a conversation with no tools are four halves of "book in the playground". The biggest row; built in steps
  on one branch: configuration and snapshot v2 with the settings section (the owner looks behind `make start`, the new
  sizing rule); `CalendarPort`, the fake and availability; the tools; the multi-turn booking and its evals.
- **T303 stays its own row.** Connecting Google is showable alone, needs the owner's Google client, and its security
  surface (OAuth, the first secret stored at rest) is unlike the booking's. It builds the "חיבורים" page T318 adds to.
- **T314 + T315 + T316 + T317.** Channel tables with no webhook, a webhook with no turn and a turn with no rendering
  cannot be tried; the simulator makes the whole path tryable with no Meta account.
- **T318 stays its own row:** it waits for the owner's Meta app, and everything before it runs without one.
- **T309 + T319.** Pausing the AI is only useful with a place to see the handoff and resume.
- **T306 and T307 stay apart.** Each is a screen the owner can try alone; T307 needs no migration, so it runs beside
  T301, and the owner sees "פרסום" before T303, T306 and T318 each add their gate to it.
- **T311 is spread out,** as T210 was: cases are written with the prompt they judge (booking in T301, WhatsApp in T315);
  T313 runs the whole set. **T312 is folded into T313:** hardening waits (workflow, "Sizing and slicing").

### Order and parallel work

Migrations, one at a time: T301, then T315, then T303, T306 and T309 in that order. T307 and T318 are expected to need
none (if a brief finds one, it waits for the slot). Two builders run together only when at most one writes a migration.

1. T301 beside T307 (disjoint files inside `snapshots`: T301 the document and compiler, T307 the service and router;
   `messages/{he,en}.json` is shared, rebase).
2. T315 after T301 merges (it renders T301's slots as a list and needs its idempotent booking); T307 may still run.
   This departs from the dev plan's "booking beside channel": both write migrations, and two migration rows never build
   at the same time (workflow, "Working in parallel", rule 2).
3. T303, then T306, then T309. T318 runs beside any of them once T303 and T315 are merged and the owner's Meta app exists.
4. T313 last.

## 3. Exit criteria check

| Criterion (dev plan, Phase 3) | Delivered by |
|---|---|
| A non-technical owner goes from sign-up to a published receptionist, no developer help | T301 (settings), T303 (connect calendar), T307 (publish through gates); measured in T313's demo. WhatsApp's connection as Q6 |
| A customer on WhatsApp books; it appears in the real Google Calendar; a second attempt is refused; a retry never double-books. CI on simulator and fake; demo from a phone | T301 (re-check, idempotency key by code), T315 (CI on the simulator and fake), T303 (deterministic event id), T318 and T313 (the phone) |
| A duplicated, retried or burst message never gives two replies or two bookings | T315 (store once, one turn at a time, idempotent send) on T301's idempotent booking |
| Unknown, sensitive and unsupported requests end in a message or handoff | Exists (T105); T301 fallbacks on calendar or model failure (RC-5); T315 non-text messages; T309 the pause and the inbox where messages and handoffs are read; T306 scenarios assert it |
| Every tool action audited; unauthorized actions 0; cross-tenant leaks 0 | Each row (audit in `tools`, RLS and isolation tests on each new table); T313's phase security review |
| Mandatory simulation ≥ 90%; booking success ≥ 98% | T306 (suite and gate), T301 (booking cases); measured in T313 |
| Publishing versioned; rollback works | Exists (T101); T307 the screen, history and rollback |

No row delivers nothing a criterion needs: T309 serves criterion 4 (a message nobody can read, or a handoff that does not
pause the AI, is not a safe ending) and AN-1. Not in Phase 3: the web chat link, the improvement loop, the model
comparison, retention settings (Q1, Q3, Q4, Q7), cancel and reschedule, staff booking (ADR-014), templates and outbound
messages, voice notes transcribed, coexistence and Embedded Signup.

## 4. What the owner must provide

| When | What | Cost |
|---|---|---|
| Now | Answers to Q1 to Q7; the retro's proposal to split the two slow CI legs before Phase 3 adds more integration tests (an Upgrades row, not started without your word) | — |
| Each row | Approve the brief (all are tagged `schema`, `security`, `ai` or `owner`) | — |
| When a row adds a screen | Look at it behind `make start` before the next row builds on it: settings section (T301), "פרסום" (T307), "חיבורים" (T303), "סימולציה" (T306), "שיחות" (T309) | — |
| Before T303's last step | A Google Cloud project (the one from T215 can serve): enable the Calendar API, consent screen External in Testing, add your test account as a test user, a Web OAuth client with the API's localhost redirect, its ID and secret in `.env`. A test Google account or calendar, not your personal one. Reconnect every 7 days (testing mode) | Free |
| Before T318's last step and the demo | A Meta developer account and app with WhatsApp; the test number it creates; your phone added as a recipient (up to 5); a long-lived system-user token and the app secret in `.env`; `cloudflared` installed for a TryCloudflare tunnel (no account; re-register the webhook URL each run). Unverified: whether the test number needs business verification (found when you create it) | Free inside 1,000 replies a month |
| T301, T315, T306, T313 | Real Haiku calls for evals, recordings and simulation runs, each run under `EVAL_BUDGET_USD` (at most 1.00); the orchestrator's go per recording as before | Pay per use; estimate a few dollars for the phase (Phase 2 used about $0.40 for its judging) |
| Each row | Read the Hebrew drafts, above all what customers read on WhatsApp (button titles fit 20 characters, list rows 24) | — |
| T313 | Run the demo from your phone and judge it | — |

No new paid account; nothing paid beyond model usage.

## 5. Notes each brief must take in

**All rows.** RLS and a tenant-isolation test on every new table; no user or webhook path uses the service role;
the model proposes, code decides (every tool argument validated server-side against the pinned snapshot); Hebrew RTL,
no hard-coded strings, `he` and `en`; every model call through `LLMPort`; a customer hears "booked" only after the
external system confirmed it (invariant 8); invariants 15 and 16 from T315 on. Each screen follows its canvas and
leaves out voice, recordings, staff, cancel and move (design README).

- **T301.** BEFORE_PILOT: T061 (tzdata-backed `ZoneInfo`, and the `pg_timezone_names` test); "Phase 1 security pass,
  chat" (4): the booking's idempotency key is made by code (conversation, service, slot), never from model text; "Her
  name in the prompt" and "`&` not escaped" ride on this prompt change; T212's `ui` minors for "הגדרות מזכירה" (two
  banners after approving a suggestion, no marker of where length and greeting came from). Snapshot: a new required
  section is `schema_version` 2 (`snapshots/document.py`); v1 versions keep being read and conversations pinned to them
  keep working; decide whether v2 already carries ADR-021's enabled channels so T315 needs no v3. Retro P5: typed handoff
  rules come here. Availability is a pure function: hours and dated days ∩ free/busy, duration, `Asia/Jerusalem` with both
  daylight-saving changes tested. `create_booking` re-checks the slot in the same call (8.2, ADR-014); `CalendarPort` lives in
  `integrations`. The demo calendar is local only (like `WEBSITE_DEMO_SITES`); with no calendar and no demo flag, booking
  is off and she takes a message. The phone comes from the chat as `take_message` checks it today.
- **T307.** Product plan 12.4 and 8.3; ADR-025 (D6: the critical-facts warning becomes a gate). `snapshots` may not import
  `proposals`, so the brief decides where the conflict gate is read (and updates the overview). A draft is not stored yet
  (ADR-005 note): recommended, it is named by its content hash, and publish checks the hash the owner approved, which also
  takes in BEFORE_PILOT "Publishing what the owner saw". Gates are computed on the server at publish time. T212's `ui`
  minors on publish (nothing points to the playground after "לפרסם בכל זאת"; "ההקמה הושלמה" at 52%). T216's ConfirmDialog
  e2e if it uses one.
- **T315.** Step 1: re-verify `whatsapp-cloud-api.md`, write the provider ADR and the webhook-principal ADR (ADR-021
  decision 9, like ADR-020: one narrow lookup from `phone_number_id` to the connection, then a business-scoped principal);
  say what is per business (number ID, token) and what is the platform's (app secret, verify token). HMAC-SHA256 of the raw
  body, constant-time; the handshake; a body cap (payloads reach 3 MB); 200 fast; store once by message ID, statuses by
  (ID, status) forward only; out of order and 7-day retries; one turn at a time per conversation, folding messages that
  arrived meanwhile; the idle gap; the 24-hour window guard; idempotent send; buttons ≤ 3 (title 20), list ≤ 10 rows
  (title 24), else numbered text. Contacts keyed by the business-scoped user ID, phone optional, asked for when a tool
  needs it, taken from the contact when verified. `channels` module, import contract (`receptionist` never imports it),
  overview section 3, `.claude/rules/api.md`. BEFORE_PILOT: T080 (a per-business spend cap before customers chat), "First
  customer chat", "Phase 1 security pass, chat" (1) to (3), "Handoff without a phone"; T043: list every new write grant to
  `aibos_job` and ask the owner to accept the residual again. The simulator is reused by T306.
- **T303.** `google-calendar.md`: re-verify the scopes (`calendar.events.freebusy` + `calendar.events.owned`),
  `access_type=offline`, `prompt=consent`, a `state` bound to user, business and expiry, PKCE; the callback is reached by a
  browser redirect, so `state` is its only binding. The first secret at rest: an ADR for the encryption scheme (key in
  `.env`, never returned or logged); T318 reuses it. `invalid_grant` marks "reconnect". Event id deterministic (base32hex)
  from the booking key; 409 means read it back; IANA `timeZone` on every call; `sendUpdates=none`. Capability metadata per
  connection (IN-2, BB-7). Separate from Google sign-in (ADR-028). No real Google call in CI. Adds its gate to T307.
- **T306.** SIM-1 to SIM-4, SIM-7, 12.3. Recommended: scenarios generated by code from the Brain and fixed Hebrew customer
  lines, not by a model (free, stable, testable); assertions on tool calls and final state against the fake calendar,
  never transcript likeness; runs name the version (or draft hash) they used. Real runs on Haiku with their cost shown; CI
  replays. Left out of the canvas: voice, cancellation scenarios, the automatic fix proposal. Adds the ≥ 90% gate to T307.
- **T309.** AN-1, AN-2; the Calls canvas (list and detail), without recordings, export or voice. The pause is enforced in
  the WhatsApp turn job; the customer is told once; resuming is the owner's. BEFORE_PILOT "Who may read chats": the inbox
  keeps today's rule (any member) unless the owner decides; the decision stays before real customers.
- **T318.** The Cloud API send and a health check; the connect form stores credentials with T303's scheme; the card on
  T303's "חיבורים"; a tunnel runbook. Never part of `make verify`. Adds the channel's health to T307's gates.
- **T313.** As T212: one budget for `--set all`; the screen review (`ux-reviewer`) of every Phase 3 screen; the phase
  security review; the runbook rehearsed by the verifier; the owner's demo closes the phase.
