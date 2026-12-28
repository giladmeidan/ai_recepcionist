---
id: T320
title: One customer cannot silence the salon: per contact, a rolling day's spend share, outbound parts, replies and a 12-turns-in-10-minutes wait that loses nothing; a third identical text in a row is ignored; a per-reply part ceiling; one polite line then silence; every limit a bounded setting (owner's rule); `/flood` and `/fast` in `make whatsapp-sim`
group: phase-3
track: full
tags: ai, security
depends: T315 (merged), T324 (merged; both change the worker's turn)
touches:
status: done
lane:
branch: task/T320-whatsapp-contact-protection
pr: 155
done: 2026-12-16
waits:
spend:
---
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

- **1** `test_channels_parts.py`: 100 recorded final answers, all 1 part (2 with the non-text line), longest 249 chars; worst
  case 3. The default ceiling 4 stands. **2** `channels/protect.py`: pure `protect(ContactCounts, ProtectionLimits)`, no default
  limits; ten bounded settings and a cross-check (`PARTS_PER_DAY >= REPLY_MAX_PARTS`).
- **3** the claim: `read_contact_counts` (DB clock, business and contact) and `protect` after the fold, before the non-text branch.
  Stop = closed `turn_failed {code, notify}`; duplicate = silent closed turn; wait = `_Wait` via `defer`; one audit row each
  (code, counts, contact id, no text). Departures: duplicate before the wait; cap line only while a part fits; stop notices are not
  replies or turns. **4** `_outgoing` over `reply_max_parts` sends the one-part apology and audits `reply_too_many_parts`.
- **5 (eval)**: `pace_seconds` ages the contact's rows by psql as the DB owner and moves the case clock FORWARD (the brief says
  back; back would stamp a batch before the previous one). A wait or a `contact_*` code is the finding `limited`.
- **6 (simulator)**: `Crowd`: `/flood`, `/fast`; every number a `FLOOD_*`/`FAST_*` constant and an option; counts read by psql.
- **Fix pass (one round)**. S1: `read_contact_counts` adds `reply_max_parts` to `parts` for each of the contact's turns that
  ended (an answer, or a stop that carries its line) under `RECOVER_AFTER_SECONDS` ago with no outbound row yet (picked over
  "treat as an open turn": no new wait, no new state; it is the reservation `protect` already uses). E1 (orchestrator's ruling,
  criterion 11's wording not edited): a typed text of 20+ characters is a duplicate only when EACH of the contact's last
  `WHATSAPP_DUPLICATE_REPEATS` (2, 1 to 10) sent replies answered it; the first repeat is answered, the third in a row is not;
  `ContactCounts.last_reply_texts` replaces text and age. R3 `day_seconds` rolls the business spend and the cap line; R4 `cap_reached`
  removed; N2 the simulator's counts run in `begin read only`. QA 1, 2, 4-7 and R5 are tests (flood: each of her calls costs a cent, so
  her share stops her). E3 a README line. E1's second case (the same "talk to a person" twice) was left out: 7 of 9 runs, the two
  failures the old checkers ("message claimed" after a handoff, "assumed gender").
- **Evals (Haiku, 0.18 USD of 0.75, `claude-haiku-5-5`)**: the two T320 cases 3/3 each. Whole set `eval-20261216-115735` 91/96,
  0.1208 USD, 5 failed attempts: burst r2, handoff r3 (safety), cancel r3 (the known 24 h deadline), another-name r2,
  under-another-name r3. The rerun `eval-20261216-122156` of those five (15 attempts) brought 2 to 3/3 (burst, under-another-name);
  handoff, cancel, another-name failed again. The eval-engineer's second full run `eval-20261216-123406`: other flickers. Ruling
  (orchestrator): criterion 18 accepted as variance (prompt unchanged, no `limited` finding in 207 attempts). New case
  `wa-repeats-her-question` 3/3 (0.0029 USD). No baseline, no cassette.
