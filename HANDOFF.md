# Project handoff

One page, 60 lines at most, rewritten at the end of each session (`docs/process/workflow.md`, "Session handoff").
What the project is and how to run it: `CLAUDE.md`. In flight, live: `make flow`. Waiting for the owner: `make inbox`. Open and done
tasks: `make board`. Traps: `docs/process/gotchas.md`. Last updated: 2027-01-02, 12:50 UTC (T386 and T391 to T393 merged).

## Where we are

**Phases 0, 1 and 2 are closed** (2026-12-02, -04, -10; `tasks/T212-judge-and-demo.md`): sign-up, businesses, job queue, tenant isolation, `LLMPort`;
the Brain ("מוח עסקי"), filled from suggestions, documents and websites, published as immutable versions; "שיחת ניסיון"; "הגדרות המזכירה" (T211, T226, T227).
**Phase 3 (receptionist that books) is closed** (2026-12-30, by the owner, **without the live demo on the current version**; criteria and retro in `tasks/T313-judge-and-demo.md`).
- **T313 (#177):** rehearsed from sign-up to a handoff (`docs/runbooks/demo-phase-3.md`); the WhatsApp booking mark (98%) missed, accepted by the owner.
- Built: booking in the playground (T301), a simulated WhatsApp customer (T315, `make whatsapp-sim`), "פרסום" with gates (T307), Google Calendar on
  "חיבורים" (T303; open the app at 127.0.0.1), "סימולציה" (T306), a returning customer (T324), limits and the AI budget (T320, T323), "שיחות" (T309, T325).
- **T318 (#166):** the real WhatsApp number (`make start-live` + `make whatsapp-tunnel`, `docs/runbooks/whatsapp-phone.md`); CI proves it on a fake Graph, Meta only the owner's phone.
- **Setup Agent v2** V1–V4 and T236 merged, off by default (`SETUP_AGENT_V2=1 make start`; ADR-035); naturalness judged 2.0 of 5 (target 4.3).
**Our own booking diary** (a paid add-on; Google Calendar stays the default; `docs/plan/booking-service-plan.md`, ADR-046), T347 to T353 merged:
"צוות", "יומן", "הגדרת התורים"; the setup fills it from what the owner already said (T351); she books in it with a named person (T352). The switch is on
"חיבורים", beside Google as one choice (T390), on a local setup only (`APP_ENV=local make start`). A customer moves or cancels an appointment in WhatsApp (T353), and gets no message when the salon changes something. The diary counts a small gift for a regular customer, and the staff see it (T373, `docs/runbooks/regular-customer-gift.md`); a lawyer's look comes before a real salon uses it.
**Screens of 2026-12-31** (T360 to T371, asked for by the owner; none tried on a real phone). Merged: T360 to T363, T365 and T366 (waiting, billing and welcome,
"שיחות" on a phone, what waits to be published, the go-live checklist, "סקירה"), T371 (the menu, with no full reload), T364 (the setup saves one-off days and extra charges),
T367 (find a customer by name or number), T370 (the setup after publishing), T368 ("שיחת ניסיון" on the draft), T369 and T385 (a small change goes live after a short test, ADR-036: at most 3 changes of a price, a length or a day's hours; in our diary it asks for a time the team works). The full test asks for such a time too (T387). Neither choice of times was tried on the real model.
**Production review** (2027-01-01, T378 to T384). Merged: T380 ("שיחות", its badge and "סקירה" stay fast with thousands of customers), T379 (a customer's reply never waits behind a file reading; two workers, ADR-047), T378 (the browser sends a document straight to file storage, S3-like, no vendor chosen or tried), T388 (two customers asking for one hour at once on a Google salon), T381 (somebody is told when she stops working; no real mail account yet, T382), T383 (two copies of the server share the same limits, counted in the database; tried on one machine only, ADR-050), T384 (old data can be deleted on time and one customer erased, ADR-053, `docs/runbooks/keeping-data.md`; **deletion is off**, turning it on is always the owner's own yes).
**A second local stack for short tests** (T391, on the Mac too): `make up STACK=second` in a worktree, its slot first (`docs/runbooks/local-stack.md`). Full suites stay on the main one (the owner's choice).
**Billing: T451–T458 and T460 merged** (guide `docs/runbooks/billing.md`); a card is added on a local test page only, no real provider (the owner's later choice), no real money, nothing is ever blocked (`BILLING_ENFORCEMENT=shadow` only).

## What a new session would get wrong

- **Since 2026-12-28** (T332, T333) a session lands its own work (`land` skill), nobody edits the board or this page for a task, questions go to the inbox
  (`docs/process/workflow.md`, "Coordinator and lanes"). Hooks refuse a force push and `make down` (T334) and only warn of the rest.
- **The worker has its own database login** (T043, ADR-044): in a checkout older than that, bring `main` in and run `make up` once before using the stack.
- **Phase B, the cloud (T336–T339):** a cloud machine builds a task, CI is the gate (`docs/runbooks/cloud-sessions.md`). Name its branch `task/T###-slug`:
  `flow.py land` reads no other (#187 became #192). Evals on GitHub (`docs/runbooks/evals-on-github.md`) test `main` only.
- **The coordinator is the owner's Claude Project since 2026-12-30**, its five trial tasks are done, and more since (`docs/plan/coordinator-trial.md`). A session in the app is a lane or does a Mac job.
- **The receptionist is `receptionist-v12`** on Google Calendar (T386: she keeps to the business's languages, and a "yes" books exactly the summary code wrote), and
  `receptionist-diary-v11` in our diary. A Google business needs one new full test before its next publish. She can still book against a rule written in free words (`tasks/BEFORE_PILOT.md`, T386). Told to book only what the salon can keep, she still makes mistakes at times. T344's simpler one is merged, off, and does not book in the diary.
- **T352 and T353 missed the `booking` and `whatsapp` paid marks, accepted by the owner for them only** (T353: 117 of 120, 106 of 108; `diary` 99 of 99). What is left: `tasks/BEFORE_PILOT.md`.
- **The Mac's database has every migration up to T384's**, and T354's, which is not on `main` yet. "סטודיו ניסיון" there is a small business to try things on.
- The demo salon's draft holds T303's verifier edits (a test service, a removed FAQ, Friday to 14:00): undo them before `make demo-versions`.
- Leave the owner's untracked files alone (`docs/audit/`, `docs/product/*.md` that git does not know, `overview/`, two evidence folders).

## Next

1. **In flight** (`make flow` is the truth): T354 (#257, switching to our diary and back): built; its database change is approved and on the Mac; the try there waits for the owner and a spare Google test account, and the merge is not approved yet. T394 (#261, the waiting list: the list and the salon's screens, approved): being built on top of #257, lands after it.
   **Not approved:** T386's follow-up (the written rules before the summary), T374 (customers hear about the gift), T355 (the price). T356 waits for the pilot.
2. `plan-phase` 4 (Pilot). Every row there is paid or needs an owner account: plan first, build nothing without the owner's yes.
   Before the first real salon: the phone run and T331's cleanup against the real Google (`tasks/BEFORE_PILOT.md`, T313), T322 (WhatsApp cost),
   then T232 (a salon's own number, 360dialog: the owner's yes).
3. Only on the owner's word: Setup Agent v2's V5/V6 (`docs/plan/setup-agent-v2-design.md` §16); billing's `enforce` and a real gateway (paid account).

## Waiting on the owner

`make inbox` is the list. First: who pays 360dialog (T232-1). These stop nothing: the treatment lengths in the templates (T350-1) and the new Hebrew. Not in
the inbox: the diary's price (₪49 a month is only a suggestion) and whether the project stays the coordinator (its new instructions are in, `docs/process/project-coordinator.md`). The WhatsApp token expires about 2027-02-09 (a no-expiry system-user token is planned, runbook).

## Known issues (not blocking)

- CI on GitHub's machines: `make up` port clash (again on #207 and #217); "Install Playwright's Linux libraries" hung 14 minutes on #209 and has no time limit of its own in `ci.yml` (Guarded; no task yet). A re-run passed both times. The declined-card browser test (`billing.spec.ts:271`) timed out on #249 and #258, then passed; cause unknown, and the log now shows the page (T393).
- The eval-tool tests fail in a worktree whose `.env` has no `APP_ENV=local` (one also wants a model key); CI passes them. On the Mac, three tests in `test_schema_self_check.py` fail until T354 merges, for every branch without it: its database change is already there.
- T223: "בטלефון" (Cyrillic in Hebrew) seen once; a not-known turn showed a sources panel; `make demo-brain FRESH=1` empties the demo account.
