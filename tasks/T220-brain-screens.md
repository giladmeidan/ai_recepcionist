---
id: T220
title: The Business Brain in the new look: version bar and draft banner, counters, kit tabs, waiting suggestions (conflicts first, folded groups, sticky bulk bar), the facts table that scrolls in its box on a phone with a sticky name column, changes and undo, the section, entry and suggestion forms on kit fields; status pills are the kit Badge
group: upgrades
track: fast
tags: ui
depends: T216
touches:
status: done
lane:
branch: task/T220-brain-screens
pr: 108
done: 2026-12-08
waits:
spend:
---
# T220 — Keep the Brain in the new look

| | |
|---|---|
| Phase | Upgrades and additions (redesign, `docs/plan/redesign-plan.md`) |
| Track | `fast` (screens only; `reviewer` and `ux-reviewer`) |
| Tags | `ui` |
| Depends on | T216 |
| Branch | `task/T220-brain-screens` |
| Status | see `tasks/BOARD.md` |

## Brief — written by the orchestrator (fast)

### Goal
"מוח עסקי" and its section, entry, new-entry and suggestion pages read as serious business software in the light
navy-and-cobalt look of `docs/design-system.md` (ADR-029), with the right density, in he and en, phone to desktop.

### In scope
- The overview (`details/page.tsx`, `details-overview`): the version bar with publish and the draft banner (kit
  `Alert tone="warning"`, no role); the three counters; the tabs as kit `TabsList`/`TabLink` (still `?view=` links).
- Waiting (`waiting-suggestions`, `waiting-list`, `suggestion-content`, `source-line`): conflicts first as
  side-by-side cards; groups folded; each suggestion a line that opens; the sticky bulk bar (`z-sticky`, `shadow-lg`).
- Facts (`brain-facts`, `facts-table`, `fact-search`, `entry-value`, `link-row`, `scroll-row`): one section at a time
  as a real table on one card with hairlines between rows (source, quote, search); on a phone it scrolls inside its
  own box, never the page.
- Recent changes and undo (`changes-card`, `undo`).
- The section, entry ("new" too) and suggestion pages and their forms (`details-section`, `details-form`,
  `details-fields`, `form-fields`, `day-fields`, `suggestion-form`, `suggestion-view`, `details-load-error`): kit
  `Label`, `Input`, `Select`, `Textarea`, `FieldHint`, `FieldError`, `PageHeader`; day/hours fields aligned.
- `status-pill.tsx`: becomes a thin wrapper over the kit `Badge` (same props `tone` approved/neutral/warning/danger;
  approved → `success` with `check`). `status-cue.ts` and `STATUS_CUE`: the kit's cobalt soft look.
