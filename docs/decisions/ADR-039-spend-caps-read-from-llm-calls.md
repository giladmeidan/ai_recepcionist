# ADR-039: Spend caps are read from `llm_calls`, per business and once for the platform

## Status

Accepted, 16 December 2026 (approved with the T323 brief; gate G1 of the product plan).

T043, 18 December 2026 (ADR-044), Decision 2's "executable by `aibos_api` only" is read as "executable by `aibos_api` and `aibos_worker`": the worker builds its platform cap on its own login (`build_platform_gate(login=)`) and calls `private.platform_llm_spend` there, so ADR-044 D5 grants EXECUTE to `aibos_worker` and keeps it for `aibos_api`, which the API's gate uses. The function and the cap are unchanged; nothing is read from a tenant table by either login. Decision text is not edited.

T379, 1 January 2027 (ADR-047): the worker is two processes, so there is one more gate that the others cannot see, and the customers' process runs 8 turns at once instead of 1. The platform's total can pass the cap by what the other processes have in flight and by the later calls of every turn that runs, in the same process too: for the customers' process 8 turns × 4 calls = 32 at most (40 on our own diary); ADR-047 has the other processes. A business's WhatsApp cap can be passed by all the calls of its running turns, at most `WORKER_TURNS_PER_BUSINESS` (3) turns instead of 1, when every process has the same value. Both are tested (`tests/integration/test_worker_lanes.py`).

T383, 1 January 2027 (ADR-050): two copies of the API are two more gates that cannot see each other. The platform's total can pass the cap by what the other copy has in flight and by the later calls of the turns it is running (at most 20 a copy); the owner accepted this with the T383 plan. Tested (`tests/integration/test_spend_caps.py`, two gates on one database). The per-user and per-salon counts of the API are now in the database; the platform's gate stays in each process.

## Context

Until T323 the API and the worker each held a lifetime `Budget(LLM_RUN_BUDGET_USD)` in memory: a
restart forgot it, the two processes never saw each other, and one tenant could use up the whole
budget so every other business's paid path failed. Four paths (playground, documents and websites,
the preferences suggestion) had no per-business cap at all. `llm_calls` is tenant data under
Row-Level Security: no role may sum it across businesses, which a platform-wide cap must do. Gate G1
(plan section 6) wants one salon at every one of its caps to leave every other salon's paths running
before a phone but the owner's reaches the receptionist.

## Decision

1. **No budget lives in a process.** The API's and the worker's ports hold a `PlatformSpendGate`
   (`llm/platform_cap.py`). Before each call it reads the platform's spend in the rolling window and
   refuses (`PlatformCapReached`, a `BudgetExceeded`) when spend + this process's reservations in
   flight + this call's reservation would pass `LLM_PLATFORM_DAILY_CAP_USD`. A reservation lives until
   its `llm_calls` row is written. A sum that cannot be read refuses the call (`SpendCheckFailed`, fail
   closed). `Budget` stays for script runs only (recordings, `make eval`, tests).
   The platform cap refuses only the call that OPENS a turn (`LLMRequest.opens_turn`, set by the code
   that runs the turn's loop: the receptionist's `converse`, the setup turn's reply after its
   extraction; never from model output). The later calls of a turn that began pass the gate, and still
   reserve and write their row, so a turn is never cut after its tool ran (a booking made, then "not
   available"). Owner's ruling, 16 December 2026, on the review's M1.
2. **One definer, one number.** `private.platform_llm_spend(window_seconds, per_business_ceiling)`
   returns the sum of every business's `cost_usd` in the window, each business adding at most the
   ceiling (`LLM_PLATFORM_PER_BUSINESS_CEILING_USD`, default 5.00, not above the platform cap: the
   API and the worker refuse to start otherwise), and nothing else; `SECURITY DEFINER`,
   `search_path = ''`, executable by `aibos_api` only, the shape of the webhook's lookup (ADR-032
   decision 7). The comparison with the cap is code, not SQL. An index on `llm_calls (created_at)`
   serves it. The sum crosses tenants only because the function's owner bypasses row security: the
   schema self-check pins that. The read has its own deadline, `LLM_SPEND_READ_DEADLINE_SECONDS`.
3. **Per-business caps on the paths that had none**, summed from that path's own rows in the caller's
   RLS session and checked when the path starts: playground (`receptionist_turn` of playground chats),
   reading sources (`document_extract`: documents and websites together), preferences suggestion.
   Each ends in the path's existing code (`budget_exhausted`, `model_budget`).
4. **Every limit is a bounded setting**: `LLM_PLATFORM_DAILY_CAP_USD` (no default except under an
   explicit `APP_ENV=local`; the API and the worker refuse to start without it), `PLAYGROUND_`,
   `SOURCES_`, `PREFERENCES_DAILY_CAP_USD`, and `LLM_SPEND_WINDOW_SECONDS` (3600 to 604800), the
   window of all of them, setup's and simulation's included.
5. **At the platform cap WhatsApp** ends the turn `budget_exhausted` and the "not available" line goes
   once per chat per roll; a message with no text asks the gate at the claim to follow the same rule.
   The refusal is a row (cost 0, `budget_exceeded`) and one ERROR line with ids only; no audit event
   (`llm` imports no module and the cap is not a business's action).

## Consequences

Good:

- A restart forgets nothing; the API and the worker see each other; one business cannot use up
  another's paid paths (only the platform cap, set above the pilot salons' caps, can stop everyone).

Bad:

- One more indexed sum per model call, on the API's login. It is one query on a time range; if it
  shows up in latency, cache it for a second and accept the overshoot.
- The cap bounds, it does not meter. Each process holds reservations the others cannot see, so the
  total can pass the cap by what the other processes had in flight when the cap was reached (that
  bound assumes one API process and one worker: `uvicorn --workers N` or a second worker adds N more
  gates). A turn that began is finished, so the total can pass the cap by a turn's rounds times the
  turns in flight (`MAX_MODEL_CALLS`, 4, rounds of the receptionist's loop, 5 on our own diary (T352); three at most for
  setup's). SDK retries after a dropped connection
  and a sink write that failed are spent and not counted; the margin over the pilot's caps and the
  Anthropic Console's monthly limit cover them (a pilot step).
- One account can make many businesses and gets every cap for each: it can still reach the platform
  cap and stop everyone (a cap on businesses per user, T051, is blocking before public sign-up). Any
  member can insert an `llm_calls` row (the grant); while the Data API is off that is unreachable, and
  a forged row adds at most the per-business ceiling to the platform's sum, so no one business can stop
  the others (only the ceiling's worth, and N businesses N times it: T051).

## Alternatives considered

- **A rolling window in each process's memory.** A restart forgets it, and the API and the worker
  have two: rejected.
- **The Anthropic Console's limit alone.** Monthly, stops every business at once, no record per business.
- **A role that may read `llm_calls` across businesses.** Breaks the rule that no role reads across
  tenants; a function that returns one number leaks nothing else.
- **A separate spend table.** A second source of truth for what `llm_calls` already says.

## Revisit when

A pilot salon is stopped by the platform cap while another is well under its own, or the sum's latency
shows in a turn's p95, or per-account caps (T051) are built.
