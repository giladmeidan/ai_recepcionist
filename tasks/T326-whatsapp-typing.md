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

## Review — written by `reviewer`

## Outcome
