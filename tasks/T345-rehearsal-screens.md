---
id: T345
title: Three screens stop saying the wrong thing: "פרסום" after a restore, the setup's "בדיקה", "סימולציה" before a run
group: phase-3
track: fast
tags: ui
depends:
touches: `apps/web`, `tests/e2e`
status: done
lane: rehearsal-screens
branch: task/T345-rehearsal-screens
pr: 203
done: 2026-12-30
waits:
spend:
---
# T345 — Three mistakes the Phase 3 rehearsal found on screens

## Brief — written by the orchestrator

### Goal
The owner reads only true things on three screens. All three were seen in T313 (F4, F2, U5) and reproduced on `main` at 9441dab
on 2026-12-30 in a real browser (`tasks/evidence/T345/before-*.png`):
- **"פרסום":** publish version 2, restore version 1: the page says "גרסה 1 חיה שוב" and still "גרסה 2 פורסמה. מעכשיו המזכירה עונה לפיה."
- **"בדיקה":** three suggestions made after the page was opened, then "ממשיכים": "אין הצעות שממתינות לאישור"; after a reload, "3 הצעות".
- **"סימולציה":** never run, the primary (navy) button is "לפרסום" and "הרצת כל התרחישים" is secondary; "הרצה חוזרת" inside one scenario
  reruns them all and does not say so.

### In scope
1. **Publish result.** `PublishPanel` shows "published" / "unchanged" only while the version it names is the live one. The same the other
   way round in `VersionHistory`: "restored" / "already" goes when a later publish makes another version live.
2. **Waiting count.** `readSetupAction` also reads the count (`countWaiting`, in parallel, the same short timeout as the page; not read:
   null, and the rest still answers `ok`). `SetupScreen` keeps it in state for who writes (a viewer keeps null, as today) and updates it
   on every read of the setup, and when a source that was being read ends while the owner is on another step. Both places that show it
   follow: the "בדיקה" card and the sources recap line. An unknown count is never shown as 0: the recap then names the sources only.
3. **Simulation buttons.** Who may run, with no run yet or a run that is not of this draft (`stale`): "הרצת כל התרחישים" is primary and
   "לפרסום" secondary; otherwise as today. A run that could not be read is not "never run". One primary button at a time.
4. **Rerun label.** `Simulation.rerun`: he "הרצה חוזרת של כל התרחישים", en "Run all scenarios again". The Hebrew is a draft (T345-1).

