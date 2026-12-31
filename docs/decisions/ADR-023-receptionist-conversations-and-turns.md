# ADR-023: Receptionist conversations: append-only events, a turn as short transactions, a lock per conversation

## Status

Accepted, 3 December 2026 (approved with the T105 brief; step 2 added decisions 12 to 15, step 3 decisions 16 to 19, the first review round decisions 20 to 24 and amended 3, 4, 17 and 18). Builds on ADR-005 (a conversation pins a snapshot),
ADR-017 and ADR-019 (user sessions, membership policies), ADR-021 (the turn interface) and ADR-022 (keys that start
with `business_id`, immutability by missing privilege).

## Context

T105 is the first caller of `LLMPort` and the first code that writes customer-shaped text. A turn must survive a
browser that leaves, a model that fails, two sends at once and a crash, and it must never hold a database connection
while a model works (a user transaction lasts about 4.5 s; a model call can last 90 s).

## Decision

1. **Five tables, all append-only.** `conversations`, `conversation_events`, `tool_invocations`, `messages_taken`,
   `handoffs`. `authenticated` holds SELECT and INSERT and nothing else; `anon`, `service_role` and `aibos_job` hold
   nothing; the policies are the membership shape of ADR-019 for any role (a viewer may chat). All five are in the
   self-check's `APPEND_ONLY`. A turn is a log: "running" is a customer message with no ending after it, "closed" is one
   more row. `llm_calls` gains the foreign key `(business_id, conversation_id)`.
2. **Nothing leaves its business.** Every foreign key to `conversations` and to the pinned snapshot carries
   `business_id`, so a row naming another business's conversation fails for every role, `postgres` included. Keys are
   `(business_id, id)`; `conversation_events` is keyed `(business_id, conversation_id, seq)`.
