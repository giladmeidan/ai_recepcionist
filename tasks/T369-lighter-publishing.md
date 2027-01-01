---
id: T369
title: A small change goes live faster, with the checks the owner chooses for it
group: upgrades
track: full
tags: owner, ai, ui
depends: T363, T368
touches: `apps/api` (snapshots, simulation), `apps/web`, `docs/decisions`, `tests`
status: done
lane: T369 thread
branch: task/T369-lighter-publishing
pr: #241
done: 2027-01-01
waits:
spend: 0
---
# T369: a small change goes live after a short test

## Brief — written by the orchestrator, on option B, which the owner chose

### Goal
The owner changes one price or one day's hours, runs a short test of what changed and the risky cases, sees what was and was not tested, and publishes.

### In scope
- **The base** is the newest published version with a finished **full** run that met the mark, with no failed safety check, on the current prompt version. Not the live
  version: comparing with the last fully tested one stops small changes from piling up untested.
- **Small** = between base and draft, at most 3 entries differ, and each is an existing service whose only changes are price or length, or the hours of one weekday or one
  date. Added or removed services, any other field or section, and hours while booking is off are not small. An unknown section is not small (fail closed). Pure code.
- **The short run:** the price question of each changed service; for changed hours a booking and a refused time on that day; always, when booking is on, `booking_free`,
  `booking_busy`, `out_of_policy`; a person asked for, when the draft has that rule. The customer's lines and the checks are today's.
- **The gate:** a short run counts only when code, computing again at publish time under the lock, finds the change still small against the same base and the same scenarios.
  **All** its scenarios must pass. When a finished full run exists on this draft, the newest full run decides: a short pass never hides a failed full run.
- "סימולציה" and "פרסום" offer the short test when it is allowed, say why when it is not, and say what it did not test. The full test is always offered.
- Each result links to the detail it is about (service, policy, handoff rule, hours).
- An ADR note on ADR-036 (decisions 3 and 7); `docs/runbooks/simulation.md`.

### Out of scope
- Every other gate, the 90% mark of a full run, the safety checks, the daily cap, rollback, the local tools' skip. Publishing by itself after a pass.
- Prompts, tools, new customer lines, the scenarios of a full run (its cassettes stay valid). The draft in "שיחת ניסיון" (T368).

### Acceptance criteria
1. After a full pass and a publish, one changed price is offered a short run; it passes, and the draft can be published.
2. One failed scenario of a short run, safety or not, blocks the publish and names the scenario.
3. A fourth changed entry since the base is refused a short run by the API, with the reason, also when each earlier change was published after a short run.
4. A changed name, policy, FAQ, handoff rule, permission, preference, added or removed service, or hours with booking off: refused, full run needed.
5. No full pass on the current prompt version: no short run.
6. A short pass does not open the gate after a later edit, after the base stopped being valid, or when a full run on the same draft failed.
7. A run row written directly by an owner, claiming to be short or with another scenario count, does not open the gate.
8. Changed hours: the booking and the refused time are on the changed day; a day now closed is asked for and refused.
9. The screens, he and en, phone and desktop: what was tested, what was not, why a short test is not possible; each result links to its detail.
10. A full run behaves as before: same scenarios, same mark, the recorded cassettes replay unchanged.

### Files likely touched
- `apps/api/src/aibos_api/modules/simulation/{scenarios,service,jobs,router}.py` and a new pure module for "small"; `modules/snapshots/{gates,service}.py`
- `packages/api-contracts` (generated); `apps/web/src/components/{simulation-screen,simulation-parts,publish-gates}.tsx`, `apps/web/messages/{he,en}.json`
- `docs/decisions/ADR-036-*.md`, `docs/runbooks/simulation.md`

### Tests
- Unit: the small rule, one case per section and field of the document, and an unknown section; the short scenarios; the gate.
- Integration: AC 1 to 7 with a scripted model, tenant isolation of any new read. Web unit and one browser flow for AC 9.
- Not planned: a paid run. No prompt, tool or customer line changes. The time of a real short run is therefore **not measured** at merge.

