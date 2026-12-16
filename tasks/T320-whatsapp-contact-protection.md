# T320 — One customer cannot silence the salon (per-contact WhatsApp protection)

| | |
|---|---|
| Phase | 3 (Receptionist that books, on WhatsApp) |
| Track | `full` |
| Tags | `ai` `security` |
| Depends on | T315 (merged), T324 (merged; both change the worker's turn) |
| Branch | `task/T320-whatsapp-contact-protection` |
| Status | see `tasks/BOARD.md` |

## Brief — written by `planner`

**No migration, no new index** (checked): the counts use `channel_messages_contact_idx`, `conversations_contact_idx` and `llm_calls (business_id, created_at)`, under the contact's advisory lock. Source of scope: the [protection plan](../docs/plan/whatsapp-protection-plan.md) §3–§6 (approved; O2, O3, O5 decided). Where this brief departs from it, Q1–Q5 say so.

### Questions for the owner (work starts on each recommendation; an answer changes one string or one default)
- **Q1 `/flood` length.** At the approved defaults a line every 2 s gets about 12 turns per 10 minutes: about 36 turns and 56 parts in 30 minutes (each of the 20 voice notes adds a line), so the stop and the polite line come at about minute 32–35, not within 30. **Rec:** `/flood` sends until the contact line arrives, then 2 minutes more to show the silence, at most 45 minutes; `/flood MINUTES` sets another length.
- **Q2 Check 7 (repeated text) would silence a real "כן"**: two yes/no questions in a row, answered "כן" twice within 10 minutes. **Rec:** check 7 applies only to typed text of at least 20 characters, never to a tap or a bare number.
- **Q3 The O3 line.** "אלייך" addresses a woman only, and "אעביר אותן לצוות" promises a handoff that nothing does before T309. **Rec:** "קיבלתי את ההודעות שלך ואעביר אותן לצוות. נחזור אליך בהקדם." ("אליך" reads for anyone); the promise stays, since the messages are stored and T309 shows them.
- **Q4** T324's out-of-scope list named "a per-contact booking cap (T320)"; neither the plan nor this row has one. **Rec:** not in T320.
- **Q5** Plan §3 joins adjacent text messages before applying the ceiling. Measured (step 1): no recorded reply needs it; the only join it would make is her answer with the voice-note line, which changes what she sends and the eval's `fixed_line` check. **Rec:** leave joining out.

### Goal
A customer who floods the salon's WhatsApp is slowed, then gets one polite line and silence, at most 61 outbound parts and 25 % of the business's daily cap in a rolling 24 h, while every other customer is still answered and a fast real customer is never slowed. It closes the hole where one contact spends the whole cap and silences the salon for a day, before Phase 3's "books on WhatsApp" meets a real phone.

### In scope
- **`protect(...) -> Decision`**, a pure function in a new `channels/protect.py`: counts and times in; `allow`, `wait(seconds)`, `stop(code, notify)` or `duplicate` out. Order: business cap (check 2, exists), contact spend share (3), outbound parts (4), replies (5), turns in the short window (6, a wait, never a stop), repeated text (7). Stops are checked before the wait.
- **Where it sits in `turn._claim`**: after the contact lock, the open-turn wait, `read_unanswered`, the quiet gap, the window split, the chat choice, the `late` skip, the fold and the `if not batch` window-closed record; before the non-text branch (`if not folded.text`) and `begin_turn_as_job`. Today's business-cap block moves into it as check 2, so a voice note is now counted and capped (plan check 8). A stop is a `closed(...)` turn `turn_failed {code, notify}`, which takes the messages once (the inbox already reads a non-`interrupted` failure as answered); `notify` is true only when this contact got no contact line in the last 24 h, in any of its chats. A duplicate is a silent closed turn with code `duplicate`.
- **The wait**: `_claim` returns `_Wait(seconds)`, the time until the oldest counted turn leaves the window by the DB clock (at least 1 s), and `run_whatsapp_turn` calls `deps.defer(seconds)`, which is `enqueue_once` with `turn_lock_name`: one waiting job per contact. A message that arrives meanwhile joins that job (nothing written); if the webhook queued a job while this one ran, `defer` writes nothing and that job checks again. Either way nothing is lost and the wait ends with no new message.
- **The counts**, read under the lock by the DB clock (as `_SPENT` and the quiet gap are), each filtered by `business_id` and `contact_id`: parts = the contact's outbound rows in 24 h whose status is not `failed`; replies = their distinct (conversation, turn); turns = the contact's turns in the window that answered (a model turn or a fixed line; silent records do not count); spend = `llm_calls` of the contact's chats in 24 h. Check 4 stops when `parts + ceiling > max_parts`. Only the contact line may pass `max_parts`, by one, once per 24 h; every other fixed line (non-text, the cap line, the apology) is sent only inside the headroom.
- **The per-reply ceiling** at delivery (`deliver_turn` / `_outgoing`): a reply that renders to more than `ceiling` parts is not sent; the one-part `FAILURE` apology goes instead and the audit code is `reply_too_many_parts`. Recovery renders the same, so a retry sends the same.
- **The contact line**, `CONTACT_LIMIT` (`he`, `en`) in `receptionist/whatsapp_texts.py`, the drafts file every fixed customer line lives in (no string at the call site): `he` is O3 as adjusted by Q3, `en` our draft; the language is picked as for the other lines.
- **Turn codes** `contact_budget`, `contact_parts`, `contact_cap`, `duplicate` added to `receptionist.models.FailureCode` (`turn_views` validates that Literal, so a code must exist before one is written); `make contracts`; `apps/web/src/chat/failure.ts` maps `contact_*` to `budget` and `duplicate` to `refused` (existing words; no new web string). Rejected, simpler: reuse `budget_exhausted` with a sub-field. The plan names the codes, and T309 needs them apart.
- **Audit**: every stop and every throttle wait writes `channel.message_skipped` with `reason` = the code, the counts and the contact id; never text, phone or BSUID (nor in the log line).
- **Settings** (`core/settings.py`, bounded; commented in `.env.example`; the worker's `configure` passes them through `TurnDeps`): `WHATSAPP_CONTACT_SPEND_SHARE` 0.25, `WHATSAPP_CONTACT_PARTS_PER_DAY` 60, `WHATSAPP_CONTACT_REPLIES_PER_DAY` 40, `WHATSAPP_CONTACT_TURNS_PER_WINDOW` 12, `WHATSAPP_CONTACT_WINDOW_SECONDS` 600, `WHATSAPP_REPLY_MAX_PARTS` 4.
- **Simulator** (`scripts/whatsapp_sim.py`): `/flood [MINUTES]` floods in the background from a NEW simulated customer (its own WhatsApp id): a line every 2 s plus 20 voice notes spread over the run, ending as Q1 says. You go on chatting as yourself. It prints one short line per reply to the flooder, then a summary: turns, replies, parts, contact lines, and the flooder's model spend (read only, through the `/newchat` local-only path). `/fast`: another new customer plays a scripted 12-turn booking, answering 5–10 s after each reply and tapping her first offered time; it prints each reply's delay. Runbook rows for both, and a note that a day's limits apply to your own customer too (`--user-id` makes a new one).
- **Eval** (`scripts/whatsapp_evals.py`, `whatsapp.he.yaml`): a case key `pace_seconds` (between batches the harness moves the contact's stored rows and the case clock back by it, so the 10-minute window sees the pace); a wait or a stop becomes a finding `limited`, not an assertion crash; two cases, `wa-fast-booking-twelve-turns` (pace 20 s, books) and `wa-long-conversation-twenty-five-turns` (pace 60 s, relevant questions, never limited).

### Out of scope
Check 1 and blocking (T321); the handoff with the line (T309, O2); Meta's `pricing` (T322); the platform cap and the other paid paths (T323); any webhook change, or a rate limit in front of it (T318 N4); a booking cap (Q4); text joining (Q5); owner-set thresholds, any screen, automatic blocks; prompt or RULES changes; `simulation` (it does not run this turn); re-recording a cassette, or writing the WhatsApp baseline (BEFORE_PILOT T324: the next RULES change); a migration.

### Steps (each a commit, the touched checks green)
1. **Measure.** A unit test, `apps/api/tests/test_channels_parts.py` (no stack), renders every final `TurnOutput` in `tests/integration/cassettes/{receptionist,whatsapp,simulation}` through `build_reply` and `render_reply`, with and without the non-text line, and fails if any reaches the ceiling. Planner's count: 100 replies, every one 1 part (2 with the line), longest text 249 characters. The structural maximum is 3 (text over 1,024 characters + choices + the line), so the default of 4 stands. If the builder's count differs, set the default above the largest seen, from the data, and record it in the build log.
2. `protect.py` and the settings, with unit tests.
3. The claim: counts, codes, the contact line, the contract and web map; integration and tenant-isolation tests.
4. The ceiling at delivery.
5. Eval `pace_seconds`, the two cases, the Haiku run.
6. `/flood`, `/fast`, the runbook; the owner's try.

### Acceptance criteria (U unit · I integration on the stack · T tenant isolation · E eval on Haiku · S simulator, by the owner)
1. U: step 1's test passes at the default ceiling; `test_whatsapp_cassettes`, `test_receptionist_cassettes` and `test_simulation_cassettes` pass unchanged (no new recording).
2. I: 20 concurrent `run_whatsapp_turn` jobs for one contact, each after a new message: no 10-minute window holds more model turns than the limit, and every message is taken exactly once.
3. I: a webhook body sent again adds no turn, no `llm_calls` row and no outbound row (regression).
4. I+E: **fast legitimate booking**, 12 turns, the customer answering 5–10 s after each reply, taps included: no turn waits, every message is answered, the booking is confirmed.
5. I: **fast customer over the line**, 15 turns in 10 minutes: turns 13–15 wait, each no longer than until the window frees; the waiting job runs with no new message; every provider id is in exactly one turn's `sources`; the last reply answers the last message.
6. I: **flood**, 30 virtual minutes in steps (store a step's messages, run the job, age the rows), a line every 2 s plus 20 voice notes, scripted model: no 10-minute window holds more than 12 turns; every message is taken once; then the contact line once, and silence; at most 61 non-failed outbound rows and at most the spend share in `llm_calls` for that contact; a second contact of the same business, writing every minute, is answered every time with no wait.
7. I: replies of 3 parts each stop the contact on check 4 before check 5, at most 61 rows; a stored reply over the ceiling sends one apology part and audits `reply_too_many_parts`.
8. I: 40 replies in 24 h, then the contact line once, then nothing until the oldest counted reply is 24 h old; then she answers again.
9. I: a contact whose spend reaches 25 % of the cap gets the line once; a second contact is still answered.
10. I: 20 voice notes in a burst: no model call, one fixed line; voice notes after a stop: nothing; at the business cap a voice note gets the cap line (once per chat per day), not the non-text line.
11. I: the same text of 20 characters or more, again within 10 minutes of a sent reply: no model call, no reply, the messages taken (`duplicate`); after 10 minutes it is answered; "כן" twice and a repeated tap are answered both times (Q2).
12. I+E: a scripted 25-turn conversation at a 60 s pace is never limited.
13. I: every stop and wait has its code in the audit event; the captured logs and the audit payloads hold no customer text, phone or BSUID.
14. I: no mix of fixed lines (non-text, cap, apology, contact) takes a contact past `max_parts + 1` non-failed outbound rows in 24 h.
15. T: business A's contact stopped at every cap; a contact of business B with the same BSUID is answered, and B's counts never include A's rows.
16. U: each default is a setting, and a value out of bounds fails at load; an English customer gets the `en` line.
17. `make contract-check` and the web typecheck pass with the new codes; `make verify` is green.
18. E: `make eval EVAL_ARGS="--set whatsapp"`: the two new cases pass in 3 of 3 runs, and no other case does worse than in `eval-20261214-230741`.
19. S: `make whatsapp-sim`, `/flood`: slowed batches, one polite line, silence, while you are answered normally; the summary shows at most 61 parts and the flooder's spend. `/fast` books, with every reply delay at most 30 s. The transcript goes in `tasks/evidence/T320/`.

### Files likely touched
- `apps/api/src/aibos_api/modules/channels/{protect.py (new),turn.py,__init__.py}`, `apps/api/src/aibos_api/modules/receptionist/{whatsapp_texts.py,models.py}`, `apps/api/src/aibos_api/core/settings.py`, `.env.example`, `apps/workers/src/aibos_workers/whatsapp.py`
- `packages/api-contracts/*` (generated) and `apps/web/src/chat/failure.ts` + its test: outside the row's area list, as `scripts/` is
- `scripts/whatsapp_sim.py`, `scripts/whatsapp_evals.py`, `packages/eval-datasets/{whatsapp.he.yaml,README.md}`, `docs/runbooks/whatsapp-simulator.md`
- `apps/api/tests/{test_channels_parts.py,test_channels_protect.py}` (new), `apps/api/tests/test_channels_turn.py`, `tests/integration/test_whatsapp_protection.py` (new), `tests/integration/{test_whatsapp_turn.py,test_whatsapp_sim.py}`, `tests/tenant-isolation/test_webhook_isolation.py`

### Tests
- Unit: `protect` at limit −1, limit and limit +1 of each check; stop before wait; the wait's seconds; Q2's rules; the cassette part count; settings bounds; the line in both languages.
- Integration (scripted model, fake port, rows aged as `test_whatsapp_turn.py` does, spend seeded as `llm_calls` rows): criteria 2–14. The flood test steps virtual time and stays under about 60 s of wall time. A sim test drives `/flood 1` and `/fast` on lowered limits.
- Tenant isolation: 15. Replay: 1. Eval: 18. Simulator: 19, by the owner.

### Review panel
- `reviewer`: brief met, scope, simplicity, the order inside the claim, the invariants.
- `security-reviewer`: tagged `security`; a stranger's input now decides whether the salon answers: counts filtered by tenant and contact, no PII in audit or logs, the bounds hold.
- `qa-reviewer`: tagged `ai` and `security`; every criterion and unhappy path (none lost, none taken twice, each boundary) has a test that would fail.
- `eval-engineer`: tagged `ai`; the two cases and the pacing harness, that limits never touch a legitimate conversation, the line's Hebrew.

### Risks, invariants and what to read first
- Silencing a real customer (the throttle at exactly 12; Q2) or losing a message during a wait: "unanswered" is derived from `sources`, so prove it per provider id.
- An unknown turn code breaks every read of its chat (`TurnView.failure_code` is a Literal): add the codes before anything writes them.
- A fixed line that slips past the headroom breaks the bound of 61 (criterion 14). The one turn in flight can pass the spend share (accepted in T315).
- After a stop each flood batch is a silent closed turn (about one per 20 s, a new chat every 40 turns): bounded, and T321's block ends it; T309 should group chats by contact (a proposed BEFORE_PILOT entry). After a long wait `SOURCES_PER_TURN` (100) takes the oldest first, as today.
- Invariants 8 (no "booked" line changes), 12 (every model call through `LLMPort`), 15 (`receptionist` imports no channel code: `protect` lives in `channels`, the texts in `receptionist`), 16 (a retried delivery never adds a reply).
- Read first: plan §3–§6; ADR-023 decisions 4 and 11; ADR-031 decisions 4 and 7; ADR-032 decision 6; the docstrings of `turn.py` and `inbox.py`; `docs/process/testing.md` "Testing things that talk to a model"; `docs/process/gotchas.md` (one worker; workers on older code).
- Cost (Haiku only, no recording): the two new cases with `--case` first (about 0.08 USD), then the WhatsApp set at `EVAL_BUDGET_USD=0.50` (about 0.15 USD); the owner's `/flood` about 0.05 USD (capped by the 0.25 share), `/fast` about 0.01 USD.

### Owner approval
Needed: tagged `security`, and Q1–Q5 depart from or add to the approved plan. · Given on: 2026-12-16, with Q1–Q5 as
recommended, and one rule (owner): **every limit is a setting, none a constant in code, because each can change.** That
covers the six settings above and also: the 24 h roll (`WHATSAPP_CONTACT_DAY_SECONDS`, 86400), the repeated-text window
(`WHATSAPP_DUPLICATE_WINDOW_SECONDS`, 600) and its minimum length (`WHATSAPP_DUPLICATE_MIN_CHARS`, 20). Each is bounded
in `core/settings.py`, commented in `.env.example`, passed to `protect` as an argument (a `ProtectionLimits` value built
from settings, never a default inside `protect.py`), and tested with a non-default value. A changed value takes effect on
the worker's next start; changing them per business or without a restart is not in T320 (it needs a table).

---

## Build log — written by `builder`

**Steps 1-3 of 6 (later steps append here; 30 lines at most in all).**
- **1 (`test_channels_parts.py`)**: every recorded final answer through `build_reply` + `render_reply`, with and without the
  non-text line, `he` and `en`. 100 final answers, 5 empty (held back, never sent), 95 replies: all 1 part (2 with the line);
  longest 249 chars; synthetic worst case 3. The default ceiling 4 stands.
- **2 (`channels/protect.py`, settings, `.env.example`)**: pure `protect(ContactCounts, ProtectionLimits)`; the limits have no
  defaults, `limits_from_settings` builds them; nine bounded settings plus a cross-check (`PARTS_PER_DAY >= REPLY_MAX_PARTS`).
- **3 (the claim)**: `TurnDeps.limits` (required; `daily_cap_usd` is gone, the worker builds `limits_from_settings`).
  `read_contact_counts` (one SQL, DB clock, `day_seconds`/`window_seconds` from the limits, every statement filtered by
  business and contact); `protect` runs after the fold and the `if not batch` record, before the non-text branch and
  `begin_turn_as_job`. Stop = closed `turn_failed {code, notify}`; duplicate = silent closed turn; wait = `_Wait` (same
  `defer`/`turn_lock_name` as the quiet gap); audit `channel.message_skipped` per stop/wait/duplicate (code, counts, contact id).
  `CONTACT_LIMIT` (he as Q3, en), `FailureCode` + `failure.ts`/test, `make contracts`, `inbox.typed_by_hand`.
- **Decisions**: duplicate is decided before the wait; the cap line only while one more part fits; `replies` and `turns` exclude
  stop notices (else the contact line would count as a reply and the oldest reply leaving would not lift a limit of 40); a turn
  counts if it ended `reply` or failed in a model way (not interrupted, duplicate, a stop); `last reply` ignores stop turns;
  the late-message `window_closed` audit moved after the wait (a wait takes nothing); 1 s wait floor is a constant.
- **Tests**: `test_whatsapp_protection.py` (17: criteria 2, 4-11, 13, 14, 15 and 12; flood of 33 virtual minutes, first stop at
  minute 31, 9 s wall; each setting read by the SQL with a non-default value), tenant counts test, unit tests. Criterion 3
  is `test_whatsapp_turn.py`'s first test. Two existing tests needed a wider limit (daily cap: share 1; 40-turn chat: window 41).
- **Commands (all green)**: integration `test_whatsapp_{protection,turn,turn_faults,cassettes,sim}`, `test_simulation_cassettes`,
  `test_receptionist_cassettes`: 89 passed, 3 opt-in skips; tenant `test_webhook_isolation`: 6 passed; `pytest apps/api apps/workers
  packages/api-contracts`: 4261 passed; ruff, mypy, `make imports`, `make contract-check`, web `failure.test.ts` (13) + typecheck, prettier, eslint.

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

### Security — `security-reviewer`

### QA — `qa-reviewer`

### AI behaviour — `eval-engineer`

---

## Verification — written by `verifier`

---

## Outcome — written by the orchestrator

- Pull request:
- Added to `BEFORE_PILOT.md`:
- Docs, rules or skills changed because of what we learned:
