---
id: T213
title: A calmer "מוח עסקי": tabs, folded suggestions, one facts section at a time, search
group: upgrades
track: fast
tags: ui
depends: T201 (done)
touches:
status: done
lane:
branch: task/T213-brain-layout
pr: 96
done: 2026-12-05
waits:
spend:
---
# T213 — A calmer "מוח עסקי": tabs, folded suggestions, one section at a time

| | |
|---|---|
| Phase | 2 |
| Track | `fast` |
| Tags | `ui` |
| Depends on | T201 (done) |
| Branch | `task/T213-brain-layout` |
| Status | see `tasks/BOARD.md` |

## Brief — written by the orchestrator

### Goal
The owner said "מוח עסקי" is too crowded (one ~6,300 px scroll). They approved a mockup on 2026-12-05
(`tasks/evidence/T213/mockup.html`, open it in a browser; the blue dashed notes explain each change). Rebuild
`/businesses/<id>/details` to that layout with the data and actions that exist today.

### In scope
- **Header:** title + intro, and beside it a small version bar (version, "חיה" pill, date, the owner's
  publish button / "owner only" line) replacing the big `PublishPanel` card. `DraftBanner` stays, one line.
- **Stats row:** approved facts (count of facts in the Brain), waiting suggestions, open conflicts (sets of
  suggestions that differ, `set.length > 1`). Each is a link to its tab. Three tiles; no "missing" tile.
- **Three tabs**, as `?view=suggestions|facts|changes` on the same route (no new route): default `suggestions`.
  A real `<a>` per tab, `aria-current` on the active one, works with no JS. Counts on the tabs.
- **Suggestions tab:** sets whose suggestions differ go first, as a card each, the options side by side
  with their values, source, quote and today's approve / edit / reject buttons (one by one, as today).
  Then the ADR-010 groups (prices, hours, policies, rest) as `<details>` that fold; only the first is open.
  Each suggestion is one line (checkbox, name, short before ← after, source, status pill); the line opens
  (`<details>`) to show today's `SuggestionContent` and buttons. One sticky bulk bar at the bottom replaces
  the per-group "select all"; bulk rules (`mayGoInBulk`, `BULK_MAX`) stay as they are.
- **Facts tab:** a section menu (`?view=facts&section=<s>`, default `contact`; a scrolling chip row on a
  phone) and one section shown at a time as a compact table. Drop the per-row "מאושר" pill and show the
  source only when it is not the owner ("אתם"); keep the quote link. A dot on a section that has a
  waiting suggestion. A search box (client enhancement) that, when it has text, filters facts across all
  sections; without JS the page still works.
- **Changes tab:** today's `ChangesCard` and undo, moved here.
- Every message after an action (approve, reject, bulk, undo, the saved-change cookie) still appears and
  gets focus, on the tab the action came from: redirects carry `view`.
- New and changed Hebrew/English as keys in `messages/he.json` and `en.json`, new Hebrew marked for the owner.

### Out of scope
- Picking one option of a conflict and rejecting the rest in one click, "other value" (T209).
- Any API, schema, contract or proposals-module change. The section edit pages (`/details/<section>`).

### Acceptance criteria
1. `/details` shows header + version bar, stats, and the suggestions tab; the page with the demo data
   (`make demo-salon && make demo-proposals`) is far shorter than today (record before/after height).
2. Each tab and each facts section is reachable by URL and by keyboard; works with JS off.
3. Approve, edit-and-approve, reject, bulk approve and undo all still work and show their message on the
   right tab. Existing tests in `details/*.test.tsx`, `pending-and-wiring.test.tsx`, `suggestion-form.test.tsx`
   pass or are changed only where the markup moved (say which in the build log).
4. A role that may not edit sees all three tabs with no controls.
5. Phone (375 px) and desktop: no horizontal scroll, RTL correct, numbers not reversed.
6. Empty states: no suggestions (tab says so, stats 0), Brain never published, review could not be read.
7. `make verify` stages for web (lint, typecheck, test, build, e2e) green in CI; no hex values outside tokens.

### Files likely touched
`apps/web/src/components/` (details-overview, waiting-suggestions, waiting-list, brain-facts, changes-card,
undo, new small parts), `apps/web/src/app/[locale]/businesses/[id]/details/page.tsx`, `apps/web/src/business/`
(redirect targets of the actions, if they need `view`), `apps/web/messages/*.json`, tests beside them, `tests/e2e`.

