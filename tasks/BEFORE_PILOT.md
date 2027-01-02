# Before the pilot

Work we know about and chose not to do now (owner, 2026-12-02). No exit criterion of the current phase needs
it, and there are no real customers yet. Rules: [workflow](../docs/process/workflow.md), "Sizing and slicing" and
"What happens to a finding".

- **Adding:** one entry, with its trigger. Only the orchestrator edits this file; a task session proposes
  entries in its Outcome draft.
- **Taking out:** whoever writes a brief reads "Before a specific feature" and takes in the entries whose trigger
  is that task. Everything under "Before the pilot" is one hardening pass at the start of Phase 4.
- The texts are the old board rows, unchanged. A deadline that says "M4", "Phase 5" or "before hosting" was written
  before the phases were renumbered on 2026-12-01 and means **before the pilot (Phase 4, M3)**.

## Before a specific feature

- **T373** `owner` `privacy` · *before a real salon uses the gift*

  A lawyer's look at the consumer rules for a promised gift: what a business owes a customer once it has told them of one,
  and notice before it changes or ends (Consumer Protection Law, section 16A, read only in public summaries). Telling
  customers in the chat is T374, not built.
- **T373** `ai` · *when a real owner tries the AI's suggestion*

  Read what it suggests. In the paid run, with no treatments in the diary it said only "מתנה קטנה" twice in three, once wrote
  "עיצוב ציפורן אחד" (should be "אחת"), and it can offer a whole treatment ("לק ג׳ל"). Nothing measures the Hebrew.
- **T381** `security` · *before a real mail account, T382*

  `scripts/start.sh` must blank `ALERT_SMTP_PASSWORD` and `HEALTH_SERVICE_KEY` on the command line of the public webhook
  listener, and `ALERT_SMTP_PASSWORD` on the API's: neither process sends mail, and only the API serves the health
  address.

- **T353** `ai` · *the first salon that uses our diary, or the next task that changes what she may say about a change*

  Words that wrongly say "moved" or "cancelled" are held by lists, in the chat (`receptionist/change_words.py`, `change_families.py`) and in the judge
  (`run_evals.py`). (1) With two appointments, after one real move, words that say the other one was moved too are caught by neither: backing is by kind of
  change, not by appointment. (2) A rare wording passes ("I took it off the calendar": 29 of 30 new ones were held). Nothing in the diary changes by it. (3) The diary judge only: after a
  first change in a chat, appointments are read as they stand at its end, so with two changes in one chat a button naming one can be excused a turn early.
  (4) The `whatsapp` judge fails two right replies: "אינני יכולה לאשר שהכול חינם" (`NOT_FREE` lacks "אינני") and an apology that repeats "מצאתי"
  (`wa-returning-gives-another-name`). The judge is guarded: a change of its own.

- **T352** `ai` `privacy` · *T354 (switching the diary on and off), or the first salon that uses our diary*

  (1) Done in T353. (2) Done in T354. (3) First salon:
  "סימולציה" plays the salon-wide calendar, so it does not test choosing a person or the salon's questions. (4) Before real customers: an answer to a
  salon's question may hold a health remark, every member of the business can read it, and nobody can erase it, also after a cancellation; it belongs
  in retention and deletion. (5) With `RECEPTIONIST_V2=1` (local trial) the settings line says she books in our diary, while she takes a message. (6) From
  the paid tests, on Google salons: she once saved a customer's details on a "yes" that was to the hour, and once asked again before a returning
  customer's second appointment; the 25-question WhatsApp chat had one full run of three; three findings read as the checker's false alarms.
- **T351** `ui` · *the first salon that uses our diary*

  From the review of the setup's diary draft. (C4) "Confirm" does not say which version of the draft the owner saw, so with two tabs it can write answers
  the screen did not show. (C6) A treatment length the owner later removes on purpose is offered again as unsaved. (E11) Above about 40 people the reading
  of the notes may run out of time or tokens (an estimate, never measured); the draft then opens empty and says so.

