# Screen design

The owner's screen designs for the owner dashboard, made in Claude Design. **Every task that builds
or changes a screen follows them for layout, hierarchy, components and visual style.**

- **Source of truth (visual):** the canvas "BizOS — AI Business OS screens",
  <https://claude.ai/artifact/1YjakeWygshahXLs7rpmpP> (owner's account, private). Open it and press
  Play to click through; every screen's sidebar links to the others.
- **Copy in this repo:** [`screens/`](screens/) holds each artboard's source (`*.dc.html`) and the
  canvas index (`canvas.json`), synced 2026-11-29 from canvas version `1795803148-1ffa`. Read the
  markup for exact sizes, colours and structure. The files use the canvas runtime (`<x-dc>`,
  `support.js`), so they are reference, not code to copy: rebuild them with `packages/ui`
  components, Tailwind and next-intl.
- **When the canvas changes,** re-sync `screens/` and this file in a docs pull request, and note
  the new version above. If code and canvas disagree, the canvas wins on look; ask the owner if
  the change looks unintended.

## What the design does not decide

The design is a picture of the product, not its scope. Where they disagree, this order wins:
[product plan](../product/product_plan.md) and the task brief on **what** is built, the ADRs on
**how**, the design on **how it looks**.

- The screens show features beyond the MVP or beyond an ADR: cancelling and moving bookings
  (ADR-014 allows availability and create only), CRM, Outlook, voice settings, Arabic
  and Russian, call recordings, cost per call. Build only what the brief asks; leave the rest out
  rather than drawing it disabled, unless the brief says to show it as "coming soon".
- WhatsApp is MVP scope since ADR-021 (2026-12-01): the WhatsApp card on the Integrations screen
  is built by T318; the inbox's WhatsApp conversations by T309 and T319.
- **Copy:** the Hebrew in the screens is the owner's draft wording and a good starting point for
  locale keys, but it still goes into `messages/he.json` and `messages/en.json` as keys, and new
  or changed wording is marked for the owner (`.claude/rules/web.md`). No string is hard-coded.
- **Demo data** (מספרת דנה, phone numbers, prices, counts, percentages) is illustrative. Never
  ship it as fixed text; it comes from the API or the seed.
- **Product name:** "BizOS" in the sidebar is the canvas's working name; use the name in the
  locale files.
- **Physical CSS:** the markup uses inline styles. Translate to logical Tailwind classes (`ms-`,
  `pe-`, `start`, `end`); never copy `left`/`right`.

## Visual style: "V1 soft charcoal"

Dark theme only (owner decision, 2026-11-29: dark only for now; a light theme would be a new board row). Hebrew RTL first (`lang="he" dir="rtl"`). These values are the shared tokens
in `packages/ui/src/styles/globals.css` (T063): the only file where a hex value may be written.
`packages/ui/src/styles/tokens.test.ts` pins every value below and checks the contrast of every pair
of text and fill. Tasks use the token names and add any missing token there, never a hex value in a
component (`apps/web/src/design-rules.test.ts` fails on one).

### Colour

| Role | Token (shadcn name) | Value | Used for |
|---|---|---|---|
| Page ground | `--background` | `#17191A` | page background, input fill |
| Card / panel | `--card` | `#1F2223` | cards, sidebar items, secondary buttons |
| Raised surface | `--secondary` | `#262A2B` | agent chat bubbles |
| Track / neutral chip | `--muted` | `#2A2E2D` | progress track, neutral pills (עובדה, הוחלפה) |
| Border / input border | `--border`, `--input` | `#2C302F` | every 1 px border |
| Text | `--foreground` | `#E9EEEB` | body and headings |
| Secondary text | `--muted-foreground` | `#8E9692` | labels, descriptions, table meta |
| Faint text | `--subtle-foreground` | `#5B6460` | disabled text only (2.89:1 on the page ground, 2.62:1 on a card, below the 4.5:1 readable text needs; placeholders use `--muted-foreground`) |
| Accent (emerald) | `--primary` | `#3FB984` | primary button, links, focus ring, active states, success |
| Accent hover | `--primary-hover` | `#5FD3A0` | link hover |
| Text on accent | `--primary-foreground` | `#0D1F17` | label on the primary button |
| Accent soft fill | `--accent`, `--accent-foreground` (`#3FB984`, its text) | `#1C3027` | selected toggle, icon tiles, "approved" pill |
| Accent border | `--accent-border` | `#2E7D5B` | selected toggle border, text selection |
| Accent faint fill | `--accent-faint` | `#23302A` | owner chat bubble, segmented control's selected item |
| Warning | `--warning`, `--warning-soft` | `#D9A54A` on `#33291A` | "needs checking", draft, handed to a person, publish warning |
| Danger | `--destructive`, `--destructive-soft` | `#E07A7A` on `#352020` | conflict, failure, missing, "before" values |
| Info | `--info`, `--info-soft` | `#79A9E0` on `#1D2838` | booking made, message taken, provider logos |