- The publish warning box (`publish-form`): stays an inline box under the button (not `Dialog`: the heading takes
  the focus and the box lives in the form, which `setup.spec.ts`, T219's, asserts), restyled as the kit warning look.
  Its props, text, focus and submit behaviour do not change. Links move from `text-primary` to cobalt (`text-brand`).
- Unit tests and e2e specs (`details`, `details-refusals`, `suggestions`, `statuses`) updated only where an asserted
  role, class or text changed. New Hebrew strings (if any) marked for the owner in the Build log.

### Out of scope
- `apps/web/src/business/**` logic, server actions, proposals, publish/undo behaviour, routing, data loading.
- `sources-panel`, `website-form`, setup, playground, frames, `packages/ui` (a missing token or kit part: ask the
  orchestrator, never add it). `tasks/BOARD.md`, `HANDOFF.md`, `tasks/BEFORE_PILOT.md` (proposed lines go in Outcome).
- No merge, no merge of `main`, no clean-up: this task session stops at the pull request.

### Acceptance criteria
1. Every Brain page and tab renders in the new look in he (RTL) and en at 390, 768 and 1440 px, in the empty,
   waiting, conflict, error and saved/undo states; no horizontal page scroll at 390 (the facts table scrolls in its box).
2. No hand-drawn pill, banner or tab is left in the owned files: `Badge`, `Alert`, `Tabs`, fields, `Button` from the kit.
3. `publish-form`, `entry-value`, `status-pill` keep their props and behaviour (setup and sources still render them).
4. `pnpm --filter web lint`, `typecheck` and unit tests pass; `design-rules`, `physical-classes`, `frames` guards pass.
5. The affected e2e specs pass locally if the stack runs (CI is the judge).
6. Screenshots in `tasks/evidence/T220/` (from `make demo-salon` + `make demo-proposals`): overview he 1440 and 390,
   waiting with a conflict, facts table on a phone, an entry form with an error, en 1440.

### Files likely touched
Routes `apps/web/src/app/[locale]/businesses/[id]/details/**`; the components listed above and their tests;
`tests/e2e/{details,details-refusals,suggestions,statuses}.spec.ts`; `apps/web/messages/{he,en}.json` (only the
namespaces these components already use).

### Tests
Existing unit tests kept green; add a test that `StatusPill` maps each tone onto the `Badge` (approved has the check).

### Risks, invariants and what to read first
`docs/design-system.md` (all), ADR-029, `.claude/rules/web.md`, `docs/design/README.md` ("Recurring patterns" and
the Knowledge row), `docs/design/screens/Knowledge.dc.html` and `Publish.dc.html` (layout only), `tasks/evidence/T213/`.
T219 restyles the setup screen in parallel: keep shared components' DOM roles and text stable.

### Questions for the owner
None.

### Owner approval
Not needed (fast, `ui`, no scope change).

---

## Build log — written by `builder`

- **Built:** every Brain page on the T216 kit. `StatusPill` wraps `Badge` (approved → `success` + `check`; same props,
  `status-pill.test.tsx`). Draft banner, publish warning, review/load errors, decision and saved messages are `Alert`s
  (banner no role; the load error's live region stays the `<p role="alert">` inside). Tabs are `TabsList`/`TabLink`
  (`?view=` links, counts as `Badge`), 2×2 on a phone, one row from 640 px with the current tab scrolled into view
  (`CurrentInView`). `PageHeader`, `FieldError`/`FieldHint`, `buttonVariants` for the delete summary; links and the back
  link `text-brand`; `STATUS_CUE`/`BOX` the info Alert look; bulk bar `z-sticky` + `shadow-lg`; no raw z number.
- **Facts:** one table on one card that scrolls in its own focusable, named box (`role="region"`, `aria-labelledby`
  the `h3`); the box is `relative`, else the quote's `sr-only` words widened the page by 79 px at 390.
- **Day fields aligned:** the week's state select moves down by the time labels' height while the hours show.
- **Deviations:** the edit-mode details form is on the page ground (design-system §14); read-only and the suggestion
  page keep cards. `status-cue.ts` also styles the forgot/reset password message (`rounded-xl`, tests pass).
  `back-link.ts` untouched (colour overridden with `cn`). No new Hebrew strings; no `messages` change.
- **Tests changed (markup only):** tab regexes (kit `<a data-slot="tab" aria-current … href>`), the conflict option's
  `rounded-lg`, the field error `<p … id role="alert">`, the saved region (`<div role="status">` + success alert).
- **Fix pass (review round):** C1 `toneOf` in `waiting-list.tsx`: success only for `approved` or a `many` with all
  approved; partial/zero `many` warning; `decided`/`rejected` info; refusals danger (`waiting-list.test.tsx`). U5 the
  title draws only the name in `<bdi>` (message split around a marker, no key change). U1 the section menu sits beside
  the table from `xl` (at 1024 the card would be 504 px), chips above below that. U2 `table-fixed`, `min-w-128`, name
  `w-28`/28 %, source `w-56`/30 %: values wrap in their cell, the name column is sticky on the card's white, and at
  390 the source header and start show at the box's end edge (box 512/356; 768 512/454; 1024 and 1440 fit; page
  overflow 0 in he and en at all four). C2 the version bar is `PageHeader`'s sibling (full width on a phone). U3 saved
  → success `Alert` in an always-present `role="status"` div. U4, U6 left (owner's wording).
- **Commands (fix pass):** `pnpm exec eslint --max-warnings 0 apps/web` ok, `prettier --check` "All matched files use
  Prettier code style!"; `pnpm --filter @aibos/web typecheck` "Types generated successfully", tsc clean;
  `pnpm --filter @aibos/web test` "Test Files 122 passed (122) · Tests 3473 passed (3473)"; the five e2e specs "12 passed (42.8s)".
- **Evidence:** `tasks/evidence/T220/` (demo salon, demo proposals, one conflicting pair "החלקה אורגנית" added by
  `suggest_facts.py`): overview with a conflict he 1440/390, en 1440, facts he 390/1440 and en 768 (fix pass), entry
  error 1440/390, bulk bar, publish warning, hours, changes, English suggestion names.

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| C1 | major | `apps/web/src/components/waiting-list.tsx:80` | The decision message's tone is `success` (cobalt fill and the kit's check mark: "it went through") for every result that is not a refusal or a rejection. That includes `decided` ("this was already handled, nothing to do") and `many` with `approved: 0` ("No suggestion was approved") or with some `notApproved` (a partial result, with a list of "these were not approved"). The look says that nothing worked was a success. No test pins the tone. | Tick two suggestions, have another tab approve both, then approve in bulk. `decideMany` returns `{status:"many", approved:0, notApproved:[…]}`, and the alert shows the check mark beside "אף הצעה לא אושרה". The same happens for a single approve of a suggestion decided elsewhere (`status:"decided"`). Fix: `success` only for `approved` and for `many` with `approved > 0` and no `notApproved`; a partial or empty `many` is `warning`; `decided` is `info`. Add a unit test per status → `data-tone`. | fixed in e1a32a9 |
| C2 | minor | `apps/web/src/components/details-overview.tsx:222` | `className="[&>div:last-child]:max-sm:w-full"` reaches into `PageHeader`'s private markup (the actions wrapper being its last `div` child). If the kit's markup changes, it stops working without any error, and the version bar stops filling the phone's width. | Change the order or wrapper in `page-header.tsx` and the version card on the overview at 390 px shrinks to its content. Nothing fails. Ask the orchestrator for an `actionsClassName` on the kit, as `TabsList` has `listClassName`, or give the card the full width from its own side. | fixed in 0d44aa3 |

Checked, no finding: the diff stays inside the brief's files, with no `business/**`, action, routing or `messages` change. `publish-form` keeps its props, the `h2` that takes the focus inside the form, and its submit and cancel (the `Alert` title slot is a `div`, so the `h2` is valid). `status-pill` keeps its props, and its new test fails if any tone mapping or the check breaks. The `FieldError` ids still match `aria-describedby`, the region is always in the page, and an empty one draws no icon. The draft banner and `ReviewError` have no role. The load error's `p role="alert"` is kept. The facts scroll box is a named, focusable `region` whose ids match its `h3` (in search mode too), and the 375 px sideways-scroll e2e covers it. The `cn` merges (`text-h1` with a colour, `BACK_LINK` with `text-brand`) are safe through the kit's `extendTailwindMerge`. No hex and no physical classes in the added lines. The test edits keep their assertions. `status-cue` reaches only the forgot and reset password forms (radius only). Ran: `vitest run` on the components, details pages and guards (30 files, 843 passed; details 6 files, 267 passed); `pnpm --filter @aibos/web typecheck` is clean.

**Verdict:** changes needed (C1).

### UX — `ux-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| U1 | major | Facts tab, `apps/web/src/components/brain-facts.tsx:189` with `facts-table.tsx:25` | At 768 px the section menu (12rem) sits beside the facts card from `md` while the sidebar takes 232 px, so the card is 246 px wide. That is narrower than on a 390 px phone (356 px). The table is now `min-w-lg` (512 px), so only the fact name and half the value show; the "Source" column and its quotes are entirely off-screen; the search placeholder is cut ("For example "keratin" or "Fr"). On this screen a tablet is worse than a phone. | 768 px, he or en, `/businesses/<id>/details?view=facts&section=services`: the region measures `scrollWidth 512 / clientWidth 246`. Screenshot `review/facts-en-768.jpg`. Put the menu beside the card from `lg` (or `xl`) instead of `md`, so 768 gets the phone layout (chips above, full-width card). | fixed in 0d44aa3 |
| U2 | major | Facts tab at 390, `apps/web/src/components/facts-table.tsx:25` | The table keeps 512 px in a 356 px box, so the whole third column ("מקור": source and quote) and its header are out of view. Nothing on screen shows the box scrolls. The visible edge cuts the value text mid-word ("…כולל קרנ"), and rows with a quote show a tall empty band with no visible reason. A salon owner on a phone will not find where a fact came from, which is the point of this table. | 390 px, he, `?view=facts&section=services`, scroll to "עיצוב גבות" / "חפיפה וסירוק". Screenshot `review/facts-he-390-source-hidden.jpg`. Keep the in-box scroll the brief asks for, but stop the cut text and show that there is more: for example, a smaller minimum so the source column starts in view, or a visible scroll cue at the box's end edge. | fixed in 0d44aa3 |
| U3 | minor | Section edit page, `apps/web/src/components/details-form.tsx:122` | After a save, "נשמר." shows in the info look (`STATUS_CUE`: faint cobalt, no icon). The overview's `SavedNotice` for the same news is a success `Alert` with the check (`undo.tsx:146`). The same "saved" looks two ways. Design-system §1 and §14 say success has the check mark, and the info look without it reads as information, not done. The "השינוי בוטל." after an undo has the same look. | 1440 px, `/details/contact`, change the street, press "שמירה": the box has no check. Compare a new entry saved from `/details/services/new` (the success Alert on the overview). | fixed in cf45132 |
| U4 | minor | Waiting empty `waiting-list.tsx:364`; changes empty `undo.tsx:183` | The empty states are not one pattern and neither gives a next step. "Waiting" uses the kit `EmptyState` (icon tile, dashed card), but on a new business (0 facts, 0 suggestions) it only says there is nothing waiting, with no way on to "מקורות" or the setup agent. "Recent changes" is a centred grey line in the card, not the kit `EmptyState`. Rule: empty states say what to do next. | The T219 test business (0 everything), 390 px, `/details`, then `?view=changes`. Wording is the owner's (see note). | dropped (owner's wording, noted in Outcome) |
| U5 | minor | Waiting list in `en`, `apps/web/src/components/waiting-list.tsx:311` and `:333` | The suggestion title "{name}, suggestion {index} of {count}" (en.json:283) is drawn inside one `<bdi>`. The Hebrew name makes the whole thing right-to-left, so an English page reads "suggestion 1 of 2 ,החלקה אורגנית" (the comma lands on the wrong side, the suffix before the name). Only the name should be isolated. This was there before T220, but en LTR is in this task's criteria. | `/en/businesses/<id>/details`, 1440 px: the conflict cards and the rows "suggestion 1 of 2 ,צבע שורש" (also the builder's `overview-en-1440.png`). | fixed in e1a32a9 |
| U6 | minor | Hours form, `apps/web/src/components/day-fields.tsx:106` and `:128` | On a closed day (שבת) the new cobalt toggle "הערה ⌃" sits directly above a field whose label is also "הערה", so the same word appears twice in a row. The toggle styling makes this more visible than before. | `/details/hours`, 390 or 1440, "יום שבת" (closed, note open). | dropped (owner's wording, noted in Outcome) |

Checked, no finding: `dir`/`lang` follow the locale (rtl/he, ltr/en). No horizontal page scroll at 390 on the overview, waiting (with the bulk bar), facts, hours, contact or the empty business (`scrollWidth` 390). Tap targets: every control measured is 44 px or more (checkbox labels 44×44, the "עריכה" link 44, section chips 44, the day toggle). The sidebar items are 40 px at desktop, which the design system allows. Focus: real Tab presses show the cobalt outline on the conflict option's "אישור", and the order runs publish → counters → tabs → select-all → conflict → groups. Headings go h1 → h2 → h3 on the waiting and facts views. LTR fields (phone, email, website) are `dir="ltr"`. No green anywhere. Saved → undo works and restores the value. Not checked live: the error states (seen in the builder's shots and the unit tests only) and the publish warning at 390.