### Tests
Unit: tab and section chosen from search params, bad values fall back; stats counts; conflict sets first;
first group open only; source hidden for the owner. Existing action tests keep the messages. E2E: open
the page, switch tabs, approve one suggestion, see the message on the suggestions tab.

### Risks, invariants and what to read first
`.claude/rules/web.md`, `docs/design/README.md` (tokens, logical classes), T201's task file (why the
focus and message rules are as they are). No hard-coded strings. Read `searchParams` defensively.

### Questions for the owner
None. Owner approval: given on 2026-12-05 (the mockup).

---

## Build log — written by `builder`

**Built.** The mockup at `/details`: title + small version bar (owner's button or "owner only"), the one-line banner,
three counter links, three tabs by `?view=` (`<a>`, `aria-current="page"`, counts), one panel drawn at a time.
`business/details-view.ts` reads `view`/`section` (anything else, arrays too, falls back to suggestions/contact) and counts
facts, conflicts (sets with `length > 1`) and the sections with a dot. Suggestions: conflict sets first as cards (today's
options and buttons), then ADR-010 groups as `<details>` (first open), each suggestion a line (box, name, short before →
after, source, pill) that opens to `SuggestionContent` and its buttons; one sticky bar (select all that may go in bulk,
approve), bulk rules unchanged. Facts: section menu (chips on a phone), one section as a `<table>` that stacks on a
phone, no "מאושר", no source for the owner's own word, quotes kept; a client-only search across sections (not drawn
without JS). Changes: `ChangesCard` in its tab, with an empty line.
**Decisions.** Message and focus rules are T201's; whatever holds a message is drawn `open` so focus reaches it. No
redirect needed `view`: decide and undo `refresh()` the current URL; edit-and-approve lands on the default (suggestions)
tab it came from. The select-all box sits outside the bulk `<form>`: React resets a form after its action (e2e caught it
drawn unchecked while still chosen). `CONFLICTS` lives in `business/suggestions.ts`, not the client module.
**Deviations.** No "missing" tile, no "open/close all", nothing pre-ticked. Docs fixed: `runbooks/review-suggestions.md`,
the screen-map row in `design/README.md`.
**Height, demo salon** (1 waiting; before = main on :3000, after = this build): 5,683 → 800 px (fits the viewport) at
1280, 9,871 → 854 px at 375. 12 demo suggestions on a throwaway business: 1,319 / 2,148 px (`evidence/T213/after-*.png`).
**Tests changed (markup moved):** `details/page.test.tsx` (pages take `searchParams`; facts per section as `<tr>`; no
"אתם"/"מאושר"; changes on `?view=changes`, empty says so), `details/suggestions.test.tsx` (groups are `<details>`, no
per-group select-all or "further" links, sr-only heading), e2e `details.spec.ts` (sections via the facts tab, search,
undo on its tab, a no-JS context), `suggestions.spec.ts` (opens folded lines, bar select-all, facts on their tab, phone
overflow). `suggestion-form.test.tsx`, `pending-and-wiring.test.tsx` unchanged. New: `details-view.test.ts`, tab tests.
**Commands.** `make lint` exit 0 · `make typecheck` exit 0 · `make imports` 19 kept, 0 broken · `make test` 1625 passed,
1 skipped; web 2744 passed · `make e2e` (runs `make build`) 38 passed. `make verify` not run (fast track).
**Hebrew for the owner (drafts):** new `Details.tabsLabel`, `tabs.*`, `statsLabel`, `stats.*`, `sectionsLabel`,
`waitingHere`, `columns.*`, `search.*` (with `found`), `Suggestions.selectEvery`, `Changes.empty`; changed
`Suggestions.rejected` ("בלשונית"); removed unused `Details.approved`, `Suggestions.selectAll`, `further`, `Publish.explain`.
**Fix pass:** R1–R5 fixed in 8087e14 (keyed lines; select-all above the list, bar only once chosen, `scroll-mb-32`;
`ScrollRow`; back/retry keep `view`/`section`; search reads shown words, says the count). Tests: unit + e2e for each;
`make lint`/`typecheck` exit 0, web 2744 passed, `make e2e` 38 passed. Open: not measured on `make demo-proposals` data.

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| R1 | minor | `components/waiting-list.tsx:431-438` | `one.sets.map(... => [line(...), after(...)])` returns unkeyed arrays. React matches nested arrays by position, so when a decided line leaves, every later line's `<li key>` is compared with the line that used to be in its place and is mounted again. Each later `<details>` the owner opened closes. Wrap the pair in `<Fragment key={set.rows[0].id}>` | Open "כל השאר", open lines B and C, approve A above them. B and C come back closed | fixed in 8087e14 |
| R2 | minor | `components/waiting-list.tsx:339` and `:353` | The bulk bar now shows whenever anything may go in bulk, not only once something is chosen. At 375 px it wraps to two rows: about 110 px tall, plus `bottom-3`, so about 122 px. `scroll-mb-24` keeps only 96 px clear, so a control reached by Tab, or a message that gets the focus, can stop under the bar (WCAG 2.4.11), and the bar covers about 18% of a phone screen all the time | `after-suggestions-375.png`: the bar covers the top of the conflict card. At 375 px, Tab down a group's open line: its "דחייה" button stops partly behind the bar | fixed in 8087e14 |
| R3 | minor | `components/details-overview.tsx:128`, `components/brain-facts.tsx:90` | On a phone, the tab row and the row of section chips scroll sideways, and nothing brings the current item into view. The third tab shows as one letter, and the selected section chip (with its dot) is cut off or out of sight | `after-facts-375.png`: "שינויים אחרונים" shows as "ש", and the current chip "שירותים" is clipped at the edge | fixed in 8087e14 |
| R4 | minor | `components/details-section.tsx:51` (back link), `components/details-overview.tsx:75` (`ReviewError` retry) | Both lead to `/details` without `view`/`section`, so the owner lands on the suggestions tab, not where they were. The section pages are out of scope for this brief, but the flow facts tab → section → "Back" is new with this task and loses the owner's place. One line each: `viewHref(page, "facts", section)` | `?view=facts&section=hours` → "עריכה" → back link: suggestions tab. On `?view=changes` with `/proposals` down, "retry" opens the suggestions tab | fixed in 8087e14 |
| R5 | minor | `business/details-view.ts:47-55`, `components/fact-search.tsx:34` | The search looks in the stored values, not in the words shown. Enum and boolean fields never match their Hebrew label. When there are results, nothing is announced (the status line is empty) | Search "חם" (tone `warm`), "עברית" (languages `he`) or "סגור" (a closed day): "לא מצאנו…", though the row on screen says that word | fixed in 8087e14 |

