---
id: T326
title: She shows "מקליד/ה…" on WhatsApp while she writes: the turn marks the customer's newest message read with Meta's typing indicator before the model runs (best effort, `WHATSAPP_GRAPH_TYPING_SECONDS`; never on a turn that asks no model)
group: phase-3
track: fast
tags:
depends: T318
touches:
status: done
lane:
branch: task/T326-whatsapp-typing
pr: 173
done: 2026-12-17
waits:
spend:
---
# T326 — She shows "typing…" on WhatsApp while she writes

| | |
|---|---|
| Phase | 3 |
| Track | `fast` |
| Tags | — |
| Depends on | T318 |
| Branch | `task/T326-whatsapp-typing` |
| Status | see `tasks/BOARD.md` |

## Brief — written by the orchestrator

### Goal
The owner, chatting from their phone (T318), saw an empty screen for several seconds before each reply (owner,
2026-12-17). When the worker takes a customer's message, her WhatsApp shows the typing indicator until the reply
lands (or 25 s), and the message is marked read (blue ticks), using Meta's Cloud API typing indicator.

### In scope
- Meta's call (docs page `developers.facebook.com/docs/whatsapp/cloud-api/typing-indicators`, read 2026-12-17):
  `POST /<phone number id>/messages` with `messaging_product` "whatsapp", `status` "read", `message_id` the inbound
  wamid, `typing_indicator` `{"type": "text"}`; answer `{"success": true}`. It marks that message read in the same
  call; the indicator ends on our reply or after 25 s. Add it to `docs/references/whatsapp-cloud-api.md`.
- A new `MessagingPort` method (name it, e.g. `show_typing(account, message_id)`) on `GraphMessaging`,
  `fake_graph.py`, `fake.py` and the simulator's adapter (the simulator records it; `make whatsapp-sim` may print one
  dim "מקליד/ה…" line, through i18n-free terminal text as the simulator already does, or nothing).
- `channels/turn.py` `_ask`: before the model runs, call it once for the newest inbound message of the claim (a burst
  folded into one turn gets it on its last message). Best effort: a refusal, an error or a timeout is logged
  (codes only, never the phone, the text or the token) and the turn goes on exactly as today.
- Its own bounded timeout as a setting (`WHATSAPP_GRAPH_TYPING_SECONDS`, default short, e.g. 3, with bounds like
  the other Graph timeouts in `core/settings.py`; owner rule: every limit is a setting).
- Never on a turn that does not call the model: a paused chat (handoff), a blocked contact (T321, decided in `_claim`,
  before `_ask`), a contact-limit wait, a non-text-only turn answered by a fixed line, no model key. `_ask` is reached
  only after those, so putting the call in `_ask` after the `deps.llm is None` check is enough; prove it in tests.

### Out of scope
- Refreshing the indicator for turns longer than 25 s; read receipts for staff replies in "שיחות"; any web change;
  any database change; any prompt change.

### Acceptance criteria
1. A WhatsApp turn that calls the model sends exactly one typing call, for the newest inbound message's provider id,
   before the model call (the fake records the order).
2. A typing call that fails (Graph error, timeout, any exception) does not change the reply: the same reply is sent.
3. No typing call on a paused chat, on a turn with no model key, or on a non-text-only turn.
4. `GraphMessaging` posts the documented body to `/<number id>/messages` with the connection's token (unit test with
   the HTTP mock the Graph adapter's tests already use), honours the timeout setting, and maps a non-2xx to a logged
   refusal, not an exception out of the turn.
5. The setting is bounded and documented; `make verify` (CI) is green.
6. The owner, with `make start-live` and the tunnel, writes "שלום" from their phone and sees the typing indicator
   before her reply (the orchestrator runs this after merge).

### Files likely touched
`apps/api/src/aibos_api/modules/channels/{port,graph,fake_graph,fake,simulator,turn}.py`, `core/settings.py`,
`docs/references/whatsapp-cloud-api.md`, `docs/runbooks/whatsapp-phone.md` (one line), tests under
`apps/api/tests/` and `tests/integration/` beside the existing turn and Graph tests.

### Tests
Unit: the Graph body, URL, auth header, timeout and non-2xx; the setting's bounds. Integration (worker turn with the
fake port): criteria 1–3, with the order of calls.