### Review panel
`reviewer`; `security-reviewer` (a gate becomes lighter, and AC 7); `qa-reviewer` (tag `ai`); `ux-reviewer` (screens).

### Risks, invariants and what to read first
- **No migration is planned.** A run must say it is short and name its base. `generator_version` is a checked text (`[a-z0-9._-]`, 64) and can hold it, for example
  `scenarios-v2-short-v12`. If that does not hold up in review, stop: a column is a migration, which needs the owner's Mac.
- `service.py` and `jobs.py` both compare `generator_version` for equality and make the scenarios again: both must read the short form the same way, through one function.
- An older worker must refuse a short run (it does: another generator version), never play it as a full one.
- What the short test misses: an old price left in a FAQ or policy, and the other services, policies, complaints, unknown questions and English.
- Read: ADR-036, ADR-005, `docs/runbooks/simulation.md`, `snapshots/changes.py` (a display diff: do not decide "small" from its texts), T368's merged code.

### Questions for the owner
T369-1, answered: "B".

### Owner approval
Needed: yes (`owner`; a check becomes lighter, so typed in this task's own thread) · Given on: 2026-12-31 22:10 UTC, "B", typed in this task's own thread (T369-1)

## Build log — written by `builder`
Built by the orchestrator in the project thread (no separate `builder` agent; the panel is fresh).
- `simulation/small.py` (is it small, which entries), `simulation/short.py` (the run's name and its base), `scenarios.generate_short`; `service.py` (`short_offer`,
  `RunsReader`), `jobs.py` (a short run makes its scenarios from the base's document too), `gates.py` (`simulation_short_failed`). No migration.
- A short run is refused by the API as `simulation_not_ready` (409) with the reason as its one detail.
- The full generator's output was compared before and after for 42 pairs of document and clock: byte-identical.
- Web: `short-test.tsx` (the offer, or why not) on "פרסום" and "סימולציה"; `simulation/detail-link.ts` (a scenario's link to its detail).
- Choices of the builder, all towards the full test: a changed note on a day, a date past the booking horizon, and a full pass that was never published are not enough for a short run.
- `publish-gates.tsx` words `simulation_short_failed` on top of T368, which came to `main` first.
- The fix pass (one round): no base while the newest full run, on any draft, did not pass or stopped after a failure; the usual three booking scenarios always play;
  no short run while she only takes messages; the offer leaves the screen once this draft was tested; a changed day or service is named in the list; a test for each.
- "At most 3" is a constant in `small.py`, not a setting: it is the owner's rule for a gate, and nobody should change it by an environment value.
- Not measured: the time and cost of a short run on the real model.
- Run here: `test_simulation_small.py` 21 passed, `test_simulation_short.py` 20 passed, `short-test.spec.ts` and `simulation.spec.ts` passed. Pictures: `tasks/evidence/T369/`.

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| C1 | major | `simulation/scenarios.py` `generate_short` | The approved rule says `booking_free`, `booking_busy` and `out_of_policy` are played **always** when booking is on. The code swaps the usual ones out (`bookings or usual`, `refusals or usual_refusal`) when a length or a day changed, so the gate is lighter than the owner's rule and than the ADR-036 note. The build log's "choices, all towards the full test" does not name it. | Demo salon, Sunday's closing 19:00 to 15:00: played are `booking_free.sunday`, `booking_busy`, `out_of_policy.sunday`, the person. No request for a closed day (the full run's `out_of_policy` asks for Saturday). A changed length drops `booking_free`. Play the usual ones as well, or get the owner's yes to the swap and fix brief and ADR. | fixed in 1d7a47e |
| C2 | major | `simulation/service.py` `short_offer`, `scenarios.py` `generate_short` | With "message only outside hours" and booking on, a short test started while the salon is closed can never pass: the run's clock is now, `outside_hours_refusal` refuses every booking, and all scenarios must pass. It is still offered, costs money and blames the receptionist. A full run survives it (the mark allows 3 misses of 30). | Demo salon with `outside_hours = message_only`, one new price, clock Monday 21:00 in Jerusalem: offered with 5 scenarios, `booking_free` among them; the booking tool's check raises `ToolRefusal("outside_hours")`; at 10:00 it does not. Do not offer it then, and say why. No test has this setting. | fixed in 1d7a47e |
| C3 | minor | `simulation/service.py` `short_offer`, `_standing_short` | A failed full run counts only on the exact same draft. One more small edit gives a new hash, and the failure is forgotten, also a failed safety check in a scenario the short test does not play. This follows the brief's words ("on this draft"), so the fix is the owner's to choose: for example, no short test while the newest full run since the base failed. | By reading (`_runs` filters by `content_hash`): price 180 to 190, the full run fails safety in `handoff.complaint`; price to 191, the short test is offered, has no complaint in it, passes, and the gate opens. | fixed in 1d7a47e |
| C4 | minor | `simulation/checks.py` `_price_stated`, used by the short run | The check passes without looking unless the price is fixed. So for a changed "from" price the short test never checks the one thing that changed, and the screen does not say so. | By reading: "from 200" to "from 250" while another service costs 200; she answers "from 200" and cites the service: `price_stated`, `invented_amount` and `cites_entry` all pass. Say it under "not tested", or ask for the full test. | before pilot |
| C5 | minor | `simulation-screen.tsx` `Refusal` | "Run the short test again" posts through the header's form, whose refusal reads the reason as a `document` code: the owner sees that the draft is not ready and "an item this screen does not know". `ShortTestCard` words the same reason correctly. | Two tabs on a draft with a short run: a full run ends in one, press the short rerun in the other: 409 with `full_run_on_this_draft`. | fixed in 1d7a47e |

Verdict (reviewer): changes needed (0 blockers, 2 majors, 3 minors). Found no path where a draft that is not small, or a stale, partial or forged short run, opens the gate. Full runs: old and new generator gave equal scenarios for 414 pairs of document and clock. Run: `test_simulation_small.py` and `test_publish_gates.py` (39 passed), the real-job test of `test_simulation_short.py` (passed).

### Security — `security-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| S1 | major | `apps/api/src/aibos_api/modules/simulation/service.py:268` (`_BASE`), `:573` (`short_offer`), `RunsReader` | A failed full run is forgotten after any small edit, with no crafted row: "the newest full run decides" holds for one content hash only. A full run on the draft fails a safety check, the owner changes a price by 0.01, a short run is offered, passes and the draft is published; what failed (a policy, an unknown question) is not in the short set. The same when the full run on the newest published version fails: `_BASE` falls back to an older version that passed. Before T369 both needed a new full pass. Fix: in the one place that finds the base (so the offer and the gate agree), no base when the business's newest finished full run on the current prompt, on any snapshot, missed the mark or failed a safety check | Base v1; price 190, full run with a failed safety check: gate closed. Price 190.01, short run passes: gate `(True, [])`, v2 published. Second case: v1 and v2 passed and published, full run on v2 again fails safety, one day changed: `scenarios-v2-short-v1` is offered and opens the gate. Both run on a throwaway database | fixed in 1d7a47e |
| S2 | minor | `apps/api/src/aibos_api/modules/simulation/service.py:626` (`RunsReader.read`, `short_offer`) | An unfinished full run on this very draft that already holds a failed safety check, then stalls (30 minutes, its worker died), does not count, and a short pass opens the gate over it. Fix: a full run on this draft with any failed result, finished or not, rules out a short one | Full run stalled with 1 failed safety result of 4, then a short pass: gate `(True, [])`, published (run) | fixed in 1d7a47e |
| S3 | minor | `apps/api/src/aibos_api/modules/simulation/scenarios.py:517` (`generate_short`) | With booking off, a changed length is offered a short run that never tries the length (only "how much does it cost"), against its docstring ("None: a changed ... length ... has no scenario"); the screen's "not tested" text does not say so. Changed hours with booking off are refused for this reason. Fix: refuse it the same way, or say it on the screen | Booking off, only `duration_minutes` changed: `why_not` None, scenarios are the price question and a person asked for (run) | before pilot |
| S4 | note | `RunsReader` before T369 | The API of before this change counts a short run as a full one (it does not read the generator version), so after a revert, or while two versions run, an all-passed short run opens the old gate. Say so in the runbook | Read, not run | fixed in 1d7a47e |
| S5 | note | `simulation_runs` insert policy (older than T369) | A row written in SQL with a future `created_at` reads as running for ever and blocks runs and publishing of that one business. It fails closed, and the Data API is off | Inserted as the owner: gate `simulation_running`, start refused (run) | before pilot |

Tested and sound: as the owner under RLS, run rows with the full name and count 1, or the right short name, count and another clock, do not open the gate; results and the queue's enqueue are refused to that role (42501), so no result can stand behind such a row. A stored document is checked against its hash on every read, so a crafted base or draft fails closed. Read: every new query filters `business_id` and runs under the caller's or the job's RLS; base, smallness and scenarios are computed again after the publish lock; changes are counted from the last full pass; a short run takes the same start lock and daily cap, checked again before each scenario; the links use a fixed path per key kind and an id only when it is a whole UUID.

Verdict (security-reviewer): changes needed (S1). 0 blockers, 1 major, 2 minors, 2 notes.

### Tests — `qa-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| Q1 | major | `modules/simulation/service.py:276`; `tests/integration/test_simulation_short.py:351` | No test has a base whose newer full run met 90% but failed a safety check (AC 5, 6). Only a run below the mark invalidates a base. | Delete `l.safety_failed = 0 and` from `_BASE`: 20/20 pass. Publish v1, then a full run on it with 9 passed and 1 `invented_amount`, then change a price: a short test is offered (must be `no_full_pass`). | fixed in 1d7a47e |
| Q2 | major | `modules/simulation/service.py:694`; same test file | No test where the base MOVED: a short pass counted from v1 after v2 became the base (AC 6). The forged `short_generator(2)` row stops earlier, at "no such version". | Delete `or base[1] != base_version_of(...)`: 20/20 pass. v1; price 190, short run passes, not published; price 170, full run, publish v2; price 190 again: the gate opens (must not). | fixed in 1d7a47e |
| Q3 | minor | `modules/simulation/service.py:688`; `router.py:68` | The prompt version of a short run is untested, both for counting it and for the GET offer (only the default version is ever used). | Delete `prompt_version=self.prompt_version` in `_standing_short`: 20/20 pass, and a short pass on `receptionist-v0` opens the gate. Dropping it from GET: with `RECEPTIONIST_V2` the screen would say `no_full_pass`. | fixed in 1d7a47e |
| Q4 | minor | `modules/simulation/service.py:702`; `test_simulation_short.py:392` | Nothing tests that the results must be of exactly the scenarios computed again (AC 7). Every forged case stops on an earlier guard (count, base, name). | Delete the `(ordinal, scenario_key)` comparison: 20/20 pass. Missing case: `short_generator(1)`, 5 scenarios (the right count), made-up keys. | fixed in 1d7a47e |
| Q5 | minor | `apps/web/src/components/simulation-screen.tsx:194`; `simulation-screen.test.tsx:575` | The test checks the label "run the short test again", not that its form sends `scope=short`; the offer card's own hidden field is a different form. | Delete the hidden input: 171 web tests pass, and the button starts a FULL run, which costs more. | fixed in 1d7a47e |
| Q6 | minor | `simulation-screen.tsx:300`; `simulation-parts.tsx:91` | AC 9 "what was not tested" beside a short run's results has no assertion, and `toContain("100")` does not prove the 100% mark. | Delete `<NotTested done />`, and show `mark` (90%) for short runs: 171 web tests still pass. Test a short run with the offer refused (`nothing_changed`). | fixed in 1d7a47e |
| Q7 | minor | `test_simulation_short.py:203`; `tests/e2e/short-test.spec.ts` | No booking-on short run is played to a PASS: integration writes passes by SQL, the real job run only fails, and the browser flow has booking off (2 scenarios). AC 8's new `booking_free.<day>` and `out_of_policy.<day>` are never shown passable. | A generated start the booking tool refuses would block every hours change with all tests green. | fixed in 1d7a47e |

Verdict (qa-reviewer): changes needed (Q1, Q2: two guards of the lighter gate can be removed with the suite green; the code itself behaves correctly in both, checked on a scratch copy). AC 1 to 4 and 8 have tests that assert behaviour; AC 10 rests on the existing scenario and cassette tests (not run by me). No CI run to read yet.

### Screens — `ux-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| U1 | major | "סימולציה" and "פרסום"; `simulation-screen.tsx:168-174,293`, `service.py:593-605` | The offer stays after the short test has finished on this draft, passed or failed: same heading, same primary "הרצת בדיקה קצרה", above its results. It reads as not run yet and invites a second paid run; on a phone the results sit under two tall cards. By the code it also stays on "סימולציה" after publishing that version (base is still the full-run version). | `short-test.spec.ts` at 390 he: run the short test, open "סימולציה" (picture not kept). | fixed in 1d7a47e |
| U2 | major | "סימולציה"; `simulation-screen.tsx:169-172` | With no published base yet (every new business) or after a full run on this draft, a card titled "השינוי הזה צריך בדיקה מלאה" sits above that very full run, also when all 11 passed. The owner reads that the pass did not count, though the next step is to publish. "פרסום" hides it before the first publish; this screen does not. | New salon, run all scenarios, 11/11 pass, before publishing (picture not kept). Same title for `full_run_on_this_draft`. | fixed in 1d7a47e |
| U3 | major | offer card "מה ייבדק" and the short run's scenario list; `simulation-words.ts:89-90`, `short-test.tsx:90-96`, `scenarios.py:556-557` | Booking and refusal titles name no day and no service. A change of Sunday's hours is listed as "קביעת תור", "בקשה מחוץ למדיניות": the owner cannot see that Sunday is tested; two changed days (or lengths) give identical rows. AC 9, "what was tested". | Read from code, not seen on screen: booking on, change one weekday's hours after a published full pass, open "פרסום". The title keys `booking_free` and `out_of_policy` take no subject; the day is only in the scenario key. | fixed in 1d7a47e |
| U4 | minor | offer card; `short-test.tsx:88`, `Simulation.short.text` he/en | `{count}` has no plural form: with one scenario it reads "להריץ 1 שיחות" / "run 1 chats". | Booking off, no "asks for a person" rule, change one price. | fixed in 1d7a47e |
| U5 | minor | result detail; `simulation-parts.tsx:337` | The new link to the detail is a bare text line about 20 px high; the design system asks for 44 px tap targets on a phone (section on widths, line 241). | 390 px he, any scenario: "לשירות הזה". | fixed in 1d7a47e |
| U6 | note | owner: Hebrew wording | The card says "שיחות" ("להריץ 2 שיחות") where the counters, list and gate on the same screens say "תרחישים". For the owner with T369-2. | "פרסום" with a changed price. | fixed in 1d7a47e |

Verdict (ux-reviewer): changes needed (3 major). Looked at he at 1280 and 390, en at 1280, on a fresh run of `short-test.spec.ts` and `simulation.spec.ts` (both passed, current code); no sideways scroll at 390, Enter starts the run, RTL and both locales hold. Not seen on screen: a changed day's hours.

## Verification — written by `verifier` (full track only)
1 January 2027, on the uncommitted working tree of the branch, local stack, scripted model, no paid call. Runs:
```
[U] uv run --locked --all-packages pytest apps/api/tests/test_simulation_small.py apps/api/tests/test_publish_gates.py -v      -> 41 passed in 0.30s
[I] env -u LLM_RECORD uv run ... pytest tests/integration/test_simulation_{short,gate,cassettes}.py -v                          -> 48 passed, 1 skipped (the recording test) in 101.99s
[E] E2E_SHOTS=/tmp/verify E2E_WORKERS=1 make e2e E2E_ARGS='--trace off short-test.spec.ts'                                      -> 1 passed (33.0s)
[W] apps/web: pnpm exec vitest run (simulation-screen, publish page, src/simulation) --reporter=verbose                          -> Test Files 8 passed (8), Tests 217 passed (217)
```
AC 1: pass. [I] `test_a_changed_price_goes_live_after_a_short_run PASSED` (gate stale, short run, gate open, version 2); [E] price 120: short run passes, "פרסום" publishes version 2.

AC 2: pass. [I] `test_one_failed_scenario_blocks_and_is_named PASSED` (`simulation_short_failed:booking_free`, publish refused; `simulation_safety_failed:booking_busy`); [E] price 130: gate shut, screen names "שאלת מחיר".

AC 3: pass. [I] `test_small_changes_are_counted_from_the_last_full_pass PASSED` (versions 2, 3, 4 each after a short run, then `too_many_changes`); `test_the_route_offers_refuses_and_starts_a_short_run PASSED` (409, reason as the one detail); [U] `test_three_entries_are_small_and_four_are_not PASSED`.

AC 4: pass. [U] `test_every_other_field_of_the_document_needs_the_full_test`, `test_added_removed_and_reordered_entries_need_the_full_test`, `test_hours_with_booking_off_and_an_old_document_need_the_full_test` PASSED; [I] `test_any_other_change_needs_the_full_test[a name|a policy|a new service|a date past the booking horizon] PASSED`; [E] a new name: refused with the reason, no button.

AC 5: pass. [I] `test_nothing_is_small_without_a_published_full_pass PASSED`, `test_a_full_pass_on_an_older_prompt_is_not_a_base PASSED`.

AC 6: pass. [I] PASSED: `..._ends_with_the_next_edit`, `..._ends_when_its_base_fails_the_full_test`, `..._ends_when_the_base_moves`, `test_a_short_pass_never_hides_a_failed_full_run`, `test_a_failed_full_run_is_not_forgotten_after_a_small_edit`.

AC 7: pass. [I] `test_a_run_row_that_only_claims_to_be_a_short_pass_counts_for_nothing[4 cases] PASSED`, `test_a_short_claim_on_a_change_that_is_not_small_counts_for_nothing PASSED`, `test_results_of_other_scenarios_do_not_count PASSED`.

AC 8: pass. [U] `test_shorter_hours_are_tried_on_that_day_at_a_time_that_was_open`, `test_longer_hours_...`, `test_a_day_now_closed_is_asked_for_and_refused_whole` PASSED; [I] `test_the_scenarios_of_a_changed_day_can_pass PASSED` (real booking tool, `booking_free.sunday` and `out_of_policy.sunday`).

AC 9: pass. [E] offered, failed and refused screens in he at 1280 and 390 and en at 1280, looked at (this run's pictures and three of the committed ones): what is tested, what is not, why not, a link to the service; no sideways scroll at 390 (asserted, en too). The browser salon has booking off, so day names in "what will be tested" rest on [W] (`says what it tests, ... and has the one primary button`, he and en: "יום ראשון"/"Sunday", "14 בפברואר"/"February 14") and links per kind of detail on [W] `detail-link.test.ts`; a changed day's screen was not looked at in a browser. In `publish-short-failed-he-1280.png` the side menu sits mid-page (looks like the full-page capture of a sticky menu).

AC 10: pass. [I] `test_replay_the_recorded_run_through_the_real_adapter[simulation_text|simulation_whatsapp] PASSED` with no cassette changed; the 13 tests of `test_simulation_gate.py` PASSED (90% mark, safety, rollback, local skip).

Beyond the brief (temporary test on a throwaway database, removed afterwards): Run pressed twice: `PROBE second press: AppError simulation_running`; edited while it ran, then passed: `(False, ['simulation_stale'])`. A failed short run, then the price put back to 180.00: `(True, []) nothing_changed` (the earlier full pass counts again, no short test offered).

---

## Outcome — written by the orchestrator
- Pull request: #241. Track: full. The owner needed once (T369-1, "B"). No paid run, no migration.
- Works now: after one full test and a publish, a changed price, length or day goes live after at most 10 scenarios, all of which must pass.
- Not measured: how long that takes on the real model. Not seen in a browser: a changed day (booking was off there); unit and integration tests cover it.
- Added to `BEFORE_PILOT.md`: T369 (a price that is not fixed, a length with booking off, a run row with a future time).
- Docs changed: ADR-036 (dated note), `docs/runbooks/simulation.md`, `docs/architecture/overview.md`.
- Learned: the tenant-isolation tests must not run beside the worker tests on one database (those grant a shared role for a moment).