Checked and fine: the select-all box outside the bulk form, which still sends every chosen id as a hidden `proposal` and stays ticked after a failed post (unit tests and the e2e "API down" step). Conflict options are never bulk (the API puts `suggestions_differ` in `blocks`). Messages and focus follow T201: a row's message opens its line and group, a gone row's message lands after the one before it or at the top of its group, and bulk and edit-and-approve messages go above the list. Undo uses `refresh()` and stays on `?view=changes` (e2e). `viewOf` handles arrays, case and `__proto__`. Read-only roles see no form, button, input or bar on any of the three tabs (tested). The empty, never-published and review-error states work. No-JS tabs and sections work (e2e), and the search is not drawn without JS. There is no hex and no physical class in the diff, and every new string is in both catalogues. No change to the API, schema, contracts or routes, so it stays on the fast track. Rerun here: web `vitest` 2744 passed, `tsc` and `eslint` clean.

Verdict: ready. No blockers or majors; 5 minors. Note for the orchestrator: criterion 1 has a "before" height only for the 1-suggestion salon (5,683 → 800 px). The 12-suggestion case has "after" only.

---

## Outcome — written by the orchestrator

- Pull request: #96
- What works: "מוח עסקי" is three tabs (`?view=`), conflicts first, suggestions folded by category, one facts
  section at a time (`&section=`) with a search across all of them, changes and undo on their own tab. The demo
  salon's page went from 6,306 px to 750 px (orchestrator, browser, 2026-12-05); phone and desktop looked at.
- Review: 5 minors, all fixed in 8087e14 and checked against each finding.
- Not done on purpose: one-click "pick this option, reject the rest" in a conflict card (T209).
- Added to `BEFORE_PILOT.md`: nothing.
- Docs changed: `docs/runbooks/review-suggestions.md`, the screen-map row of `docs/design/README.md`.