Status pills are always text colour on its own soft fill (for example warning text `#D9A54A` on
`#33291A`), never a solid colour with white text. Check contrast at 4.5:1 for 12–13 px text.

### Type

- Fonts (replaced by T216, redesign plan decision 3): **Heebo** (Hebrew), **Inter** (Latin), **IBM Plex Mono**
  (technical details, tool calls, IDs). Weights 400, 500 and 600; 700 only for the display heading
  (`text-display`). The canvas still shows IBM Plex at 400 and 500: its layout holds, its fonts do not.
- Sizes in use: page title 24 px (`h1`, weight 500, on all eight app screens; onboarding hero 32;
  26 px is only the size of the KPI numbers), card title 15–18, body 14, secondary 13 (`text-small`),
  meta and table 12, overline 11. Line height about 1.6 for multi-line Hebrew.
- Numbers, phone numbers, times, URLs and Latin names sit inside Hebrew text with `dir="ltr"` (or
  `<bdi>`) on the value.

### Shape and spacing

- Radius: 12 px cards, 8 px buttons, inputs and toggles, 10 px icon tiles, 4–6 px pills and
  small chips, 3 px progress bars.
- Card: `#1F2223` fill, 1 px `#2C302F` border, padding about 18–20 px (28–32 on the onboarding
  form). Gaps of 20 px between cards, 32 px between page sections.
- Controls are 44 px tall (buttons, inputs); toggles and chips 36 px.
- Focus: 2 px emerald outline, 2 px offset, on every focusable element.
- Icons: 16 px inline stroke icons, 1.5 stroke, round caps, no emoji. Directional icons mirror in
  RTL.

## Layout

Built so far: two frames.

- **Sidebar** (T073), on every page of a business: the product, the business with its city (its category
  until there is one), the group "תפעול יומי" with "סקירה", the group "הקמה והגדרות" with "סוכן הקמה" (T203), "מוח עסקי" (T102, T201; with the badge of what waits, for who can decide), "שיחת ניסיון" (T105),
  "כל העסקים" after the groups (the way back to the businesses list, not in the design), then, above the
  language switch, "החשבון שלי" (an item like "כל העסקים") and a quiet "התנתקות" button (T075; the design has
  neither). The language switch is where the design has the receptionist status. 232 px from 768 px up. On a
  phone (no design) it is above the page and closed: the product, the business and a "תפריט" button, which
  opens the rest under them. The other items below come with the screens they open.
