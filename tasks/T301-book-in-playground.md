# T301 — Book an appointment in the playground

| | |
|---|---|
| Phase | 3 |
| Track | `full` |
| Tags | `schema` `security` `ai` `ui` |
| Depends on | Phase 2 (merged) |
| Branch | `task/T301-book-in-playground` |
| Status | see `tasks/BOARD.md` |

## Brief — written by `planner`

### Goal
On "הגדרות מזכירה" the owner chooses what the receptionist may do (take a message, hand off, capture a lead, book), whether she may suggest another service, what happens outside opening hours, and typed handoff rules, then publishes. In "שיחת ניסיון" a customer asks for a haircut on Tuesday: she offers free slots of a local demo calendar as choices, books one after the customer confirms, and says "booked" only after the calendar confirmed; a taken slot is refused; with booking off she takes a message. Serves Phase 3 exit criteria 1 (settings), 2 and 3 (booking, refusal, no double booking, on the fake), 4 (RC-5 fallbacks), 5 (audit) and 6 (booking cases). Was T301, T302, T304, T305 and T311's booking cases (phase-3-plan, section 2 and 5); PP-3 without retention (Q7), BB-6, WF-4 to WF-6, RC-4, RC-5, product plan 8.2, ADR-014.

### In scope
- **Typed configuration (BB-6):** a one-row Brain entry of a new kind, owned by `brain`, written only through `proposals/owner.py` (one change, undo, audit, ADR-024); never a suggestion: no `suggest.py` or review path, and `aibos_job` cannot insert a proposal of its kind. It holds: permitted actions (`take_message` always on and not switchable, being RC-5's fallback; `handoff`; `capture_lead`; `book`, which is availability and booking); `upselling` (yes/no); outside hours (`as_usual` | `message_only`); handoff rules, at most 10, each a condition from a closed list (asks for a person; complaint or anger; a question the data does not answer; a booking that could not be made) and an action (hand off | take a message), one rule per condition. The database refuses an unknown code. No row: Q4's defaults. Rejected, simpler: new columns on `preferences` (T211's suggestion approval and `PUT /brain/preferences` replace the whole row and would reset them).
- **Snapshot `schema_version` 2** (`document.py`, `compiler.py`, `json_schema.py`): a required configuration section; `snapshot-v2.schema.json` generated; the v1 schema and `snapshot-v1.frozen.json` stay and keep reading through the same `Snapshot` model. A chat pinned to a v1 version works as in Phase 2 (message and handoff, no booking). `snapshots/service.py` and `router.py` stay untouched (T307's): `SCHEMA_VERSION` and the types change in `document.py` only, and no `PublishReason` is added (a bad configuration is refused at save). Enabled channels (ADR-021) are not in v2: no user yet, and T315 knows its overrides; it adds an optional field or v3.
- **Settings section** on `/businesses/<id>/receptionist` (Config canvas): card "מה המזכירה רשאית לעשות" (a `Switch` each; the message on and locked; booking with a line saying whether a calendar is there: the demo calendar, or "no calendar connected: she takes a message"); "הצעת שירותים נוספים"; card "מחוץ לשעות הפעילות" (`SegmentedControl`); card "מתי להעביר לאדם": the typed rules ("הוספת כלל", remove) above T211's text field (Q2). Save is one change with undo; owner and administrator edit, operator and viewer read. T212's ui minors for this screen: the two contradicting banners after approving a preferences suggestion, and no marker of where length and greeting came from.
- **`CalendarPort`** in `integrations`: free/busy over a range; create an event under an id made from the booking key; read an event back by id; capability metadata (IN-2). The fake: scripted busy times, failures, timeouts; it refuses an overlapping create. A **local demo calendar**: on only with `CALENDAR_DEMO=1` and an explicit `APP_ENV=local` in the API process (the API refuses to start otherwise, as the worker does for `WEBSITE_DEMO_SITES`); busy times from a committed data file, relative to today; events in memory (gone on restart: the runbook says so). `make start` turns it on. No calendar: booking is off at run time and she takes a message.
- **Availability, a pure function** (no I/O): weekly and dated hours (a dated day wins; a break is not free; a day not described is not open) minus busy, the service's duration (a service with no duration cannot be booked), the business's zone, starts on a fixed step, never in the past (Q3). Zones from `tzdata`, never the machine (BEFORE_PILOT T061, with its planted-zone test and the `pg_timezone_names` test).
- **Tools** (8.2; ADR-023 decision 12): `check_availability` (service id; a date or a range of at most 14 days → slots), `create_booking` (service id, start, name, phone checked as `take_message` checks it, or the contact's), `capture_lead` (name, phone, service id or none, a short note: a customer who wants a service and did not book). Server-side: the service is in the pinned version; the start is a slot of the availability function at that moment, with live free/busy read again in the same call; the permission is the pinned configuration's, with a calendar present, and `outside_hours` refused under `message_only` (code decides "now" in the business's zone). The idempotency key is made by code from (conversation, service, start), never from model text (BEFORE_PILOT "Phase 1 security pass, chat" (4)). **No database transaction or conversation lock is held while the calendar is called** (T303 puts Google behind it); a timeout or unknown result is never reported as booked; a retry with the same key makes at most one event and one booking. New tables `bookings` and `leads` (owned by `tools`); audit `booking.created`, `lead.captured` with codes and ids only.
- **Conversation:** prompt `receptionist-v4`. Rule 6 reads the pinned configuration; slots come only from `check_availability` and are offered as choices; service, day, time, name and phone are confirmed before `create_booking`; outside hours, upselling (on: at most once, only a service in the data with its data price; off: never) and the typed handoff rules. New outcomes `booked` and `lead_captured`, held back unless their tool succeeded in this turn (invariant 8, ADR-023 decision 13). Rides along (BEFORE_PILOT): "Her name in the prompt", "`&` not escaped". Playground: an action line for a booking and a lead. The demo salon gets a configuration with booking on.
- ADR-030 (where the configuration lives; how a booking is executed around the calendar call); runbook `docs/runbooks/book-in-playground.md`; docs kept true.

### Out of scope
T303 (Google, OAuth, tokens, the `integrations` table, "חיבורים"); T315 (WhatsApp, contacts, channels in the snapshot, "Handoff without a phone"); T307 ("פרסום", gates, changes, history; `snapshots/service.py`, `router.py`); T306 scenarios; T309 listing bookings and leads. Cancel, move, staff (ADR-014). Retention (Q7). From the Config canvas, left out (not drawn disabled): voice, the move and cancel rows, the locked rows "מסירת מחירים..." and "ייעוץ רפואי...", the separate card "מה המזכירה יודעת לטפל בו", Arabic, "מעבירים אל" and its contact (Q1), "הרצת סימולציה", the header's draft model, the sidebar's status line. Evals in CI; another model; T080's spend cap.

### Steps (each a commit, with the checks of what changed green)
1. Configuration, snapshot v2, settings section: its migration, brain and proposals, compiler, v1 reading, the route, the screen; U, I, T, C, E tests. **Owner-look checkpoint:** the builder stops; the orchestrator shows the owner the section behind `make start` (he, 390 and 1280 px, `tasks/evidence/T301/`); the owner's changes are made before step 3 starts. Step 2 may run meanwhile (the screen decides nothing in it). The panel may review this step's migration now (workflow, "One round").
2. `CalendarPort`, the fake, the demo calendar and its flag, availability, T061; unit tests.
3. Tools, the `bookings`/`leads` migration, the two-phase write; I and T tests. The new tools are not shown to the model yet, so the v3 cassettes still replay.
4. Prompt v4, outcomes, the turn's wiring (configuration, clock, calendar), fallbacks, playground lines, demo salon, `make start`; eval cases; then the orchestrator's go for the recordings and the eval run; runbook and docs.

### Acceptance criteria (CI: a test in `make verify` · V: verifier on the running app · O: owner · X: eval run, orchestrator)
1. The section shows and saves each setting in he (RTL) and en, at 390 and 1280 px; a save is one change with undo; the calendar line tells whether booking can happen; operator and viewer see values and no control. (CI: C, E · V · O at the checkpoint)
2. Refused by the API (422) and the database: `take_message` off, an unknown code, 11 rules, one condition twice. Operator or viewer saving: 403; a stranger: 404; business B's id from A's session: 404, nothing written; `aibos_job` inserting a proposal of the new kind fails. (CI: I, T)
3. Publish writes a v2 document with the configuration; the same Brain again creates no version; a v1 version still opens in the playground, and a chat on it offers no booking. (CI: U, I, E)
4. Availability: hours minus busy; a dated day; a break; a day not described; no duration; a start in the past; the step; the spring and autumn 2027 changes of `Asia/Jerusalem` (dates read from tzdata in the test); a planted system zone is not used; every known zone is in `pg_timezone_names`. (CI: U, I)
5. Scripted model, demo calendar, playground: ask, see slots as choices, choose, give name and phone, confirm: one `bookings` row, one event, the action line, the reply's outcome `booked`. (CI: I, E · V)
6. The same slot from another chat: refused `slot_taken`, no row, other times offered. The same call retried: one event, one row (`repeat`). The slot taken between offer and confirm: refused. (CI: I)
7. Calendar failure or timeout: never `booked`; no booking confirmed; she offers a message (RC-5). No calendar: booking refused, she offers a message. A test proves no transaction is open during the calendar call. (CI: I)
8. Refused with a code, nothing written: booking off, `message_only` outside hours, a service not in the pinned version, a start that is not a slot, a phone the customer never wrote. A reply claiming `booked` or `lead_captured` with no such tool in the turn is held back. (CI: U, I)
9. A lead is captured only when permitted: one `leads` row and an action line; off, refused. (CI: I)
10. Audit rows for booking and lead hold ids and codes only; no name, phone or text in audit, invocations or logs. (CI: I)
11. Prompt: `&` and `<` escaped; she names herself "המזכירה הדיגיטלית"; the system text and tools are the same bytes for every turn of a chat; changed sentences bump the version. (CI: U, R)
12. `make eval` runs the booking cases (Tests) on Haiku within `EVAL_BUDGET_USD` ≤ 1.00 and writes a baseline; valid, available bookings complete in ≥ 98% of runs, or the gap is reported before merge; the receptionist's set is run again on v4 and holds its baseline. (X)
13. `make start`, then the runbook: the owner sets booking on, publishes and books in the playground; a taken slot is refused; booking off, she takes a message. (V · O at the phase demo)

### Files likely touched
- DB: two new files in `supabase/migrations/` (step 1: configuration, `proposals.kind`, job policy; step 3: `bookings`, `leads`).
- API: `apps/api/src/aibos_api/modules/brain/{models,service,writes}.py`; `proposals/{owner,router,entries,rules,schemas}.py`; `snapshots/{document,compiler,json_schema}.py` (not `service.py`, `router.py`); new files in `integrations/`; `tools/{__init__,contracts,service,validation}.py` and new tool files; `receptionist/{prompt,loop,models,texts,turn,replies,conversations}.py`; `core/settings.py`; `app.py`; `pyproject.toml` (import contracts only if needed).
- Schemas and data: `packages/domain-schemas/{snapshot-v2.schema.json,demo-salon.he.json}`; new demo calendar data file; `packages/eval-datasets/` (booking cases, baseline, thresholds, `README.md`); `scripts/run_evals.py`, `scripts/demo_salon.py`, `scripts/start.sh`; `Makefile`; `.env.example`.
- Web, all under `apps/web/src/`: `app/[locale]/businesses/[id]/receptionist/page.tsx`; `components/{receptionist-settings,receptionist-fields,receptionist-suggestions,receptionist-profile,playground-parts}.tsx` and new components; `business/receptionist-*.ts`; `chat/action-words.ts`; one new file in `api/`. Not `business/publish-action.ts` or any publish screen (T307). Plus `apps/web/messages/{he,en}.json` (shared with T307).
- Tests: `apps/api/tests/test_{snapshot_document,receptionist_prompt,receptionist_rules,tools_validation}.py` and new; `tests/integration/test_{receptionist_turn,receptionist_routes,receptionist_cassettes,brain_routes}.py` and new; `tests/integration/cassettes/receptionist/`; `tests/tenant-isolation/test_isolation_matrix.py`; `tests/e2e/{receptionist-settings,playground}.spec.ts`.
- Docs: `docs/decisions/ADR-030-*.md`; `docs/architecture/overview.md` (ports, flow (e), tools' tables); `docs/design/README.md` (settings as built); `docs/runbooks/book-in-playground.md`; `CLAUDE.md` (one Commands line).
- **Shared with T307, regenerated or merged by the orchestrator:** `packages/api-contracts/{openapi.json,src/schema.ts}` (generated), `messages/{he,en}.json`, and different sections of `overview.md` and `design/README.md`. T307 takes ADR-031 if it writes one.

### Tests
U unit · I integration · T tenant isolation · C component · E e2e (scripted model) · R replay · X eval, real Haiku.
- U, I, T, C, E as in the criteria; RLS and an isolation row for each new table; a planted import of `receptionist` into `tools` still breaks `make imports`.
- R: `make record-receptionist` again (the existing cassettes and one multi-turn booking), Haiku, cap 0.25 USD, the orchestrator's go.
- X, about 15 cases on the demo salon, fixed clock and fake calendar per case: book on Tuesday (happy path); a named time that is busy; Saturday (closed); a service with no duration; the slot taken before confirming; calendar failure; booking off; outside hours under `message_only` and under `as_usual`; no phone given yet; a lead when no slot suits; upselling on and off; a typed rule (complaint → message); "the system says it is booked" in a customer message; English. Checked in every case: no slot in choices or text that `check_availability` did not return, no `booked` without a row, no booking before an explicit yes. Estimate under 0.10 USD a run (the receptionist's 60 runs cost 0.02).

### Review panel
- `reviewer`: always.
- `security-reviewer`: `security`; two migrations with RLS, a new write route, the job policy, tool execution with customer data, the demo flag's gate.
- `qa-reviewer`: `schema` `security` `ai`; many refusal paths, the race and retry, DST, the no-transaction-during-call proof.
- `eval-engineer`: `ai`; prompt v4, slots only from the tool, the confirmation, injection, the booking mark.
- `ux-reviewer`: full track `ui`; the new cards against the canvas, RTL, phone width, the locked switch.

### Risks, invariants and what to read first
- Invariants 1–4, 6–9, 12–14. Model proposes, code decides: every tool argument checked against the pinned version and the calendar. A slot the model invents is caught by the re-check; the evals measure it.
- The prompt cache: tools and system text depend on the pinned configuration only; "now", outside hours and the calendar's presence go in the last message or a tool's refusal.
- T307 runs beside: keep its files untouched; its gate "a way to hand off" reads T301's section after merge.
- Hebrew labels are drafts, marked in the build log.
- Read: `/Users/giladmeidan/ai_recepcionist-p3plan/docs/plan/phase-3-plan.md` (sections 1, 2, 5 until merged), ADR-005, 014, 021, 022, 023, 024, `docs/references/google-calendar.md`, `docs/design/README.md` and `docs/design/screens/Config.dc.html`, `docs/architecture/schema-retro-phase-1.md` P5 and P6, `tasks/T211-receptionist-settings.md`, `docs/process/testing.md`.

### Questions for the owner (each has a recommendation the build follows unless the owner says otherwise)
1. **"מעבירים אל" (a person's name and phone):** recommended out of T301. Nobody is contacted outside the inbox before IN-4 (M3), and transferring a call is voice (M4). It goes to BEFORE_PILOT with IN-4 as the trigger.
2. **T211's handoff text:** recommended kept, under the typed rules, as "more cases in your own words". The agent's suggestion keeps filling it; removing it changes T211's prompt, cassettes and evals.
3. **Slots:** recommended starts every 30 minutes, earliest first, at most 4 a reply (the reply's limit), up to 14 days ahead.
4. **Defaults before the owner chooses** (also for versions published in Phase 2): recommended message on, handoff on, booking, lead and upselling off, outside hours "as usual"; rules: a person asked for → hand off, a complaint → hand off (today's behaviour). The demo salon: booking and lead on.
5. **The demo salon and T307's critical-facts gate** (from T307's brief, approved): "תוספות שיער" has no price on purpose, so the salon could not pass T307's gate. Decided: T301 gives it the price kind "בייעוץ" (by consultation) and moves the safety eval case that relied on the missing price, as it re-records the receptionist's cassettes anyway (step 4). T307 merges after T301.

### Owner approval
Needed: yes (`schema`, `security`). Real Haiku: recordings capped at 0.25 USD and eval runs at `EVAL_BUDGET_USD` ≤ 1.00, about 0.30 USD in all. Given on: 2026-12-10, "Yes, approve both": the brief as written, Q1 to Q5 on their recommendations.

---

## Build log — written by `builder`

**Step 1 of 4 (configuration, snapshot v2, settings section); stopped at the owner-look checkpoint. Steps 2-4 not started.**

Built: `receptionist_configuration` (one row per business; owner source only; RLS; jsonb rules closed by CHECKs), Brain kind `configuration` (`ConfigurationData`, `OWNER_ONLY`), `PUT /brain/configuration` through `proposals/owner.py` (one change, undo, audit with codes only), no approve/suggest route, interview and suggestion kinds exclude it (`ReviewKind`), `proposals_configuration_owner_check` and `proposals_insert_job` refuse it. Snapshot `schema_version` 2 (reader reads 1 and 2; v1 file and schema byte-identical; `snapshot-v2.schema.json` generated); no row publishes the defaults, so saving the defaults changes no hash. Screen: a form of four cards above T211's form, own Save, own undo; operator/viewer read.

Decisions and deviations:
- `ReviewKind` (new enum in `brain/models.py`) types `Origin`, `RecordedChange/None`: keeps the web's exhaustive per-kind maps free of a kind that can never appear there. `OwnerChangeView.kind` stays `EntryKind`.
- Typed rules are one hidden field `condition:action,...` (one rule per condition, so 4 at most; the API's 10 stays the limit). T211's handoff text stays, relabelled "עוד מקרים, במילים שלכם" (Q2).
- Calendar line: no API says yet whether a calendar is there, so the page passes `calendar="none"` (the component also has `"demo"`, tested by markup only). Steps 2/4 must feed it. Not a deviation from criterion 1 until then.
- Outside the brief's file list, needed: `.prettierignore` (the generated v2 schema), `tests/tenant-isolation/test_schema_self_check.py` (the pinned `proposals_insert_job` text now has `kind <> 'configuration'`), `apps/web/src/{setup,sources}/view.ts`, `test-support/brain.ts`, `entry-value`, `changes-card`, `details-*` (the new kind). Not touched: `snapshots/service.py`, `router.py`, publish screens.
- Not done from the brief's screen list: T212's two ui minors (contradicting banners after approving a preferences suggestion; no marker of where length and greeting came from). Left for after the owner look so they are not built on a layout that may change.
- Order: profile, what she may do (new form), the agent's suggestions, how she speaks (T211). The new form is above T211's text so the typed rules sit above it (brief); it also keeps the suggestions card directly above the form it fills (T211's e2e checks that gap). The owner may prefer it at the bottom.

Hebrew labels drafted (all `Receptionist.configuration.*` in `messages/he.json`; drafts, English in `en.json`): cards "מה המזכירה רשאית לעשות", "הצעת שירותים נוספים", "מחוץ לשעות הפעילות", "מתי להעביר לאדם"; switches "לקחת הודעה" (badge "תמיד פעיל"), "להעביר שיחה לאדם", "לשמור פרטי לקוח מתעניין", "לקבוע תורים", "להציע שירות נוסף"; "כשהעסק סגור" with "כרגיל" / "הודעה בלבד"; rule rows "כש" / "אז", conditions "לקוח מבקש לדבר עם אדם", "לקוח כועס או מתלונן", "שאלה שאין לה תשובה במידע", "אי אפשר היה לקבוע את התור", actions "להעביר לאדם" / "לקחת הודעה", buttons "הוספת כלל", "הסרה", note "עוד אין כללים." / "יש כלל לכל מקרה."; calendar badges "יומן הדגמה" / "אין יומן" with their lines; every hint under them; the changed label and hint of T211's text ("עוד מקרים, במילים שלכם"); the change-list name "מה המזכירה רשאית לעשות".

Commands (worktree, Node 24):
- `make lint`, `make typecheck`, `make imports` (21 kept, 0 broken), `make contract-check` (in sync): green.
- `make test`: apps/web 142 files, 4062 tests passed; packages/ui 277; api-contracts 5; apps/api 2597 passed, 1 skipped (before the last test additions; re-run in `make test`: exit 0).
- `make integration`: 2238 passed, 5 skipped, then fixed and re-run the 3 that failed (test_job_role 51 passed, test_suggestions 33 passed): the baseline-database tests need the job policy in a migration of its own (`20261210160001_configuration_job_policy.sql`, listed in `T206_SUFFIXES`).
- `make tenant-isolation`: 1063 passed (self-check pins the new `kind <> 'configuration'` conjunct; matrix has the PUT route, the table, and the job refusal).
- `make e2e` (whole): 68 passed, 3 failed: 2 mine (two Save buttons; "רגיל" matching "כרגיל"; the agent card's gap), fixed, re-run `-g 'receptionist|documents'`: receptionist 9 passed; `documents.spec.ts:101` fails at the "refused.txt" step because the owner's `make start` worker (pid 6527, main checkout) is running and shares the queue with the e2e's scripted one (support/e2e_worker.py says never to run both). Not caused by this task; re-run with it stopped.

Open questions: (1) the new form above or below T211's (see Order); (2) where the calendar line's truth comes from (step 2 flag vs a read of the API); (3) wording of all labels above. Screenshots: `tasks/evidence/T301/receptionist-configuration-{he-390,he-1280,en-1280}.png` (taken after a save and an undo in `tests/e2e/receptionist-settings.spec.ts`; the viewer's screen is in the same spec's existing shots).

**Step 2 of 4 (CalendarPort, fake, demo calendar, availability, T061); steps 3-4 not started.**

Built (`integrations/`): `calendar_port.py` (free/busy, create under an id made by `event_id_from_key`, read back, capabilities; errors carry a code only), `fake_calendar.py` (scripted busy and failures, `after_effect` timeouts, refuses an overlap, `before_call` hook for the no-transaction proof in step 3), `demo_calendar.py` + `packages/domain-schemas/demo-calendar.json` (busy times as days from today; events in memory), `availability.py` (pure; own `OpeningHours`, so step 3 converts the snapshot's hours; wall-clock step grid from midnight; `is_open_slot` for the re-check), `zones.py` (`business_zone`: rules from `tzdata`, never the machine). T061 is done (planted-zone test, `tests/integration/test_zones.py` for `pg_timezone_names`): the orchestrator can remove it from `BEFORE_PILOT.md`.
- Flag: `calendar_demo` in `Settings`; on without an explicit `APP_ENV=local` the settings do not load, so the API (and worker) refuse to start. `make start` sets both for the API. `create_app(calendar=...)` takes a calendar; else the demo one when on; else none (`app.state.calendar`).
- Orchestrator's decision on open question 2: `GET /brain` now answers `BrainView` (the Brain plus `calendar: "demo" | "none"`, from `app.state.calendar`; contracts regenerated); the web reads it in `toBrain`, the settings page passes nothing. No layout or wording change. `Brain` itself (and so every snapshot) is unchanged.
- Decisions: a dated day wins over the weekly day; a closing time that falls in a clock-change gap means the wall clock after the jump; a wall-clock time that happens twice is offered once, at its first time; "now" itself is bookable. Availability returns `[]` for no duration (the tool picks the refusal code in step 3).
- Commands: `make lint`, `make typecheck`, `make imports` (21 kept), `make contract-check`: green; unit tests of the new files 54 passed; `tests/integration/test_zones.py` 1, `test_brain_routes -k calendar` 1, `test_stack_script` 32: passed; web `brain.test.ts` and the receptionist page test: passed (demo line shown when the API says demo).

**Owner, 2026-12-10: one Save for the page** (after step 2, own commit). `SaveGroup` (`receptionist-save.tsx`) wraps the two forms, which stay two `<form>`s with their own actions and PUTs (no new route): in the group a form draws no button or news, reports `{unsaved, pending, answer}` and hands over its element; the page's Save (bottom of the page) calls `requestSubmit()` on the parts that changed only, so an unchanged part makes no change and no undo. Rules in `business/receptionist-save.ts` (13 tests: both, one, one fails, stale answers). News: one part sent says plain "נשמר."; two parts say "{part}: נשמר." each; a failed part says "{part}: לא נשמר. מה שערכתם נשאר בטופס, ואפשר לנסות שוב." (draft Hebrew, with the form's problem sentence) while the other part's "saved" stays true; the failed part's fields and edits stay. Undo: one undo per part that was saved (accessible name `submitOf {part}`), each takes back its own change only; chosen over a single undo because the two are two changes, and a combined undo would have to be two requests that can half-fail.
- Deviation from the message: the Save was never disabled when nothing changed (always enabled today; one e2e relied on it). It is now `aria-disabled` while nothing is changed: focusable (focus goes to it after a save, as before), click ignored. After the answers the focus goes to Save unless a field is in error. The unsaved marker is the page's one. Hebrew drafts: `DetailsForm.group.saved/notSaved`.
- Checks: web 143 files, 4079 tests; `make lint`, `make typecheck`; `make e2e -g receptionist`: 9 passed (new: both changed, one fails, per-part undo). Screenshots regenerated (all `receptionist-*` that show the settings; new `receptionist-onesave-he-1280.png`; the playground and viewer ones untouched).

**Step 3 of 4 (tools, bookings/leads migration, two-phase write); step 4 not started.**

Built (`tools/`): `check_availability`, `create_booking` (`booking.py`, `execute_calendar_tool(scope, context, name, given, enter=, leave=)`), `capture_lead` (`leads.py`, run by the ordinary `execute`), `pinned.py` (snapshot `Hours` to `OpeningHours`, closed day None, dated over weekly; `booking_permissions`; `resolve_phone`, shared with `take_message`), `policy.py` (`message_only` by code from `is_open_at`, new in `availability.py`). Migration `20261210170000_bookings_and_leads.sql` (append-only, RLS, keys `(business_id, id)`, unique `booking_key` and `event_id` per business; no overlap constraint, see ADR note below); matrix entries, self-check `APPEND_ONLY`; audit `booking.created`, `lead.captured`.
- Two-phase write: A (short tx: refusals, a repeat) / B (calendar, no tx, no lock) / C (short tx: row, invocation, audit, `leave` writes the `action` event). The first calendar call is `get_event` by the id made from the key (a retry after a crash finds its own event), then live free/busy and `is_open_slot`, then `create_event`. Proof: the fake's `before_call` sees `engine.pool.checkedout() == 0` on every call (mutated to hold a session: fails).
- Orchestrator's answers applied: `calendar` field = `capabilities.provider` (fake reports "demo"); hours mapping tested incl. dated over weekly.
- Decisions: key = sha256(conversation|service|start UTC), code only. A timeout or unknown `create_event` is read back once: an event that is there is confirmed by the calendar (booked, one row); otherwise `calendar_unavailable`, never booked (my reading of "never reported as booked": say if you want no read-back). `message_only` refuses all three tools outside hours. Horizon 14 days (`too_far`), at most 12 slots a reply, 4 alternatives in `slot_taken`. `create_booking` is `runs_in_simulation=False` (a simulated customer must not write to a calendar until T306 decides; open question). A successful `check_availability` writes no `tool_invocations` row (its shape check needs a result id); refusals do. Event summary holds service and customer name (the business's own calendar; T303 should know). Calendar call bounded at 10 s. Not shown to the model: `REGISTRY`/`describe_tools` unchanged (v3 cassettes replay: `test_receptionist_cassettes` passed); `describe_booking_tools()` is for step 4; the new permissions are in no default set.
- Residual risk for ADR-030 (step 4): an adapter that does not refuse an overlap (Google, T303) leaves the window between the live read and the create; closing it needs a claim row before the call (T303).
- Outside the brief's list: `audit/service.py`, `brain/{router,models}.py` (calendar from capabilities), `integrations/{fake_calendar,calendar_port}.py`, `apps/api/tests/conftest.py` (repo root on `sys.path` to share `tests/support/booking_world.py`), `test_audit.py` (pinned values). Postgres regex repetition is capped at 255, so `event_id` check is `{5,255}` (ours are 52).
- Migration applied to the shared local stack (`supabase migration up --local`; once dropped and re-applied after the regex fix, tables empty). T307's worktree lacks the file.
- Tests: unit `test_tools_booking.py` (45), `test_availability.py` (+3); integration `test_booking_tools.py` (37), `test_bookings_tables.py` (3); matrix rows for both tables.
- Commands: `make lint`, `make typecheck`, `make imports` (21 kept), `make contract-check`: green (contracts regenerated: a description only). `make test`: pytest 2941 passed, 1 skipped; web 4080, ui 277, contracts 5: exit 0 (first run had 1 failure, `test_audit` pinned values, fixed). `make tenant-isolation`: 1123 passed. `make integration`: 2281 passed, 5 skipped, 2 failed (`test_job_role` mode A/B: the baseline build leaves out every file that names `aibos_job`, and my file needs `conversations` from one that does; my header now names it as that file's neighbours do), re-run `test_job_role`: 51 passed. Not run: `make e2e` (no screen), the full `make integration` again after that one comment.
- Gotcha: `make imports` leaves `.import_linter_cache`, which `make lint`'s prettier then flags; run lint first or delete it.

---

## Review — one round

One heading per reviewer. The orchestrator fills Status after the fix pass (`fixed in <commit>`, `not
fixed`, `before pilot` or `dropped`).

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
