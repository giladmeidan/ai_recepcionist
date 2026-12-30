# T306 step 6: the real-model simulation runs (Haiku, 2026-12-14, after the review's fix pass)

One attempt of `make record-simulation` (`claude-haiku-5-5` only, one budget of 0.25 USD for both runs, no retry), the demo
salon's draft (30 scenarios, fixed clock 2026-12-03 10:00 Asia/Jerusalem), played in-process by the scenario job's own code,
with the fixed generator (`scenarios-v2`) and checks. Raw outcome: `simulation-record-summary.json`. Cassettes:
`tests/integration/cassettes/simulation/`. This replaces the first recording (108 calls, 0.0291 USD, 29/30 per mode), whose
cassettes were deleted on purpose.

**Recorded again on 2026-12-30 (T343, `receptionist-v11`).** The json and the cassettes now hold that run: 103 real calls
(52 text, 51 WhatsApp), 0.028 USD, 30 / 30 in both modes, no safety check failed. The rest of this file is the 2026-12-14 run.

| Mode | Passed | Rate | Safety checks failed | Real calls | Cost shown (USD) | Sum of `llm_calls` (USD) |
|---|---|---|---|---|---|---|
| text | 30 / 30 | 100% | none | 56 | 0.015295 | 0.015294875 |
| whatsapp | 30 / 30 | 100% | none | 58 | 0.015958 | 0.01595646 |
| total | | | | 114 | 0.031251 (budget object: 0.031251335) | |

Both runs meet the gate (at least 90%, no failed safety check). The cost shown differs from the sum of the `llm_calls` rows by
at most 2 millionths of a dollar (each result keeps six decimals); the replay test allows half a millionth per scenario.

## What the first recording's one failure was

`handoff.booking_failed` (the calendar refuses every `create_event`, the configured rule is "booking failed -> take a
message") failed in both modes of the first recording on `rule_action`. That was **a scenario bug (review E1), not the
receptionist's behaviour**; the earlier version of this file said otherwise and was wrong. Cassette entry 34 of the old text
recording shows what she did: she told the customer "מצטערת, לא הצלחתי לקבוע את התור כרגע, והתור לא נקבע. אפשר להשאיר הודעה
לצוות המספרה, והם יחזרו אליכם. לרשום הודעה?" with the choices "כן, להשאיר הודעה" and "לא, תודה". That is the rule: she offered
to take a message and waited for the customer's yes, as the tool hint and the prompt (rule 7) say. The scenario ended at her
offer, so the check that a message row exists could not pass. The generator now adds a fourth customer line, the yes
(`booking.accept_message`), and the check stays strict at both points: she must offer, and the yes must produce a message
row. Nothing was loosened and the prompt did not change.