- **Header** (T063), on every other page: a 24 px emerald mark, the product name at 16 px weight 500,
  the language switch at the end, and a centred column. The create page is the Onboarding screen, so it
  has the header and a "כל העסקים" link above its title. On a page that needs a signed-in owner (the
  businesses list, the create page, `/account`, the dashboard's error state) the end holds, before the
  switch, the link "החשבון שלי" and the "התנתקות" button, both the quiet 44 px button (T075; the design
  has neither). Where the three do not fit beside the product name (390 px) they go together to a second
  row of the header. The sign-in, sign-up and recovery pages, home and the 404 have none of this.

- **App shell** (every screen except onboarding): a sidebar nav of about 232 px on the start
  side (right in Hebrew) with a border on its end side, then the content column.
  - Sidebar top: product mark and name, then the business name and city.
  - Group "תפעול יומי": סקירה, שיחות.
  - Group "הקמה והגדרות": סוכן הקמה, מוח עסקי (with a count badge of pending items), הגדרות
    מזכירה, חיבורים, סימולציה, פרסום.
  - Sidebar bottom: receptionist status ("המזכירה פעילה") with the live and draft snapshot
    versions ("גרסה חיה 12 · טיוטה 13 בעבודה").
- **Page header:** title, one-line description in secondary text, actions at the end (primary
  action last).
- **Draft banner:** on configuration screens, a banner says the owner is editing draft N and the
  receptionist answers from live version M until publish (ADR-005, snapshots).
- **Onboarding** has no sidebar: centred column, max width 1120 px, step progress at the top.
- Pages are fluid: designed at 1440 px, they must work at 375 px (the sidebar collapses, cards
  stack, wide tables scroll inside their box).

## Screens

| # | Screen | File | Product area | Board tasks (today) |
|---|---|---|---|---|
| 0 | Flow map: setup state machine to screens | [Main](screens/Main.dc.html) | onboarding states | reference only |
| 1 | Create business | [Onboarding](screens/Onboarding.dc.html) | WS-2, create business | T046 |
| 2 | Setup workspace: agent chat + live Brain readiness + proposals | [Setup](screens/Setup.dc.html) | onboarding agent, sources | T203 builds it at `/businesses/<id>/setup` (below, "The Setup screen as built"); T206 the upload and list of documents in its מקורות step (no design: the chat's attachment button and file chip are not built); T207 the website |
| 3 | Business Brain and knowledge review: facts table, sources, conflict resolution | [Knowledge](screens/Knowledge.dc.html) | brain, proposals | T102 (plain forms), T201, T213 (at `/businesses/<id>/details`, after the owner's mockup of 2026-12-05 in `tasks/evidence/T213/`: a small version bar with the publish button, three counters, and three tabs by `?view=`: what waits (conflicts first as cards, then the groups of ADR-010 folded, each suggestion a line that opens, one sticky bulk bar), the facts one section at a time (`&section=`) as a table with its source and quote and a search, the last five changes with an undo; no filters or source list) |
| 4 | Receptionist settings: tone, permissions, skills, languages, handoff rules | [Config](screens/Config.dc.html) | brain preferences, policy | Phase 2 |
| 5 | Integrations: calendar, phone line, health checks | [Integrations](screens/Integrations.dc.html) | integrations | Phase 3 |
| 6 | Simulation: scenarios, transcript with tool calls, checks, fix proposal | [Simulation](screens/Simulation.dc.html) | simulation | T105 builds the playground at `/businesses/<id>/playground` (the transcript, its action lines and folded technical details, with chat bubbles from the Setup screen, the receptionist's name above her bubbles and a status pill on an action line; the chat's version always shown, and whether it is the live one; no scenarios, checks or scores), Phase 2 the rest |
| 7 | Publish: gate checks, diff between versions, version history, rollback | [Publish](screens/Publish.dc.html) | snapshots | T307 (T101 builds the publish and rollback services and the version data it shows; T102 adds the plain publish button) |
| 8 | Overview after launch: KPIs, Brain health, recent calls, improvement queue | [Overview](screens/Overview.dc.html) | dashboard | T046 (dashboard), later phases |
| 9 | Call detail: call list, transcript with actions, outcome, metadata | [Calls](screens/Calls.dc.html) | conversations | Phase 3 |

Screens not drawn yet (sign-in, sign-up, password recovery, account, business list, the
customer chat): build them in the same style from these tokens and patterns, and say in the task
file that no design exists so the owner can review the look.

## The Setup screen as built (T203)

The design's layout: the title with the step and the moves at the end, the stepper, then the chat (3 parts) beside the
Brain's panel (2 parts), which goes below the chat on a phone. The chat's bubbles are the design's (the agent's on the
raised surface with its name in the accent, the owner's on the accent's faint fill with its border). Differences, each
decided by the brief:

- **D4, the stepper:** the plan's five states (היכרות, מקורות, סקירה, העדפות, מוכן לפרסום), not the design's nine.
  "לשלב הבא" and "לשלב הקודם" move it; there is no pause button ("leaving is the pause") and no "saved N seconds ago".
  The line between two steps is drawn only where the five fit in one row; a narrow window wraps the steps without it.
  After a move the focus goes to "שלב N מתוך 5" under the title, which a screen reader reads with the step's name.
- **D3, what an answer recorded:** under the owner's bubble, "נרשם במוח העסקי", each change and each "there is none"
  with the owner's words and its own "ביטול". The design's "הצעות חדשות לאישור" cards are not built: what the owner
  said is recorded, and what the agent only inferred is a count with a link to "מוח עסקי".
- **The question:** "למה אני שואל" under each question, from the catalog, and "לא עכשיו" under the last one. A step
  that asks nothing (מקורות, סקירה, מוכן לפרסום, or one with nothing left) has no open question, no "לא עכשיו" and
  no message box: the agent says "אין לי עוד שאלות בשלב הזה", and the step's own action is above the chat.
- **The panel:** the percent without the design's "נדרש 95%" (owner decision 4: the publish warning is about critical
  facts, not a percent), each group's count with its bar (emerald when complete, amber otherwise), and "עדיין חסר" as
  a list (not the design's chips), each item with a folded "למה שואלים"; a waiting item links to "מוח עסקי". The
  critical items come first, each with a "חשוב" tag in the design's danger colours (the chip of its "עדיין חסר"),
  then the useful ones; the first eight show, and "ועוד N פרטים" opens the whole list ("להציג פחות" closes it).
- **Not built:** the attachment and voice buttons, the file chip, the conflict question with choice buttons (T207,
  T209), the sidebar's version status. T206 has the upload and the list of documents in the מקורות step (a button
  "העלאת מסמך" and a card per file with its status pill and what it found; no design draws them, the owner reviews
  the look); the same on "מוח עסקי" in a fourth tab, "מקורות", after "שינויים אחרונים". T207 adds, below the
  upload and above the list, a card "קריאת אתר" (owner and administrator: an address field, always left to right,
  and "קריאת האתר"; a refusal is a red line under the field with the focus on it, and the field keeps what was
  typed); a website's row shows the host (not a link), "אתר · N עמודים · נקרא היום", what it found, or why it
  failed and what to do. **The chat:** each source done or failed, a file or a website, is a bubble of the agent
  at the time it finished, among the turns ("קראתי N עמודים באתר ...", "מצאתי ...", a link "לבדיקת ההצעות", or the
  reason it failed); written by code from the row, never by the model, and still there after a reload. A website
  suggestion in "מוח עסקי" shows the host and the path of its page as plain text (no link) and the quote. No design
  draws any of it; the owner reviews the look.
- **The publish warning** (here and on "מוח עסקי"): the publish button first opens a box in the warning colours that
  lists the critical requirements still missing, and apart what the owner said there is none of, with "לפרסם בכל זאת",
  "להשלמה עם סוכן ההקמה" and "לא עכשיו". No design draws it; the owner reviews the look. "להשלמה עם סוכן ההקמה"
  moves the setup back to the step that asks the first critical item still missing (from מוכן לפרסום), and opens
  the setup screen there.

## Recurring patterns

- **Fact row:** fact name, value, source and confidence ("ודאות גבוהה" / "כדאי לבדוק"), status
  pill (מוצע, מאושר, סתירה, חסר פרט, הוחלף בגרסה N), one action (אישור, פתרון, השלמה).
- **Suggestion** (T201, from the fact row): the design's checkbox only where it may be approved with others; the
  value, or "כתוב עכשיו" beside "אחרי האישור"; the source with its quote; a line that says why it is approved
  alone; three actions (approve, edit and approve, reject). The groups are prices (what states a price), hours and
  policies, each marked "חשוב במיוחד", and the rest. "אישור נבחרים" is a bar at the bottom of the list, there while
  something is chosen, and not in the page's header: the list is long, and the header is then out of sight.
- **Conflict card:** both values side by side, each with its source and a quoted excerpt, the
  chosen one marked, then "what happens after approval". T201 has the suggestions side by side, each with its own actions; picking one for
  all is T209.
- **Action in a transcript:** a line between bubbles saying what the receptionist did, a status
  pill (הצליח / failure), and a collapsed "פרטים טכניים" with the tool call in IBM Plex Mono.
- **Checklist with status:** gate checks and simulation checks, each with a pass / warning /
  fail pill and a one-line reason.
- **Readiness meter:** percentage with the threshold to publish, and per-category counts (6/6,
  14/18).
- **Segmented toggle:** options as 36 px buttons with `aria-pressed`; the selected one uses the
  accent soft fill and border.
