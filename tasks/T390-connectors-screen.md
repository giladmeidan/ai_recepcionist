---
id: T390
title: "חיבורים" shows Google Calendar and our diary as one clear choice
group: upgrades
track: fast
tags: ui
depends: T348
touches: `apps/web` ("חיבורים" only), `messages/*.json`, three browser tests
status: done
lane: project thread
branch: task/T390-connectors-screen
pr: 253
done: 2027-01-01
waits:
spend:
---
# T390: "חיבורים" shows Google Calendar and our diary as one clear choice

## Brief

### Goal
The owner (2027-01-01): "I dont like how the panels of the google calender and our claender looms like together in the screen." On "חיבורים" they see at a
glance which calendar takes the bookings, and switch on the other one. Approved on the pictures the same day ("Yes, build it").

### In scope
- Where our diary is offered (local setup, owner or administrator): a section "היומן לתורים" with two matching cards, a strip on each that says whether
  appointments are booked there, and the one switch on the card not in use. WhatsApp has a row of its own below.
- Google's card says true things while our diary is the one used (its state, what she would do, the notice, the disconnect question).

### Out of scope
- The API, the database, the price, who sees our diary, and where it is not offered: the layout there stays.
- Sorting appointments before a switch, or a confirmation (T354). The switch stays one action that can become a link.

### Acceptance criteria
1. Google used: its card says so, and the switch is only on our card; the other way round when our diary is used.
2. Google chosen but not connected, or needing a reconnect: a warning strip, never "in use".
3. Our diary used: Google's card never says that she books there or that she stopped booking.
4. The mode could not be read: it says so, with no strip and no switch.
5. Where our diary is not offered, the page shows its two cards as before.
6. A refused switch still lists what to check and takes the focus; so does the line after a switch.
7. Hebrew and English, 1280 and 390 px, no sideways scroll.

### Files likely touched
- `apps/web/src/components/integrations-*.tsx`, `diary-mode-card.tsx` (goes), `apps/web/messages/*.json`, `tests/e2e/integrations.spec.ts`

### Tests
- Unit: criteria 1 to 5 in `integrations-calendar-choice.test.tsx`. Browser: the switch, its refusal and the cards (`diary-staff`, `diary-draft`, `integrations`).

### Owner approval
Given on: 2027-01-01, on the decision card with the pictures.

---

## Build log

- `integrations-calendar-choice.tsx` replaces `diary-mode-card.tsx`; the two connection cards keep their behaviour and take a small prop each.
- Headings: under a section's heading the cards are one level down (`h3`).
- Decided: "קובעת תור, כשיומן Google מחובר" on the WhatsApp card became "קובעת תורים ביומן של העסק, כשהוא מחובר", because it was not true with our diary.
- Decided: where our diary is used, our card also has "פתיחת היומן".
- Evidence, local: the web unit tests of the touched files (1,397) passed, and the three browser specs (9 of 9); CI runs the whole gate.
- Pictures: `tasks/evidence/T390/`, from the real app with sample connections.

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | major | `integrations-calendar-choice.tsx` | A failed switch was said above both cards, off screen on a phone | 390 px, the call lost | fixed in d6f03ba |
| 2 | minor | both cards | With the choice unread, the cards still implied that Google is used | `mode={null}` | fixed in d6f03ba |
| 3 | minor | `unusedText.not_connected` | It said to connect first, while the switch works without a connection | Our diary used, Google never connected | fixed in d6f03ba |
| 4 | minor | our card | "In use" with nobody on the team; the card now says who is booked | Switch in a new business | fixed in d6f03ba |
| 5 | minor | `diary-staff.spec.ts` | The focus after a switch, and a failed one, had no test | Delete the focus line | fixed in d6f03ba |
| 6 | minor | `docs/design/README.md` | Described the old card | Search "היומן לתורים" | fixed in d6f03ba |
| 7 | nit | the strip | "Not connected" beside the pill "connected" on a machine without Google | `configured: false` | fixed in d6f03ba |
| 8 | nit | `data-own-diary` | "other" when unread | `mode={null}` | fixed in d6f03ba |

Verdict: changes needed (the major only); all eight fixed in one pass.

---

## Outcome

- Pull request: 253.
- Added to `BEFORE_PILOT.md`: nothing. Not tried on a real phone.
- Docs: `docs/design/README.md`, "The calendar as one choice".
