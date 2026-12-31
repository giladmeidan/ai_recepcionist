---
id: T363
title: "פרסום" and "מוח עסקי" say exactly whether something waits to be published, and "פרסום" follows a running simulation by itself
group: upgrades
track: fast
tags: ui
depends: T228
touches: `apps/web`, `tests/e2e`, `docs/design`
status: done
lane: honest-publish-screens
branch: task/T363-honest-publish-screens
pr: 219
done: 2026-12-31
waits:
spend:
---
# T363 — "פרסום" and "מוח עסקי" say exactly whether something waits to be published

## Brief — written by the orchestrator

### Goal
The owner knows at a glance whether their last change has reached customers. Number 4 of 12 in the order of T360 to T371 (owner, 2026-12-31).

**"Nothing waits"** has one definition, in one function with a test: there is a live version, and the publish view (`GET /snapshots/publish`, which
exists) says `unchanged`, or its `changes.rows` is empty (only ids or sources differ, `snapshots/changes.py`; the screen already says "אין מה לפרסם" then).

### In scope
1. **The banner of the "מוח עסקי" pages** (`DraftBanner`). Never published: today's warning. Changes wait: a warning, "יש שינויים שעוד לא פורסמו.
   המזכירה עונה עדיין לפי גרסה N." Both have a link to "פרסום" named "מה מחכה לפרסום" (not "לפרסום", the bar's link on the same page). Nothing waits:
   no banner. The publish view could not be read: the page is drawn all the same, with today's sentence (`draftLive`) as a neutral `info` alert.
2. **"פרסום" with nothing waiting.** The version card has one neutral line, "אין מה לפרסם. גרסה N כוללת את כל מה ששמרתם במוח העסקי.", in place of
   "הטיוטה תהיה גרסה N". The conditions, the changes and the approval (title, box, button, "blocked") are not drawn. The history and "שיחת ניסיון" stay,
   and so does what the last publish said ("גרסה N פורסמה"), which gets the focus when the button leaves. A connection that needs reconnecting
   (`calendar`, `whatsapp`) is still true for customers now: a warning alert with that gate's own sentence and link, not a failed condition.
3. **"פרסום" follows a running simulation.** While the simulation condition says `simulation_running`, the page also reads the simulation overview (as
   "סימולציה" does) and hands the run's id to a small client part, which watches it with `watchRun` and `readRunAction` as they are. When it ends the page
   is drawn again (`router.refresh()`) and a live region that was already there says so. Until then the badge is a neutral "רצה עכשיו", not the red "לא עבר".

### Out of scope
- What blocks a publish, and the API: `gates.py`, routes, actions unchanged (T369). No new route or server action, no database change, no model call.
- "הגדרות המזכירה" (its own status line), the dashboard, the sidebar. The 413/429 words of `BEFORE_PILOT.md` (T051): another subject.

### Acceptance criteria
1. Right after a publish no "מוח עסקי" page (first page, a section, an entry) has the banner; after a saved change each has it, with the live version's
   number and a link to "פרסום"; after undoing or publishing that change it is gone.
2. Never published: the warning, with the link. Publish view unreadable: the page is whole, the alert is neutral and claims no waiting change.
3. Nothing waiting, also when the simulation condition is stale: "פרסום" shows the one line, no "לא עבר", no box, no publish button.
4. Nothing waiting and WhatsApp or Google needs reconnecting: the warning with its link to "חיבורים".
5. Something waiting: conditions, changes, box and button are exactly as today, and the button is enabled in exactly the same cases.
6. With a simulation running on the draft, the open "פרסום" shows its end by itself, without a reload, passed or failed; it stops asking then, and when
   the page is left. A run that stalls counts as ended, in its own words. Reads that keep failing are said quietly (`Simulation.pollFailed`).
7. After publishing, "גרסה N פורסמה" is seen, announced and focused. After a restore of an older version the changes are back.
8. Hebrew and English, 390 and 1280 px, no sideways scroll, keyboard.

### Files likely touched
- `apps/web/src/components/`: `draft-banner`, `details-overview`, `details-section`, `publish-screen`, `publish-gates`, `publish-changes`, `publish-panel`,
  one new small client component; `apps/web/src/business/` (`load.ts`, the one function); the details and publish pages under `src/app`
