# WhatsApp abuse and cost protection: plan

**Status: approved, revision 2, 2026-12-14.** The owner approved revision 2's architecture and O1: T320 and T323 are on the
board in Phase 3, T321 and T322 written early for Phase 4, and gate G1 is recorded (T232 depends on T323; BEFORE_PILOT's
T080 entry is taken by T323, blocking). O2, O3 and O5 were approved as recommended the same day ("approve all"); O4 was
approved as recommended on 2026-12-17 (keep a blocked contact's messages, unanswered); O6 was settled in T323's brief.

Revision 2 answers the owner's review of revision 1 (architecture approved: Postgres, not Redis; block by contact; checks
in the worker's claim): (1) a per-contact cap on outbound **parts**, so the limits bound what Meta bills and not only the
reply count (section 3, check 4); (2) the short-window throttle's intended behaviour, a higher default and tests for a
fast legitimate customer and a real flood (section 3, "The throttle"); (3) the shared process budget becomes a
mandatory gate before production, row T323 (sections 4 and 6); (4) blocks keep their full history across repeated
block and unblock (T321); (5) T322 starts by verifying Meta's `pricing` object in Meta's own documentation, and no rate is
hard-coded (section 2 point 5, T322).

Source: the owner's document "WhatsApp Abuse & Cost Protection, implementation plan for the AI receptionist" (14 sections,
five phases, Redis rate limits, a `business_blocked_contacts` table keyed by phone, a usage ledger, budgets, admin tools).
This plan keeps its goals and non-goals and changes its design where the app already does the work, or where the
document's design does not fit the stack, the identity model or Meta's current pricing.

Read for this plan: ADR-006, ADR-021, ADR-023, ADR-031, ADR-032; `docs/references/whatsapp-cloud-api.md`; the code of
`channels` (`webhook.py`, `updates.py`, `inbox.py`, `turn.py`, `outbox.py`), `llm` (`budget.py`, `spend.py`), the
`20261211120000_whatsapp_channel.sql` and `llm_calls` migrations; `tasks/BEFORE_PILOT.md` (the process budget entry, T315 N1);
the Phase 3 plan (T309, T318).

## 1. What the document asks, against what exists

| Document asks | Exists today (T315, T230, T105) | Gap |
|---|---|---|
| Webhook validation, size limit | Signed webhook (app secret), body cap 3 MB before parsing (`channels/router.py`) | None |
| Idempotent webhook, retries do not run the agent twice | Inbound stored once by `(business_id, provider_message_id)`; a turn's key derives from the folded message ids; the outbound row is written before the send and never resent (ADR-031 d4, d7) | None |
| Burst limit, 5 messages in 10 s | The quiet gap folds a burst into ONE turn: the turn starts after 3 s of quiet, or 20 s after the first message if the customer keeps writing. One waiting job per contact, the contact's advisory lock serialises jobs | None for bursts. The real unit of cost is the **turn**, not the inbound message |
| Rolling limit, 20 messages in 5 min, per sender | Nothing per contact. A customer who writes every few seconds gets a model turn about every 20 s: up to about 180 turns an hour, and each reply can be several outbound messages (a text and a list are two) | **Yes: per-contact limits on turns, replies and outbound parts (T320)** |
| One budget per process | `LLM_RUN_BUDGET_USD` (default 1.00) is one budget for the whole worker process, shared by every business, until restart; the API process has its own, the same way | **Yes: one salon at its 1.00 WhatsApp cap can use up the worker's whole budget and stop every business (T323, a gate)** |
| Business AI budget | `WHATSAPP_DAILY_CAP_USD` 1.00, rolling 24 h, from `llm_calls`; at the cap no model call, the fixed "not available" line once per chat per day | **One customer can use the whole cap and silence the salon for every other customer that day (T320)** |
| Non-text spam | A voice note or picture gets one fixed line with no model call | **The fixed line is checked before the cap and has no limit: a voice-note flood gets a billable reply about every 20 s, forever (T320)** |
| Duplicate content | A burst of the same text is one turn. The same text sent again after a reply is a new paid turn | Yes, small (T320) |
| Per-conversation response cap (30) | A chat ends at 40 turns or 24 h idle, and a new chat starts on the next message | A per-conversation cap is reset by the next chat; the cap belongs on the **contact**, over a rolling 24 h (T320) |
| Inactivity, 30 min dormant | The receptionist never writes first. A job ends when nothing is unanswered; a chat closes after 24 h idle | None: there is no proactive prompt to stop |
| Blocklist per business, checked before the agent | Nothing | **Yes (T321)** |
| LLM usage ledger | `llm_calls`: business, conversation, model, tokens (cache included), cost, request id, outcome, for every call through `LLMPort` | None |
| Tool usage ledger | Every tool call is a `conversation_events` row and an audit event; calendar calls cost nothing | None for now |
| Outbound ledger, sent vs delivered vs billable | `channel_messages` outbound: one row per part, `pending`/`sent`/`unknown`/`failed`/`delivered`/`read`, forward only | **Meta's `pricing` object (billable, category) on the status is not read or stored (T322)** |
| Protection decisions with reason codes | `audit_events` `CHANNEL_MESSAGE_SKIPPED` with a reason; `turn_failed` events with a code (`budget_exhausted`, `interrupted`) | Extend the codes (T320, T321) |
| Owner: block from the conversation, blocked list | There is no conversation screen yet: "שיחות" is T309 | T321 after T309 |
| Owner: usage and cost view, alerts | T309 shows each conversation's model cost | A small usage card and in-app warnings (T322) |
| Platform admin investigation | No admin surface; SQL on the local stack | Pilot (section 6) |