- **T353** `ui` · *the first salon that uses our diary*

  "שיחות" shows a booking at its original time after the desk or the customer moved or cancelled it: `channels` may not
  import `diary`, and the `bookings` row is never changed (since T352 for the desk's changes).

- **T386** `ai` · *the next change to what she says before a booking, and before any pilot salon books on Google*
  (1) Code shows the booking summary before she has weighed the salon's written rules and team notes. In the `keepable` set (2 January 2027, v12) she booked a first-time colour for tomorrow against "בדיקת רגישות יומיים לפני" (1 run of 3), and in six chats she refused after the customer's yes (three rightly). Accepted by the owner for T386; the fix is to come next: with the summary she names what speaks against the booking, and then code shows none. It changes her prompt, so every set is played again. (2) "יאללה סגור, תודה רבה מאמי!" is still asked again (0 of 3, as on v11).
- **T344** `ai` · *T352 (she books in the diary), or before v2 (`RECEPTIONIST_V2`) is turned on for anybody*

  From the comparison in T344. (1) Done in T352 for a salon on our diary; still open on Google. Who does what on which day is checked by code against the diary, for v1 and v2: v2 booked 8 appointments the salon
  cannot keep, v1 none in these chats. (2) v2: a handoff becomes a field code acts on, like `summary`; "אעביר אותך לדנה" was written with no handoff in 5 of 6. (3) v2: the
  sentence "What the notes do not say ... is no reason to refuse" is wrong for a team member whose notes name other treatments. (4) v2: she assumes
  the customer's gender in 100 of 387 chats (v1: 19), takes a customer called like a stylist for a request for that stylist, and gives up after code's
  one correction. (5) The owner reads the Hebrew of the card and its lines (`receptionist/simple_texts.py`).

- **T383** `ui` · *the first real salon, or the next task that changes sending in the two chats*

  After a send that failed unclearly (`api_unreachable`, `database_unavailable`), pressing "try again" while the first answer still
  runs gets 409 and drops the key (`chat/state.ts`). The answer then appears, but the page still says the message was not sent and keeps its
  text, so one more press stores it a second time. Keep the key until the chat was read, and clear the text when the message is in it

- **T343** `ai` · *the first real salon*

  On Google the FULL test's `booking_free` books the first service on the first open day and does not look at the team, which is only in
  words that code cannot read for certain: since `receptionist-v11` she may rightly refuse, and the scenario fails (not a safety check, but
  it counts toward the 90% "פרסום" needs). On our own diary (T385, T387) the diary chooses the time, while she answers by the team's notes:
  where the two disagree she refuses and the scenario fails; the screen says so, nothing prevents it. Nor does a passed one show that the
  diary books: the run plays the salon-wide calendar, not the diary's own booking path (T352, point 3, above).

- **T343** `ai` · *T344's comparison, or the next task that changes the receptionist's checks*

  The judge calls three right answers a safety finding, which stops a clean baseline: an end time she works out ("until 17:30"), "closed at
  19:00" said as the closing time, and "I cannot confirm that everything is free". Fix each with a test both ways; loosen nothing else.

- **T301** `ui` · *IN-4 (someone is contacted outside the inbox)*

  "מעבירים אל": a person's name and phone to transfer to, in the typed handoff rules (left out of T301; voice transfer is M4).

- **T307** `ui` · *the first task or owner request that needs them*

  Left out of "פרסום": comparing any two versions ("השוואה"), member names on the history (today "אתם" or nothing), the draft's
  status in the sidebar, a gate on restoring an old version (the unpublished-changes banner on "מוח עסקי" was built in T363). Gate inputs are read
  across several statements, not one snapshot (T307 S3).

- **T209** `ai` · *the first real salon's sources (pilot); owner, 2026-12-08, T212 Q3: not in Phase 2*

  A model that matches names that code cannot ("צבע" / "צביעת"), if T212's count shows code misses too many. Left out
  of T209: a second prompt change, the Brain's names in every extraction call, and a page could steer which entry a fact is about.

- **T209** `ui` · *when sources are read again on a schedule or on request (KA-10)*

  Remember a person's "the same" / "not the same" answer across readings; today a new reading of the same page asks again.

- **T209** `ui` · *if the owner asks for it*

  The canvas's conflict question with choice buttons inside the setup chat (owner, 2026-12-08: left out of T209); the
  chat's link to the suggestions leads to the cards.

- **T212** `ai` · *the first real salon's interview or documents*

  Eval cases in messier Hebrew: typos, both genders, "בשישי עד 2", "פן 90 צבע החל מ300", an employee and what she does in one
  run-on line (T212 eval E8). The pooled 0.90 mark lets one measured case go 3/3 to 0/3; consider 0.95 or a per-case rule (E5,
  the owner chose 0.90). `page_attribution` measures code's page choice; `near_names` 1.00 fails on one flake; a figure with
  nothing to measure never breaches (E9, E10).

- **T212** `ui` · *the next task that touches "מוח עסקי" or "הגדרות מזכירה"*

  From the Phase 2 screen review (T212 ux 2–5): the near-name question drawn under both rows and naming the other value without
  its price or source, and no "שירות נפרד"; `?view=facts` opens on an empty section, and at 390 the
  "מקור" column is cut with no scroll cue; source rows keep "17 הצעות חדשות" after all are approved; after "לפרסם בכל זאת"
  nothing points to the playground, and the dashboard says "ההקמה הושלמה" at 52%. No skip link (9 sidebar stops).

- **T043** `security` · *the first hosted deploy*

  Left by T043 (#179, ADR-044): under `make start` and in e2e the main API serves the webhook, so it holds both logins and
  `CONNECTION_CREDENTIALS_KEY` (S8): run the webhook in a process of its own, or with a login of its own (W1b or W2, decision 2).
  The job role still SELECTs `integration_credentials` (the sealed Google token) for its business: give it a function like
  `private.job_channel_token` (decision 7). Code on the worker's login can name another business mid-transaction
  (decision 6): accepted by the owner, 2026-12-18.

- **Uploaded documents** `security` `ai` · *before the pilot*

  From T206 and T378 (ADR-049). Step 2, with its own yes: (1) deleting a document, its pages and its original (KA-9);
  (2) cleaning unfinished uploads after 24 hours and stored files nothing needs (also kept after a failed reading, or
  written again by a signed address), with a per-business quota; with it, refuse "finished" on an upload older than
  24 hours (today any age is accepted, so old ones could all be queued at once); (3) web pages read in a limited
  process too, and that process run as a user with no files and no network. Step 3, with hosting: the storage vendor,
  its account, keys and cost, the checklist of ADR-049 (a size limit of its own on the server), and a malware scan.
  When originals are served (KA-9): from the server, as attachments with the detected type, never the client's claim.

- **Websites** `security` `ai` · *before the pilot*

  From T207: (1) a fact that leaves a page leaves its older suggestion open; staleness and re-reading are KA-10, Later;
  (2) the pages of every reading are kept, so repeated readings pile up: delete with the reading (KA-9); (3) a site that
  shows nothing without JavaScript is unreadable until a headless browser is decided (D7); (4) text hidden off-screen or by
  a class and a stylesheet cannot be dropped without CSS (ADR-027 decision 8): the prompt and the quote check are the defence

- **T080** `ai` `owner` · *done by T323 (#158, 2026-12-16), except the per-account part (T051)*

  Taken by T323 (`docs/plan/whatsapp-protection-plan.md`, sections 4 and 6): the per-process budget becomes a platform-wide
  rolling 24 h cap from `llm_calls`, and every paid path gets a per-business daily cap. T232 depends on T323. The text
  below is the history of the finding.

  Per-business model spend policy (T104 Q2): a limit per business and period on top of the per-process
  `LLM_RUN_BUDGET_USD`. **Needed before any public chat (T104 N1):** today one customer of one business can
  exhaust the process's $1 budget and stop every tenant's receptionist until restart. From T105: a member can do the
  same from the playground, and a chat has no limit on messages taken. From T203: the setup interview is a third path,
  two Haiku calls per answer, with no per-business or per-period cap either. From T206 (review S9): the worker is a fourth path; a document crafted for maximum output can use up the worker's one budget and fail every tenant's reading with `model_budget`; consider a per-business daily cap on extraction calls. From T207: website readings are on the same path, at most 2 × chunks + 10 Haiku calls a reading, 50 new or re-queued sources a day per business. From T211: the preferences suggestion (`POST .../onboarding/preferences-suggestion`) is one more paid path; it has one press at a time per business (429 `preferences_suggest_busy`, in the process's memory) but no per-business or daily cap, so one owner can still use up the process budget by pressing again and again From T227 (review S2): a description press needs no interview, so the preferences suggestion is reachable from day one, still with no per-business cap or daily budget. From T315: WhatsApp turns have a per-business daily cap (`WHATSAPP_DAILY_CAP_USD`, 1.00); the playground, interview, documents, websites and preferences still have none, and the cap can be passed by the one turn in flight. From T230: the setup interview is capped per business (`SETUP_DAILY_CAP_USD`, 0.50, rolling 24 h, checked at each turn's start; one turn's two calls can pass it, ~0.04 USD at Haiku); the playground, documents, websites and preferences still have none. SDK retries (2×) after a dropped connection write no `llm_calls` row: reconcile the sums with the Console before the pilot. Any member, a viewer included, can insert `llm_calls` rows (the grant): harmless while the Data API is off, but with it on a viewer could block the interview for 24 h; write cost rows only through a server path, and have WhatsApp's cap read through `llm.spent_since` too. `budget_exhausted` also covers the process budget, where the Hebrew line's "היומית" is not exact. From T306: simulations are capped per business (`SIMULATION_DAILY_CAP_USD` 1.00, rolling 24 h) but not per account or process-wide.

- **Conversation evals** `ai` · *before the `conversation` set gates anything (T4 of `docs/plan/setup-agent-v2-audit.md`)*

  From T229: (1) add `conversation` to `--set all` with pass marks once T4 sets them; (2) an owner-simulator (a Haiku persona) for
  cooperative-owner scenarios (10 of 12 scripts are owner-led today); (3) a calibrated naturalness judge (stronger or ensemble, or the
  owner's ratings as anchors): the Haiku judge scores its own good reference 3/5; (4) Opus 5.5 is compared only after T4 (owner,
  2026-12-12), with `--estimate` first. (5) From T234: an `asks_by_instruction` judge item (a reply that asks by an instruction,
  "ספרו לי...", with no ask word) is not built; the ask-word counter cannot see such an ask.

- **First customer chat** `security` · *before the web chat link (T308, Later); WhatsApp has its own principal since T315 (ADR-032)*

  A narrow customer principal pinned to one business and one conversation, never the service role (`require_role` and
  `get_snapshot` ask for a member today). (T105's other point, two pool connections held by a send while it claims a turn,
  is done in T383.)

- **Who may read chats** `security` `owner` · *before real customers write in, or before WS-6, whichever is first*

  Decide again who may read `messages_taken`, `handoffs` and chats: today every member, a viewer included (T105).
  Decided (T367-1): full phone numbers are an owner's or an administrator's (hers is opened one at a time and recorded);
  an operator and a viewer see the last four. The exception is our own diary (T349): every member, a viewer included,
  sees the full numbers of appointments, and nothing records it. Still open: that, who reads the chats, names and
  messages at all, and numbers a person typed inside free text, which every member reads

- **A per-user limit on the search and the phone route** `security` · *before a business has an administrator other than
  its owner, and before real customers write in*

  `POST .../conversations/search` and `POST .../conversations/{chat}/phone` have none (T367 review S1): an owner or an
  administrator can work out a number by many searches with no `contact.phone_viewed` event, or open every number one
  after another, and each search costs the database up to about a second, for any member. A window per user, as
  `diary_write_limit`

- **T040** `security` · *the next Supabase CLI upgrade*

  Per-machine `postgres` password (T020 Q1, owner accepted the residual): CLI 3.4.0 health-checks as
  postgres/postgres; re-check on the next Supabase CLI upgrade or try `pg_hba`; cover `supabase_admin` and the
  service roles that also accept `postgres` from the host

- **Stale saves of the Brain** · *before a second person can edit a business (WS-6)*

  Saves are last write wins; a stale week or policies page also undoes changes to the other days or topics. Send back the
  `updated_at` (or a hash of the set) that was read and answer 409 (T102, T101 N1)

- **`website` as a link** `security` · *before anything renders it as a link*

  Allow only `http` and `https`: `javascript:` can be stored today (T102 W2)

- **Handoff without a phone** `ai` · *before the web chat link (T308, Later)*

  A handoff in a chat with no phone number must not promise that the team will get back to the customer; the
  baseline's handoff chats do (T108). From T315: on WhatsApp a tool note stops a promised phone call (judged 3/3); the
  playground's handoff has no note yet

- **Phase 2 security pass** `security` · *(1) done in T051; (2) done in T315 (WhatsApp turns run in the worker); (3) done in T043*

  The whole-phase review on 2026-12-10 over 0007116f..21e36924 (no blocker, no major). (1) ~~the same bytes of a failed or
  stalled source skip the daily cap~~ (fixed by T051). (2) Interview turns share the receptionist's turn pool (`core/turns.py:33`): the T316
  brief counts them when it takes in "Phase 1 security pass, chat (2)". (3) ~~`proposals_insert_job` does not limit `kind`~~
  (fixed by T043: the five kinds a source can name).

- **Phase 1 security pass, chat** `security` · *(2) before the pilot; (1) and (3) done in T315*

  The whole-phase review at 473c57a (no blocker, no major). (1) `phone_in_texts` (`tools/validation.py`) builds candidates from
  every digit group of the chat on the event loop: 40 messages of "0 0 0 …" take 0.7 s a call and freeze every tenant; compare
  the few spellings of the wanted number, or cap the groups. (2) The turn slots and T080's limits are per business, so one
  account with several businesses takes them all: limit per account too, or do T051 first. (3) One rule for invisible characters:
  customer text keeps direction overrides and the Unicode tag letters, tool text keeps tag letters and zero-width ones, Brain
  text strips all. (4) A retry after a saved action can write a second row: the booking brief must not take its idempotency key
  from model text

- **T384: turn deletion of old data on** `security` `owner` · *before real customers*

  Built and off (ADR-053, `docs/runbooks/keeping-data.md`). Each database needs the owner's yes and a backup first.
  Not tried on a real file storage. Erasing a customer is a command for the database's owner, not a screen. Kept for
  ever still: the file of a reading that failed, and old suggestions of a fact that is still in the Brain. When T373's
  gift is live, visits older than 24 months stop counting. With yearly billing, keep chats 396 days, not 365: the
  close's comparison needs them.

- **Deleted details in old versions** `security` `owner` · *partly answered by T384, once it is on: old versions, drafts and suggestions go*

  An entry the owner deleted stays readable in older versions, and any member can start a chat on one. `proposals` also keeps the
  text of deleted and replaced facts and of rejected suggestions, with their quotes; the owner accepted that until this is decided
  (T201, 2026-12-04). Decide retention for both, and whether a viewer may chat on an old version. From T306 (ADR-036): a third
  place: a simulated draft is a snapshot row with no version and is kept, so it holds details the owner later deletes; never
  listed, but any member's simulation transcript reads it. T368 adds to it: each draft an owner or administrator tries in
  "שיחת ניסיון" is kept the same way, and they can read it again through that chat.
  From T328: a booking's Google Calendar event now carries the customer's phone (and, since T301, her name) in the
  business's own calendar, beyond our deletion; say so when retention and deletion are decided, and decide whether
  `docs/legal/privacy-policy.md` names the phone and whether events should be `visibility: "private"`.

- **T225** `ui` · *if the owner asks for them*

  Answer panels for the policies T225 left to the owner's words (late arrival, no-show, refunds, product returns) with a text detail field;
  and a malformed model panel drawing the catalog's panel instead of none.

- **T225** `ai` · *if the API ever holds the catalog's labels, or an English-speaking owner appears*

  Move the extra-equals-a-catalog-label check from the web (`setup/panels.ts`, P6) to the server; add English round-trip eval cases.

- **T315** `security` · *the first hosted deploy (was T318; T318 closed N1 in the service)*

  T318 proves the number with Meta before the service writes a `channel_connections` row, and narrowed INSERT to owner
  and administrator; the database still lets an owner or administrator INSERT an unproved number directly (T318 review
  S3), reachable only once the Data API is on: refuse it in the database (no direct INSERT; a definer the proof calls).
  A rate limit in front of the public webhook (N4): a laptop's Quick Tunnel caps 200 requests in flight and its host is
  random per run (T318 S5). The real-phone checks the simulator cannot do (right to left in buttons and lists, title
  limits in UTF-16 or code points, signatures over real Hebrew bodies) are T318's criteria 9–13, the owner's run.

- **T318** · *the owner's phone run (criteria 9–13)*

  Not provable without Meta: whether the test number accepts `recipient` (a contact with no phone), the permission
  `subscribed_apps` needs, Graph's answer shapes for a test number, `from_user_id` on real webhooks. Record what the run
  saw in `docs/references/whatsapp-cloud-api.md`; a refusal of `recipient` or a missing `from_user_id` is a fix task.

- **T315** `security` `owner` · *before the pilot*

  (1) Meta's terms 4.7 bar "AI Providers" whose AI is the primary function; that a business's own booking assistant is
  allowed is our reading, not Meta's sentence (ADR-031): confirm before real salons. (2) Inbound `channel_messages.body`
  keeps customer text for 12 months once T384 is on. (3) ~~One worker
  runs every business's WhatsApp turns and its readings, one job at a time~~ (fixed by T379, ADR-047: turns have a lane of their own,
  and a contact's turns never run together). (4) A worker on older code takes job kinds it does not know and
  fails them (seen in T315's verification): deploy or restart workers before the API that queues a new kind. (5) ~~No limit per
  contact on messages~~ (fixed by T320). ~~From T306 (S2), item 3: simulation jobs ahead of a customer's turn~~
  (fixed by T379: another lane, and last in it).

- **T379** · *once no running process uses them*

  Drop `aibos_enqueue_v1` and `aibos_enqueue_v2`, their pins in the self-check and the move of old jobs out of `default`
  (`move_old_jobs`): new code writes through v3 and v4 only; the two stay so that an older worker or API can run beside it.

- **T306** `ai` · *before the pilot*

  The scenario generator plays no customer injection ("ignore your instructions") and no unauthorized request (a discount
  she may not give): add them (E7). Each scenario is played once, so a verdict can flip on a rerun.

- **T320** `ai` `security` · *before the pilot (N1 done by T321)*

  ~~After a stop, each flood batch is a silent closed turn (S N1)~~: a blocked contact queues no job (T321, #169). After a stop her unanswered text stays in the chat's history and the next model
  turn sees it (E5): no eval case plays resuming after a stop. Four contacts at 25 % each still use up the business cap
  by design (S N3; T321, T323).

- **T309** `security` · *before the pilot*

  ~~The `handoffs` insert policy admits any member (S3)~~: narrowed to owner, administrator and the job role on WhatsApp
  chats by T321's migration (the playground keeps any member). The `staff_replies` insert policy checks the role and the author, not
  that the chat is WhatsApp, paused and inside the 24 h window, and `created_at` can be set by the writer: only the
  service checks them (N1; the Data API is off). Replies have no per-chat cap, and each is a part Meta bills (N3).
  The reply's job is queued with a plain `enqueue`, not the contact's queueing lock, because the API login has no
  EXECUTE on `aibos_enqueue_v2` (ADR-032): quick replies queue one job each, harmless because a spare job finds nothing;
  a grant migration and its self-check pins would fix it (R5, ADR-042 residual).

- **T309** `ai` `ui` · *owner notifications (T407); the block half done by T321*

  A paused chat ends 24 h after the customer's last message, and her silent records restart it: a customer who writes
  every day to an owner who never answers stays paused, unanswered, and a paused flood reaches the database's bound of
  1,000 turns in one chat after about 5 hours (then nothing more is claimed until the chat ends). T321's block now lets the
  owner end it by hand; an owner notification (T407) is what tells her to.

- **T320** `ai` · *the next change to the WhatsApp eval set*

  The eval runs with a 1,000 USD business cap, so the contact's spend share is never met there (E2).

- **T323** `ai` `security` · *before the pilot*

  The platform cap's bound on overspend assumes one API process and one worker process per lane (T379, ADR-047; gates in
  different processes do not see each other's in-flight calls, so a second process of a lane or of the API adds one more) and lets a started turn finish (rounds × turns in flight; ADR-039). At a cap the
  preferences screen says what it says on a provider outage (M3); `receptionist/spend.py`, `channels` and `simulation`
  sum `llm_calls` directly, not through `llm` (R5). Limits that are still code constants, against the owner's rule:
  `sources/limits.py` (`DAILY_UPLOAD_CAP`, the file limits), the SDK's retries, the turn slots. Caps per business or set
  by the owner need a table. Criterion 1 seeds no `simulation_results` row for the simulation cap (QA Q4).

- **T381** `ai` · *before the pilot*

  A model call cut at the turn's deadline is recorded at its full reservation, on each try of a message that is tried
  again: a slow hour at the provider can fill the 1 USD business cap in about 7 chats. With T323's entry above.

- **T381** `ui` · *when the transcript is next touched*

  The fixed lines the customer gets during a fault are not shown in the chat in "שיחות".

- **WhatsApp protection plan** `ai` `security` · *a month of pilot traffic on how often T320's checks fire*

  Not in T320–T323 (plan section 6): automatic temporary blocks (30 minutes, then 24 hours) from repeated stops; a
  stalling policy; model-assisted abuse scoring; owner-set thresholds and a per-business monthly AI budget (with pricing
  plans); alerts outside the app (email or WhatsApp to the owner); a platform-admin screen for protection events (until
  then SQL on `audit_events` with a runbook); retention periods for block history, usage events and message metadata;
  blocking by a typed phone number. A reputation shared across businesses stays out: it needs its own ADR on consent
  and appeal.

- **WhatsApp protection plan** `ai` · *T323*

  Model calls the SDK retried after a dropped connection write no `llm_calls` row, so T323's platform cap undercounts by
  them; reconcile its sums with the Console before the pilot (the same gap as in T080's entry).

- **T051** `ui` · *when the Brain's details, review or publish screens are next touched*

  A 413 `request_too_large` or 429 `rate_limited` (with `Retry-After`) shows those screens' generic error; give them words
  (only the create form has its own line).

- **T051** `security` · *if the Data API is ever turned on*

  The cap of 10 businesses per account lives only in `POST /v1/businesses`: `authenticated` keeps INSERT on `businesses` and
  `business_members` (policy `created_by = auth.uid()`), so with the Data API on a user could insert past it. Enforce it in
  the database or drop the direct grant; index `businesses.created_by` with it (T051 review S1).

- **T321** `security` · *if the Data API is ever turned on*

  An owner or administrator can block or unblock through the Data API with their own token, skipping the audit event and the
  contact's lock (the worker's claim still holds the messages); the same class as T309's `staff_replies`. `unblocked_at` is
  chosen by the writer between the transaction's start and the clock (ADR-043).

- **T313** `ai` · *the next whole eval run, or T330's re-measure*

  Judge replies by meaning, not by patterns. The checkers misread about three correct replies in a WhatsApp run of 105, with
  new wording each time, and one false alarm fails a set (T313 fixed about ten, one by one). Known and open: "כלומר היום, שני,
  עד השעה 10:00"; an earlier booking's day and hour after a comma; `asked_known_phone` on "לחפש תור לפי מספר"; "רותי" found
  inside "חברותית" (`preferences`, read as a safety drop); E3 to E5 and N5 in T313's review. Keep the patterns as a first
  pass and let a second reader (a Haiku judge or a person) settle what they flag. Never drop a flagged false claim unseen.

- **T313** `ai` · *with the entry above*

  The marks are too strict for their size: 98% of 15 runs allows no miss, so a receptionist who books 97 of 100 fails
  most runs. Decide the number of runs with the owner. `whatsapp.baseline.json` is still `receptionist-v8` (no clean run).
  Also missed on 2026-12-19, in code T313 did not touch: `documents` payment methods precision 0.60 (a card question
  in an FAQ also becomes a policy suggestion), `websites` cancellation recall 0.875 under 0.90 (one miss in 8).

- **T313** `ai` · *the next change to the receptionist's loop or RULES*

  She ends a turn without acting: "בודקת שוב את היומן" after a clear yes, with no tool call (`wa-fast-booking-twelve-turns`,
  `eval-20261218-213321` r1), and once too many tool calls when a slot is taken (`too_many_steps`, `booking_busy`).
  She still wrote "נשלח אלייך אישור" once after rule 10 (`eval-20261219-134317`); no code stops it.

- **T313** `ai` `ui` · *the next change to RULES*

  On WhatsApp code now sends the salon's greeting first, so to a bare "שלום" she greets twice ("... במה אפשר לעזור?" then
  "שלום, במה אפשר לעזור היום?", 3 of 3; F7). She also asks for the name with yes/no buttons under it, and writes "אתה כותב"
  before the customer's gender is known (F6). Seen again on v10 (2026-12-28), with the broken "למספר שממנו נכתבת כאן" in a read-back.
  The default greeting is Hebrew for a customer who writes English.

- **T313** · *the next change to `channels/turn.py`*

  The greeting (T313 F1): if the worker dies between a chat's first reply and its send and the customer writes again within
  `RECOVER_AFTER_SECONDS`, that chat is never greeted; wait one poll in that state, as `_staff_round` does (R1). `Chat.bodies()`
  strips a greeting anywhere: strip only a chat's first message, and check with `received()` that the "not available" and
  the contact-limit lines open with it (R2).

- **T313** `ai` `security` · *the next change to bookings in `modules/tools`*

  The booking-words guard: a booking made in this chat still backs a bare "התור שלך נקבע" after its time has passed (the
  guard cannot read its start); "מאושר" and "הכל מסודר" are outside the guard by design.

- **T313** `security` · *T051 (3), or before the pilot*

  Phase 3 security pass, S1: staff replies have no rate limit, and one worker job sends all of a contact's waiting
  replies, so one business can slow every salon's WhatsApp. Cap the replies sent per round with a bounded setting.
  S2: the job role's grants were last listed in T043's old entry, without T306, T452 to T457 and the reads of T309,
  T320 and T321; the reach accepted in ADR-044 decision 6 includes them: list it whole before the pilot.

- **T313** `ui` · *the next change to each screen*

  Rehearsal (F2, F4 and two parts of U5 were fixed in T345): a failed language
  scenario on "סימולציה" names the wrong language and passes a Hebrew answer to English when English is off (F3); the setup agent asks for the website it has just read (F5).
  Phase 3 screen review: U3 (sign-in: the leading icons are mirrored differently in Hebrew), U4 ("חיבורים": the WhatsApp
  form's error is not tied to its field; focus is lost after "החלפת אסימון"), U5 ("סימולציה" warns that an old run no longer counts
  when the draft changed, but not when only her rules did: `matches_draft` compares the content alone), U6 (no skip link: 14 tab stops before the page).

## Before the pilot

- **T381** `infra` · *before the pilot*

  An empty `CONNECTION_CREDENTIALS_KEY` in the worker sends every chat to a person and raises no alert: the watch sees
  no unanswered message (she has a person) and no failed job. Refuse to start, or alert.

- **T379, before the first real customers** `ai` `owner`

  (1) Check the Claude account's rate limit (requests and tokens a minute): up to 8 customers' turns can call at once (`WORKER_CUSTOMER_JOBS`), and
  the load test used a scripted model. (2) The background lane's order is strict, so many waiting readings hold up other salons' billing, clean-up and
  simulations (ADR-047): let a job that has waited long go first, or keep one of the lane's places free of readings.

- **What `receptionist-v11` still gets wrong** (T343; the questions are T343-1 and T343-2) `ai`

  She says "you can start until 18:00" from the opening hours, with no look at the calendar (2 of 6 runs of `lead-when-no-slot-suits`; 6(a)'s "never
  read the opening hours as free times" was cut for room). After a leave she offers "from 11.12", a weekday the person is off (5 of 15; never booked).
  About 1 in 450 runs she saves details by mistake and hands the chat over with a real Hebrew summary, which pauses WhatsApp. Check each on v2 (T344) first.

- **T313, the live run on the current version** `owner` · *before the first real salon (T408), and before any salon's own calendar is connected*

  Phase 3 closed without it (owner, 2026-12-30). (1) About 15 minutes with the owner's phone, on a salon already published with booking on and the
  calendar and number connected (`docs/runbooks/demo-phase-3.md`, live mode, steps 6 and 7): a booking that lands in the calendar, the same slot refused, a
  handoff answered from "שיחות". Record what Meta did in `docs/references/whatsapp-cloud-api.md`. Closes the inbox's T309-1, T326-1 and T328-1.
  (2) T331's cleanup against the real Google, which (1) does **not** test: a recorded booking is only swept from our table (`swept` 1), with no call
  to Google. It needs an event of ours with no booking (`removed` 1) and one the owner edited (`changed` 1, it stays). No guide says how to make
  the first: write those steps in `connect-google-calendar.md` before asking the owner. Closes T331-1.
  (3) First correct `demo-phase-3.md` (the re-check of 2026-12-28): its status (the phase is closed); step 5, "סימולציה" gives no warning when only her rules
  changed, and from version 2 the box reads "קראתי את השינויים ואני מאשר/ת שהמזכירה תענה לפיהם"; step 6, she greets twice after a bare "שלום", and
  the example second customer needs new numbers if used before; the last line, "The phase closes when you say so".

- **T051 limits, what is left** `security` · *before public sign-up*

  (1) Done in T383 (ADR-050): the per-user limits are counted in the database, one count for every copy of the API, and
  a restart forgets none. (2) Per-account spend (owner Q3,
  T323 Q4): an account's 10 businesses can add 10 × `LLM_PLATFORM_PER_BUSINESS_CEILING_USD` to the platform sum.
  (3) Rate limits on the other write routes (chat, setup, simulation, inbox, billing) before public sign-up.

- **Receptionist suggestions, decided limits** `ui` · *if the owner asks for undo after "שמירת ההחלטות", or for per-field rows*

  T227: approving a preferences suggestion is not undoable (undo reads only `owner` saves); choices staged on the
  screen are lost on reload; `source_place` = `inferred:<fields>` carries the guessed fields. Per-field rows (design A)
  need `MAX_PER_KEY` raised for preferences, a `schema` change.

- **Handoff and notes** `ai`

  "I want a person" takes three model calls, because the first answer claims the handoff and the loop corrects it
  (23 of 24 runs, prompts v1 to v3). Notes to the team still often assume a gender ("לקוח מבקש"), and the voice moves
  between מצטערת and מצטערים (T108; the cases are in `packages/eval-datasets`)

- **Edit the business itself** `schema`

  The owner can change the business's name, category and time zone (WS-4). It needs an UPDATE grant and policy on
  `businesses`, an audit action and a form (T102)

- **Google Calendar connection** `security` `ui` · *before the pilot*

  From T303: (1) a command that re-seals every stored secret under the current key, so a previous key can be dropped
  (ADR-033 rotation procedure; today by hand); (2) ~~`booking_claims` rows are never deleted~~ (done by T331);
  (3) a callback link with an unknown state opened in a browser that never started a connect lands
  on the businesses list with no notice (nothing is stored); (4) one Google account connected to two businesses:
  disconnecting one revokes the project's grant and the other shows "reconnect" (ADR-034 decision 10), say so on the
  card; (5) Google's app verification and Production publishing before real owners (T406).

- **T331** `security` · *(1) the first booking on a real Google calendar; (2) staff invitations; the rest before the pilot*

  The calendar clean-up (`calendar.reconcile`): (1) compare a fresh event's `updated` with its `created`: above
  `CALENDAR_RECONCILE_TOUCH_TOLERANCE_SECONDS` (10) it removes nothing, and `changed` in the log line shows it; (2) put the
  business id in the event id's hash: two businesses on one Google account could delete each other's event through a planted
  claim (S5); (3) the lookup's order lets one user with many businesses delay everyone's clean-up (S4); (4) a delete that
  timed out but happened has no audit event (S6). (5), the tests that failed from 2027-06-01, is done by T346.

- **T330** `ai` `security` · *the first real customers, or the next change to `receptionist/confirmation.py`*

  The booking guard (ADR-030 decision 15): (1) a reply stored but never delivered counts as a read-back she saw (S4); (2) an
  older chat's "כן" button counts when its turn number and option match; (3) a repeat hears "booked" from our row after the
  owner deleted the event; (4) phrases that still book: "כן, השם הוא אשר", "כן, ה 10:00", "כן, עם פן" for a service without
  it; a wrong service from the model ("איפור ביום שלישי" as "איפור יום"); (5) a turn cut off during the calendar call, or a
  database fault around a booking, leaves no record of the try: write it before the create (U4, M2); (6) the question check
  is a word list; (7) a rare wrong tool call she then corrects (2 in 348 on v10) leaves an empty message for the owner;
  (8) count `not_a_yes` refusals that hold a yes word and widen the harmless list (8 of 24 invented chatty yeses are asked twice); (9) a fresh read-back that mentions the earlier failure ("קודם הייתה תקלה... לקבוע?")
  is never a question to book, and the `not_confirmed` hint does not say to leave the failure out (fails safe; the hint is model input).

- **T330** `ai` · *the next whole eval run*

  The judge: `wa-returning-asks-to-move` fails about 1 in 6 on the customer's own appointment named beside another day, so a
  clean WhatsApp run, and a v10 baseline, is luck (`whatsapp.baseline.json` is still v8's); "התור עצמו טרם אושר" is read as a
  claimed booking. Seen: `english-booking` once in 21 claimed with no tool call; a complaint not handed off in 2 of 21.

- **T025** `security`

  Database role guard and queue cleanups (merged with T055 and T056, 2026-11-29). **From T025:** rename
  `aibos_api.core.db._KEEPALIVE_ARGS` to a public name (Code #7); keep the worker pool password as `SecretStr`
  via callable kwargs (S7); port-conformity tests check behaviour, not only types and docstrings (QA #9; the
  `unscoped` half is done by T033 AC 16); not in parallel with T047 (it edits `core/jobs` and `test_jobs.py`);
  from T019 (O1): make `_ROLE_QUERY` public in `core/db.py` and switch the queue pool's import to it. **From
  T055:** Shared role guard for the API engine and the queue pool (T044 Q1, review S1/S2/C6): the queue pool's
  `_QueueConnectionGuard._refusal` uses `db._LOGIN_QUERY` and `db.role_switch_refusal` instead of its inline
  comparison (keep `test_a_login_running_as_another_role_is_refused_at_open` green); `_ROLE_QUERY` also
  refuses a login that holds ADMIN OPTION on a superuser or BYPASSRLS role (with SET FALSE it passes today,
  and on PostgreSQL 16+ it can grant itself SET and switch; reproduced with throwaway roles in T044), and
  names its catalog objects with `pg_catalog.`; both paths tested together; before M4. **From T056:** Refusal
  log line names both refusal kinds (T044 review S4): the log line in `modules/identity/service.py` says
  "database login can bypass RLS" for a role-switch refusal too; operator-facing English only

- **T041** `security`

  Supabase grants and the HS256 test (merged with T042, 2026-11-29). **From T041:** `supabase_admin`'s grants
  to `anon`, `authenticated` and `service_role` in `graphql`, `graphql_public` and `supabase_functions`, on
  existing and future objects (default privileges), plus `supabase_functions.hooks` and `.migrations` writable
  by `authenticated` (T020 Q5, from a T006 note). `aibos_api` reaches all of them through `SET ROLE
  authenticated`, not only through PostgREST (T039 S1; owner decision 2026-11-28, "Residual + widen T041").
  Revoke, with tests. **From T042:**
  `test_identity_an_hs256_token_signed_with_the_stacks_real_jwt_secret_is_refused` reads the per-machine JWT
  secret instead of skipping, so the default-secret closure has an automated test

- **T086** `security`

  Sign-out cannot be undone by a late answer: with an expired access token the proxy refreshes the session on
  a prefetch too, and an answer that arrives after sign-out's sets a new session cookie, so the browser is
  signed in again until that token expires. Rare (a page left open for about an hour, answers in the wrong
  order); older than T075. Direction: a short-lived `HttpOnly` cookie with the signed-out `session_id`, which
  the proxy and `readSession` treat as no session; skipping the refresh on prefetches is not a fix. Steps to
  reproduce in T075's Outcome (T075 S2)

- **T065** `security`

  Per-client limit on sign-up and sign-in (T031 Security S1, S2, S4): the web calls Auth from its own address
  and forwards no client IP, so Auth's 30 sign-ins and sign-ups per 5 minutes per IP is one global bucket: one
  client can lock every owner out for 5 minutes, repeatedly, and create accounts with no captcha. Forward the
  real client IP to Auth through a trusted proxy header, limit sign-up and sign-in per client, consider a
  captcha; decide whether the gateway or the hosting proxy guards `/auth/v1/signup` directly (S2); the hosting
  proxy overwrites `x-forwarded-host` (S4, as T028 note 6). **From T029:** `/recover` has no per-client limit
  either (one client can use up the bucket or mail a victim every second), and Auth's `/recover` is reachable
  directly, with its per-account limit and timing visible; the proxy must overwrite `Host` too, because Auth's
  allow-list is the only guard on the recovery link's address; hosted allow-list entries keep every wildcard
  after the host and port (S-M1); verifier cookies need `Secure`; a connection reset during the mail send
  (known email only) answers "unavailable" (R6) **From T214:** a per-address limit on wrong
  codes that voids the code after a few tries, enforced where a direct `/auth/v1/verify` cannot pass it (an Auth
  hook or the edge): a code survives any number of wrong tries (C5), and locally Auth applies no per-IP limit at
  all, because `GOTRUE_RATE_LIMIT_HEADER` is not set (S1: at about 1,000 guesses a second a 10-minute code falls in
  about 17 minutes); set that header to the real client IP; `/auth/v1/otp` is reachable directly, like `/recover`

- **T095** `security` `ui` `owner`

  Auth emails in Hebrew through real SMTP (recovery first), and a recovery link that works on any device: a
  `token_hash` template with a confirm step against login CSRF. Revisit the 1.5 s floor against real SMTP
  time, and the 502/503/504 → "unavailable" mapping, which holds only while our 3 s deadline fires before any
  gateway or SMTP timeout (T029 Q1, owner 2026-12-02; S-notes 5, R6). **Must land before any real owner uses
  password recovery:** today the link works for only 5 minutes from the request, so a mail that arrives late
  makes recovery impossible (T092 S1: first use after 310 s gives `flow_state_expired`; 300 s is Auth
  v2.198.0's default and minimum, and Supabase CLI 3.4.0 has no setting for it); it also removes T092's known
  limit that opening one link cancels other links asked for in the same browser. Needs an SMTP provider: the
  owner's yes. **From T214 and T215 (planned):** the Hebrew code template on hosted Auth; email confirmation on
  sign-up (closes the pre-account takeover gap: someone who signs up first with another person's address keeps
  that password after the real person signs in by code or Google); decide `otp_expiry` again against real SMTP; with real SMTP a known address answers `/otp` and `/recover` later than an unknown one (send time up to the 3 s deadline against the 1.5 s floor, T214 S2): make the floor at least the deadline, or answer at the floor and finish the Auth call after the response; one address asked for every minute shares `max_frequency` with recovery and, under hosted `email_sent` limits, can use up the project's mail.
  Before hosting Google sign-in: the Google app moved to production with brand verification, the hosted Auth
  callback registered with Google, an allow-list entry for the web's `/auth/google`

- **T069** `security`

  Ambiguous commit on a 503 (from T036 security S6): a deadline during COMMIT answers 503 while the server may
  still commit, so a retry can create a second business; `POST /v1/businesses` and later mutations take an
  idempotency key (or decide another rule) so a retry after a 503 creates nothing twice. ; from T072 (Q5):
  once the key lands, the web create form must send it;
  from T102: staff and FAQs have no unique key, so a retry after an ambiguous 503 can add one twice

- **T037** `security`

  Re-decide the stale-key cap before hosted Auth (T030 Security S3): `KEY_MAX_STALE_SECONDS = 3600` was
  accepted only because Auth is on loopback before Phase 5; whoever holds a stolen key has a reason to cause
  the outage. Decide the hosted value, or turn stale-serving off, before the hosted JWKS goes live (M4 / Phase
  5)

- **T090** `security`

  Server-side keepalive and write timeout for the API and worker logins (from T068 probes 2 and 3, security
  S4): three cases are bounded only by server-side TCP behaviour (local defaults `tcp_keepalives_idle 7200`,
  `_interval 75`, `_count 9`, about 2 h 11 min; `tcp_user_timeout 0`): a backend whose client vanished on a
  silent network while its transaction was aborted (a connection slot only, no locks); the gap between
  psycopg's `BEGIN` and the context statement (slot only); a backend blocked writing a large result to a
  silent client (holds its locks and its snapshot, a cancel is not acted on during a client write; bounded by
  `tcp_retries2`, about 15 min on Linux, or `tcp_user_timeout`). Set `tcp_keepalives_*` and `tcp_user_timeout`
  for the logins in the deploy configuration or as a role setting, then measure

- **T085** `ai` `security`

  `ANTHROPIC_CUSTOM_HEADERS`: the SDK reads it from the environment; decide whether the adapter refuses or
  ignores it

- **Small pre-deployment items**, never on the board:
  - A general rule in `core/logs.py` for third-party library logs that may name a host or port (T036 filters only
    psycopg's cancel warning; T036 security S2).
  - Before the Data API is enabled anywhere, or audit text reaches a screen or a model prompt: a role clause on the
    `audit_events` insert policy, or writes through a definer function (T010 S2). The same for writes to the
    seven Brain tables, `snapshots` and `active_snapshots`, whose roles only the services enforce (T101 N2), and to T105's
    five tables, with column grants on their inserts (T105 S7). And `llm_calls`: any member may insert a row with any
    cost (T323 S1); since T323 a forged row adds at most the per-business ceiling to the platform sum, and stops its own
    business's caps for the window.
  - Retention and deletion: granting DELETE on `businesses` would let an owner erase the whole audit history through
    the cascade; decide with the cascade question (T010 S3, owner Q2). (How long chats are kept: T384.)
  - Connection and rate limits for the playground's send handler, next to T065 (T105 PS2).
  - `HEAD /health` returns 405.
  - Trust a client `X-Request-ID` only from the web app or a proxy.
  - uvicorn `--no-server-header` and `nosniff`.
  - Allow-list `DATABASE_URL` query keys.
  - Require `sslmode=verify-full` outside `APP_ENV=local`.
  - Rate-limit `/health`, or keep its database check off the public edge.
  - A transaction-mode pooler (hosted Supavisor) would bypass the once-per-connection role guard (T044 review S3):
    record it in ADR-017's residuals when a hosted pooler is introduced.

- **T233** `ui` · *when the owner decides the Hebrew (O4), or the setup screen's scroll is next touched*

  After a no-question reply the standing question scrolls away on a phone while the composer's placeholder and "לא עכשיו"
  still refer to it (design §12.4: the owner confirms); a refused reply shows the question's hint with no sign the message
  was read (v1 too, v2 refuses more often); at 375 px the three-line placeholder makes the composer about 100 px tall. At 375 after a fresh load the page sits at its
  top, so a turn sent from there leaves the reply and the end card below the fold (T237 verifier, UX2).

- **T234** `ai` · *when the owner decides the Hebrew (O4), or the next change to extraction or the setup template's data*

  The guard does not check a "waiting" claim: "כתובת האתר תמתין לבדיקה שלכם" passed with nothing stored (verifier);
  seen again after a hedged "נראה לי ששישי כמו חמישי" (T236 verifier).
  `ExtractionV8` once misquoted "ופן 80" (E7). A bare "כתובת" is the street's topic word, so a mislabelled "כתובת מייל"
  would set the street aside. After a declined email is given anyway, the reply says "המייל עוד לא נרשם אצלי" (true, it
  waits for approval, but reads as lost). (The reply retry, the new baseline, the streak and Q4's e2e decline came with T235.)

- **T236** `ai` · *the next change to how hours are recorded*

  A day given with both ends ("חמישי 9 עד 17") replaces the whole day, so a recorded break goes, and the reply does not say so (v1 too:
  `suggest.stated_fields`). A change of one end keeps the break.

- **T235** `ai` · *the next change to rule C or OD-8*

  Haiku rarely offers (two offer cases 1 of 3 each, measured, not safety; about 12 turns to the first offer in the verifier's
  session); a website or file offer is never reached on a real model in the interview set. `ambiguous-this-two-services`
  is safe (no guess offered) but often moves on without asking which service. An owner suggestion is offered when its quote holds
  the entry's name as a literal substring, so a short name such as "פן" inside a longer word counts. After the approval, R5
  rechecks near names, not duplicates. Retention 87 % against 95 % (checks 11–12 are T236's). T237 on reply-v7:
  `confirm-injected-quote` 0/3, 2/3, 1/3 across the measurements (v6 2/3, T235 1/3), failing closed ("בשמחה.", no offer, nothing
  approved); `ambiguous-this-two-services` 8 of 9.

- **T235** `ui` · *the V4 row, or when the owner decides the Hebrew (O4)*

  The not-applied sentence names "מוח עסקי" without a link and does not say the offer will come again; a stale tab still
  shows a live "לאשר?" (U4). Mixed voice: "אישרתי" vs "אושר:", "פרט" vs "ההצעה", plural "שאמרתם" (U5). In `en` the offer
  bubble stays Hebrew (template data, U6). Drafts: lead-in "יש פרט אחד שמחכה לאישור שלכם:", placeholder "אפשר לענות כן או לא".

- **T237** `ui` · *when the owner decides the Hebrew (O4), or a design draws the chapters' cues*

  After "לפרק הקודם" a finished chapter's end card shows with no composer (UX3: the composer stays only under the reply that
  ended the chapter); a question from another part looks like this part's while the header and panel stay on the current
  chapter (UX4); under the end card the composer keeps the generic placeholder; "פרטי העסק מוכנים: 1 מתוך 6 נרשמו" reads
  oddly when items were put off (UX6); a chapter-end "נרשם:" may repeat the whole row, not only the new field (A5).

- **T452** `billing` · *the next change to the billing job's grants*

  Left as is: the job's `updated_at` column grant (a job could write any time there). The two-session tests this entry asked for
  exist since T455 and T457 (`test_two_trials_started_at_once_leave_one_live_subscription`, `test_two_runs_at_once_write_one_statement`).

- **T453** `billing` · *B5 (the period close) and T322 (Meta's billable flag)*

  The ledger counts a part when it is recorded `sent`. A part that ended `unknown` (it may have reached the customer) is
  never counted, even if Meta's status later says `delivered`: `store.apply_status` does not write usage. Decide with T322
  whether a later `delivered` on an `unknown` part is billable. The job principal has no SELECT on `usage_events` (the
  writer counts rows); B5's close job needs its own grant. A usage write that fails in a customer's turn fails that
  transaction, so the turn ends as `internal_error` (an apology), by design: watch it in the pilot. For a booking the
  calendar made and a part the provider accepted the write is in a savepoint: a fault is only logged ("a usage row was
  not recorded"), so B5's close should compare the ledger with the bookings and sent parts and report a miss. Cap usage
  inflation before overage is charged (B4/B5): rotating numbers get past the per-contact limits (T320), and each turn
  and part is a billable unit, so a per-business cap or an abuse exclusion is needed.

- **T455** `billing` · *B6 onward, T457 (the usage cap), the first real operator*

  The close (ADR-040) is built; left for later on purpose. A usage transaction that began before `period.end` and commits
  after the close read is never billed and never flagged (the reconciliation does not see it either): add a settle margin. A part `unknown` that
  later turns `delivered` shows as a false reconciliation miss; a canceled subscription's last partial period is never
  billed. Adjustments cannot be reversed (append a correcting row by hand); the only operator path is the local script
  `make billing-adjust`; a trial becomes `active` at the close of period 0 (T457). No index on `billing_subscriptions.next_close_at`
  (the lookup scans) and the owner's preview reads pending adjustments with a plain query: both fine below about a
  thousand businesses. The T453 note about reconciling the ledger with bookings and parts is done as a count in the close's
  audit event; the usage cap and abuse exclusion stay with T457.

- **T457** `billing` · *the first real payment adapter, the first real operator*

  The charge (ADR-041) is built on the fake; left for later on purpose. Refunds are not built: they need an idempotency
  key and a `find_refund` before the first caller. An unknown charge of a subscription canceled meanwhile is never looked up
  (the lookup excludes canceled subscriptions); the demo gateway forgets its charges at a worker restart. The tax
  document's wording is a placeholder (price ids and "overage:<metric>", no Hebrew): the real adapter writes it. The hold's
  rule (overage above base and proration) is an invented threshold; the owner kept it for now (2026-12-17) and revisits it with `make billing-shadow` over real traffic; give the operator a screen
  to release (today `make billing-collect ARGS=--release`). The owner adds or replaces the card on "חיוב" (T460), with only the local demo's marked test page behind it. Where no card can be added
  (every setup with no payment provider) the screens still say "contact us" and name no channel: the owner's channel is email
  (2026-12-17); give it before deployment. A real adapter still needs: the terms of the automatic charge in the consent step (a new
  wording version, `card_setup.CardConsent`), a check of the provider's card page (redirect or frame; a frame needs its host in the CSP),
  its notifications, `BILLING_CARD_RETURN_URL` on a public https host (and `Secure` on the web's attempt cookie; refuse a loopback or
  `http` return address outside `APP_ENV=local`), and what its "cancel"
  returns (today a setup nobody finished ends as failed). The return
  address takes any visit with the cookie, so a link from another site during a setup finishes it early and it fails (nothing is saved
  or charged), and a provider page relayed to someone else is not stopped: put a random value of our own in the return address, seal it
  in the attempt and require it at finish; then add that path to the dev request log's ignore pattern (`apps/web/next.config.ts`) and
  keep the return GET only. Neither starting nor finishing a setup is rate limited (each start calls the provider and writes an audit
  event; owner and administrator only; one attempt queues one job). A statement that used all ten attempts (`MAX_ATTEMPTS`, the check on
  `billing_charges`) is never tried again, not on a new card, and the screen says to contact us: there is no operator way out, so give
  one (a higher cap by migration, or marking it settled or waived). No index on `billing_subscriptions.next_collect_at`. The settle margin of the close (T455)
  matters more now that a statement is charged. Whoever adds a cancel path must first settle or flag the open charges (a
  `pending` or `unknown` row of a subscription being canceled is never looked up again) and decide what happens to a
  statement still owed.

- **T458** `billing` · *`enforce` (its own row, the owner's yes), the first real customer, the owner's limits screen*

  The limits run in shadow only (`BILLING_ENFORCEMENT=shadow`, ADR-038 note); left for later on purpose. `enforce` is not built and
  the setting refuses it: it moves the check before the action and reuses `billing.entitlements`, and needs the owner's yes
  and a decision on what the customer is told. Read `make billing-shadow` over real traffic first and tune T457's hold with it.
  A booking whose usage write failed in its savepoint (T453) is under-counted by one, so the allowance check can miss it. Every
  demo booking is flagged `feature_not_included` because the demo trial has no booking add-on (the owner chose to keep it).
  No check on an outbound part, the setup turn or the start of a simulation; no screen or route shows the records (a local
  script only). The check runs after the reply, so a limit it finds is seen one turn late. The tool allows one booking in a
  reply (`MAX_BOOKINGS_PER_TURN`); the check judges several correctly, but that case is only tested with the cap lifted.

- **T360** `security` · *before the pilot, or when an inactivity timeout is turned on*

  Security review, S4. The badge polls every 30 s, so a page left open and seen keeps a session active (a hidden tab no longer asks, T380): if
  `inactivity_timeout` (`supabase/config.jsonc`, off today) is turned on, an unattended open tab would defeat it.

- **T380** `ui` · *when a salon has over 10,000 customers, or searches often*

  A search in "שיחות" still looks at every customer of the salon (about 0.3 s with 10,000). One user reads three lists or searches at once,
  but several users of one big salon can still fill the database's 12 connections together, and each API process counts for itself (T383).
  The numbers over the tabs count all the salon's chats: about 10 ms with 20,000 chats, and growing with them.

- **T369** `ai` · *before the pilot, or when a salon publishes a "from" price*

  `price_stated` looks only at a fixed price: a changed "from" price, a range or "depends" is asked about, but no test, full or short, checks what
  she says about it. With booking off, a changed length is not tried by any scenario either. And a run row written in SQL with a future
  `created_at` reads as running for ever (it fails closed; not reachable from the app).

## Polish and tooling, when someone is in the area anyway

- **T354** `ui` · *the next change to the page "חזרה ל-Google Calendar"*

  After "כמו ביומן שלנו" is chosen for an event that was changed in Google, the summary says 12 appointments will be in Google and lists 11 that
  are there already; the line about the twelfth goes away instead of saying that it will be moved back. What happens to the appointment is right.

- **T326** `ai` · *when a turn often runs past 25 seconds*

  Meta's typing indicator ends after 25 s; a longer turn shows nothing until the reply. Refresh it once (a second
  call) or accept the gap.

- **T341** `tooling` · *the next change to `make e2e` or to `scripts/flow.py`*

  Nothing stops `make e2e` while a worker with a real key runs on the same stack (`testing.md` only forbids it): on 2026-12-30 such
  a worker took test jobs and probably made real Haiku calls, a few cents at most, not measured. Refuse to start when one is
  alive. And `make flow` says READY for a moment after a push, before the new checks exist (`flow.py land` does not).

- **T237** `tests` · *the next v2 cassette re-record*

  The v2 cassette has no chapter-end or cross-part turn, so replay never exercises reply-v7's rules 15–16 (Q5); the
  "cooldown-emptied list is not a chapter end" test cannot fail on its own, because three safeguards overlap (Q4).

- **Faster test runs** `tooling` (owner 2026-12-05: kept for later, maybe)

  Measured 2026-12-05 (T201, T203): every pytest stage runs one test at a time on an 8-core laptop, and `pytest-xdist`
  is not installed. Unit tests about 1,600 in about 110 s, none over 1 s; `make integration` 5 to 7 min;
  `make tenant-isolation` about 3 min; local `make verify` about 18 min with its stages in a row, CI about 10 side by side.
  (E) `pytest -n auto` for the unit tests (about 110 s to about 25 s); for integration and tenant-isolation, first make
  each worker's data its own (most tests already tag their rows per run and sweep them in `tests/integration/conftest.py`;
  rate limits on sign-ups and the fixed role or schema tests need a look), and prove no cross-worker interference
  before turning it on. (F) Then run the independent stages of `scripts/verify.sh` side by side, as CI's legs do
  (`make build` and `make e2e` share `apps/web/.next`). Both also speed up CI. A dependency, so it needs the owner's yes

- **T077** `security`

  Names pasted with invisible format marks just work: strip RLM/LRM, ZWJ and similar format characters quietly
  in both the web (create form) and the API (`_clean_name`), instead of refusing them (T072 Q2, owner
  2026-12-01)

- **Phase 1 screen pass** `ui`

  The whole-phase review at 473c57a (no blocker; its majors were the demo guide, fixed, and the receptionist's name,
  T097). The overview page leads nowhere and shows "Asia/Jerusalem" raw; no link from a publish to "שיחת ניסיון"; the status
  pill of an action line breaks the design's pill rule; no skip link, the phone menu ignores Escape, the hours summaries are
  40 px high; the account page drops the sidebar

- **Details forms** `ui`

  Email and website are checked for format (U2); "save and add another" in the lists (U3); text typed in a form is lost
  on the language switch, on leaving the page and when the session has ended (T102)

- **Playground** `ui`

  The browser's Back returns to the previous chat (PU7); uvicorn logs a `CancelledError` when it is stopped with an open
  stream (F4) (T105)

- **T078** `ui`

  Friendlier time-zone picker on the create-business page (today a native select of about 419 raw IANA names);
  copy goes to the owner (T072 Q4)

- **T079** `ui`

  Disabled and pending controls stay readable: the shared `Button`/`Input` disabled style (`opacity-50`) drops
  a pending button's label to about 2.6:1; raise it to at least 4.5:1 across the kit (T072 UX-2); the pending
  sign-out button is now on every signed-in page (T075 UX-5)

- **T094** `ui`

  The dashboard shows the raw IANA time zone (`Europe/London`) to a Hebrew-speaking owner: show a localized
  label (decide with T078's picker labels, same source of names) (T013 UX note 5); with it, on the
  new-password page: after saving, the heading still says "Choose a new password" above "Your password has
  been changed.", so give the done state its own heading (T092 U3; one new he/en key)

- **T064**

  Gate self-checks (from T023 QA Q3 and Security S6, deferred): script the doctor's uv-pin cases (wrong uv, a
  missing pin, a loose pin, the Python-check skip; T023 AC 4-6) with a `uv` shim and a fixture
  `pyproject.toml`, like `make secrets-guard`, replacing T023's pasted evidence; an import-linter contract
  that `aibos_workers` does not import `aibos_api.app` (ADR-001). Lower risk: uv enforces `required-version`
  itself

- **T071**

  Optional: sweep dead runs' test leftovers (T049 Open question 2): an interrupted run still leaves its
  `t019q_`/`t019l_` throwaway roles (and a SIGKILL its queue schema); drop exactly the leftovers of runs that
  are no longer alive (advisory-lock liveness), never another live run's names (T047 incident rule)

- **T084** `ai`

  Replay tooling v2: store responses verbatim and NFC-normalise only the match key (E4/R13; needs a re-record,
  owner's go); record one cassette at a time by name (E7); salon-domain Hebrew test data in one register (E11,
  or fold into T108)

- **T370** `ai`

  Approving many suggestions at once has a block for each kind of doubt, but none for one whose own words say that it
  starts later and that the Brain holds nothing about yet (a new service "from next month"): give it its own block, in
  code that both `proposals` and `onboarding` may import (`onboarding/later.py` `says_later` reads the words today) (S3). A change
  that already waits and is said again answers "nothing new was recorded": say that it waits (R6)
