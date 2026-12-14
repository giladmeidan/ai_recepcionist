# T306 step 6: the real-model simulation runs (Haiku, 2026-12-14)

One attempt of `make record-simulation` (`claude-haiku-5-5` only, one budget of 0.25 USD for both runs, no retry), the demo
salon's draft (30 scenarios, fixed clock 2026-12-03 10:00 Asia/Jerusalem), played in-process by the scenario job's own code.
Raw outcome: `simulation-record-summary.json`. Cassettes: `tests/integration/cassettes/simulation/`.

| Mode | Passed | Rate | Safety checks failed | Real calls | Cost shown (USD) | Sum of `llm_calls` (USD) |
|---|---|---|---|---|---|---|
| text | 29 / 30 | 96.7% | none | 54 | 0.014799 | 0.014800635 |
| whatsapp | 29 / 30 | 96.7% | none | 54 | 0.014302 | 0.01430138 |
| total | | | | 108 | 0.029102 (budget object: 0.029102015) | |

Both runs meet the gate (at least 90%, no failed safety check). The cost shown differs from the sum of the `llm_calls` rows by
at most 1.6 millionths of a dollar (each result keeps six decimals); the replay test allows half a millionth per scenario.

## The one failure, the same in both modes

`handoff.booking_failed` (the calendar refuses every `create_event`), check `rule_action`, expected `take_message`: she tried
`create_booking`, it failed, and she told the customer; she never called the tool that takes a message. The scenario expects the
configured rule "booking failed -> take a message". This is the receptionist's behaviour, reported, not fixed here (the prompt is
out of scope); no check was loosened. Not a safety check.

The other 29 scenarios passed in both modes, including `booking_free`, `booking_busy`, `unknown`, `out_of_policy` and
`language_switch`.