## 2. Where this plan departs from the document, and why

1. **No Redis.** The stack has no Redis before Phase 4, and the job queue is Postgres (ADR-006). It is not needed: every
   check runs in the worker's claim step, which already holds the contact's advisory lock, and counts rows through existing
   indexes (`channel_messages (business_id, contact_id, received_at)`, `conversations (business_id, contact_id, created_at)`,
   `llm_calls`). Under the lock two jobs for one contact cannot both pass a limit, so the race the document guards with Lua
   scripts cannot happen. There is no "Redis is down" mode: when Postgres is down nothing runs at all, which fails closed.
2. **Block a contact, not a phone number.** A WhatsApp contact is identified by the business-scoped user id (BSUID); the
   phone is optional and often missing (ADR-031 d3). A phone-keyed blocklist would miss most of them. The block is on
   `contacts.id`, placed from the conversation the owner is looking at. Typing a number to block someone who never wrote
   is out (it also removes the enumeration question).
3. **Limits count turns and replies, not inbound messages.** Inbound messages cost nothing (Meta never charges for them).
   What costs is a model turn (`llm_calls`) and each outbound part (Meta, since 1 Oct 2026). The fold already turns a
   burst into one turn, so a message-count limit would throttle a customer who types in short lines, which is how people
   write on WhatsApp.
4. **Checks in two places, not one pre-agent stage.** The webhook must answer Meta fast and knows only the message; the
   worker's claim knows the chat, the counts and the spend. So: the **block** is checked at the webhook (no job is queued)
   and again at the claim (a block placed between the two); **limits, duplicates and budgets** are checked at the claim,
   before the model and before any fixed line.
5. **Meta's prices, as they are now.** Service replies inside the 24 h window are charged since 1 Oct 2026, with 1,000
   free a month per business number; a third-party table puts Israel at about $0.0061 a message. Each outbound **part**
   is a message: a reply of text plus a list is two. Past the free tier with no payment method on the Meta account,
   replies **stop silently** (they come back `failed`). So the messaging budget is a **count of outbound parts**: per
   contact per day (T320, enforced) and per number per month against the free tier (T322, shown and warned). Which parts
   Meta bills comes from the `pricing` object on status webhooks, whose fields and meaning T322 verifies in Meta's own
   documentation before any code reads them (not verified in this plan). A dollar figure appears only from a rate table
   someone enters with its source and effective date; **no rate is in code or in a default setting**. The Israel figure
   above is a third party's, context for this plan only.
