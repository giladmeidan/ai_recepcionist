---
id: T222
title: A fact the owner typed or said shows "אתם" ("You") as its source on the facts tab, so every fact shows its source (owner, 2026-12-09)
group: upgrades
track: fast
tags: ui
depends: T213, T212
touches:
status: done
lane:
branch: task/T222-own-word-source
pr: 117
done: 2026-12-09
waits:
spend:
---
# T222 — The owner's own word says "אתם"

| | |
|---|---|
| Phase | 2 — Setup agent and knowledge |
| Track | `fast` |
| Tags | `ui` |
| Depends on | T213, T212 |
| Branch | `task/T222-own-word-source` |
| Status | see `tasks/BOARD.md` |

## Brief — written by the orchestrator

### Goal
On "מוח עסקי" → "מה המזכירה יודעת", a fact the owner typed or said, with no approved suggestion behind it, shows
"אתם" ("You" in English) in the source column instead of an empty cell. This serves Phase 2 exit criterion 4 (every
fact shows its source). The owner decided this on 2026-12-09, after T212's verifier found the empty cells.

### In scope
- `brain-facts.tsx`: drop the `ownWord` guard so `FactSource` always renders. Its `origin === null` branch already
  says `Sources.you` ("אתם" / "You") for `source === "owner"`.
- The tests that pinned the empty cell, turned around.

### Out of scope
- The playground's fact panel (it shows no source either; the owner asked about the facts tab).
- Telling the interview apart from typing: both are the owner's word, so both say "אתם".
- New message keys: `Sources.you` exists in both catalogues.

### Acceptance criteria
1. A fact with `source: "owner"` and no origin shows "אתם" in its source cell (unit test, page render).
2. A fact with an origin still shows the origin's source and quote, unchanged (the existing tests stay green).
3. An origin of another entry does not leak: the fact shows "אתם", not that origin's source or quote.
4. A fact with `source: "website"` and no readable suggestions still shows "האתר" (unchanged).
5. The e2e facts tab: the facts typed in the test show "אתם".
6. Seen on the running app (demo salon, facts tab), both languages, one screenshot.

### Files likely touched
- `apps/web/src/components/brain-facts.tsx`
- `apps/web/src/app/[locale]/businesses/[id]/details/page.test.tsx`
- `tests/e2e/details.spec.ts`

### Tests
Vitest page render (criteria 1–4), Playwright (criterion 5), a screenshot (criterion 6).

### Risks, invariants and what to read first
- None to data or permissions: display only. The comment above `Fact` and the file's header say the source is
  "unsaid" for the owner's word; fix them.

### Questions for the owner
None.

### Owner approval
Not needed (fast, `ui`) · The decision itself: the owner, in chat, 2026-12-09 ("Yes, show אתם").

---

## Build log — written by `builder`

Built by the orchestrator (a two-line change). `brain-facts.tsx`: the `ownWord` guard is gone, so `FactSource` always
renders; its `origin === null` branch already said `Sources.you`. The file's header comment says so.
Tests turned around: the page test's every-row case now wants "|אתם|" on each owner fact (criterion 1), the
other-entry origin case wants "אתם" and no "האתר" (criterion 3); the e2e facts walk wants `Sources.you` (criterion 5).
Criteria 2 and 4 are the existing cases, unchanged and green. Both changed cases fail on the old code (checked).
Vitest: 4 files, 195 passed; eslint, tsc and prettier clean on the changed files.
Criterion 6: the worktree's web app on port 3001 against the shared API, the demo salon: "שירותים ומחירים" shows
"אתם" beside "קובץ · …" and "האתר · …" rows; English "Address and contact" shows "You"
(`tasks/evidence/T222/facts-he.jpg`, `facts-en.jpg`).

## Review — written by `reviewer`

**Verdict: changes needed** (0 blockers, 1 major, 1 minor). Vitest page test re-run by me: 83 passed.

- **major** `docs/runbooks/demo-phase-2.md:140-143`: still says what you said in the interview "has an EMPTY 'מקור' cell
  ... not 'אתם' ... That is a gap in the product". After T222 this is false, and the owner's demo follows the runbook word
  for word (step 4, "Every approved fact shows its source"). Fix: the three interview policies show "אתם" in "מקור"; drop
  the "gap" sentence. (Line 183, the playground panel with no source, stays true: out of scope.)
- **minor** `tests/e2e/details.spec.ts:154`: `.first()` plus `toContainText("אתם")` is a loose check; it would pass if
  "אתם" appeared in any other cell of that row. Narrow to the row's last cell (`.getByRole("cell").last()`). The three
  rows are typed by the form in this test, so source is `owner` with no origin: the assumption holds.

Checked and fine: criteria 1-5 map to the page test (every-row `|אתם|`, other-entry origin gives "אתם" and no "האתר"
and no `<details`) and the unchanged origin and website cases; `Fact`/`FactSource` has one user of `BrainFacts`
(`details-overview.tsx`), `FactSource` is also used only by `brain-facts.tsx` (the playground and suggestions screens use
their own code), so no other screen changes; the comments in `brain-facts.tsx` and `page.test.tsx` no longer say
"unsaid"; no other e2e spec asserts an empty source (`suggestions.spec.ts` and `receptionist-settings.spec.ts` only
check width and a link); screenshots exist in `tasks/evidence/T222/`. Not run by me: e2e and the 375 px width check for
the new text (short word, low risk). `tasks/T213-brain-layout.md` and `tasks/T212-judge-and-demo.md` mention the old
behaviour but are history; leave them.

Fixed by the orchestrator: the runbook's step 4 now says the interview's policies show "אתם"; the e2e check reads the
row's last cell with `toHaveText`. `make e2e E2E_ARGS="details.spec.ts"`: 1 passed (24.4s).

## Outcome

Merged by pull request #117 (2026-12-09). Every fact on "מה המזכירה יודעת" now shows a source; the owner's own word
says "אתם" / "You". Not changed: the playground's fact panel still shows no source (out of scope, said in the runbook).
