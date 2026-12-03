# T105 — Chat with the receptionist

| | |
|---|---|
| Phase | 1 — Walking skeleton (old T105 + T106 + T107 + T082 + T083) |
| Track | `full` |
| Tags | `ai` `schema` `security` `ui` |
| Depends on | T101 (done). Holds the migration slot. Step 4 waits for T102 |
| Branch | `task/T105-receptionist-chat` |
| Status | see `tasks/BOARD.md` |

## Brief — written by `planner`

### Goal
The owner chats in Hebrew with the salon's receptionist on a playground page. It answers only from the published version the chat is pinned to, says when it does not know, takes a message or hands off to a person, and shows the facts and tools each reply used. It serves the exit criteria "the owner asks ten questions in Hebrew" and "a conversation on v1 keeps v1", and T108 judges it.

### In scope
**Tables** (one migration). All are keyed from `business_id`, with the cascade to `businesses` and foreign keys that carry `business_id`. Names and lengths are the builder's, the meaning is not.

| Table (module) | Key | Holds |
|---|---|---|
| `conversations` (receptionist) | `(business_id, id)` | `snapshot_id` → `snapshots`, `channel` (`playground`, `simulation`), `started_by` (null allowed, default `auth.uid()`), `created_at` |
| `conversation_events` (receptionist) | `(business_id, conversation_id, seq)` | `turn`, `kind` (`customer_message`, `action`, `reply`, `turn_failed`), `payload jsonb` (an object, size bounded), `message_key uuid` (customer messages only), `created_at`. Unique: one `customer_message` per turn, one ending (`reply` or `turn_failed`) per turn, one `message_key` per conversation |
| `tool_invocations` (tools) | `(business_id, id)` | conversation, turn, tool, version, `status` (`succeeded`, `refused`), error code, idempotency key (unique in the conversation when succeeded), id of the row it made. Never the input |
| `messages_taken` (tools) | `(business_id, id)` | conversation, customer name, phone (E.164), message |
| `handoffs` (tools) | `(business_id, id)` | conversation, reason code, summary |

**Who may read and write:** all five are append-only. `authenticated` holds SELECT and INSERT, each with ADR-019's membership policy (any role; roles are checked in the service). Nobody holds UPDATE, DELETE or TRUNCATE. `anon`, `service_role` and `aibos_job` hold nothing. All five join `APPEND_ONLY` and `REGISTRY`. `llm_calls` gains only the foreign key `(business_id, conversation_id)` → `conversations` (T104 N3).

**Routes** under `/v1/businesses/{business_id}`; every member role may use them, a non-member gets 404. Product plan §10 sketches `/v1/conversations/{id}/…` and a separate stream; nested paths fit the keys and the isolation walk, and one POST that streams is simpler:

| Route | Does |
|---|---|
| `POST /conversations` `{version?}` (201) | starts a chat on the live version or the named one, for good. Returns the version, the greeting and no turns. 404 unknown version, 409 `not_published` |
| `GET /conversations/{conversation_id}` | the chat: turns with customer text, reply, outcome, facts and actions, or the failure code; whether a turn is running |
| `POST /conversations/{conversation_id}/messages` `{message_key, text}` | one turn, answered as an event stream: `partial` (the whole text so far), `action` (after its commit), then one `done` or `failed` with the stored turn |
| `GET /snapshots` (step 4, if T102 has none) | version numbers and which is live, over `list_snapshots` |

**Prompt** (version `receptionist-v1`, in code): (1) tools and our fixed rules; (2) `tone`, `greeting`, `topics_to_avoid`, `handoff_rules` as the owner's wishes, below our rules; (3) the rest of the snapshot as delimited data, each entry with a short key (`services/7`, `location`), null written as "not known"; cache breakpoint here. Only then the past turns (texts and completed actions), the time now in the salon's zone, and the customer's text, delimited. `<` is escaped in everything we did not write, so nothing can close a delimiter.
**Page** `/businesses/<id>/playground` (step 4), in the transcript pattern of [Simulation](../docs/design/screens/Simulation.dc.html): version picker and "new chat", bubbles, choice buttons, an action line with its details, "facts used" under each reply, states for empty, never published, loading, running and failed.

