---
id: T329
title: Each card on "חיבורים" starts its heading with its connector's official logo (Google Calendar from Google's Workspace pack, the WhatsApp glyph from Meta's), unchanged, 32 px, in place of the grey "G" / "WA"; sources and rules in `docs/references/connector-logos.md`
group: phase-3
track: fast
tags:
depends:
touches:
status: done
lane:
branch: task/T329-connector-logos
pr: 175
done: 2026-12-17
waits:
spend:
---
# T329 — Each connector's official logo on its "חיבורים" card

| | |
|---|---|
| Phase | Upgrades and additions |
| Track | `fast` |
| Tags | ui |
| Depends on | — |
| Branch | `task/T329-connector-logos` |
| Status | see `tasks/BOARD.md` |

## Brief — written by the orchestrator

### Goal
The owner (2026-12-17): each card on "חיבורים" (`/businesses/<id>/integrations`) shows its connector's official logo,
Google Calendar and WhatsApp, in place of today's text placeholder ("G", "WA" in a grey box). Brand rules matter, so we
use the brands' own files unchanged, as the Google sign-in button does with `public/google-g.svg`.

### In scope
- The two files are already on the branch, taken from the official packs and read in full:
  `apps/web/public/google-calendar.png` (64×64, Google ships Calendar only as PNG) and `apps/web/public/whatsapp-glyph.svg`.
  Sources, hashes and rules: `docs/references/connector-logos.md`. Do not edit, re-export or optimise them.
- In both cards' heading row (`integrations-calendar-card.tsx`, `integrations-whatsapp-card.tsx`) replace the
  `size-9` placeholder `<span>` with `<img src=… alt="" aria-hidden="true" width={32} height={32}>` (with the same
  eslint comment and reason as `google-button.tsx`), `shrink-0`, first in the row, so it sits at the start in RTL and
  in English. No background box, border or colour classes around it (the brands forbid altering the mark).
- `WhatsappLoadError`'s heading gets the same logo in the same row shape, so the card looks the same when it fails.
- Remove the now-unused `Integrations.calendar.mark` and `Integrations.whatsapp.mark` keys from `messages/he.json`
  and `messages/en.json`.

### Out of scope
Anything else in the cards: text, what is written to the calendar (another session changes the calendar card's body;
touch only the heading row), the screen's layout, other logos.

### Acceptance criteria
1. Each card, in every state and both locales, renders one `<img>` with its file, `alt=""`, `aria-hidden="true"`, 32×32,
   before the `<h2>` in source order; the WhatsApp load-error card too.
2. The heading text, the address or number line, and the status pill are unchanged; the pill stays at the row's end.
3. No colour value, `fill`, `filter` or background class is applied to the logo; no component holds a colour value.
4. The placeholder text "G" / "WA" and the `mark` keys are gone; `make lint`, `make typecheck` and the web tests pass.
5. On phone (375 px) and desktop (1280 px) widths, Hebrew, the logos are 32 px, crisp, aligned with the heading's
   first line, and nothing wraps differently than before (screenshots by the orchestrator with `make start`).

### Files likely touched
- `apps/web/src/components/integrations-calendar-card.tsx`, `integrations-whatsapp-card.tsx` (heading rows only)
- `apps/web/src/components/integrations-calendar-card.test.tsx`, `integrations-whatsapp-card.test.tsx`
- `apps/web/messages/he.json`, `apps/web/messages/en.json` (two keys removed)

### Tests
- Calendar card test: for each state, the markup contains `src="/google-calendar.png"` with `alt=""` and
  `aria-hidden="true"`, once, and before `<h2`. No "G" placeholder.
- WhatsApp card test: the same with `/whatsapp-glyph.svg`, for each state and for `WhatsappLoadError`.
- Check whether `tests/e2e/integrations.spec.ts` relies on the placeholder text; adjust only if it does.

### Risks, invariants and what to read first
- `google-button.tsx` (the pattern), `docs/design-system.md` (no colour values in components), the reference note.
- Next's `<Image>` is not used for these fixed tiny files (as in `google-button.tsx`).

### Questions for the owner
None.

### Owner approval
Not needed (fast, `ui`); the download of the two official files was approved on 2026-12-17.

---

## Build log — written by `builder`

Built: the heading row of the calendar and WhatsApp cards (and `WhatsappLoadError`'s heading, now in the same
`flex items-center gap-3` row) starts with `<img src=… alt="" aria-hidden="true" width={32} height={32} className="shrink-0">`
(plain img, same eslint comment as `google-button.tsx`); the grey "G"/"WA" box and the two `mark` keys are gone.
Logo files untouched. Calendar card body untouched.
Tests: one test per card, in he and en, for every state (connected, needs reconnect, not connected, not set up; the
WhatsApp load error too): the exact `<img>` once, before `<h2`, no placeholder text. Seen red, then green.
Decision: the load error row uses `items-center` (single-line heading); the cards keep `items-start`.
e2e: `tests/e2e/integrations*.ts` does not mention the placeholder text; unchanged.
Commands: `pnpm vitest run` of the two files: 157 passed; `make lint`: clean; `make typecheck`: clean.
Not run: `make test` whole stage, screenshots (criterion 5, the orchestrator's).

---

## Review — written by `reviewer`

Verdict: ready. 0 blockers, 0 majors, 0 minors.

Checked: both card diffs touch only the heading row (calendar body untouched); the `<img>` is first in the row, `alt=""`,
`aria-hidden`, 32×32, `shrink-0`, no colour/filter/background class; `WhatsappLoadError` has it in the same row shape;
both `mark` keys gone from he and en and no `t("mark")` left in the two cards; the two card test files pass (157);
the tests assert the exact `<img>` once, before `<h2`, and no placeholder, in each state and both locales, so they
fail if the logo or order breaks; SHA-256 of the PNG and the SVG match `docs/references/connector-logos.md`; the SVG has
two `<path>`, one `fill` style, no script, event handler or external reference; no new dependency, env var or ADR need.
Not checked (the orchestrator's, criterion 5): 375/1280 px screenshots, in particular the 32 px logo against the
heading's first line with `items-start`, and the load-error row with `items-center`.

---

## Outcome — written by the orchestrator

Pull request #175. Both cards on "חיבורים" now start their heading with the brand's own logo, 32 px, unchanged: the
Google Calendar icon (PNG; Google publishes it only as PNG) and the green WhatsApp glyph (SVG), in place of "G" / "WA".
The WhatsApp load-error card has it too. Sources, hashes and the brands' rules: `docs/references/connector-logos.md`.
Looked at by the orchestrator on 2026-12-17 in Hebrew at 375 px and 1280 px (this branch's web app on port 3001
against the running API): both logos load at 32×32, at the start of the heading row, the heading and pill unchanged.
The screenshots show the owner's Google address, so they were given to the owner and are not committed.
Not done: no `HANDOFF.md` change (nothing in flight changed). Reviewer: ready, no findings.