3. **A turn is short transactions with no model call inside one:** the claim (the customer's message), one per tool
   call, the ending. The claim runs in a scope of its own and has committed before anything else starts (the route starts the turn's task only after it); the rest use a
   session scope (a function that opens a fresh user session), so the core takes a scope and never a user or a token.
   Between the claim and the ending the model works with no connection checked out. A model call writes its own
   `llm_calls` row through a sink in its own scope, so a cancelled or failed turn still keeps its cost row.
4. **Every event write takes the conversation's lock.** `pg_advisory_xact_lock(hashtext('conversations.events'),
   hashtext(<conversation id>))`, then it reads the events and writes (the pattern of ADR-022 decision 7). Two sends
   at once take turns: the second sees an open turn and is refused `turn_in_progress` (409). A turn is busy while its
   last turn has no ending and is younger than 120 s; an older one is closed as `interrupted` by the next claim. A late
   writer, whose turn was closed meanwhile, sees the ending under the lock and writes nothing; so does a turn whose own
   customer message is not there (a member removed after the claim: Row-Level Security shows nothing). The read of the
   context, every tool call and the ending require that message, and a turn without it ends quietly as closed, with no
   further model call. The unique indexes
   (one customer message and one ending per turn, one `message_key` per conversation) remain as the backstop. The
   brief said "the keys are the lock"; keys alone leave a late `action` writable at a higher sequence number.
5. **A retried send never asks the model again.** The same `message_key` returns the stored ending, or 409 while
   that turn runs. "Try again" after a failure is a new message with a new key. A conversation holds 40 turns
   (`conversation_full`).
6. **The model returns `{outcome, text, choices, facts}`** (all required, in that order). `outcome` is `answered`,
   `unknown`, `clarify`, `declined`, `message_taken` or `handed_off`. Code strips Markdown, makes the option ids and
   turns each fact key (`services/7`) into a section and an optional id with the entry from the pinned version; a key
   the version does not have is dropped and counted on the turn. Fact keys are positions in the immutable document.
   Prose that states a false price under `answered` cannot be caught in code; the eval measures it (T108).
7. **The prompt** is versioned in code (`receptionist-v1`, now `receptionist-v7`: T301 adds a fourth system block, the pinned configuration, and a service line holds its id): fixed rules, then the owner's four wishes as delimited data, then the
   rest of the snapshot as delimited data with the cache breakpoint at its end; only then the past turns, the time now
   in the salon's zone and the customer's text. The system text is byte for byte the same for every turn of a chat.
   Everything we did not write has `<` escaped.
8. **A chat pins its version when it starts**: the live one, or the one named; never changed afterwards.
9. **One client and one budget per process, one sink per turn.** Only `create_app()` with no arguments builds the
   Claude port; an app given settings gets the model it is handed, or none (503 `model_unavailable`). The port hands
   out a copy with other sinks (`with_sinks`) that shares its backend and budget.
10. **Starting a chat and its turns write no audit event** (the tables are append-only already). `message.taken` and
    `handoff.requested` do, with the tool name, its version and (for a handoff) the reason code only, never a name, phone or
    text. The audit target is the row the tool made (`message_taken`, `handoff`).
11. **Failures end a turn with a stable code** (`model_overloaded`, `model_timeout`, `model_rate_limited`,
    `model_refused`, `model_truncated`, `model_invalid_output`, `model_unavailable`, `budget_exhausted`, `model_error`,
    `turn_timeout`, `too_many_steps`, `unconfirmed_action`, `interrupted`, `internal_error`). Only the class of an
    exception is logged, never its text.
12. **Tools are a registry in `tools`; the turn owns the transaction around a call.** A definition holds name, version,
    input and output model, a permission code, idempotency (`take_message` by its validated input, `handoff_to_human` once
    per conversation), an audit action, and whether it runs in a simulation; the contract has no channel. `tools.execute`
    takes the caller's session, never a scope, and imports nothing from `receptionist`. The receptionist opens ONE short
    transaction per call, takes the conversation lock, refuses to write when the turn already has an ending (a late call
    after `interrupted` writes nothing and no success reaches the model), runs `execute` (row, invocation, audit) and writes
    the `action` event, then commits. The result goes to the model only after the commit; a call that cannot commit gives
    the model a fixed `tool_failed` error and no event. A refusal (unknown tool, no permission, invalid input, a phone the
    customer never wrote) writes only a `refused` invocation (the name of an unknown tool is not stored) and returns an
    `is_error` result with a stable code and a fixed hint, never an exception text. A repeat of an earlier identical call
    writes no new row: it returns the first row's id, with an `action` event marked `repeat`. Tool input is model output
    and is validated against the contract's input model: texts are trimmed and free of control characters, and a phone is
    read to E.164 (Israeli local forms, `+972`, `00972`) and accepted only when its digits are in the customer's own
    messages of this conversation (local and international forms are the same number, spaces and dashes are ignored, and a
    number may be spread over two consecutive messages), or when the channel's contact carries a verified phone, which
    wins over the model's. The caller grants permissions, never the model.
13. **A claim of an action is about THIS turn.** The outcomes `message_taken` and `handed_off` are allowed only when a tool
    of the same turn succeeded for them (a repeated identical call counts: its result says the work is done). A reply that
    claims one without that is held back, never stored or streamed: the model is asked once more with a fixed correction
    that names the tool to call first (`handoff_to_human`, `take_message`), and a second false claim, or no call left, fails
    the turn `unconfirmed_action`. An answer with no text once cleaned is held back and asked about the same way (one
    correction per turn for both); a text still empty fails `model_invalid_output`. Real Haiku answered a first message
    asking for a person with `handed_off` and an empty text, no tool call (verification F1), so the port must not fail it first. We chose the turn, not the
    conversation, because "the conversation has a row" would let a new request ("also tell them I am late") be answered
    "message taken" with no new row, which is false; a truthful "yes, your message was taken" one turn later uses the
    outcome `answered`, from the `<completed_actions>` record below, and is not held back. At most 4 model calls per turn;
    a fourth call that still asks for tools ends the turn `too_many_steps` and its tools do not run.
    Note 2026-12-31 (T352): a turn on the salon's own diary may make a fifth call. A look asked for in the fourth is
    not run, and she is told to answer from the looks she has; a tool asked for in the fifth ends the turn as above.
14. **Thinking blocks are opaque.** The port returns them as `ProviderBlock`s and the loop sends them back first in the
    assistant message, unchanged, inside a turn (the API requires it and Haiku 5.5 may check the prefix). They are never
    read, logged, dumped, stored or recorded: cassettes replace the text, signature and data of a thinking block with a
    fixed word in the request and the response, so a replay still matches. They are dropped when the turn ends; later turns
    are built from stored texts and actions only.
15. **Past actions are visible to the model as our own data.** A past turn's user message holds the customer's text, then
    `<completed_actions>` (tool, version, outcome; never a name, number or text), written by code from the stored `action`
    events; a repeat is not listed. A booking the calendar did not let through (`calendar_unavailable`, `slot_taken`,
    `booking_unconfirmed`) is there too, as `<failed_actions>`, with what code knows (it failed, or its result is unknown; T330): without it she took back a failure she had told the customer about. A turn is rendered from its own stored data only, so the system text, the tools and the
    earlier messages are byte for byte the same in every later turn, and the cache holds. `max_tokens` is 4,000 per call,
    because thinking tokens count against it.

16. **Streaming is `stream(request, on_text)` on the port, through the same runner as `complete`.** One reservation, one cost,
    one record. `on_text` gets pieces of text only (never thinking or tool JSON, nothing after the first tool call of the
    reply). A failure before the provider began costs nothing; one after it (an `error` event, which has HTTP status 200 and is
    mapped by its own type, a lost connection, an error in `on_text`, a cancel) is settled as the full reservation, once.
17. **What may be streamed.** The reply is JSON that starts with `outcome`, so no text goes out before the outcome is a whole word
    of the six; a reply whose outcome claims an action no tool of this turn confirmed is held back whole, not even in part; what
    goes out is cleaned like the stored reply (Markdown stripped, length cut). A `partial` holds the whole text so far. Text of a
    call that then asks for a tool, or fails, stays on the page until the next `partial`, `done` or `failed` replaces it: no event
    withdraws text. `action` goes out after the tool's commit.
18. **The send route.** The claim runs in its own `async with scope()` block, committed before the turn's task is started (review
    C1: a claim that cannot commit is an ordinary JSON error, no model is asked); `UserSessionDep` only checks the token. The model
    is checked before the claim. The turn runs in a task the app holds (strong reference, 90 s, not cancelled by a disconnect;
    shutdown waits briefly, then cancels and the turn ends `interrupted`). It opens its sessions through `UserScopeDep`: the token is
    verified once, at the start, and every scope of the turn (90 s at most) runs as that verified user. The stream carries typed events
    (`partial`, `action`, `done`, `failed`), a comment ping while the model thinks, `Cache-Control: no-store` and no proxy buffering;
    it never raises and never holds exception text. A retried key streams just the stored `done` or `failed`.
19. **Facts come with their entries.** `done` and the read of a chat carry, for each fact of a reply, the entry read from the pinned
    snapshot (section, id, fields); the entries are never stored in a turn.
20. **Code trims what the API does not enforce.** The provider does not hold a model to `maxLength` or `maxItems`, so only
    only `outcome` is strict in `TurnOutput` (an empty `text` is well formed: decision 13 holds it back and asks again). Choices over 40 characters are dropped and the
    first 4 stay, facts go to 40 (the demo salon has 15 services), a text over 2,000 characters is cut, in the stream and the stored
    reply alike (`shown_text`); every character a person could not safely read (`tools.is_unsafe_character`: control but line breaks,
    surrogates, bidirectional overrides) is stripped from the model's text and choices. A reply the database still refuses closes the
    turn `internal_error`. The cleaning is bounded: cut first, Markdown patterns that look a few hundred characters ahead at most,
    and the streamer cleans again only after a twentieth more text, so a crafted reply cannot hold the event loop.
21. **The cap holds under parallel calls.** A reservation is `max_tokens` of output plus a bound on the input: the request's UTF-8
    bytes (a token is at least one byte, so bytes bound tokens) plus 1,024, at the dearest input rate of the tier the bound is in,
    the long-prompt tier included (`llm/bounds.py`). Settlement stays one, at the real cost. At most 20 turns run per process and 5
    per business (`TurnRunner.reserve`): a slot is taken after the member check and before the claim, else 429
    `receptionist_busy` with `Retry-After` and nothing stored; a stranger still gets the 404, whatever the load.
22. **Shutdown fits the script's kill.** uvicorn waits for open connections before the app's shutdown runs, and `scripts/start.sh`
    kills after 10 s: it passes `--timeout-graceful-shutdown 2`, the runner waits 5 s for running turns and then cancels them
    (`interrupted`, cost row kept), and a test pins that the three add up.
23. **A dead turn reads as failed.** An open turn older than 120 s is shown as `failed` with `interrupted` by every read, and the
    next claim writes that ending in the log (on turn 40 only the read can). A cancel that lands while a cost row is written waits
    for the row, then goes on; blocks of a model reply (thinking, text, tool calls) go back in the order they came.
24. **A harness can see what happened.** `finish_turn` and `run_turn` take `extra_sinks` that hear every call's record beside the
    one that writes `llm_calls` (unchanged), and a stored reply carries `held_back`, how many false claims of an action were held
    back and asked about again (0 or 1).
25. **Code decides the reply language.** A model told to follow the customer's language answered an English customer in Hebrew
    when the chat, greeting and data were Hebrew (verification F2). `receptionist/language.py` reads the customer's own letters:
    the latest customer message of the chat with a letter decides (a phone number or an emoji has none); any Hebrew letter is
    Hebrew; otherwise the first language of the salon's `languages` whose script is in it (Latin, Arabic, Cyrillic); anything else
    is Hebrew. The result is a line `<reply_language>English</reply_language>` in the last user message beside `<current_time>`,
    never in the system text, so the cached prefix and the earlier messages do not change. One rule (rule 9) points to it. The
    customer's text has `<` escaped, so it cannot write the tag.

## Consequences

Good: a viewer's chat, a cancelled browser and a crash all leave a readable, consistent log; no connection is held for
a model; tenants cannot cross through a conversation key. Bad: a conversation write waits for the lock (milliseconds,
inside the 3 s statement timeout); a turn whose process dies stays open for up to 120 s; chats are never deleted
(Phase 3 and the pilot decide retention).

## Alternatives considered

- **Keys alone as the lock.** A late writer at a higher sequence number is not stopped.
- **A `status` column and UPDATEs on a turn.** A late writer overwrites; needs row locks and UPDATE grants.
- **Holding one transaction for the whole turn.** A model call outlasts the user transaction deadline.
- **A trigger to enforce one ending per turn.** Rule T6 forbids business rules in triggers; the unique index does it.

## Revisit when

A second process runs turns for one conversation (the WhatsApp worker, ADR-021); chat retention or deletion is
decided; the lock shows in latency.