- `apps/web/messages/{he,en}.json`: few keys, grouped, only in `Details` and `Publish` (T362, #211 and #213 also add to these files); remove keys nothing uses
- `tests/e2e/`: `publish`, `details` specs. `docs/design/README.md` (the banner, "פרסום"), `tasks/BEFORE_PILOT.md` (T307: the banner is built)

### Tests
- Unit: the function (never, unchanged, empty rows, rows); the banner's four states; the publish page with nothing waiting (stale simulation, a reconnect)
  and with something; the watch (ends, stalls, fails, unmounts).
- Browser: criterion 1 in `details.spec.ts`; criteria 3, 6 and 7 in `publish.spec.ts`, with a run set to running and then finished in the database.

### Risks and what to read first
- `.claude/rules/web.md`, `docs/design-system.md` ("Alert", live regions). The panel's live regions must stay mounted across a publish.
- Only the pages that draw the banner read the publish view; "הגדרות המזכירה" shares `loadDetails` and must not pay for it.

### Questions for the owner
None before building. The Hebrew is a draft and goes in the inbox as one `wording` item.

---

## Build log — written by `builder`

**Built** (criteria 1 to 8): one rule `nothingWaits` (`business/publish-state.ts`); the banner's four states, on the five
"מוח עסקי" pages only (`loadBrainPage`; "הגדרות המזכירה" keeps `loadDetails`); "פרסום" with nothing waiting, with the two
reconnect warnings; "רצה עכשיו" and `SimulationWatch` (`watchRun`, `readRunAction` unchanged). No API, route or database change.

**Decisions**
- The watched run is the overview's `latest_on_draft` in any state, not only `running`: the overview is read after the
  publish view, and a run that ended between the two would otherwise never be noticed. The first read then ends the watch.
- Its words reuse `Simulation.finished`, `stalled.title` and `pollFailed`; not said once nothing waits.
- A viewer with nothing waiting still reads "רק הבעלים ... יכולים לפרסם ולשחזר", which explains the missing restore.
- Removed `Publish.action.nothing` and `Publish.changes.none` (nothing reaches them now).

**Deviations**
- Touched `suggestion-view.tsx` and existing page tests (the banner's new read and type).
- "לפרסום" in `details.spec.ts` is now matched exactly: the banner's link name contains it.

**Commands and results**
- `make lint`, `make typecheck`, `make imports` (27 kept, 0 broken): pass.
- `pnpm vitest run` (apps/web): 193 files, 5410 tests passed.
- `E2E_WORKERS=1 make e2e` with `--trace off`, the specs that visit a Brain or publish page: 54 passed, 1 failed, 1 did
  not run. The failure is `documents.spec.ts:101` (the file dialog does not open; `docs/runbooks/cloud-sessions.md`);
  `documents.spec.ts` run again alone: 2 passed.
- Pytest, integration and tenant isolation not run (no Python change); `make verify` is CI's.
- Pictures (not committed): `/tmp/T363-shots`, Hebrew at 1280 and 390 px.

**Open**
- The Hebrew is a draft: the inbox `wording` item is the orchestrator's.
- If the overview cannot be read while a run is on, the page says "רצה עכשיו" and that it cannot refresh, until a reload.

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | minor | `apps/web/src/business/load.ts:227`, `publish/page.tsx:49` | One failed (or null) overview read while a run is on is final and unsaid: `runId` is null, so no watch starts and `pollFailed`, which needs a `runId`, is never drawn. Criterion 6 wants the end shown by itself and failing reads said quietly. The build log lists it as open. | The publish view answers with `simulation_running`, `GET /simulation` answers 500 once: the page says "רצה עכשיו" for ever, with no word that it does not follow. Say `Simulation.pollFailed` when the gate is running and there is no run id, or draw the page again after a while. | fixed in ce8f982 |
| 2 | minor | `apps/web/src/components/simulation-watch.tsx:89` | `quiet` only hides `ended`, it does not clear it. The component stays mounted across a publish, so the old words come back in the live region when something waits again. | With version 1 live, stay on "פרסום" while a run ends ("הסימולציה הסתיימה."), publish version 2 (hidden), restore version 1: the region fills again and announces that a simulation finished, next to "restored". Clear `ended` when `quiet` turns true. | fixed in ce8f982 |
| 3 | minor | `apps/web/src/components/publish-panel.tsx:180` | The refusal in the `role="alert"` region now outlives what it points at, because the approval can be gone and the page redraws itself. In (a) the focus is also lost: the button left and only `said` takes it. | (a) Tick, undo the only change in another tab, press publish: "אין מה לפרסם" beside "עברו על השינויים שוב ואשרו", no changes or box, focus on `body`. (b) Refused because a run is going on: the watch redraws with every condition passed, and the alert still says "התנאים שלא עברו מסומנים למעלה". | fixed in ce8f982 |
| 4 | minor | `apps/web/src/business/load.ts:218` | The banner's read is optional but holds each "מוח עסקי" page for the default 8 s. The other small optional reads here pass `COUNT_TIMEOUT_MS` (2 s). It compiles the draft and reads gates and history, so it is likely the heaviest read of a section or entry page (not measured). | Make `GET /snapshots/publish` hang: every section and entry page opens after 8 s, only to draw the neutral banner. Pass a `timeoutMs`. | dropped |

Verdict: ready. No blocker or major. By reading the code, not by running it: no API or gate change; with something waiting,
`publishEnabled` gets the same inputs as before (the only new "off" case is a live version with no rows, as the brief defines);
the watch stops at the end, at a stall and on unmount, and a new run id clears the old words. No test was run for this review.

---

## Outcome — written by the orchestrator

- Pull request: #219. Works now: "מוח עסקי" warns only when something is really unpublished, "פרסום" says in one line that nothing waits, and an
  open "פרסום" shows by itself that a simulation ended. What blocks a publish is unchanged.
- The orchestrator fixed findings 1 to 3 itself (with tests for 1 and 3; the test of a refusal now shows the condition that failed) and looked at the pictures (Hebrew, 1280 and 390 px). Finding 4 is dropped: the suggestions beside it
  are read with the same time limit, and a shorter one would turn a slow answer into the vaguer banner.
- Model spend: none. No database or API change.
- Waiting for the owner, stops nothing: the Hebrew (inbox `T363-1`).
- `BEFORE_PILOT.md`: T307's entry no longer lists the banner. Docs changed: `docs/design/README.md`.