### Out of scope
Rerunning one scenario; `matches_draft` ignoring rule changes; F3, F5, U3, U4, U6 of T313; any API, prompt or schema change; the
runbooks (T343, #201, is changing `demo-phase-3.md` and `simulation.md`).

### Acceptance criteria
1. Publish 2, restore 1: only "גרסה 1 חיה שוב" is said; "גרסה 2 פורסמה" is gone. Right after a publish its message still shows.
2. Restore 1, then publish 3: "גרסה 3 פורסמה" is said and "גרסה 1 חיה שוב" is gone.
3. Suggestions made after the page was opened: "ממשיכים" into "בדיקה" shows their number with no reload; so does a reading that ends
   while "בדיקה" is open. The recap line shows the same number.
4. The count cannot be read: no number and no "אין הצעות", the setup still works. A viewer sees what they see today, less the recap's false 0.
5. Never run, and stale: the run button is primary and "לפרסום" is not. After a run of this draft: as today. A viewer, who has no run
   button: "לפרסום" as today.
6. The button inside a scenario says it runs all the scenarios, in both languages; at 390 px nothing scrolls sideways.

### Files likely touched
- `apps/web/src/components/{publish-panel,version-history,setup-screen,simulation-screen}.tsx`, `apps/web/src/setup/actions.ts`
- `apps/web/messages/{he,en}.json`, the unit tests beside these files
- `tests/e2e/{publish,setup-chapters,simulation}.spec.ts`; `docs/design/README.md` (the label and the buttons)

### Tests
Failing first. Unit: 2, 4, 5, the recap, and a reading that ends (`setup-screen-interactive.test.tsx`, `simulation-screen.test.tsx`, the
action's test). E2E, inside tests that already get there: 1 in `publish.spec.ts` after its restore (that test is near its time limit: one
assertion), 3 in `setup-chapters.spec.ts`, 6 through the existing rerun step.

### Risks and what to read first
`.claude/rules/web.md`; `docs/process/gotchas.md`. The result of an action and the redrawn page must not race: compare versions, never
clear on an effect. Fast track: the count is an existing API call with the person's own token; no new route.

### Questions for the owner
None that stop the work. The new Hebrew label is T345-1.

---

## Build log — written by `builder`

**Built.** All four in-scope items. "Published" / "unchanged" and "restored" / "already" are compared with the live
version the page was drawn with (no effect clears anything). `readSetupAction` returns `waiting`; the setup screen keeps it for
who writes, takes it on every read and when a reading ends on another step (the number only). Never run or stale, for who may
run: the run is primary. The rerun button names all the scenarios.

**Decisions.** A new key `Setup.chapters.recap.sourcesOnly` for an unknown count (the first half of the existing line, he and en).
A move after which the whole read fails drops the count to unknown. Restore 2 again and "version 2 is published" shows again:
it is true then. The live version in the history comes from its `is_live` row, so `publish-screen.tsx` is untouched.

**Deviations.** `business/load.ts`, not in the list: `COUNT_TIMEOUT_MS` is exported so the action uses the page's timeout.
`publish/page.test.tsx`: the existing answer cases drew "published 3" over a live version 2; their view now names the version.

**Commands** (cloud machine).
- Unit tests failed first: publish page 8, setup screen and action 16, simulation 2.
- `pnpm vitest run` (apps/web): 4993 passed. `make lint`, `make typecheck`, `make imports` (26 kept, 0 broken): pass.
- `E2E_WORKERS=1 make e2e E2E_ARGS='--trace off publish.spec.ts setup-chapters.spec.ts simulation.spec.ts'`: 6 passed.
- The new browser assertions were not run against the old code. No Python changed: the Python stages were not run.
- Screenshots `tasks/evidence/T345/after-*.png` (he, 1280 and 390), from a temporary spec, deleted; it asserted no sideways scroll.

**Seen, not changed.** The sidebar's waiting badge is still the page's: in `after-review-he-1280.png` the card says 3 and
"מוח עסקי" has no number until a navigation or reload.

**Open.** T345-1: the Hebrew "הרצה חוזרת של כל התרחישים" is a draft.

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | major | `apps/web/src/components/setup-screen.tsx:311-317` | When a reading ends on another step and the read after it fails (`result.status` not `ok`, or the call throws), the old count stays. `advance` sets it to unknown in the same case; here "אין הצעות שממתינות לאישור" stays right after a reading that probably found some. Criterion 4 asks for no number and no "אין הצעות". `readSetupAction` answers `error` when any of its three other reads fails, even if the count was read. | Review open, count 0, one source being read; it ends and `readSetupAction` answers `{status: "error"}` or rejects: the card still says "אין הצעות שממתינות לאישור." and the recap "0 פרטים לאישור". Seen with a temporary unit test (4 of 4 failed: error and throw, he and en; removed). The failing read has no test on this path. Fix: null there too, with that test. | fixed in 2bc3f6a |
| 2 | minor | `tasks/BEFORE_PILOT.md:315-324` | The T313 entry still lists F2, F4 and two parts of U5 (the main button before a run, the rerun label) as open; this task closes them. #201 also edits that file and the two runbooks that still quote "הרצה חוזרת" (`simulation.md:35,63`, `demo-phase-3.md:154`), so do it at landing, after #201 or in it. | After the merge, read the entry: it asks for work already done. | left on purpose: #201 owns these files now; the coordinator is told |

Verdict: changes needed (1 major, 1 minor).

---

## Outcome — written by the orchestrator

- Pull request: #203, 2026-12-30. Works now: "פרסום" names only the live version after a publish or a restore; "בדיקה" and the sources line show
  the number that waits with no reload, and never "none" when it is not known; "סימולציה" offers the run first while this draft has none,
  and the button inside a scenario says it reruns all of them.
- Not done: the sidebar's own badge on "מוח עסקי" still changes only on a navigation. No model call, nothing spent.
- After #201 merges, whoever lands next takes T313's F2, F4 and the two parts of U5 (main button, rerun label) out of `tasks/BEFORE_PILOT.md`,
  and the lines about them out of `docs/runbooks/demo-phase-3.md` (step 2; step 5's "הרצה חוזרת") and `docs/runbooks/simulation.md`.
- Hebrew to read: T345-1. Docs changed: `docs/design/README.md`.
