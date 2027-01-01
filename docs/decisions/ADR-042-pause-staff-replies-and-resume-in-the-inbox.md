# ADR-042: A handoff pauses a WhatsApp chat; a person's reply is sent by the worker; a resume starts a new chat

## Status

Accepted, 17 December 2026 (the owner approved the six recommendations of the T309 brief). Notes in ADR-019, ADR-022, ADR-031 and ADR-032.

T043, 18 December 2026 (ADR-044), the "until T043" residual (code on an `aibos_api` connection can switch to the job role and read both new tables for any business) is answered by ADR-020's note of the same date: that code can no longer become the job role. The worker login's residual stays (ADR-044 D6).

## Context

T309 ("שיחות") lets the owner answer a customer after a handoff (workflow WF-3, phase plan Q5). Until now a handoff was a row nobody acts on: the receptionist kept answering the same chat. A person's words now reach a customer, so three things must be exact: when she stays silent, who may write and give the chat back, and what she knows afterwards. WhatsApp lets a business reply freely only for 24 hours after the customer's last message (ADR-031).

## Decision

1. **The pause is derived, not stored.** A WhatsApp chat is paused when it has a `handoffs` row and no `conversation_resumes` row. The gate is one rule in the WhatsApp turn job's claim, under the contact's lock, before any fixed line, cap, limit or model call; a paused batch is one silent closed turn with the code `paused`. Nothing is updated: `staff_replies` and `conversation_resumes` are append-only by missing privilege (ADR-022). The chat must also be her newest and not idle for more than 24 hours: an old handoff on a chat that has gone quiet pauses nothing (decision 5). A paused chat is never closed for its 40 turns (the silent records do not count), and the database bounds it at 1,000 turns. The playground and simulations never pause.
2. **Who and what writes a handoff.** The model's `handoff_to_human` tool (as today); the contact limit's `notify` stop (reason `contact_limit`, a fixed summary written by code, never model text); and the owner's "השתלטות" (reason `owner_took_over`) on a chat whose window is open (refused 409 when it is already paused, over, or its window is closed). Each pauses the chat the same way. The contact-limit line changes the plan's O2 ("silence until the 24 h roll"): she answers again only after a resume or after 24 hours of quiet, and the owner sees the handoff.
3. **Owner and administrator only** may reply, resume and take over: the service checks the role and the insert policies check it again (`m.role in ('owner', 'administrator')`, the writer is `auth.uid()`), so an operator or a viewer is refused by the database. Every member may read, as today (BEFORE_PILOT "Who may read chats").
4. **A reply is a request, sent by the worker.** `POST /v1/businesses/{id}/conversations/{chat}/replies` refuses unless the chat is paused (409 `not_paused`) and its window is open (409 `window_closed`: the newest inbound message that was answered or fixed-answered is under 24 hours old by the database's clock); the same client key again returns the first reply. It stores a `staff_replies` row (1 to 4,096 characters, one client key per chat), audits ids only and queues the contact's `channels.whatsapp_turn` job in the same transaction. The worker runs a staff round before every claim, under the contact's lock: it sends each unsent reply once, oldest first, through `MessagingPort`, writing the outbound `channel_messages` row first (`staff_reply_id` set, no turn, no part), calling the port with no transaction open, and never resending an `unknown` one. It waits while a turn of hers is running or while ANY recent turn of the chat (not only the last: a silent `paused` record can follow a handoff turn that is still sending) has parts not yet out, so a reply never falls between her parts. A reply written during the pause is still sent after a resume. The window is read again at the moment of sending: if it has closed, the row is written `failed` with the code `window_closed_at_send` (a visible failure for the owner, not a silent skip), nothing is sent, and one `channel.message_skipped` audit event is written. A take-over does not cut off a turn the job has already claimed: that turn finishes and its answer is sent once; only the next batch is a silent `paused` record. A staff reply is recorded in `usage_events` like any sent part and does not count toward the contact's limits.
5. **A resume ends the chat.** `POST .../resume` (a second one changes nothing and says so; 409 `not_paused` when there is nothing to resume) writes a `conversation_resumes` row; reply, resume and take-over all take the contact's advisory lock, so a customer message racing a resume is taken silently before it or answered after it, never lost or taken twice. A message the job has not claimed yet when the resume commits is answered by her in the NEW chat (the job reads the pause under the same lock, after the resume); one it claimed before is already a silent record in the old chat. The customer's next message starts a NEW chat on the version live then; she never sees the person's replies or what was written during the pause, so no prompt, tool text or cassette changes. A paused chat that nobody resumes ends by the usual rule: 24 hours measured from the customer's last message, and her silent `paused` records count as messages, so each restarts the 24 hours; the old handoff stays listed.
6. **The inbox is a read model** over existing rows (`GET /v1/businesses/{id}/conversations`, one row per contact, WhatsApp chats only; the detail is `GET .../conversations/{chat}/inbox`, because `GET .../conversations/{chat}` is the playground's). Simulated rows never count. The code is in `channels` (`chat_state.py` is the one reading of "paused" and "window open"; `inbox_reads.py`, `staff.py`, `inbox_routes.py`), since `receptionist` may not import channel code; `inbox_routes.py` is in the `routers` contract. `channels` may import `tools` (overview §3; `tools` never imports `channels`, so the graph is acyclic): it writes a code-made handoff through `tools.record_code_handoff` and reads the tools' tables (`handoffs`, `bookings`, `leads`, `messages_taken`, `tool_invocations`) only through `tools/inbox_reads.py`, as read functions and, for the one aggregate query of the list, two named SQL fragments (the chat has a handoff; the five counts of a chat) that cannot be split without a round trip per chat. The longest list inside a detail and the bookings it lists are bounded settings (`INBOX_DETAIL_LIMIT`, `INBOX_BOOKINGS_LIMIT`), like the page size.

## Consequences

Good:

- The pause cannot be skipped by a path that forgets to check a flag; it is the rows.
- A person's reply and the receptionist's turn never interleave: both are sent by the worker, each step under the contact's lock, and the staff round waits (the job schedules itself again) while a turn of hers is running or still sending. The lock is taken per step, not held across a send, so the order comes from that wait, which a test pins (a reply is never sent between two parts, also after a later silent record).
- No migration of the model's prompt, so no eval run and no re-recording.

Bad:

- An outbound `channel_messages` row may now have a null turn: every reader of those rows is checked.
- A paused flood still stores one silent turn per batch (bounded at 1,000 turns per chat until T321's block); residual, proposed for BEFORE_PILOT.
- After a resume she knows nothing of what the customer told the person; the customer may have to repeat it.
- Residual until T043: code on an `aibos_api` connection can switch to the job role and read both new tables for any business.
- A reply wakes the contact's job without a queueing lock (the user's login has no EXECUTE on the delayed, deduplicated enqueue, ADR-032), so several quick replies queue several jobs; the job reads what is to be done when it runs, so a spare one finds nothing. Residual, proposed for BEFORE_PILOT.
- A person can set `created_at` on their own reply (a table-level INSERT grant), so "oldest first" is the writer's own order; harmless for the writer's own chat.

## Alternatives considered

- **A `paused` column on `conversations`.** It would make that table updatable and give two sources of truth; rejected.
- **The same chat with the person's replies in her history.** A prompt version, new cassettes and eval work; deferred as a later row.
- **Sending from the route.** The route would race the customer's turn and a retry could double-send; the worker owns the contact's lock.
- **Operators may reply.** Rejected for now (the owner's Q1); the policy is the single place to widen it.

## Revisit when

A second channel or voice needs a pause (the rule moves to the shared turn), or the owner wants her to see the person's replies after a resume.

## Note, 2026-12-31 (T360: who waits)

A paused chat now has two readings for the owner. It is **answered** when a staff reply of that chat was written after the
contact's newest answerable message was received and its delivery did not fail; `chat_state.staff_answered_sql` is the one
definition, for the list and the detail. A contact **waits** while her newest chat is paused, unanswered and she is not
blocked. The inbox's outcome `staff_answered`, its `waiting` total, the filter `paused` and the order (waiting, answered, the
rest; the cursor carries the rank) follow it. The pause rule itself and what the turn job does are unchanged. The web asks
`GET /[locale]/businesses/[id]/conversations/waiting` (a count and nothing else, the user's own session) from one poller
(`apps/web/src/conversations/poller.ts`), which stops, in every tab, when sign-out is pressed. Polling, not a push channel: one owner, one
screen; revisit with messages outside the app (T407) or if the reads cost too much.

## Note, 2027-01-01 (T380: fast with thousands of customers)

The web's count comes from `GET /v1/businesses/{id}/conversations/waiting/count`, a number alone, any member. A tab nobody
looks at does not ask. The list finds its page by a statement of its own, the newest message first through an index; the
filters and the search look for theirs among all who fit. Every page is still one statement with the same order, cursor
and numbers; no time is kept on the contact.

## Note, 2026-12-31 (T367: find a customer and call her)

- **The name** in the list and the chat is the newest one she gave, by the row's time, over her WhatsApp chats' bookings
  (never a simulated one), messages taken and leads. It is her words, not a verified name.
- **Search** is `POST /v1/businesses/{id}/conversations/search`: the list's one statement with one more condition, so its
  order, cursor, filters and blocked rule hold (a blocked contact is found under "חסומים" only). Any member. A POST, so
  the words reach no address and no access log. It matches any name she gave, the words of her last message, and, for a
  query of digits, spaces and `+ - ( )` only, numbers: anywhere for an owner or an administrator (`050...` too); for
  anyone else at most four digits against the last four of her WhatsApp number or of a number she left. Only ASCII digits
  are a number. No index: measured on 2,000 contacts, see the task's build log.
- **Her full WhatsApp number** is in no list, search or chat response, for any role. An owner or an administrator opens
  it with `POST .../conversations/{chat}/phone`, and each opening writes `contact.phone_viewed` (ids only) in the same
  transaction (T367-1).
- **The exception is our own diary** (T349, not changed here): `GET .../appointments` gives every member, a viewer
  included, each appointment's full `phone`, which for a WhatsApp booking is her number, and nothing records it. Open for
  the owner to decide (`tasks/BEFORE_PILOT.md`, "Who may read chats").
- **A number she left** in a message or a lead goes whole to an owner or an administrator, as `phone_last4` only to
  others. One that IS her WhatsApp number (what the tools store on WhatsApp) is sent whole to nobody: the phone route
  opens it, so that the chat never holds it.
- **The record is of openings, not of everything a manager can learn.** A digit search is not recorded, and by many
  searches (one digit added at a time) an owner or an administrator can work out a customer's whole number with no
  `contact.phone_viewed` event. Neither the search nor the phone route has a per-user limit yet (BEFORE_PILOT).
- Free text (a chat line, a message's words, a handoff's summary, a name) is read as written, by every member.