### Risks, invariants and what to read first
- The cloud session T321 (draft PR #169) also changes `turn.py` (`_claim` only) and `outbox.py`: touch neither
  `_claim` nor `outbox.py`; whoever merges second merges `main` in.
- Every external call is behind the port with a fake. A customer message is data. Log codes, never content.

### Questions for the owner
None. Blue ticks on taking a message: accepted (owner asked to build it, 2026-12-17).

### Owner approval
Not needed (fast, no tag). 2026-12-17: the owner asked for it on the board; a first build was stopped on the owner's word, nothing kept. Not started.

---

## Build log — written by `builder`

Built: `MessagingPort.show_typing(account_id, message_id)`; `GraphMessaging.show_typing` posts Meta's documented body
(`status: read`, `typing_indicator: text`) with the connection's token, its own deadline `WHATSAPP_GRAPH_TYPING_SECONDS`
(default 3, 0.5 to 10, in `.env.example`), answers only `{"success": true}` as accepted, logs codes only. `FakeGraph` serves and
records it (operation `typing`); `FakeMessaging` records `typing` and an ordered `events`; the simulator adapter only keeps it.
`turn.py` `_show_typing`, called in `_ask` after the no-model check and before the calendar and the model: reads the turn's
`sources`, takes the newest SENT message (`taken_ids` is oldest first), one call; every failure (also of the read) is logged
(error class and code) and the turn goes on.

Decisions: no `_claim` change (T321's file part): `_Claim` does not carry the ids, so `_show_typing` reads them from the turn's
first event, one short extra transaction per model turn. `typing_seconds` is a required constructor argument (no limit in
code), so the 8 existing adapter calls in `test_channels_graph.py` gained it. The simulator prints nothing (the brief allowed it).
The turn itself adds no timeout: the adapter's deadline bounds it (a worst case of 3 s before the model on a dead network).

Deviations: none. Docs: reference section, one runbook line. Not changed: `outbox.py`, `_claim`.

Commands (uv 0.12.16 from pip in a scratch dir; the machine had 0.11.32): `pytest apps/api/tests/test_channels_graph.py
apps/api/tests/test_settings.py` 703 passed; `pytest apps packages` 5373 passed, 6 failed and 27 errors, none about this
change (a test that needs `example.invalid`, a worker DB handshake test, and `packages/api-contracts` needing Node 24 and pnpm
install); `make lint` ruff part, `ruff format --check`, `make typecheck` mypy part, `mypy tests/integration`, `make imports`
(26 kept) clean; the pnpm halves of lint and typecheck could not run (Node 22, no `pnpm install`).
NOT RUN: `make integration` (criteria 1 to 3 in `tests/integration/test_whatsapp_typing.py`): no Supabase CLI or Node 24 here,
`make setup` fails; these tests pass `mypy` and `ruff` and are for CI. `make contracts`: no route changed. Not done: criterion 6
(the owner's phone run).

Fix pass (after the review): R1 `FakeMessaging.fail_typing_next` is the typing call's own failure queue, `fail_next` is again
only the sends' (a test guards it). R2 `test_whatsapp_graph.py`: `opened == 2`, `calls == ["typing", "send"]` (three places), and
the first Graph turn test asserts the typing call (number, token, the customer's message id). R3 the simulator's `show_typing`
does nothing. R4 the fake Graph parses the JSON to tell a typing call (a unit test: a text with `"status"` is a send). R5 `turn.py`
reads one row (`_NEWEST_SOURCE`: the turn's first event's `sources` joined to the messages, newest sent first), and the docstring
says what is unbounded. Also checked by grep: no other test counts the Graph port's calls or the token opens during a model
turn (`SecondFails`, `HookedPort`, `fail_next` users and `worker.opened` readers do not see the new call). Still not run here:
`make integration` (no stack); the SQL of `_NEWEST_SOURCE` is run only by CI.

## Review — written by `reviewer`

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| R1 | blocker | `channels/fake.py:104` | `FakeMessaging.show_typing` pops the same `_failures` queue as the sends. Every existing test that scripts `fail_next(code)` before a turn that asks the model now has its failure taken by the typing call, so the send succeeds. CI (`make integration`, group `receptionist` and `rest`) goes red. This also changes what `fail_next` means ("the next send"). | Turn with `fail_next(REFUSED)` → the typing call raises and is logged, then the send goes out: `outbound() == ["1.1:sent:wamid.fake.1"]`, not `["1.1:failed:"]`. Broken: `test_whatsapp_turn.py:513` (refused part) and `:766` (3 params); `test_billing_usage.py:197` (2 params) and `:795` (`{"unknown","failed","sent"} <= statuses` fails); `test_whatsapp_protection.py:758` (`outbound() == ["1.1:failed:"]`) and `:780` (the second LONG is delivered, so the third is a `duplicate`, and `asked() == 2`, not 3). Fix: give typing its own script (for example `fail_typing_next`) and leave `fail_next` for sends. `test_whatsapp_typing.py:111` then uses the new method. | |
| R2 | blocker | `tests/integration/test_whatsapp_graph.py:212,276,279,307` (not in the diff) | Through the Graph adapter, a model turn now makes a `typing` call and opens the sealed token twice: once for typing (`graph.py:321`) and once for the send. Assertions written for one call are not updated. | `test_the_reply_goes_through_graph…`: `worker.opened == 2`, not 1. `test_a_definite_refusal…`: `graph.calls == ["typing", "send"]`, not `["send"]`. `test_a_timeout_or_a_5xx…` (6 params): the same. Update them, and in one Graph turn test assert the typing call (number, bearer, message id). Today no integration test drives `GraphMessaging.show_typing` through a turn. | |
| R3 | minor | `channels/simulator.py:166` | `SimulatorMessaging.typing` keeps every (account, inbound message id) for the life of the `make start` worker. No test reads it (`grep -rn "\.typing" tests apps`: only `FakeMessaging` and `FakeGraph`). Nothing is gained, it only grows, and it keeps provider ids in memory. | Make it a no-op (`return None`). The brief allowed "or nothing". | |
| R4 | minor | `channels/fake_graph.py:158` | The fake decides "typing" by the bytes `b'"status"'` anywhere in the body. A send whose text ends in `"status` encodes as `"\"status"` and is routed to `_typing`. The send is then refused as a malformed typing call (400, code 100, `problems == ["typing"]`). | `httpx.Request(..., json={…"text":{"body":"מה ה\"status"}})`: `b'"status"' in content` is `True` (checked). Parse the JSON and test `"status" in body` (or the absence of `type`). | |
| R5 | minor | `turn.py:1095-1099`; `graph.py:321` vs `:333` | The deadline `WHATSAPP_GRAPH_TYPING_SECONDS` bounds only the HTTP post. The cost before the model is two short transactions per model turn on a real connection: `_show_typing`'s own transaction, which reads EVERY event of the chat (`read_events`, up to 40 turns of payloads) to get one `sources` list, and the token open. Neither has a deadline, so a slow database delays the reply here as well as later. That is not new in kind, and it fits inside 90 s + 10 s < `STALE_TURN_SECONDS` 120. | Acceptable as is, given that `_claim` is off-limits. Worth a line in the build log or a comment saying it is deliberate. A narrower read of the turn's first event, `select payload->'sources' … where turn = :t and kind = 'customer_message'`, avoids loading the whole chat. | |

Checked and sound:
- `_claim` and `outbox.py` are untouched. The `turn.py` diff covers only the import, `_show_typing` and one line in `_ask`.
- The call sits after the `deps.llm is None` return. A paused chat, a window-only batch, every `Stop`, a `Duplicate`, a contact-limit `Wait`, the platform cap for non-text, and a non-text-only batch all return from `_claim` as a closed turn or a `_Wait` before `_ask`. The new tests cover paused, no key, non-text and the contact-limit wait, and each would fail if the call moved into `_claim` or before the key check.
- Every `Exception` from the read, the token source, the adapter, or an `AttributeError` is caught and logged as class plus code. `CancelledError` still propagates (`_gives_up_if_cancelled`). `asyncio.timeout` in the adapter cancels cleanly, so `cancelling()` is 0.
- Newest-id choice: `taken_ids` orders by `provider_timestamp`, so late messages (older) never win over the fresh batch. Test 1 inserts the newest message first, so it tells sent order from stored order.
- The order test's spy on `Model.send` is valid: `CallRunner` calls the instance attribute, and `runner()` is built in `run()`, after the patch.
- Logs: the adapter logs `http_status` and `meta_code`; the turn logs `error` and `code`. No id, text, phone or token appears. The unit test checks the token and the wamid.
- Setting bounds 0.5–10 are in `.env.example` and in the settings test. The Graph unit tests pass locally: `.venv/bin/pytest apps/api/tests/test_channels_graph.py -k typing` gave 9 passed.
- Track: the diff calls the existing token source unchanged. It adds no route, job, migration, prompt or tool, so fast track holds.
- I could not run the integration tests: there is no stack here. R1 and R2 are found by reading the tests against the new call order.

Verdict: changes needed (R1, R2: CI will be red on 17 existing integration cases).

## Outcome

- Pull request #173, merged on CI green at efcdf37 (all ten legs, `e2e` and `verify`); `test_whatsapp_typing.py` (11)
  and `test_whatsapp_graph.py` (26) ran and passed in the integration legs. Criteria 1–5 pass in CI.
- Review: R1, R2 (blockers) and R3–R5 fixed in efcdf37, each checked against its finding by the orchestrator.
- Criterion 6 (the owner's phone) is open on the board's "Waiting on the owner"; whether the typing call has an error
  code of its own on the real number is not verified.
- Built on `claude/nifty-darwin-4r7bgs` (the cloud session's branch), not `task/T326-whatsapp-typing`.
- BEFORE_PILOT: "Typing indicator past 25 seconds" (polish).