Notes for the owner: (a) The builder's point: the edit-mode details form on the page ground (no card) matches design-system §14 ("a single form… not in a card") and reads well at 1440 and 390. The suggestion page keeps its two side-by-side cards, which is justified because there are two things to compare. Fine as built. (b) The conflict card's two options are boxes inside the card. That is your T213 mockup's `.choice` pattern, not a nesting slip. (c) Wording: the empty "waiting" and "recent changes" lines (`Details`/`Undo` keys) could tell the owner where to go next (sources or the setup agent). Yours to decide.

**Verdict:** changes needed (U1, U2).

---

## Outcome — written by the orchestrator (draft; the orchestrator session applies it)

- Pull request: #108 (https://github.com/giladmeidan/ai_recepcionist/pull/108). Review: C1, U1, U2 (majors) and C2,
  U3, U5 fixed in one pass, each checked against its finding; U4, U6 are wording, left to the owner.
- Proposed board line (Done): `| T220 | The Business Brain in the new look: version bar and draft banner, counters, kit tabs, waiting suggestions (conflicts first, folded groups, sticky bulk bar), the facts table that scrolls in its box on a phone with a sticky name column, changes and undo, the section/entry/suggestion forms on kit fields; status pills are the kit Badge | 2026-12-08, pull request #108 |`
- Proposed `BEFORE_PILOT.md` lines: none (no `Dialog` used: the publish warning stays inline, so the T216 dialog entry
  passes to the next task that uses one).
- Proposed `HANDOFF.md` lines: "T220 (Brain in the new look) in PR #108; owner to word the empty 'waiting' and
  'recent changes' lines (next step: sources or the setup agent) and the hours form's duplicate 'הערה' toggle/label."
- Note for T217: `status-cue.ts` (shared with forgot/reset password) now draws `rounded-xl`, the info Alert's corner.
