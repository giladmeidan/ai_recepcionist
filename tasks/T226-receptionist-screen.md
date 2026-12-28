---
id: T226
title: The receptionist's profile on "הגדרות מזכירה": a summary built by code from the saved settings, what is missing and what to improve, three groups with a greeting preview, saved vs published in one line (owner's plan `docs/plan/receptionist-settings-plan.md`)
group: upgrades
track: fast
tags: ui
depends: T211 (#115)
touches:
status: done
lane:
branch: task/T226-receptionist-screen
pr: 120
done: 2026-12-09
waits:
spend:
---
# T226 — The receptionist's profile screen

| | |
|---|---|
| Phase | 2 (Brain) — screen upgrade of T211 |
| Track | `fast` (screen only; no API, route, migration, AI action or permission change) |
| Tags | `ui` |
| Depends on | T211 (#115) |
| Branch | `task/T226-receptionist-screen` |
| Status | see `tasks/BOARD.md` |

## Brief — written by the orchestrator

### Goal
On `/businesses/<id>/receptionist` the owner sees at once what kind of receptionist they have, what is missing, and
what customers hear today, then edits the same six settings in three clear groups. The screen half of the owner's
plan `docs/plan/receptionist-settings-plan.md` (2A, 2C, 2D, the non-AI states of 4, 5, P1 missing-config detection).
The AI half (2B, a description → per-field suggestions) is T227, in parallel; it later edits `receptionist-suggestions.tsx`,
`business/preferences-actions.ts`, `api/preferences.ts`: do not touch them beyond placement.

### In scope
- **Profile summary on top** (`receptionist-profile.tsx`, logic in `business/receptionist-profile.ts`), from the stored preferences by code, no model call. Headline = the tone text, or an empty-state invitation to fill in the first profile. One short line from reply length, languages and handoff. Compact labels (`Badge`) for reply length, languages, handoff set/not set. An "incomplete" mark naming the empty fields, each a link to its group anchor. It describes what is **saved**, never "published".
- **Missing-config hints by code**, at most three rules, each unit tested: English on and the greeting has no Latin letter → suggest an English line in the greeting; handoff empty → say when she cannot hand over; greeting empty → she opens with the standard line (only if that is what the runtime does; otherwise drop this rule).
- **Three groups**, cards with ids `receptionist-speech` (אופן הדיבור: tone, reply length, languages), `receptionist-greeting` (פתיחת שיחה: greeting + a live preview bubble of what is typed), `receptionist-boundaries` (גבולות והתנהלות: topics to avoid, handoff). Short hints, an example where it helps. No setting removed or added (the plan's "additional instructions" has no field: not built). Validation unchanged.
- **Saved vs published**, compact (replaces or folds in `DraftBanner` on this page only): which version customers hear (`live.version`, or "not published yet"); saves reach them at the next publish; the existing `DetailsForm` unsaved marker. "Saved after version N was published" only when `review.proposals.changes` holds a `preferences` change with `changed_at` > `live.created_at`; otherwise say nothing about it (absence proves nothing). No new API field.
- States: empty, partial, full, read-only (viewer: profile + facts, no hints that ask to edit), unsaved, no live version, review unreadable.
- Strings in `apps/web/messages/{he,en}.json`, `Receptionist.*` only; keep `Receptionist.setupCard.{text,link}`.

### Out of scope
API, routes, migrations, auto-publish, the setup screen, the playground, `ReceptionistSuggestions` behavior, T227's AI.

### Acceptance criteria
1. Full Brain: the profile headline is the tone, the line and labels match the stored values; no "incomplete" mark.
2. Empty preferences: the invitation shows, the incomplete mark names all empty fields, links go to the anchors.
3. Partial: only the empty fields are named. Each hint rule fires on its case and not otherwise (unit tests).
4. The three cards carry the three ids; every one of the six fields is in its group; the greeting preview follows typing.
5. Status: live version shown; "not published yet" when none; the "saved after publish" line appears only on the proven case.
6. Viewer: read-only facts, no Save, no edit hints. Save, undo, unsaved marker and suggestions behave as before (existing tests green).
7. `make e2e E2E_ARGS='-g receptionist'` green (needs `make up`); updated only where labels/layout moved.
8. Hebrew RTL and English, 390 and 1280 px, no horizontal scroll; phone screenshots in `tasks/evidence/T226/`.

### Files likely touched
`apps/web/src/components/receptionist-{settings,fields,profile}.tsx` (+ tests), `apps/web/src/business/receptionist-profile.ts`
(+ test), `apps/web/messages/{he,en}.json`, `tests/e2e/receptionist-settings.spec.ts`, the page test if needed.

### Tests
Unit: summary, missing fields, each hint rule, the "saved after publish" proof (true, false, no live, review null).
Component: profile in empty/partial/full/viewer; cards' ids; status in live/none. Existing receptionist tests stay green.

### Risks, invariants and what to read first
`docs/design-system.md`, `packages/ui`; no nested cards; no hard-coded strings. Hebrew wording is a draft for the
owner: list every new string in the build log. Session rules: stop after the PR; do not merge, do not bring `main` in,
do not edit `tasks/BOARD.md` or `HANDOFF.md`. Subagents on Opus or Sonnet, medium or high effort. Do not run `make verify`.

### Questions for the owner
None blocking; the Hebrew strings are drafts for them.

### Owner approval
Not needed (fast, `ui`).

---

## Build log — written by `builder`

Built: the profile card on top (`receptionist-profile.tsx`, logic in `business/receptionist-profile.ts`: summary, missing
fields, three hints, "saved after publish" proof), three group cards `receptionist-{speech,greeting,boundaries}` with a
live greeting preview, and the status folded into the profile card (`DraftBanner` is no longer used on this page; it stays
for the other details pages). No API, route, migration or new dependency. `receptionist-suggestions.tsx`,
`preferences-actions.ts`, `api/preferences.ts` untouched.

Decisions:
- Greeting-empty hint is kept: `conversations.greeting_of` falls back to `DEFAULT_GREETING_HE`. The handoff hint does NOT
  say she cannot hand over: the runtime prompt hands over on a request for a person or a complaint even with no rule, so it
  says exactly that and invites own cases. English-greeting rule fires only on a non-empty greeting (empty has its own hint).
- "Incomplete" names five fields: languages is never empty in the form (Hebrew always on), so it is not listed.
- Hints and the empty-state invitation are for editors only; a viewer sees the profile, the labels, the incomplete mark and
  the status, but no hints, no group hints, no preview. The saved-after-publish line proves only from `changes`.
- Removed unused keys `style.title`, `languages.title`, `handoff.title`, `topics.title`. Layout: speech | greeting side by
  side from 1024 px, boundaries full width with its two fields side by side; one column on a phone.
- The preview follows typing in the browser (e2e); unit tests are static markup (no DOM environment in vitest).

Hebrew strings (drafts for the owner; English mirrors them): `groups.{speech,greeting,boundaries}.{title,hint}`: אופן הדיבור,
פתיחת שיחה, גבולות והתנהלות + one hint line each; `greetingPreview.{label,empty}`; `profile.{title: הפרופיל של המזכירה,
saved: לפי מה שנשמר, emptyTitle: בואו נבנה את הפרופיל הראשון של המזכירה, emptyText, emptyTextReadOnly, noTone, line.length.*,
line.languages: מדברת {names}., line.handoff, line.noHandoff, handoffSet/NotSet, incomplete: הפרופיל לא שלם, missing: עדיין חסר:,
hintsTitle: כדאי לשפר, hints.{englishGreeting,handoff,greeting}}`; `status.{live,never,savedAfter}`. CHANGED: `style.greetingHint`
(now with an example). Not used on this page any more: `Details.draftLive/draftNever` (other pages still use them).

Commands: `make lint`, `make typecheck`, `make imports` green; `make test`: api 2479 passed, 1 skipped; web 3756 passed (134 files); `make e2e E2E_ARGS='-g receptionist'` (after `make up`): 4 passed (21.4s). Screenshots (he/en, 390/1280, unsaved, viewer): `tasks/evidence/T226/`.
Fix pass (review 1-3 and two more): a viewer gets `profile.emptyTitleReadOnly` (עוד לא הוגדר פרופיל) and `status.liveReadOnly`
(גרסה {version} היא מה שהלקוחות שומעים עכשיו.), both drafts; the page test now asserts the invitation title and the
save clause are absent for a viewer. The preview is the chat's `AgentBubble` (name from `Playground.receptionist`). The
headline is `text-h2`. Screenshots added: `receptionist-empty-he-390`, `receptionist-viewer-he-390`. Re-run: e2e 4 passed.
Not done: `make integration`/`tenant-isolation` not run (no API or DB change); `make verify` left to CI.

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | major | `apps/web/src/components/receptionist-profile.tsx:59`; test `page.test.tsx:498` | The empty-state heading `profile.emptyTitle` ("בואו נבנה את הפרופיל הראשון של המזכירה") is shown to every role. Only the paragraph under it switches on `edits`. So a viewer still gets an invitation to build the profile. That breaks criterion 6 ("no edit hints") and the brief's viewer state. The viewer test is titled "no invitation to fill in" but only checks that `emptyText` is absent, never `emptyTitle`, so it passes with the bug. | Render with `shows("viewer", EMPTY_BRAIN)`: the output contains `m.profile.emptyTitle`. Fix: a read-only title, or the tone/noTone heading, for `!edits`, plus `expect(out).not.toContain(esc(m.profile.emptyTitle))` in that test. | fixed in 0a47f13 |
| 2 | minor | `receptionist-profile.tsx:133`; `messages/{he,en}.json` `Receptionist.status.live` | A viewer is told "מה ששומרים כאן מגיע אליהם רק בפרסום הבא" ("what you save here…"), but a viewer cannot save. This is the same kind of edit hint as #1. | Viewer, with a live version: the line is in the output (the viewer screenshot shows the `never` variant). Fix: give the read-only role only the version sentence. | fixed in 0a47f13 |
| 3 | minor | `apps/web/src/components/receptionist-fields.tsx:67` | The greeting preview is a hand-built bubble (`bg-muted`, its own classes). The shared chat look of the playground and setup agent (`chat-parts.tsx` `AgentBubble`: `bg-secondary`, `leading-[1.6]`, the name above it) is not used. A preview headed "כך הלקוח יראה את הפתיח" ("how the customer will see the opening line") therefore does not match the chat the customer actually sees. `web.md` says to reuse existing components before writing new ones. | Compare the preview in `receptionist-settings-he-390.png` with the receptionist's bubble in `receptionist-playground-he-1280.png`. Fix: reuse `AgentBubble`, or at least `BUBBLE` plus `bg-secondary`. | fixed in 0a47f13 |

Checked, no finding:
- **Hint rules match the runtime.** `conversations.greeting_of` falls back to `DEFAULT_GREETING_HE`. `prompt.py:132-133` makes `handoff_to_human` run on a request for a person, a complaint or anger, with no rule needed. The handoff hint says exactly that.
- **`savedAfterPublish` is a sound proof.**
  - `_last_changes` lists only owner saves with `status='approved'`, and an undo sets `undone`, so an undone save drops out.
  - `Date.parse` reads Postgres ISO timestamps with microseconds and `+00:00`/`Z` (checked in node). Truncating to milliseconds can only hide the line, never show it wrongly. NaN compares false.
  - A rollback moves the pointer to the old snapshot's `created_at`, so the line then (correctly) names saves the rolled-back-to version lacks.
  - `review == null`, no live version, another kind and an earlier save all give false, and each case is unit and page tested.
- **The profile never says "published".** It carries the "לפי מה שנשמר" ("as saved") badge. The status names only `live.version` or "not published yet".
- **The preview resets correctly.** The fields remount on a `stored` or undo change (`DetailsForm` key), so the preview's state starts again after a save, an undo or an approval.
- **Fields, validation and save are unchanged.** All six fields are in their groups and the form still sends the same names. Save, undo, the unsaved marker and `ReceptionistSuggestions` are unchanged. `setupCard` is kept. The removed `*.title` keys have no remaining users.
- **Brief rules.** No hard-coded strings; logical CSS only; no nested cards (custom fields are not wrapped in a Card). T227's three files are untouched.
- **Tests.** `vitest run` of `receptionist-profile.test.ts` and the page test: 67 passed. The hint and proof tests would fail if a rule broke.
- **Screenshots.** The Hebrew 390 px ones show no horizontal scroll.

Verdict: changes needed (1 major, 2 minors; no blocker).

---

## Outcome — written by the orchestrator

- Pull request: #120. Owner: "הגדרות מזכירה" opens on the receptionist's profile, built by code from the saved settings
  (tone headline, one line, labels, an incomplete mark linking to the empty fields, up to three hints), then three
  groups with stable anchors (`receptionist-speech`, `-greeting`, `-boundaries`) and a live greeting preview, and one
  status line (live version, not published, or "saved after version N" only when proven). No API change, no migration.
- Review: 1 major (viewer saw the invitation), 2 minors, fixed in 0a47f13. Evidence: e2e `-g receptionist` 4 passed,
  vitest 3756 passed, screenshots in `tasks/evidence/T226/`.
- `BEFORE_PILOT.md`: none. A certain "unpublished changes" answer needs an API field; not added (out of scope).
- For the owner: the Hebrew drafts of `Receptionist.*` (Build log). Next: T227 builds its screen on this layout.
