---
id: T097
title: One name for the receptionist: "המזכירה", and "המזכירה הדיגיטלית" to customers
group: phase-0
track: fast
tags: ui
depends: T102, T105 (done)
touches:
status: done
lane:
branch: task/T097-one-name
pr: 92
done: 2026-12-04
waits:
spend:
---
# T097 — One name for the receptionist

| | |
|---|---|
| Phase | 1, its close (the Phase 1 screen review, major 3) |
| Track | `fast` |
| Tags | `ui` |
| Depends on | T102, T105 (done) |
| Branch | `task/T097-one-name` |
| Status | see `tasks/BOARD.md` |

## Brief — written by the orchestrator

### Goal
The owner and the customers meet one receptionist. The owner decided on 2026-12-04: "המזכירה" on the owner's screens, "המזכירה הדיגיטלית" when she introduces herself to customers.

### In scope
The browser title and the home page text (`apps/web/messages`), and the default greeting (`receptionist/texts.py`). English keeps "receptionist".

### Out of scope
- The model's prompt, which tells her to call herself "the salon's digital assistant" when asked. Changing it needs a new prompt version, new recordings and a real eval run, so it goes with the next prompt change.
- The home page's "under construction" text, other wording questions, and the greeting an owner wrote.

### Acceptance criteria
1. "פקידת קבלה", "פקידת הקבלה" and "העוזרת הדיגיטלית" appear in no text of `apps/` or `packages/`. [search]
2. The home page and the browser title show the new words in Hebrew. [looked at once]
3. A chat of a salon with no greeting opens with "שלום, אני המזכירה הדיגיטלית של …". [test]

### Review
`reviewer`, once.

### Owner approval
Given on 2026-12-04, typed in the orchestrator session ("Yes, use it").

---

## Build log — written by the orchestrator (three strings, no builder)

`he.json` (title, home), `en.json` (home), the default greeting, and the route test that now checks the name. Run: 2,496 web tests, `test_receptionist_routes.py` 33 passed, the cassettes 12 passed and 1 skipped (the recorder), ruff clean. Home page opened in Hebrew at desktop and phone widths: the new words and the new browser title show.

---

## Review — one round

### Code — `reviewer`

0 blockers, 0 majors, 1 minor (the board still asked the question): fixed with the board change in this pull request. Verdict: ready.

---

## Outcome — written by the orchestrator

- Pull request: #92.
- Added to `BEFORE_PILOT.md`: her name in the prompt, with the next prompt change.
