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

## Outcome