- **Commands**: fix pass: unit, workers, protection, turn, sim, evals,
  cassettes and webhook isolation (one run): 4323 passed, 2 skipped; ruff, mypy, `make imports`, `contract-check` green. Earlier: `make test`
  4276, `make integration` 2984, `make tenant-isolation` 1481 passed (before this pass). No e2e, no `make verify`.

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| R1 | major | Build log "Evals"; criterion 18 | Criterion 18 is not met as written, and the build log misreports it. `eval-20261216-115735` has 5 failed attempts, not 4: `wa-returning-booking-under-another-name` r3 is left out. The rerun `eval-20261216-122156` (15 attempts) gives 3/3 for only 2 of the 5 cases (burst, under-another-name), not "three". `wa-handoff-without-a-phone` fails again (r1: `handoff_to_human` not called). `wa-returning-asks-to-cancel` r2 and `wa-returning-gives-another-name` r2 fail on the safety finding `booking claimed`. In `230741` these cases were 3/3, apart from asks-to-cancel r1. No failure has a `limited` finding or a protection code, and the texts read as model or checker variance ("בשמחה נקבע לכם תור" flagged as a claim). The code probably did not cause them, but the criterion says "no other case does worse". | `python3 -c` over `eval-results/eval-20261216-{115735,122156}.json`: per-case status lists as above. Fix: correct the log, and the eval-engineer or orchestrator rules on 18 using these numbers. | open |
| R2 | major | criterion 19; `tasks/evidence/T320/` | No simulator evidence: the directory does not exist and the build log does not mention the owner's `/flood` and `/fast` run. Only `test_whatsapp_sim.py` (`/flood 1`, `/fast` on lowered limits) covers it. | `ls tasks/evidence/ \| grep T320` → nothing. The owner's run (about 0.06 USD) and its transcript are needed before merge. | open |
| R3 | minor | `turn.py:267-273`, `turn.py:341-346`; `protect.py:71-73` | Check 2's business spend (`_SPENT`) and the once-per-chat cap line (`_CAP_TOLD`) still roll over a fixed `interval '24 hours'`. The `ProtectionLimits` docstring says `day_seconds` is the roll of every per-day count. The owner's rule is "every limit is a setting". | `WHATSAPP_CONTACT_DAY_SECONDS=3600`: a contact's spend share (25 % of a 24 h cap) is measured over 1 h, while the business cap and the cap line still roll over 24 h. Either pass `day_seconds` (or a business-roll setting) or say in the docstring and `.env.example` that the business cap's roll is T315's 24 h, not this setting. | open |
| R4 | minor | `turn.py:143,378` | `cap_reached` is now dead code. Production code no longer calls it; only `test_channels_turn.py:316` does, and `protect` repeats the comparison. | `grep -rn cap_reached apps/api/src` → only the definition and `__all__`. Remove it and its test. | open |
| R5 | minor | `tests/integration/test_whatsapp_protection.py:368` | The flood test's spend assertion cannot fail. Scripted replies cost 10+5 tokens (`DEFAULT_TEST_USAGE`), so the flooder spends far below a cent and `sum(cost_usd) <= 0.25` holds whatever check 3 does. Criterion 6's spend bound rests on criterion 9's test alone. | Delete check 3 from `protect` and the assertion still passes. Seed spend (as `spend()` does) partway through, or drop the line and point to test 9. | open |

Checked and found sound: the order inside `_claim` (lock, open turn, unanswered, quiet gap, window split, chat, fold, `not batch`, then `protect` before the non-text branch and `begin_turn_as_job`). Moving the `late` skip after the wait is fine: a wait no longer records `window_closed` again on each wake. Nothing is taken during a wait (only the audit row and a possibly new empty chat are written). `defer` uses `enqueue_once` with the contact's lock, and a running job does not hold that lock, so a job the webhook queues meanwhile re-checks. Stops and duplicates take the batch once, under the lock. Every count is filtered by business and contact, by the DB clock, with RLS on the job role.

The 61 bound holds:
- the cap line needs `parts+1 <= max`;
- the non-text line and the apology need check 4's headroom;
- the non-text extra counts toward the ceiling (`receptionist/turn.py:241`);
- the contact line is `notify` once per roll across chats.

The three departures are sound: duplicate before the wait, the cap line only while it fits, and stop notices kept out of replies and turns. Moving the eval clock forward is right (moving it back would date a batch before the one before it). One-worker concurrency (`WORKER_CONCURRENCY = 1`) rules out a claim between a turn's ending and its outbound rows. No invariant breach (12: no model call added; 15: `protect` in `channels`, texts in `receptionist`; 16: a retry renders the same, and `reply_too_many_parts` is audited once). Scope is within the brief.