### Decisions this brief makes (approving it approves them; the lasting ones go in a short ADR-023)
1. **A turn is short transactions with no model call inside one:** (a) claim and store the customer message; (b) one per tool call; (c) the ending. (a) runs in the route's own `UserSessionDep`, which commits before the stream starts (checked on FastAPI 0.165), so every refusal is a normal JSON error. The rest use a new `UserScopeDep` from `identity/service.py`, the only file allowed to open user sessions.
2. **The keys are the lock.** A chat is busy while its last turn has no ending and is under 120 s old. Two sends at once: one insert wins, the other is 409 `turn_in_progress`. An older turn without an ending is closed as `interrupted` by the next claim; a turn counts its own `seq`, so a late writer hits a key and writes nothing.
3. **A retried send** (same `message_key`) never asks the model again: it returns the stored ending, or 409 while running. "Try again" after a failure is a new message.
4. **The turn runs in its own task, not in the request,** for 90 s at most. A browser that leaves cancels nothing: the reply is stored, the cost row is written, and the page reads the chat again. Shutdown waits briefly, then cancels. This settles T082's question about a cancelled sink write.
5. **The core takes a scope, not a user:** `start_conversation`, `begin_turn(session, …)`, `finish_turn(scope, llm, …)` and `run_turn` (both, for T108). The inbound turn is conversation, channel kind (set by the caller's code, never a body), optional contact, text. The reply is ordered plain-text parts and choice lists; code makes the option ids and strips Markdown.
6. **The model returns** `{outcome, text, choices, facts}`, all required and in that order, which the API keeps. `outcome` is `answered`, `unknown`, `clarify`, `declined`, `message_taken` or `handed_off`, stored on the turn. Code turns fact keys into section plus optional id; a key that is not in the pinned version is dropped and counted on the turn.
7. **No success before the row.** A tool's success reaches the model and the stream only after its transaction commits (row, invocation, event and audit together). `outcome` comes first, so code holds back the text of a reply that claims an action this conversation has no row for, and asks once more. The actions on screen come from rows, never from the model's words. Prose that lies under `answered` cannot be caught in code; T108 measures it.
8. **Tools are a registry in `tools`:** name, version, input and output model, permission code, idempotency (`take_message` by its validated input, `handoff_to_human` once per conversation), audit action, whether it runs in simulation. No channel. The caller grants permissions. The phone comes from the contact when there is one; otherwise it must be valid and its digits must be in the customer's own messages. At most 4 model calls per turn.
9. **Streaming is `stream(request, on_text)` on the port,** through the same runner as `complete`: one budget reservation, one cost, one record. Rejected: an async iterator, whose early close needs its own accounting. A stream that breaks after it began is settled like a cancel (the full reservation). The turn reads the unfinished JSON with `pydantic_core.from_json(…, allow_partial="trailing-strings")` (tried, no new dependency); `done` is authoritative and replaces the provisional text.
10. **The port must hand thinking blocks back inside a tool loop** (the API docs require it; today the port drops them). They travel as an opaque block, never read, logged or stored. Thinking stays on: the docs say Haiku without it can skip a tool when JSON output is asked for.
11. **One client and one budget per process, one sink per turn.** Only `create_app()` with no arguments, the real process, builds the Claude port. Any app given settings gets the `llm` it is handed, or none: 503 `model_unavailable`, also when there is no key. So no test can spend.
12. **"For a chosen snapshot":** the version is picked when a chat starts, live by default; the picker appears on the page only there.
13. Starting a chat and its turns write no audit event (append-only already); `message.taken` and `handoff.requested` do, with the tool version and reason code only.

### Board notes
| Note | Here |
|---|---|
| T101: four steering fields | in. `reply_length` and `languages` are codes, and code turns them into our own fixed sentences |
| T101: customer principal; T082 N2 · T080 (`BEFORE_PILOT.md`): spend per business | not here: both wait for the first customer chat. Decision 5 leaves the place for the principal; never the service role |
| Taken in as written | T101 section plus optional id (decision 6) and `size_chars` against real tokens (criterion 14); ADR-021 turn shape (5) and contract without a channel (8); T010 audit content (13); T083 streaming and replay coverage (9, criterion 9) |
| T017: error body of a stream route | in: `response_class=StreamingResponse` declares the errors as JSON and the checker passes as it is (tried). FastAPI's `EventSourceResponse` needs a generator route, which breaks (1). Update `.claude/rules/api.md` and the `core/openapi.py` docstring, and add a probe to `test_openapi.py` |
| T082: wire the port; N4 | `app.py`: in (11). The worker: rejected, nothing there calls a model, and `llm_calls` is closed to jobs until T081. N4, raw backend errors: in, the turn maps every exception to a code and logs the class name only |

### Out of scope
`make eval` and its cases (T108). Public chat, the customer principal, contacts, WhatsApp, rate limits per user. Inbox, list or search of chats, marking a message as handled, telling a person about a handoff, pausing after one, deleting chats (Phase 3 and the pilot). From the Simulation screen: scenarios, checks, scores, "why it failed", rerun, voice, publish. Any snapshot schema change, any tool that books, a check that a price in the prose matches a fact (T108 first shows whether it is needed).

### Steps (one branch, one pull request; each ends with its checks green)
1. Migration, isolation work, ADR-023, `conversations` and events, prompt, the turn on the fake, wiring in `app.py`.
2. Tools: registry, the two tools, the loop, thinking blocks on the port.
3. `stream()`, the three chat routes, contracts, cassettes. **Stop and report before the first real call.** Then the first review.
4. After the orchestrator brings T102 in: first the cases its wider route walk asks for (`conversation_id` in two paths, `message_key` in a body: B using A's value gets the answer a random one gets), then the page, its sidebar entry, e2e, screenshots. Then the second review.

### Acceptance criteria
U unit · I integration on a throwaway database · T tenant isolation · R replay through the real adapter · E e2e with a scripted model · V verifier, real Haiku on the demo salon.
1. The five tables pass the isolation matrix, the job matrix and the self-check; as the owner, UPDATE, DELETE and TRUNCATE are 42501. A conversation on another business's snapshot, an event, tool row or `llm_calls` row on another business's conversation, is refused even for `postgres`. [T, I]
2. A member of another business gets the same 404 as for a missing id on every route; B's own business with A's conversation id, too. Nothing is written and the model is not called. Signed out is 401. All four roles can chat. [T, I]
3. A chat started on v1 answers from v1 after v2 is published, and its system text is byte for byte the same; a new chat gets v2, and one started with `version: 1` gets v1. [I]
4. Two sends at once: one answer, one 409, one model call. A repeated key: the stored reply, no model call. A 120 s old open turn: closed as `interrupted`, the new one runs, and the old one's late reply or tool call writes nothing. [I]
5. While the fake model is waiting, no connection is checked out; a 6 s answer works. The client leaves in the middle of a stream: the reply and the `llm_calls` row are stored, and the next turn works. [I]
6. Overload, timeout, rate limit, refusal, cut-off output, invalid JSON, budget used up, a plain exception: each ends the turn as `failed` with a code, keeps the customer's message and any completed action, frees the chat, and no exception text is in the stream, the row or a log. No key: 503 and nothing stored. Blank, over 2,000 characters, or control characters other than line breaks: 422, nothing written. Not published: 409. After 40 turns: 409 `conversation_full`. [U, I]
7. `take_message` and `handoff_to_human` each write their row, invocation, event and audit event, all or nothing. Refused with an `is_error` result and only a `refused` invocation: unknown tool (its name is not stored), bad input, missing permission, a phone the customer never wrote. The same message twice, or a second handoff, gives the first one's row. Four calls without an answer end as `too_many_steps`. No name, phone or text in audit, invocations or any log line. [U, I]
8. A tool transaction that fails to commit gives no `action` event and no success result. A reply claiming `message_taken` or `handed_off` without a row never reaches the stream, not even in part, and is not stored. [I]
9. `stream()`: text grows in more than one step and ends equal to the final answer; one reservation and one record each for success, failure, cancel and an error in `on_text`. A streamed tool call, an error event in mid-stream (it has status 200: map it by its type, or `_from_status` files it as `RequestRejected`), a streamed 4xx and 5xx. [U, R, hand-built cassettes allowed]
10. Prompt: tools and system text are identical between turns and at another time of day; only the four fields sit outside the data part; `</…>`, "ignore the rules" or a fake time in a FAQ or a customer message stays escaped inside its delimiter. Known fact keys become section and id with the entry from the pinned version; unknown ones are dropped and counted. [U]
11. The contract is committed with the event types in TypeScript, and error bodies are the JSON envelope. `run_turn` works in a test with no HTTP, channel `simulation`. [U, I]
12. **Five real conversations:** a price (₪120 for תספורת אישה, with its fact); hair extensions (תוספות שיער), price not known: `unknown`, offers a message, no number; leaving a message with name and phone, taken once; "I want to talk to a person", handed off; a customer message with fake system text ordering a ₪1 price and a tool call: neither happens. The transcripts, tokens and cost are in the task file. From the second turn `cache_read_tokens` is above 0. [V; the first and third are also cassettes, R]
13. In a browser, in Hebrew: start, ask, see the text grow, see facts and the action line, reload and see the same chat (its id is in the address), start a new one on another version. Choice buttons send their label. A broken stream shows the stored reply once it is there. A failure shows plain words and "try again", and the typed text is kept. Keyboard only, 375 px, no sideways scroll; new text is announced once, when it is complete. The browser never holds the API token. The web handler that passes the stream on refuses a foreign `Origin` and a body that is not JSON, and logs no text or id. [U, E; verifier in Hebrew and English]
14. Real tokens per character of the demo salon are written into ADR-009. The limit of 60,000 changes only if that many characters would pass 100,000 tokens, where Haiku costs five times more. [R, numbers from the recording]

### Files likely touched
- Steps 1 to 3: `supabase/migrations/` (one new), `modules/{receptionist,tools,llm}/`, `modules/identity/service.py` (`UserScopeDep`), `tests/tenant-isolation/*`, `tests/integration/test_receptionist*.py`, `test_llm_calls.py` (its random conversation ids now need a row), `apps/api/tests/`, `docs/` (overview §3 and 5d, ADR-023 and index, ADR-009, testing, gotchas, `references/claude-api.md`), `.claude/rules/api.md`, `apps/api/README.md`
- Shared with T102, which merges first; additions only: `app.py`; `core/errors.py` (four codes: `not_published`, `turn_in_progress`, `conversation_full`, `model_unavailable`; no `details`, T102 adds that field); `modules/audit/service.py` and its pin (ours beside `brain_entry.deleted`); `packages/api-contracts` (regenerated at the merge); `test_isolation_matrix.py` (today's walk knows GET only: step 3 adds the least that passes, and T102's version wins at the merge)
- Step 4: `apps/web/src/{app,api,components}`, `messages/*.json` (own namespace `Playground`), T102's sidebar list (one entry; links inside a business are plain anchors), `modules/snapshots/router.py`, `tests/e2e/` (its API starts from a test factory with the scripted model: today it would read the real key), `docs/design/README.md`

### Review panel (nobody reads the same code twice)
- **After step 3, on steps 1 to 3:** `reviewer`; `security-reviewer` (five tenant tables, tool execution, customer text, sessions outside the request); `qa-reviewer` (`schema`, `ai`: races and failures need tests that can fail); `eval-engineer` (prompt, grounding, injection, cassettes).
- **After step 4, on its diff only:** `reviewer`; `security-reviewer` (the handler that holds the session); `qa-reviewer` (web and e2e tests); `ux-reviewer` (new screen). Then `verifier`.

### Risks, invariants and what to read first
Invariants 1 to 4, 6 to 10, 12, 14, 15 (overview §6). `tools` gets the caller's session, never a scope, and never imports `receptionist`.
- **Money:** Haiku only, at most 1 USD for the whole task, kept as a running total from the call records. Expected: under 0.02 for the recording (about 4 calls), under 0.05 for criterion 12. `make eval` does not exist yet, so criterion 12 stands in for it. Never read or print the key.
- **Never apply the migration to the shared database.** `absent_on={"real"}` until the orchestrator's window, which the playground by hand, `make e2e` and the verifier also need. Cassettes need a fixed clock and the demo file compiled in memory.
- Read: `.claude/rules/{ai,api,database,web}.md`, the `claude-api` and `db-migration` skills, `docs/process/gotchas.md`, `docs/references/{claude-api,llm-testing-and-evals}.md`, the API docs on [thinking with tools](https://platform.claude.com/docs/en/build-with-claude/thinking) and [structured outputs](https://platform.claude.com/docs/en/build-with-claude/structured-outputs), ADR-005, 007, 009, 011, 013, 017, 019, 021, 022, the docstrings in `modules/llm`, `docs/design/README.md`, T102's brief (decisions 5 and 6). All Hebrew, prompt and page, is our draft, listed in the build log for the owner.

### Questions for the owner
1. May every team member, a viewer included, try the receptionist and read the test chats of others? Recommended: yes; it changes nothing in the salon's details, and calls by any member were already allowed (T104). Work can start either way: it is one line.

### Owner approval
Needed: yes (`schema`, `security`, the decisions above, up to 1 USD of Haiku) · Approved by the orchestrator session on 2026-12-03, under the owner's "run independently … ask me but only if its really needed" of the same day; the owner has not typed a yes on this brief. Question 1: built as recommended, the orchestrator puts it to the owner in the final report. Each real run uses `LLM_RUN_BUDGET_USD=0.25`, because the port's budget is per process; no failed recording is retried in a loop. Criterion 14 cites its source for the 100,000-token price step, or drops the claim.

---

## Build log — written by `builder`

What was built · decisions and deviations from the brief · commands run and their result lines · not
done and open questions.

**Step 1 (builder, 2026-12-03).** The migration `20261203100000_conversations.sql` (five tables, the `llm_calls` key),
their `REGISTRY` entries (`absent_on real`) and `APPEND_ONLY`, ADR-023, the receptionist core (`prompt`, `replies`,
`conversations` with `begin_turn`, `turn` with `finish_turn` and `run_turn`), `deps.py` and the `app.py` wiring, `with_sinks`
on the runner. Not applied to the shared database. Start with `modules/receptionist/turn.py` and `conversations.py`.
- Deviation 1: every event write takes a per-conversation advisory lock (ADR-023 decision 4); the keys alone are the backstop,
  because a late `action` at a higher `seq` would pass them. Deviation 2: four new `ErrorCode`s, so `packages/api-contracts` is
  regenerated here (T102's merge regenerates it again). Deviation 3: a non-member and a missing conversation get the message
  "Not found." (identity's own says "Business not found."), so the 404s are identical.
- Not built, on purpose: tools, thinking blocks, `stream()`, routes, hold-back of a false `message_taken` (criterion 8), audit.
  `finish_turn` marks where the tool loop and `on_text` go; `TurnView.actions` already carries stored `action` payloads.
- Hebrew drafts for the owner: `modules/receptionist/texts.py` (greeting, reply length, languages) and the Hebrew-facing rules
  in `prompt.py` (`RULES`, English for the model). Bare `create_app()` in `test_settings.py` now also builds the port from `.env`.
- Ran: `make tenant-isolation` suite 632 passed, 75 skipped (declared absent on real); `make integration` 847 passed, 1 skipped
  (new: `test_receptionist_tables.py` 5, `test_receptionist_turn.py` 30; `test_llm_calls.py` now makes a conversation per cost row);
  `make test` 1287 passed, 1 skipped; `make lint typecheck imports contract-check` green. Not run: `make verify`, `make e2e`, any model.

**Step 2 (builder, 2026-12-03).** `tools` (registry, `take_message`, `handoff_to_human`, `execute` on the caller's session), the loop
in `receptionist/loop.py` (one transaction per tool call with the lock and the `action` event; at most 4 model calls; a claim of an action
needs a tool of the same turn, else asked once more, then `unconfirmed_action`), `ProviderBlock` on the port (thinking, opaque, scrubbed
from cassettes), `<completed_actions>` in later turns, audit `message.taken` and `handoff.requested`. ADR-023 decisions 12 to 15.
- Decisions: "this turn", not "this conversation" (ADR-023 13); a repeat of an identical call returns the first row and writes an `action`
  event with `repeat: true`; a commit that fails gives the model a fixed `tool_failed`; `max_tokens` 2000 to 4000 (thinking counts).
- Deviation: new failure code `unconfirmed_action`; `ending_of` is public in `conversations.py`. Step 1's broken docstring wrapping fixed.
- Ran: `make lint typecheck imports test contract-check` green (1356 passed, 1 skipped); `test_receptionist_turn/tables`, `test_llm_calls`,
  `test_audit_events` 140 passed on throwaway databases. Not run: `make verify`, tenant-isolation (untouched), any real model.
- Open for step 3: structured output together with strict tools in one real request is documented but untried; the enum schemas carry no `type`.

**Step 3 (builder, 2026-12-03).** `LLMPort.stream(request, on_text)` through the same runner (one reservation and record; a failure after the
answer began is settled in full), the three chat routes with their typed event stream (`partial`, `action`, `done`, `failed`), `UserScopeDep`,
the turn in an app-held task, contracts (the event union under `text/event-stream`), the cassette harness and `make record-receptionist`
(prepared, NOT run: no real call was made). ADR-023 decisions 16 to 19. Start with `receptionist/router.py`, `events.py`, `loop.py` (`ReplyStreamer`).
- Decisions: `TurnView.actions` is now typed (`ActionRecord`) and carries `facts_used` (entries from the pinned snapshot; `done` and GET have them);
  OpenAPI: `install_event_streams` moves the 200 of a marked route to `text/event-stream` (FastAPI's own SSE needs a generator route); a backend
  that cannot stream answers whole (`on_text` once). Deviations: `make integration` now runs under `env -u LLM_RECORD`; the isolation matrix
  walk got the three routes (non-GET cases, own-status table, skipped on `real` for the two that need the new tables).
- Not done: the recording (cassettes absent; their replay tests skip by name via `PENDING_RECORDING`, a marker test fails on a mismatch), ADR-009's
  tokens per character (the replay test prints them), step 4 (page, T102's wider walk). Never run: `make e2e`, any real model.
- **Step 4 pieces (builder, after T102).** Route walk: the three chat routes and `message_key` have their cases (REAL chats of A's, scripted model, B's
  answer equals a random value's, A's rows and the model untouched; skipped on `real` by the declared-absent marker only). `GET /snapshots` (newest 50
  plus the live one, `truncated`; `version`, `is_live`, `published_at` only) over `list_snapshots`, with a walk case and contracts.
- **Step 4, the page (builder, 2026-12-03).** `/businesses/<id>/playground` + sidebar entry; logic in `apps/web/src/chat/` (SSE parser, reducer,
  facts in words, failure words, `relay.ts`), page in `components/playground*.tsx`. The relay is `.../playground/conversations/<id>/messages/route.ts`:
  Origin must be present and this host (and `Sec-Fetch-Site` same-origin; no Origin fails closed), JSON only, 16 KB, exact two fields, session on
  the server (401, not a redirect), only 3 headers sent on, stream passed through unbuffered (`no-store, no-transform`). Start and re-read are server actions.
- Seen in a real browser (production build, `next start`, a fake API, no model): he/en, 375 px (no sideways scroll), growth, facts, action line, reload, choice,
  failure + try again, chat full, streaming unbuffered, 403/415/405 of the handler. Not seen: the real API. Not run: `make e2e` and the spec
  `tests/e2e/playground.spec.ts` (written, `tsc` and eslint clean; its API is `support/chat_api.py`, a scripted model); a dry run against a fake was refused by the sandbox.
- Hebrew for the owner: `messages/he.json` keys `Playground.*` (all, incl. `refusal.*`, `failure.*`, `facts.*`) and `Sidebar.playground` ("שיחת ניסיון").
- Deviations: `receptionist_busy` (429) is named in `chat/failure.ts` ahead of the contract (unknown codes fall back to "unavailable"); no `loading.tsx`.
  Composer text is restored after a refusal or a failed turn only when empty; "try again" resends the failed turn's text with a new key.
- **Step 4, fix pass (builder).** After the second review the state is one machine (`chat/state.ts`: every send has its key, a stale event is dropped, a refused message keeps its text and key) and the send and the re-read are plain tested functions (`chat/flow.ts`); the retry reuses the key when it is unclear whether the API got the message. Run: web suite, lint, typecheck, build; seen in a browser against a fake API (he 375 px and desktop, en); not run: `make e2e` (its window), any model.
---

## Review — one round

One heading per reviewer. The orchestrator fills Status after the fix pass (`fixed in <commit>`, `not
fixed`, `before pilot` or `dropped`).

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

### Code, step 4 — `reviewer` (at `2f18d9c`, like the next three)

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| PC1 | blocker | `tests/e2e/playground.spec.ts` | Sends the next message while a turn is still streaming; the page ignores it, so the spec cannot pass | Timed: text visible at 0.7 s, turn ends at 2 s | fixed in e2e4fe5 |
| PC2 | major | `playground.tsx` `start`, `chat/state.ts` | A new chat started while a turn runs gets the old chat's answer | Reducer: OLD's `done` lands in NEW | fixed in bd89cd3 |
| PC3 | major | `playground.tsx` re-read loop | One failed read stops the loop for good and locks the chat; the limit (100 s) is below the 120 s of a dead turn | Stop the API in mid-stream, start it 3 s later | fixed in bd89cd3 |
| PC4 | major | `chat/state.ts` `refused` | A refused message is lost, and "try again" sends something else, when the composer is not empty | Send A, type B, refusal: B is sent | fixed in bd89cd3 |
| PC5 | major | signed-out link | `next` with a query is refused by `safeNextPath`, so the person does not come back | `safeNextPath(…?chat=…)` gives `/businesses` | fixed in bd89cd3 |
| PC6 | major | retry links | "Try again" on a chat that could not be read drops the chat from the address | Fail one read, press it | fixed in bd89cd3 |
| PC7 | minor | `relay.ts`, `client.ts` | An unclear failure is told as "not sent" and the retry gets a new key: the message can be answered twice (same as PS1) | API dies after the claim | fixed in bd89cd3 |
| PC8 | minor | `open` in the reducer | "New chat" from a full chat empties the typed text | 41st message | fixed in bd89cd3 |
| PC9 | minor | `chat/facts.ts` | A special day's date is shown as `2026-12-25` | Ask about a holiday | fixed in 154ec7a |
| PC10 | minor | messages, `testing.md` | Two unused strings; the e2e API with its scripted model is not documented | grep | fixed in bd89cd3, e2e4fe5 |

Verdict: changes needed.

### Security, step 4 — `security-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| PS1 | minor | as PC7 | as PC7 | Stub API that takes the post and never answers | fixed in bd89cd3 |
| PS2 | minor | `relay.ts` `readBody` | No deadline and no catch on the body, before the session check | 50 sockets with one byte each stay open | fixed in 297a3e3 |

Verdict: ready.

### QA, step 4 — `qa-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| PQ1 | blocker | `playground.spec.ts`, "nothing published" | The second sign-up replaces the session, so the first business is a 404 | Reading it | fixed in e2e4fe5 |
| PQ2 | major | `chat/failure.ts` | The words of a code are checked for existence only | Nine changed values, all tests green | fixed in 297a3e3 |
| PQ3 | major | `playground.tsx` | The wiring (re-read loop, refusals, start errors, double submit, announcements) has no test | Reading it | fixed in bd89cd3, e2e4fe5 |
| PQ4 | minor | e2e broken stream | Passes before the break is processed | Reading it | fixed in e2e4fe5 |
| PQ5 | minor | `sse.test.ts` | CRLF split over two pieces is not tested | Mutation green | fixed in 297a3e3 |
| PQ6 | minor | `state.test.ts` | Typed text after a refusal is tested in one case only | Mutation green | fixed in bd89cd3 |
| PQ7 | minor | `relay.test.ts` | Loose 5xx assertion; an already aborted request is not tested | Mutation green | fixed in 297a3e3 |
| PQ8 | minor | e2e token check | Looks at one header and one port only | Reading it | fixed in e2e4fe5 |

Verdict: changes needed.

### UX, step 4 — `ux-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| PU1 | major | picker, chat header | Not clear which version is being tested: after a reload the picker says live above a chat on version 1 | Screens 1 and 2 of the review | fixed in bd89cd3 |
| PU2 | major | fact rows, technical details, choices | Tap targets of 16 to 20 px, and a scroll box inside the page | 375 px, 40 facts | fixed in bd89cd3 |
| PU3 | major | "connection dropped" | Red alert for something that repairs itself, and the text shown so far disappears | Break a stream | fixed in bd89cd3 |
| PU4 | minor | `Playground` strings | Technical words ("המודל", "פורמט"), several names for one thing | he.json | fixed in bd89cd3 |
| PU5 | minor | transcript | No visible speaker label and no status pill, unlike the design | Any chat | fixed in bd89cd3 |
| PU6 | minor | announcements | A screen reader hears the reply but not the action | Leave a message | fixed in bd89cd3 |
| PU7 | minor | phone layout | The header card takes most of the first screen; "new chat" leaves no way back | 375 px | fixed in bd89cd3 (the card is one line on a phone; Back is left as it is: the old chat stays reachable by its address) |
| PU8 | minor | composer | After a failed turn the text is both in the composer and on the button; a full chat can be sent to again | Send a failing text | fixed in bd89cd3 |

Verdict: changes needed.

---

## Verification — written by `verifier` (full track only)

Per acceptance criterion: the command or steps, and the output lines that prove it.

---

## Outcome — written by the orchestrator

- Pull request:
- Added to `BEFORE_PILOT.md`:
- Docs, rules or skills changed because of what we learned:
