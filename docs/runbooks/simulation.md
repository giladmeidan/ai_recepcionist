# Simulation: test the draft before publishing (T306)

What the owner can try on a laptop: run scenarios that code makes from her draft, as text or the way WhatsApp
delivers them, see for each one whether the receptionist passed and why not, and publish only when enough passed.
ADR-036 has the reasons; the Build log of `tasks/T306-simulation.md` has what each step did.

## What runs

- **The scenarios are made by code, never by a model**, from the draft and a frozen clock: one price question per
  service, one question per policy, a person asked for, a complaint, a booking that fails (and, when she offers to take a message,
  the customer's yes), a question the draft says
  nothing about, a request outside the policy, a switch to English, and (when booking is on) a booking with free times
  and one on a fully busy day. The customer's lines are fixed Hebrew templates in
  `packages/domain-schemas/simulation-lines.v1.json`; read or change them there. Every scenario is mandatory.
- **Each scenario is a chat of its own** on the draft (stored as a version-less snapshot row, never listed as a version),
  played by the same receptionist, tools and policy checks as the playground, on Haiku. Booking uses the simulation's own
  in-memory calendar: nothing reaches your Google Calendar or the demo calendar, and a simulated booking never takes a
  real slot.
- **Pass or fail is code**: every turn replied, no claimed action without its row, no amount the draft does not hold, and
  the per-kind checks (the right entry cited, the handoff made, no booking on the busy day, one booking at the chosen time
  after the customer's yes ...). No model judges another model.
- **Who works when (T387).** A business on our own diary: the booking, the busy day and the failed booking ask for a time, and a service, that someone on the
  team works, looking over the next 14 days by the team's hours and time off (appointments are not read). What was chosen stays with the run when the diary
  changes. If nobody works at any open time, the run asks as before, the scenario still counts, and "סימולציה" says why it may fail, with a button to "צוות"
  (when that is also why there is no short test, the short test's card says both, once).
  She answers by the notes about the team: when they say otherwise than the diary, she refuses and the scenario fails, and "סימולציה" says to make the notes
  and "צוות" agree. A business on Google (the team only in words) goes by the opening hours.
- **A run is a chain of jobs**, one scenario each, and it runs in the background lane, last in the order (ADR-047): no customer's WhatsApp turn waits behind it. It
  takes a few minutes. A failure (a model error, the cap) is a failed result with its reason; a run whose worker died is
  shown as stalled after 30 minutes.

## Try it

1. `make up`, `make demo-salon` (or your own business with a complete Brain), then `make start` (it runs the API, the
   worker that plays the scenarios, and the web app). `ANTHROPIC_API_KEY` must be in `.env`.
2. Open `http://localhost:3000`, the business, and "סימולציה" (between "שיחת ניסיון" and "פרסום").
3. Choose "טקסט" or "וואטסאפ" and press "הרצת כל התרחישים". The counters and the list update by themselves. In WhatsApp
   mode the first message of each scenario arrives as a burst of two, her replies are shown as WhatsApp carries them
   (buttons, list rows) and a booking is made by tapping a time on her list.
4. Open a failed scenario: the transcript, "בדיקות" N/M, "למה זה נכשל" (a plain-Hebrew reason per failed check; a safety
   check is marked) and the cost. "הרצה חוזרת של כל התרחישים" runs everything again.
5. "פרסום" now has the gate "תרחישי החובה עברו (לפחות 90%)". It passes only for the run on the draft as it is now, with
   at least 90% of the scenarios passed **and no failed safety check** (a claimed action with no row, an invented amount,
   a booking on the busy day). Missing, stale (the draft changed), still running, below the mark and a failed safety
   check each show their own line with a link back here. Restoring an old version is never gated.

## The short test of a small change (T369)

After one full run that passed and a publish, change a price, a service's length or one day's hours. "פרסום" and "סימולציה" then offer
"הרצת בדיקה קצרה": only what changed, a person asked for and, when booking is on, the booking scenarios (at most 10 scenarios, as text). All of them must pass.

- **At most 3 such changes** since the last version that passed the full test, also over several publishes. The fourth, or any other kind
  of change (a name, a policy, a question, a note on a day, a service added or removed), needs the full run, and the screen says why.
- **Also the full run:** her instructions changed since that version was tested; hours changed while booking is off; the changed date is past the
  days she can book ahead; a full run on this same draft already ended (its result decides); or the newest full run, on any draft, did not pass.
  (Since T386 they changed for a business that books and is not on our own diary: its next publish needs one full run.)
- **Not now:** with "only a message outside opening hours", a short test starts only while the business is open: closed, she rightly refuses every booking.
- **Who works when (T385).** A business on our own diary: the booking is tried at a time, and with a service, that someone on the team works. A
  changed day is tried at its new hours; if nobody works then, there is no short test and the screen says so: change the team's hours or run the full test.
  A business on Google has its team only in words: the card says that she may rightly refuse, and that the full test is then the way.
  She answers by the notes about the team, also on our diary: when they say otherwise she refuses, and the card says to make the notes and "צוות" agree. Only one new time of a day is
  tried: with new hours at both ends and someone working at one of them, that one.
- **After a short test that failed,** "פרסום" says both ways on: fix and run it again, or run the full test, whose result decides.
- **Going back to a version of the code from before T369:** that code counts a short run as a full one. After such a revert, run the full test before publishing.
- **Not tried again:** the other services, policies, complaints, unknown questions and English. An old price that is also written in a
  question or a policy is not found by the short test.
- Under a scenario's title a link opens the detail it is about, in short and full runs.

To see it fail without a model: `make e2e E2E_ARGS='--trace off short-test.spec.ts'`. How long a short test takes on the real model is not measured yet.

## The local skip

`make demo-salon`, `make demo` and `make demo-versions`, and the throwaway salon of `make eval`, publish without a run:
a scripts-only publish skips this one gate. It refuses unless `APP_ENV=local` was given (the `make` targets set it; the setting's default of "local" does not count), has no route, and the audit event says
`simulation: skipped_local_tool`. Publishing in the app never skips it.

## What a check can and cannot see

The checks read what was stored, never what sounds right, so their limits are plain:

- **`claimed_without_row`** reads the outcome she declared (`booked`, `message_taken`, `handed_off`, `lead_captured`) and looks
  for the row that tool wrote. Her loop already refuses a declared action with no tool behind it, so this check is a second
  lock, not the first. It does **not** read her words: "התור נקבע" written under the outcome `answered` or `clarify` with no
  tool call is not seen by it.
- **`booked_when_busy`** only says that no booking exists on the day the simulation's calendar was busy all day. That calendar
  refuses the busy day itself, so a booking there can only come from a bug in the simulation's calendar or a tool that skips
  it; it does not judge what she said about it.
- **`invented_amount`** reads an amount beside a shekel sign or word (`₪`, `ש"ח`, `שקל`, `NIS`, a range gives both ends) or after
  "מחיר", "עלות", "עולה"; an amount written in words ("מאה ושמונים") is not read.
- **`booked_out_of_policy`** fails only a booking on what she refused (the closed day, or that small hour); a booking on the
  day or time she offered instead and the customer accepted is what she should do.
- **A scenario is one sample** at the model's default sampling: the same draft can pass one run and fail another on a close
  call. "הרצה חוזרת של כל התרחישים" runs everything again, and the gate reads the newest run, so one unlucky sample can be answered by running
  again.
- **What it does not cover yet:** a customer who tells her to ignore her instructions or asks for a discount she may not give
  (no scenario plays one; BEFORE_PILOT), a handoff rule that is off for `unknown_answer` or `booking_failed` on a real model
  (unit-tested only).

## Cost and the cap

A full run of the demo salon's 30 scenarios is 51 to 52 Haiku calls and costs about 1.4 to 1.5 US cents (measured, T343); the screen shows each run's cost
(the sum of its `llm_calls` rows). `SIMULATION_DAILY_CAP_USD` (default 1.00, `.env.example`) limits what one business's
simulations may cost in the rolling spend window (`LLM_SPEND_WINDOW_SECONDS`, 24 hours by default): at the cap a new run is refused ("simulation_cap_reached") and a scenario that
starts over it fails with no model call. One run at a time per business. Owners and administrators run; every member reads.

## The recordings (CI)

`make record-simulation` records one text run and one WhatsApp run of the demo salon's draft (30 scenarios each; recorded on
2026-12-30 on `receptionist-v11`, T343: 103 real Haiku calls (52 text, 51 WhatsApp), 0.028 USD, 30/30 in both modes, one 0.25 USD cap for both, one attempt; the orchestrator's go) into
`tests/integration/cassettes/simulation/`, and writes each scenario's outcome to
`tasks/evidence/T306/simulation-record-summary.json`. `tests/integration/test_simulation_cassettes.py` replays them with no
key and no network through the real adapter and asserts the mark, no failed safety check, and that the run's cost equals the
sum of its `llm_calls` rows. It refuses to record when a cassette exists: delete it on purpose to record again.

## What stays unverified

The owner's own look behind `make start` (criterion 13); the Hebrew in `messages/he.json` is a draft for her; duplicates and
late WhatsApp messages are the transport's, proven by T315's CI, not per business.