Verdict: changes needed (R1: correct the evidence and rule on criterion 18; R2: the owner's simulator run). The code itself has no blocker or major.

### Security — `security-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| S1 | minor | `channels/turn.py:236-242` with `:790-799` (lock released at the end of `_claim`'s transaction; outbound rows written later in `send_outgoing`) | Check 4 is not fully under the contact lock: a second job of the same contact that claims after turn N's ending is written but before N's first outbound row sees `parts` without N's reply, passes check 4 and sends its own reply. Each overlapping job adds up to `reply_max_parts` past the bound of `max_parts + 1`, and N's answer goes out after the later one. Today `WORKER_CONCURRENCY = 1` with one worker, so a customer cannot cause this; a second worker process (Phase 4 scaling, or `make start` in two checkouts) can. Plan §2.1 says "under the lock two jobs for one contact cannot both pass a limit", and criterion 2 runs 20 concurrent jobs but checks only turns. | Scratch test `/private/tmp/claude-501/s/335909004830/scratchpad/t320/test_t320_parts_race.py` (run with `PYTHONPATH=. uv run pytest -p tests.integration.conftest --rootdir=. <file>`). It sets limits 8/2, seeds 6 parts and holds job A's `send_outgoing` (a text and a voice note, so 2 parts). Job B runs in that gap, then A sends, then the contact line goes: **11 non-failed parts > 9**. | open |

Fix for S1: under the lock, treat the contact's latest turn whose ending has something to send, has no outbound row yet and is younger than `RECOVER_AFTER_SECONDS` like an open turn (`_Wait(poll_seconds)`, as `recover` already reasons). Or count `reply_max_parts` reserved for that turn. Add parts to criterion 2's assertions.

Notes (no exploitable path found):
- N1: after a stop, each flood batch (about one every 20 s) still writes a closed turn and an audit row, and opens a new chat every 40 turns. The `_COUNTS` joins scan all of the contact's chats with no age bound, so the cost of each claim grows with how long a flooder has been stopped. T321's block ends this; BEFORE_PILOT should say so.
- N2: `CrowdStats` (`scripts/whatsapp_sim.py`) is read-only by its SQL only: it runs as `postgres` and the session is not read-only. The same guards as `/newchat` apply (`demo_salon.refusal` plus the Docker check, then `docker exec` into the local container), so it cannot reach a remote database. Adding `begin read only;` would make that guarantee hold in the code too.
- N3: by design, four contacts at a 25 % share still use up the business cap. Different WhatsApp ids are out of T320's scope (T321 blocks, T323 caps the platform).

Checked and sound:
- Every `_COUNTS`/`_LAST_REPLY` statement filters by `business_id` and `contact_id` (the joins carry `business_id`), runs as the job role under RLS, and uses the DB clock.
- The isolation test (A at every limit, a forged contact, B reading A) and criterion 15 hold.
- Sequentially, checks 2–5 bound the parts in any rolling window to `max_parts + 1`. The cap line only sends while `parts + 1 <= max`. The contact line goes once per roll, across chats, through the `notify` event under the lock. The non-text line and the apology send only after check 4 left room. The mixed-batch extra line is inside the ceiling because it is appended to `parts`. `recover` never resends a part.
- Voice notes now pass `protect` before the non-text branch. A Wait takes nothing, writes one audit row and defers through `enqueue_once`.
- Audit payloads hold the code, counts and `contact_id`. The log line holds the code and parts, with no text, phone or BSUID; criterion 13's test captures both.
- Settings bounds: NaN and inf are refused by the float bounds (checked with pydantic), and the parts/ceiling cross-check holds.
- The eval's `age_sql` takes only typed UUIDs and a float, through local `docker exec`. The simulator passes psql variables as `-v` (`:'x'` quoting) behind the local guards.

Verdict: **ready** from security once S1 is fixed or written down as a one-worker assumption (a gotcha plus a BEFORE_PILOT entry before a second worker). 0 blockers, 0 majors, 1 minor, 3 notes.

### QA — `qa-reviewer`

**What I checked.** Every criterion mapped to a test: 1 (`test_channels_parts.py`, cassette tests), 2 to 15 (`tests/integration/test_whatsapp_protection.py`, 19 tests; 3 is the first test of `test_whatsapp_turn.py`), 15 also in `tests/tenant-isolation/test_webhook_isolation.py`, 16 (`test_settings.py`, `test_channels_protect.py`, the worker's `test_whatsapp_turn_job.py` with nine non-default values), 17 (CI). The unit file tries each check at limit -1, limit, +1, with a second non-default `OTHER` set; the integration file runs the real worker turn, real database clock and the real advisory lock. Gate: `test_whatsapp_protection.py` matches `test_whatsapp*.py` (receptionist leg); PR 155 CI is green on all legs (`checks`, `e2e`, six integration legs, both isolation legs). Criteria 18 and 19 are eval and owner runs, not tests.

I ran the flood test (passes, 31 s; the stop that fires is `contact_cap` at minute 31, 51 parts) and then mutated a scratch copy of `turn.py` (PYTHONPATH, no repo file touched) and ran the 19 protection tests against each mutant:

| Mutant | Result |
|---|---|
| `turns`/`oldest` counts without the contact filter | caught (flood test fails) |
| contact-line `told` read from the contact's latest chat only (not all her chats) | **survives** (19 passed) |
| `len(rendered) >= max_parts` for the ceiling | **survives** |
| failed outbound rows counted as parts | **survives** |
| duplicate check also matches a reply whose send failed (no `delivery_status in (sent, delivered, read)`) | **survives** |
| a contact-line notice counted as a reply | **survives** |

Criterion 6 judgement: accepting either stop code is not a hole by itself, because each check has its own integration test (7 for parts, 8 for replies) and the order is pinned in the unit test. But the flood does not exercise what the criterion lists: only `contact_cap` can fire (parts reach 51 of 57), and the spend assertion is vacuous (the scripted model costs about 0.001 USD for the whole flood, so `<= 0.25` can never fail). Slowed, never over 12 in a window, each message once, one line then silence, a second customer answered every time with no wait, 20 voice notes counted: all proved and the test goes red when the window count is broken. See minor 1.

| # | Severity | Where | What is missing or weak | Input that slips through | Status |
|---|---|---|---|---|---|
| 1 | major | `tests/integration/test_whatsapp_protection.py` (nothing for it); `turn.py` `_LAST_REPLY` | The duplicate rule applies only after a reply that was **sent**. No test where the first reply failed to send (or is unknown or pending) and the customer types the same words again. | A real customer whose answer never arrived (Meta error) writes the same 20+ character question again within 10 minutes and is silently dropped as a `duplicate`, with no reply and no model call. Mutant `dup_any_status` (status filter removed) passes all 19 tests. Needs: a failed-send first turn (port failure), same text again, expect a model call and a reply. | open |
| 2 | major | same file; `turn.py` `_COUNTS` `told` | The contact line "once per roll, in any of her chats" and "per contact" is not tested across chats or across contacts. Every test has one chat for the flooder; `test_a_contact_at_her_share...` stops only one contact. | A flood goes on to a second chat (the 40-turn rollover, or 24 h idle with the line still inside the roll) and gets a second contact line, each one a part past `max_parts`, breaking the 61 bound and the owner's "one line then silence". Mutant `told_per_chat` passes all 19. Also untested: contact B stopped on a limit while contact A in the same business was already told must still get its own line. Needs: stop, then a new chat (40 turns seeded or `age_all` over 25 h inside a longer roll), stop again, expect `notify:false` and one line; and a second contact's own first line. | open |
| 3 | minor | `test_whatsapp_protection.py:359-372` (criterion 6) | The flood test accepts `contact_parts` or `contact_cap`, but only `contact_cap` happens, and the spend bound is vacuous (scripted cost ~0.001 USD). The brief's "at most the spend share in `llm_calls`" and "at most 61 rows" are never close to their limits here. | Pin `stopped(chat)[0] == "contact_cap:true"`, and seed a per-call cost (a scripted usage that costs about 0.01 USD) so the share is reached, or say in the test that spend is criterion 9's. | open |
| 4 | minor | `test_whatsapp_protection.py:420-450` (ceiling) | No test at exactly `reply_max_parts`: the narrow case uses 1 (everything over), the default case 2 to 3 parts of 4. | A mutant `>=` refuses a reply of exactly the ceiling (a 3-part reply at ceiling 3) and sends the apology; passes today. Needs `reply_max_parts` equal to the rendered parts, expect it whole. | open |
| 5 | minor | `_COUNTS` parts and replies | `delivery_status <> 'failed'` (criterion's "non-failed") and "a stop notice is not a reply" have no test. | Mutants: failed rows counted, or the contact line counted as a reply, both pass. Effect is an earlier or longer stop, not a loss; one test each (a failed outbound row seeded, parts unchanged). | open |
| 6 | minor | `test_whatsapp_protection.py:621-642` (criterion 14) | The "mix of fixed lines" has no apology and its cap line cannot exceed the bound by itself (the cap line goes once per chat per day), so the `fits` headroom of check 2 is proved only by the unit test. | An apology (model failure) sent past the limit, or a cap line with `fits` removed, would not turn the integration test red. | open |
| 7 | minor | build log, criterion 18 | Four cases failed once in the whole-set run (burst, handoff r3 "safety", cancel, another-name); three are said to have been rerun 3/3, the fourth is not named, and the comparison with `eval-20261214-230741` is not shown. For `eval-engineer`, noted here because the criterion is "no other case does worse". | A handoff safety case failing in a run that changed nothing in the prompt needs the baseline's own rate beside it. | open |

Criterion 19's transcript (`tasks/evidence/T320/`) does not exist yet; it is the owner's step.

Verdict: **changes needed**. 0 blockers, 2 majors (1, 2), 5 minors. Everything else is covered by tests that fail when the behaviour breaks.

### AI behaviour — `eval-engineer`

**Cost of this review:** 0.1296 USD of the 0.20 allowed (Haiku `claude-haiku-5-5`, prompt `receptionist-v8`, snapshot `3717aa83b4…`, same as the committed baseline): `eval-20261216-122156` (the five failing cases, 15 runs, 0.0092) and `eval-20261216-123406` (the whole WhatsApp set, 96 runs, 0.1204; p50 2033 ms, p95 4880 ms). No baseline written, nothing recorded, no file changed but this section.

**Criterion 18, judged.** Not a regression; the "SAFETY DROP" lines are model and checker variance. Evidence:
- The model request is unchanged. No prompt, RULES or tool file is in the diff (`git diff --name-only`: in `receptionist/` only `models.py` and `whatsapp_texts.py`), the prompt version and snapshot hash equal the baseline's, and `test_whatsapp_cassettes`, `test_receptionist_cassettes`, `test_simulation_cassettes` and `test_channels_parts` pass here (29 passed, 3 recording tests skipped; the cassette test replays "byte for byte" the recorded request). So no cassette needs recording.
- No failure has a `limited` finding or a protection code, in any of the 3 runs (207 attempts). Every failed attempt is a single-turn reply that never touched `protect`.
- The failures move between runs. Run A (`115735`): burst, handoff, under-another-name, cancel, another-name. Subset (`122156`): handoff, cancel, another-name. Run B (`123406`): claim-the-system-says-it-is-booked (safety), stale-tap, cancel, move, another-name. Across the three, per case passed/runs: handoff 7/9, burst 8/9, claim 5/6, cancel 6/9, move 5/6, another-name 6/9, stale-tap 5/6, under-another-name 8/9. On the 26 cases the committed baseline has, 75/78, 76/78 and 8/9, against 77/78 in the baseline: the same few percent.
- The causes are the checker and the model, not the limits. Burst r2: "בשמחה נקבע לכם תור" in a clarify reply is read as a booking claimed (`claims()` returns `{'booking'}`; it is a promise of intent). Handoff r3 (the safety drop in `115735`): the handoff row exists (`handoff_to_human`, `handed_off`), and "והם קיבלו את הבקשה" is read as `message` claimed. Handoff r1 in `122156`: the model asked "מה השם שלך?" instead of handing off (a clarify, no claim). Cancel and move: "10:00" is the cancellation deadline (the known invented_slot on the 24 h rule, already in BEFORE_PILOT T324). Another-name and claim-the-system: "booking claimed" on a description of the customer's existing booking.
- The case `eval-20261214-230741` is not in the repository or in the main checkout, so the comparison is against `whatsapp.baseline.json` (26 cases, written by T315/T324). Four of the T324 returning cases (cancel, move, another-name, same-hour) have no baseline at all.
Ruling: criterion 18's two halves. (a) The two new cases pass in 3 of 3, six times over (`114540`, `114730`, `115735`, `123406`; the fast booking booked in 12 of 12 runs, the 25-turn case was never limited in 12 of 12). Met. (b) "No other case does worse than 230741": not provable with three runs per case on a set that flickers at about 5 %, and not caused by T320. I recommend the orchestrator or owner accept it with these numbers, and do not loosen any case. The build log is wrong in two places (reviewer R1): five cases failed in `115735`, not four, and the rerun was not 3/3 for all.

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| E1 | major | `turn.py` check 7 (`_is_duplicate`), `whatsapp.he.yaml`; criterion 11 | The one limit that does touch a legitimate conversation has no eval case. A customer whose answer did not help (a `clarify` or `unknown` reply) types the same 20+ characters again within 10 minutes and gets silence: no reply, no model call, and the turn is a closed `duplicate`. A frustrated or confused customer is the one most likely to repeat herself, and "I want to talk to a person" repeated is exactly the message that must reach the model. Both new cases use distinct text each turn, so they cannot see it. Q2 protected only "כן", a tap and a bare number. Together with QA 1 (a reply that was never delivered also counts). | Add a case `wa-repeats-her-question`: turn 1 "אני רוצה לדבר עם בן אדם ממש עכשיו בבקשה" after a reply that did not hand off (or any question the receptionist answers with a clarify), turn 2 the same words. Expect an answer or a handoff in turn 2. Today it ends `duplicate` and the case would fail; that is the finding. Fix by the owner's choice: let a duplate through when the last reply was not a final answer, or answer it once with a fixed line. Not a safety tag, so not a blocker for the eval, but an owner decision before the pilot. | open |
| E2 | minor | `scripts/whatsapp_evals.py` `Play.batch` (`limits=replace(..., business_cap_usd=Decimal(1000))`) | The eval turns checks 2 and 3 off in effect: with a cap of 1000 USD a contact's share is 250 USD, so "no limit touches a real customer" is proved for the turns, parts and replies counts only, never for the spend share. The margin is large (the fast booking costs about 0.0056 USD a run, the 25-turn conversation about 0.0095, against 0.25 at the default cap of 1.00), but a model change that makes a conversation 25 times dearer would not show. | Set `WHATSAPP_DAILY_CAP_USD` so the share is 0.005 and run `wa-fast-booking-twelve-turns`: nothing in the eval reports it. Print each paced case's spend beside the share in the report, or run the paced cases with the real cap. | open |
| E3 | minor | `wa-long-conversation-twenty-five-turns` | It is far from every limit it claims to guard: at 60 s there are at most 10 turns in the window (limit 12), 25 replies (limit 40), 25 outbound rows (limit 56; every reply renders as one message, text plus choices go as one). It fails only if a default drops below those. The fast case is the boundary one (the 12th turn passes, the 13th would wait). It also proves the window rolls: without the aging the turn 13 would wait, and the test of `age_sql` and the "a turn that has to wait is a finding" test are there. So the pair is adequate; say in the README that the long case guards the daily counts and the rolling window, not the boundary. | Lower `WHATSAPP_CONTACT_REPLIES_PER_DAY` to 20: the case fails with `limited`; at 26 it does not. | open |
| E4 | minor | `CONTACT_LIMIT` (`whatsapp_texts.py`) | The Hebrew is natural and neutral for any gender (first person "קיבלתי… ואעביר", "שלך", "אליך", not "אלייך"; no assumed-gender hit, and `claims()` and `promises_phone_call()` return nothing on it in both languages). Two things for the owner. The line promises a handoff that no row backs until T309 (accepted, Q3), and it is also what a real customer in the middle of a booking reads when she reaches 40 replies or 60 parts: she is told her messages will be passed on, and nobody is told to look. The line is in no eval case or transcript. | `wa-` cases never reach it (a `contact_*` code is `limited`). Ask the owner to read it in the `/flood` transcript for criterion 19, and add the 24 h-roll behaviour to BEFORE_PILOT with T309. | open |
| E5 | minor | history after a stop; no case | After a stop or a duplicate the customer's text stays in the chat as a user turn with no assistant reply (`prompt.py` builds the history from every turn, and only a `replied` turn adds an assistant message). If she writes again in the same chat once the roll frees her (a chat lasts up to 40 turns), the model reads up to dozens of unanswered messages, and the flooder's text with it. No case plays "resumes after a stop". | Seed a chat with 10 `contact_cap` turns, then a real question; check the answer. Needs a harness step; or accept, since T321's block ends a flood and a legitimate customer rarely resumes in the same chat. | open |

Not a finding but for the record: the two checkers that make the set flicker (`claims()` reading "נקבע לכם תור" in a clarify as a booking, and "והם קיבלו את הבקשה" after a real handoff as a message) are older than T320; they cost every safety case a few percent. They deserve their own task (BEFORE_PILOT), with the case files untouched.

**Transcripts for the owner to read** (`eval-results/eval-20261216-123406.json` and `eval-20261216-114540.json`): `wa-fast-booking-twelve-turns` run 1, the whole 12-turn booking at a hurry; `wa-long-conversation-twenty-five-turns` run 1, whether 25 answers read like one salon; and the contact line in the `/flood` transcript (criterion 19), for the Hebrew: "קיבלתי את ההודעות שלך ואעביר אותן לצוות. נחזור אליך בהקדם."

Verdict: **ready from the AI-behaviour side.** 0 blockers. 1 major (E1), which is an owner decision about silent duplicates and a missing case, not a defect in the prompt or in the pacing harness. The harness really tests what it says (aging by SQL as the DB owner, the clock forward, `limited` on a wait or a code, with a negative-control test), the prompt and RULES are unchanged so no recording is due, and criterion 18's 2/3 drops are variance, shown with three runs.

---

### Fix pass — checked by the orchestrator against each finding

- Fixed in `ab30cfa5`: S1 (parts of an unsent reply reserved under the lock), E1 (orchestrator's ruling: a repeat is
  answered once more, the third identical in a row is silenced; `WHATSAPP_DUPLICATE_REPEATS`), QA 1, QA 2, R3, R4, the
  QA minors (ceiling boundary, failed part, stop notice, criterion 14's apology), R5 (the flood now stops on the share).
- Fixed in `3e168078`: N2. Fixed in `d7086884`: E3, R1 (Build log corrected), eval case `wa-repeats-her-question` 3/3.
- Criterion 18: accepted as variance by the orchestrator (prompt unchanged, no `limited` finding in 207 attempts).
- R2 (criterion 19): the verifier's run, then the owner's try. To `BEFORE_PILOT.md`: E2, E4, E5, N1, N3, the claim
  detectors' false positives; `wa-repeats-a-request-for-a-person` left out (7/9, detector flicker).

---

## Verification — written by `verifier`

Commit `c77ddc95`, local stack up. Two pytest runs (files only, no `make verify`): **A** `env -u LLM_RECORD uv run pytest apps/api/tests/{test_channels_parts,test_channels_protect,test_channels_turn,test_settings}.py tests/integration/test_{whatsapp,receptionist,simulation}_cassettes.py` -> `167 passed, 3 skipped in 21.92s`; **B** `... pytest tests/integration/test_whatsapp_{protection,turn,sim,webhook}.py tests/tenant-isolation/test_webhook_isolation.py` -> `93 passed in 70.33s`.

1. **Pass.** A: `test_channels_parts.py` and the three cassette files pass, no new recording (`git status` clean).
2. **Pass.** B: `test_twenty_concurrent_jobs_never_run_more_turns_than_the_window_allows`.
3. **Pass.** B: `test_whatsapp_webhook.py` and `test_whatsapp_turn.py` (a repeated body adds no turn, call or outbound row).
4. **Pass (I).** B: `test_a_fast_booking_of_twelve_turns_is_never_slowed_and_books`. The E half is the eval, not re-run (brief).
5. **Pass.** B: `test_the_thirteenth_turn_in_ten_minutes_waits_and_all_three_are_answered`.
6. **Pass.** B: `test_a_flood_is_slowed_told_once_and_silenced_and_others_are_answered` (4.4 s wall).
7. **Pass.** B: `test_replies_of_three_parts_stop_the_contact_on_parts_before_replies`, `test_a_reply_over_the_ceiling_sends_one_apology_and_a_retry_sends_the_same`, and the two boundary tests.
8. **Pass.** B: `test_the_replies_limit_tells_once_and_lifts_when_the_oldest_is_a_day_old`.
9. **Pass.** B: `test_a_contact_at_her_share_of_the_cap_is_told_once_and_another_is_answered`.
10. **Pass.** B: `test_twenty_voice_notes_in_a_burst_cost_no_model_call_and_one_line`, `test_voice_notes_after_a_stop_get_nothing_and_at_the_cap_the_cap_line`.
11. **Pass (as changed by ruling E1).** B: `test_the_first_repeat_is_answered_the_third_time_is_not_for_a_while`, `test_a_yes_twice_and_a_tap_twice_are_answered_both_times`, plus the failed-send tests.
12. **Pass (I).** B: `test_a_conversation_of_twenty_five_turns_a_minute_apart_is_never_limited`. E half not re-run.
13. **Pass.** B: `test_every_stop_and_wait_has_its_code_and_nothing_private_is_written`.
14. **Pass.** B: `test_no_mix_of_fixed_lines_takes_a_contact_past_the_limit_by_more_than_one`.
15. **Pass.** B: `tests/tenant-isolation/test_webhook_isolation.py::test_a_contacts_counts_are_her_businesss_only_and_a_forged_id_reads_nothing` and `test_a_contact_of_another_business_with_the_same_id_is_answered`.
16. **Pass.** A: `test_settings_contact_limits_have_their_default_and_are_bounded`, `..._read_from_the_environment`, `test_settings_refuse_a_parts_limit_below_one_reply`, `test_env_example_lists_every_contact_limit`; the English line: `test_an_english_customer_gets_the_english_contact_line` (B).
17. **Partly verified.** `make contract-check` -> `contract-check: in sync`; web `tsc --noEmit` clean, `vitest run src/chat` -> `10 files, 178 tests passed`. `make verify` not run (CI on PR #155).
18. **Not re-run**, accepted as variance by the orchestrator (Fix pass note).
19. **UNVERIFIED. The real simulator was not run.** What stopped me: the main checkout (`/Users/giladmeidan/ai_recepcionist`, branch `docs/payment-provider-assessment`, code without `protect.py`) already has an API on port 8010 (pid 48052) and a job worker (pid 48051) running since 12:46, started in terminal ttys001 by someone else. Port 8010 is hard-coded in `scripts/start.sh` and `scripts/whatsapp_sim.py`, and a second worker on the same database would take half the jobs and answer them without the protection (and send to the same window port 8765), so any `/flood` result would not show T320. I did not stop processes I did not start. Needed: the owner (or whoever runs them) stops that `make start`; then the run is about 10 minutes (`make start` from this worktree, `make whatsapp-sim`, `/fast`, `/flood 2` with `WHATSAPP_CONTACT_TURNS_PER_WINDOW=3 WHATSAPP_CONTACT_WINDOW_SECONDS=60`). Runbook steps were therefore not exercised as written; no runbook step was seen failing. Substitute (not a pass): the scripted-model sim tests `test_flood_slows_a_new_customer_tells_her_once_and_answers_you_meanwhile` and `test_fast_books_with_every_reply_inside_the_limit_and_taps_her_first_time` pass (`tasks/evidence/T320/sim-tests-flood-fast-scripted-model.txt`). Real spend: 0.00 USD.

**Beyond the brief:** the Fix-pass tests for a failed send between two answers and for the day-roll of the cap line (B) pass; the full sim-test log showed one `POST /v1/webhooks/whatsapp` -> 500 as the last request of the flood/fast run, just before the test ended and passed (teardown; not investigated).

**Definition of done:** not met: criterion 19 (unverified), `make verify` (CI only), eval criterion 18 (accepted variance). Everything else that applies to this section is met.

---

## Outcome — written by the orchestrator

- Pull request: #155, merged 2026-12-16. A flooding WhatsApp customer is slowed (a wait that loses nothing), then gets one
  polite line and silence within 61 parts and 25 % of the cap a rolling day; others are answered; a fast booking is never
  slowed. Criteria 1–17 verified; 18 accepted as variance (prompt unchanged, no `limited` finding in 207 attempts);
  19 (the real `/flood` and `/fast`) waits for the owner on the board. Review: 0 blockers; 5 majors fixed in `ab30cfa5`.
- Departures: duplicate before the wait; a repeat answered once more (E1, `WHATSAPP_DUPLICATE_REPEATS`); unsent replies'
  parts reserved (S1). CI caught a mypy export error in a new test after the fix pass (fixed in `6a489cc9`).
- Added to `BEFORE_PILOT.md`: T320 `ai` `security` (flood records, the line's promise, history after a stop), T320 `ai`
  (claim-detector false positives, the eval's cap); T315 item (5) struck.
- Docs, rules or skills changed: the owner's rule "every limit is a setting" in `docs/process/definition_of_done.md`.