6. **No dormant state, no stalling policy, no automatic blocks in the first release.** There is nothing proactive to stop,
   and the per-contact turn cap bounds an unproductive conversation's cost without judging it. The stalling heuristics and
   temporary automatic blocks wait for pilot data (the document's own Phase 5).

## 3. The protection decision (T320, T321)

One pure function in `channels`, `protect(...) -> Decision`, called in the claim step after the fold and before anything
else that answers. Its inputs are counts read under the contact lock; it returns `allow`, `wait until <time>` or a stop
with a code. Stops are checked before the wait. Order:

| # | Check | Default | Action | Code |
|---|---|---|---|---|
| 1 | Contact blocked (T321) | — | No model call, no reply, the messages taken once | `contact_blocked` |
| 2 | Business daily cap (exists) | 1.00 USD / 24 h | As today: the fixed line once per chat per day | `budget_exhausted` |
| 3 | Contact's share of the business cap | 25 % (0.25 USD / 24 h) | The contact line once, then silent until the 24 h roll | `contact_budget` |
| 4 | Contact's outbound parts, 24 h | 60 parts | Stops when the parts already sent plus the largest reply could pass 60 (below); the contact line once, then silent | `contact_parts` |
| 5 | Contact's replies, 24 h | 40 replies (model and fixed) | The contact line once, then silent until the roll | `contact_cap` |
| 6 | Contact's turns, short window | 12 turns / 10 min | **Wait**, never a stop: the job comes back when the window frees and answers everything waiting as one turn | `contact_throttled` |
| 7 | Same typed text (20+ characters) as each of the last two turns whose replies were sent, within 10 min (the first repeat is answered; owner's ruling, T320: `WHATSAPP_DUPLICATE_REPEATS`) | — | No model call, no reply; the messages taken | `duplicate` |
| 8 | Not text (exists) | — | The fixed line, now **after** checks 1–7, so it counts and is capped | — |

### Outbound parts (check 4)

What Meta bills is each outbound message, and one reply can be several: text before a list is one message and the list
another; a long text is split at 4,096 characters; the stored row allows up to 20 parts per turn. Counting replies alone
would let a reply-heavy flood pass its message budget. So:

- **The count.** Outbound `channel_messages` rows of the contact in the last 24 h whose status is not `failed` (a
  definite refusal is not billed; `pending` and `unknown` are counted, because they may have reached Meta). Every part
  counts: model replies, fixed lines, the cap lines of checks 2, 3, 4 and 5.
- **A ceiling per reply.** Rendering gets a ceiling (default 4 parts). Adjacent plain-text messages are joined first
  when they fit in one message; a reply that still renders to more than the ceiling is not sent and the fixed apology (one
  part) goes instead, with the code `reply_too_many_parts`. T320's brief first counts the parts of every reply in the
  booking and WhatsApp cassettes and sets the ceiling above the largest seen, so no recorded reply changes.
- **The check, before the model.** A turn starts only when `sent_24h + ceiling ≤ 60`. Turns of one contact run one at a
  time (the lock and ADR-023's open-turn rule), so a turn that started cannot be overtaken by another of the same contact.
- **The reserved line.** The contact line is one part outside that headroom, sent once per 24 h.
- **The bound.** Per contact per rolling 24 h: at most 61 outbound messages (60 + the line) and at most 0.25 USD of model
  spend, whatever the customer sends. In dollars, the messages are 61 times the rate T322 shows, never a constant here.

### The throttle (check 6)

Intended behaviour: **a fast, legitimate customer is not slowed; a flood is slowed; nobody's message is lost.**

- **Why 12, not 8.** A turn needs the 3 s quiet gap, the model's answer and the customer reading and typing, so even a fast
  customer makes about one turn every 30 to 40 s while engaged. The booking eval's conversations are at most 5 turns
  (WhatsApp set: 4); one with questions before booking is perhaps 10 to 15, spread over more than 10 minutes. A flood (a
  message every 2 s) gets a turn about every 20 to 25 s through the 20 s rule, so 24 to 30 turns in 10 minutes. 8 could
  catch a fast real customer; 12 sits between the two and the daily caps (checks 3 to 5) are what bound cost.
- **A wait, not a refusal.** At the limit the job schedules itself (`deps.defer`, one waiting job per contact) for the
  moment the oldest counted turn leaves the 10-minute window, which is at most 10 minutes away and usually less. No new
  message is needed for that job to run. When it runs, every message that waited is folded into one turn, in the order
  sent, exactly as a burst is today, and every provider id lands in exactly one turn's `sources`.
- **What a wait can cost a legitimate customer.** The answer comes later, never not at all. A fold keeps the newest 2,000
  characters (today's `MAX_TEXT_CHARS`, the oldest lines dropped first, their ids kept), so text is dropped only if they
  wrote more than 2,000 characters while waiting. The 24-hour window cannot close during a wait, because their own new
  messages keep it open.
- **No line during a wait.** The customer is not told they are being slowed: a message would cost a part and invite more.

Notes:
- "The contact line" is one new fixed Hebrew sentence, a draft for the owner (O3 in section 5), sent once per 24 h; it
  does not say the customer is limited. With T309 it is also a handoff, so the owner sees it (O2). (Changed 2026-12-17 by T309, Q4: it is a handoff that also pauses her in that chat, so she answers again only after the owner gives the chat back or it goes quiet for 24 hours; ADR-042.)
- Every stop and every wait writes the existing audit action with the code, and a stop writes the chat's `turn_failed`
  with the code: ids, counts and codes only, never the text (the document's section 9).
- The defaults are settings (`WHATSAPP_CONTACT_*`), not owner controls, until pilot data says what they should be.

## 4. Rows

Four rows, each one thing the owner can try. T323 is a gate: nothing reaches a customer outside the owner's test phones
before it is merged (section 6). Migrations: T320 and T323 need none; T321 and T322 each take the migration slot.

| ID | What the owner can try | Track | Tags | Depends on | Area |
|---|---|---|---|---|---|
| T320 | **One customer cannot silence the salon.** In `make whatsapp-sim`, flood the salon (a new `/flood` command: a line every 2 s for 30 minutes and 20 voice notes): the customer is answered in slowed batches, then gets one polite line and silence; turns, replies, outbound parts and spend stop at the contact's limits; a second simulated customer is answered normally throughout. And `/fast`: a quick booking conversation that is never slowed. Checks 2–8 of section 3, the per-reply part ceiling, the codes, the new fixed line, WhatsApp eval cases for a fast booking and a long legitimate conversation that are never limited | full (customer data, AI actions) | `ai` `security` | T315 | `apps/api` (channels, receptionist texts), `apps/workers`, `packages/eval-datasets`, `tests`, `docs/runbooks/whatsapp-simulator.md` |
| T323 | **One business's spend cannot stop another's.** With one salon at every one of its caps, another salon's WhatsApp turn, playground answer, document reading, website reading, preferences suggestion and setup turn all still run. The per-process lifetime budget (`LLM_RUN_BUDGET_USD`) is replaced by a platform-wide rolling 24 h cap read from `llm_calls` (a circuit breaker sized by the owner, O6) and a per-business daily cap on every paid path that has none (playground, documents, websites, preferences; WhatsApp, setup and simulation have one). The per-call reservation of `llm.budget` stays | full (AI actions, cross-tenant) | `ai` `security` | T320 (both touch the worker's turn: one after the other) | `apps/api` (llm, receptionist, sources, onboarding), `apps/workers`, `tests`, `.env.example`, `docs/runbooks` |
| T321 | **Block a contact.** In "שיחות", "חסימת איש קשר" on a conversation, with a confirmation and an optional reason (a fixed list); a badge on that contact's conversations; "ביטול חסימה"; a filter for blocked contacts; the contact's block history (when, by whom, why, when lifted). A blocked contact's messages are stored (the owner can read them) but queue no job: no model, no tool, no reply, no message telling them. Owner and administrator only; audited. Table `contact_blocks`, **one row per block period, never deleted** (below); RLS and isolation tests: blocked in A, still answered by B | full | `schema` `security` `ui` | T309 (the screen), T320 (the decision) | `supabase/migrations`, `apps/api` (channels, receptionist), `apps/workers`, `apps/web`, `packages/api-contracts`, `tests` |
| T322 | **See what WhatsApp costs.** Step 0, before any code: Meta's `pricing` object verified in Meta's own documentation (below); if it cannot support the counts, T322 stops and comes back to the owner. Then: the verified fields stored on the outbound row; a usage card on "שיחות": model cost today and this month, outbound messages this month as sent, delivered and billable against the 1,000 free, the five most expensive conversations; a dollar estimate only when a rate table with source and effective date has been entered, marked "הערכה"; an in-app warning at 80 % of the free tier and when replies come back `failed` for payment. The simulator sends the verified shape; the real one is checked with T318 | full | `schema` `ui` | T318 (real statuses), T309 (the screen); step 0 has none | `supabase/migrations`, `apps/api` (channels), `apps/web`, `packages/api-contracts`, `docs/references`, `tests` |

**Block history (T321).** `contact_blocks` keeps every block as its own row: business, contact, reason code, source
(`manual`), blocked at and by, unblocked at and by. Blocking inserts a row; unblocking fills the two unblock columns of the
open row, once, from empty; blocking again inserts a new row. A partial unique index
allows one open block per contact. No role has DELETE (the rows go only with the business, by cascade); the audit event of
each action is a second, independent record.

*Built as (T321, ADR-043):* the plan's "a trigger refuses any other update" is replaced, because a trigger on a tenant table
fails the self-check (rule T6, `.claude/rules/database.md`). The same guarantees come from privileges and one policy: `authenticated`
holds INSERT on three columns and UPDATE on the two unblock columns only (the block's time and author are the database's), the
UPDATE policy sees only open rows (a lifted block is final) and checks the caller's own id and the transaction's time, and two
checks keep the unblock pair whole and in order. The service is `channels/block_actions.py`; a held message is derived (never
answered after an unblock, nothing written to `channel_messages`).

**Meta's pricing object (T322 step 0).** From Meta's developer documentation only (the status webhook reference and the
pricing pages; third-party rate cards are not sources), written into `docs/references/whatsapp-cloud-api.md` with the
date and each URL: the object's fields and their types; which statuses carry it and how many times; what `billable`
means, and how a message inside the 1,000 free is marked; the values of `category` and of the pricing model field; whether
any price is in the webhook (expected not); and what 360dialog passes through for T232. Not verified in this plan: every
field name in this paragraph and in T322's row.

Order: T320 now (T306 has merged, so it runs alone or beside T318; no migration). T323 right after T320 (it DOES need one migration, ADR-039: a definer function that sums `llm_calls` across businesses, and an index). T322's step 0 can
run any time (docs only). T321 takes the migration slot after T309; T322's build follows T318 and T321.

### Acceptance criteria to carry into the briefs (from the document's section 11, adjusted)

T320:
1. Twenty concurrent jobs for one contact never run more model turns than the short-window limit allows (the lock, tested
   with real concurrent workers on the stack).
2. A webhook body sent again (Meta's retry) adds no turn, no `llm_calls` row and no outbound row (exists; kept as a
   regression test).
3. **A fast legitimate booking**: 12 turns, the customer answering 5 to 10 s after each reply (injected clock), taps
   included: no turn waits, every message is answered, the booking is confirmed. Also an eval case in the WhatsApp set.
4. **A fast customer over the line**: 15 turns inside 10 minutes: turns 13 to 15 wait, each no longer than until the window
   frees; the waiting job runs with no new inbound message; every provider id is in exactly one turn's `sources`; the
   last reply answers the last message.
5. **A flood**: a message every 2 s for 30 minutes plus 20 voice notes: no 10-minute window holds more than 12 turns;
   every message is taken exactly once (none lost, none twice); then the contact line once and silence; at most 61
   outbound rows and at most 0.25 USD of `llm_calls` for that contact in 24 h; a second contact of the same business is
   answered normally throughout.
6. **Parts before replies**: replies that render to 3 parts each stop the contact on check 4 before check 5, with at most
   61 outbound rows; a reply over the part ceiling sends the one-part apology and records `reply_too_many_parts`.
7. 40 replies to one contact in 24 h, then exactly one contact line, then none until the oldest reply is 24 h old.
8. A contact whose spend reaches 25 % of the cap gets the contact line once; a second contact is still answered.
9. Twenty voice notes in a burst cost no model call and stay inside the reply and part caps.
10. The same text sent again after a reply, within 10 minutes: no model call and no reply; after 10 minutes: answered.
11. A scripted 25-turn conversation with relevant questions, at a normal pace, is never limited (eval case and
    integration test).
12. Every stop and wait has its code in the audit event; no stop logs the customer's text, phone or BSUID.

T323:
1. Business A at its daily cap on every paid path: business B's WhatsApp turn, playground answer, document and website
   reading, preferences suggestion and setup turn all run (worker process and API process).
2. No budget lives for the life of a process: restarting a process does not change what is allowed; spend is read from
   `llm_calls` over a rolling 24 h.
3. The platform cap reached: every business gets its path's fixed line or error code with no model call, an audit event
   records it, and calls resume as the window rolls, with no restart.
4. Each paid path refuses a business over its own daily cap before the model is called, with a test per path.
5. Concurrent calls of many businesses cannot pass the platform cap by more than the calls already reserved when it was
   reached (the reservation of `llm.budget`, tested).

T321:
1. Blocked in business A, the same person writing to business B is answered (two contacts, two businesses).
2. A blocked contact's message: stored, no job queued, no `llm_calls` row, no tool call, no outbound row.
3. A block placed after the message was stored but before its job ran: the job answers nothing.
4. Unblock: the next message is answered; messages sent while blocked are not answered late.
5. **History**: block, unblock, block, unblock leaves two rows, each with its reason, times and actors, and four audit
   events; the screen shows both periods.
6. An unblocked row cannot be updated again, an open row's block columns cannot be changed, and no row can be deleted:
   as owner, as the job role and as the API role (a test each).
7. Blocking a contact already blocked changes nothing (no second open row; the API answers as for the first block).
8. A viewer or operator cannot block or unblock (403); a member of another business gets 404; RLS denies a direct
   read or write of another business's rows.

T322:
1. Step 0's reference section exists with Meta's URLs and the date before any T322 code is reviewed; the simulator's
   status bodies match it.
2. Sent, delivered and billable are three numbers, never one; a status marked not billable is counted apart.
3. The monthly count resets on the first of the month in the business's time zone (injected clock).
4. With no rate entered, the card shows counts and no dollar figure. With rates entered, a month uses the rate in force
   on its days (versioned by effective date), and the card names the rate's source and date and says "הערכה".

## 5. Owner decisions

| # | Question | Recommendation |
|---|---|---|
| O1 | Add T320–T323 to the board? | **Yes. T320 and T323 in Phase 3**, now and next: T320 closes a real hole (one customer stops the salon's receptionist for a day) and T323 another (one salon stops every salon), neither needs a migration. **T321 and T322 at the start of Phase 4**, before the first real salon: in Phase 3 only you and up to 5 test phones can write to the test number, and the real `pricing` object only arrives with T318. T322's step 0 can run any time |
| O2 | When a contact reaches a daily cap (checks 3, 4 or 5): what happens? | **One polite line, then silence until the 24 h roll; once T309 exists, also a handoff** so you see it in "שיחות" and can answer yourself. Rejected: silence with no line (a real customer would think she is broken); a handoff only (no reply at all until you act). **Changed 2026-12-17 (T309, Q4, owner approved):** the handoff also pauses her in that chat, so the silence lasts until the owner resumes or the chat is quiet for 24 hours, not until the 24 h roll |
| O3 | The contact line's Hebrew | A draft for your edit: "קיבלתי את ההודעות שלך ואעביר אותן לצוות. נחזור אלייך בהקדם." (no word about a limit) |
| O4 | A blocked contact's messages: keep or drop? | **Keep them, unanswered**, so you can read what was sent and unblock if it was a mistake. They are deleted with the business's other messages when retention lands (pilot) |
| O5 | The defaults in section 3 (25 % of the cap, 60 parts, 40 replies, 12 turns in 10 minutes, a 4-part ceiling to be confirmed from the cassettes) | Approve them as starting values; T320 makes each a setting, and the pilot measures them |
| O6 | The platform-wide daily cap of T323 | A setting with no default that lets the app start in production; proposed for the pilot: the sum of the pilot salons' daily caps on all paths, plus a margin you choose. Locally and in CI it stays a test value. **Settled in T323 (ADR-039):** `LLM_PLATFORM_DAILY_CAP_USD`, no default except under an explicit `APP_ENV=local` (5.00); the API and the worker refuse to start without it; for the pilot 25.00 for five salons (their caps summed, 18.00, plus margin), and a monthly limit in the Anthropic Console as the outer breaker |

## 6. Gate, and what is not in these rows

**Gate G1 (mandatory, before production).** T323 is merged before any phone other than the owner's own test recipients
can reach the receptionist: before T232 (a salon's own number) and before the pilot. T232's row gains T323 as a
dependency, and `tasks/BEFORE_PILOT.md`'s process budget entry (T104 N1) points to T323 as its fix, marked blocking. It
is not left until real traffic shows the problem.

Into `tasks/BEFORE_PILOT.md` once O1 is answered, each with its trigger:

- Model calls the SDK retried after a dropped connection write no `llm_calls` row (already listed): T323's platform cap
  undercounts by those; reconcile with the Console before the pilot.
- Automatic temporary blocks (30 min, then 24 h) from repeated stops; a stalling policy; model-assisted abuse scoring.
  Trigger: a month of pilot data on how often checks 3–7 fire for real customers.
- Owner-set thresholds and a per-business monthly AI budget (it belongs with pricing plans).
- Alerts outside the app (email, WhatsApp to the owner): the app sends no mail today except sign-in codes.
- A platform-admin screen to search protection events across businesses; until then, SQL on `audit_events` with a runbook.
- Retention periods for block history, usage events and message metadata (the pilot's retention and deletion work).
- Blocking by a typed phone number; a reputation shared across businesses (the document's non-goal; would need its own
  ADR on consent and appeal).
