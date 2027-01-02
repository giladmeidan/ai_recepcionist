# Screen design

The owner's screen designs for the owner dashboard, made in Claude Design. **Every task that builds
or changes a screen follows them for layout, hierarchy, components and patterns.** The look (colour,
type, weights, shape) comes from [`docs/design-system.md`](../design-system.md) (ADR-029).

- **Source of truth (layout):** the canvas "BizOS — AI Business OS screens",
  <https://claude.ai/artifact/1YjakeWygshahXLs7rpmpP> (owner's account, private). Open it and press
  Play to click through; every screen's sidebar links to the others.
- **Copy in this repo:** [`screens/`](screens/) holds each artboard's source (`*.dc.html`) and the
  canvas index (`canvas.json`), synced 2026-11-29 from canvas version `1795803148-1ffa`. Read the
  markup for structure and layout sizes (not colours or fonts). The files use the canvas runtime (`<x-dc>`,
  `support.js`), so they are reference, not code to copy: rebuild them with `packages/ui`
  components, Tailwind and next-intl.
- **When the canvas changes,** re-sync `screens/` and this file in a docs pull request, and note
  the new version above. If code and canvas disagree, the canvas wins on layout and the design
  system on look; ask the owner if the change looks unintended.

## What the design does not decide

The design is a picture of the product, not its scope. Where they disagree, this order wins:
[product plan](../product/product_plan.md) and the task brief on **what** is built, the ADRs on
**how**, the design on **how it is laid out** and [`docs/design-system.md`](../design-system.md) on
**how it looks**.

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

## Visual style: see `docs/design-system.md`

The look is no longer the canvas's. Owner decision of 2026-12-08 (ADR-029, `docs/plan/redesign-plan.md`): the light
navy-and-cobalt identity replaced the canvas's dark "V1 soft charcoal" (charcoal surfaces, emerald accent, IBM Plex at
400 and 500). **[`docs/design-system.md`](../design-system.md) is the source of truth for colour, type, weights,
radius, elevation, motion and components**, and describes exactly what is built in `packages/ui` (T216).

What the canvas still decides, for the screens it draws: layout, hierarchy, which components and patterns a screen
uses, its content and the order of things. What it no longer decides: colours, fonts, weights, radii, shadows. Read
its markup for structure and sizes of layout (column widths, what sits beside what); take every colour, font and
weight from the tokens and the kit, never from the canvas's inline styles.

Unchanged rules: Hebrew RTL first (`lang="he" dir="rtl"`); a colour is a token, never a hex value in a component
(`apps/web/src/design-rules.test.ts`); a missing token or component is added to `packages/ui` (design system,
section 16), not drawn per screen; icons are 16 px inline strokes, 1.5 stroke, round caps, no emoji, and directional
ones mirror in RTL.

## Layout

Built so far: three frames (their look, after T216: `docs/design-system.md`, section 13).

- **Sidebar** (as drawn for T366, `tasks/evidence/T366/menu-drawing.png`, not the canvas), on every page of a business:
  the product; the business with its city (its category until there is one) and "כל העסקים" in one box; "סקירה",
  "שיחות" (with the badge of who waits) and "יומן" (our diary only) with icons and no heading; "המזכירה": הגדרות
  המזכירה, שיחת ניסיון, סימולציה, פרסום; "העסק": סוכן הקמה, מוח עסקי (with the badge of what waits, for who can decide),
  צוות, הגדרת התורים and מתנה ללקוח קבוע (our diary only), חיבורים, חיוב; at the foot "החשבון שלי", the language and "התנתקות" (T075).
  232 px from 768 px up. On a phone it is above the page and closed: the product and a "תפריט" button, then the business
  with "כל העסקים"; the menu opens under them, the two groups in two columns and the foot in one row.
- **Header** (T063), on every other page: the logo (`BrandLogo`: the mark and the product name),
  the language switch at the end, and a centred column. The create page is the Onboarding screen, so it
  has the header and a "כל העסקים" link above its title. On a page that needs a signed-in owner (the
  businesses list, the create page, `/account`, the dashboard's error state) the end holds, before the
  switch, the link "החשבון שלי" and the "התנתקות" button, both the quiet 44 px button (T075; the design
  has neither). Where the three do not fit beside the product name (390 px) they go together to a second
  row of the header. The sign-in, sign-up and recovery pages, home and the 404 have none of this.
- **Sign-in frame** (T216, `auth-frame.tsx`, after the owner's mockup `tasks/evidence/T216/reference-sign-in.webp`;
  no canvas screen): the logo at the top, an editorial column and the form's panel side by side from 1024 px, one
  column on a phone. T217 puts the signed-out pages in it.

- **App shell** (every screen except onboarding): a sidebar nav of about 232 px on the start
  side (right in Hebrew) with a border on its end side, then the content column.
  - Sidebar top: product mark and name, then the business name and city.
  - Daily pages, no heading: סקירה, שיחות, יומן.
  - Group "המזכירה": הגדרות המזכירה, שיחת ניסיון, סימולציה, פרסום.
  - Group "העסק": סוכן הקמה, מוח עסקי (with a count badge of pending items), צוות, הגדרת התורים,
    חיבורים, חיוב.
  - Sidebar bottom (the canvas; not built): receptionist status ("המזכירה פעילה") with the live and draft snapshot
    versions ("גרסה חיה 12 · טיוטה 13 בעבודה").
- **Page header:** title, one-line description in secondary text, actions at the end (primary
  action last).
- **Draft banner:** on the "מוח עסקי" pages (T363), a banner says whether something waits to be published. Never
  published, or changes wait ("המזכירה עונה עדיין לפי גרסה N"): a warning with "מה מחכה לפרסום". Nothing waits: no banner.
  The publish view could not be read: a neutral sentence that claims no waiting change. "Nothing waits" is one rule
  (`business/publish-state.ts`): a version is live, and the draft is it or the changes table would have no row.
- **Onboarding** has no sidebar: centred column, max width 1120 px, step progress at the top.
- Pages are fluid: designed at 1440 px, they must work at 375 px (the sidebar collapses, cards
  stack, wide tables scroll inside their box).

## Screens

| #   | Screen                                                                         | File                                         | Product area              | Board tasks (today)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| --- | ------------------------------------------------------------------------------ | -------------------------------------------- | ------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 0   | Flow map: setup state machine to screens                                       | [Main](screens/Main.dc.html)                 | onboarding states         | reference only                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| 1   | Create business                                                                | [Onboarding](screens/Onboarding.dc.html)     | WS-2, create business     | T046                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| 2   | Setup workspace: agent chat + live Brain readiness + proposals                 | [Setup](screens/Setup.dc.html)               | onboarding agent, sources | T203 builds it at `/businesses/<id>/setup` (below, "The Setup screen as built"); T206 the upload and list of documents in its מקורות step (no design: the chat's attachment button and file chip are not built); T207 the website                                                                                                                                                                                                                                                                                           |
| 3   | Business Brain and knowledge review: facts table, sources, conflict resolution | [Knowledge](screens/Knowledge.dc.html)       | brain, proposals          | T102 (plain forms), T201, T213 (at `/businesses/<id>/details`, after the owner's mockup of 2026-12-05 in `tasks/evidence/T213/`: a small version bar with the publish button, three counters, and three tabs by `?view=`: what waits (conflicts first as cards, then the groups of ADR-010 folded, each suggestion a line that opens, one sticky bulk bar), the facts one section at a time (`&section=`) as a table with its source and quote and a search, the last five changes with an undo; no filters or source list) |
| 4   | Receptionist settings: tone, permissions, skills, languages, handoff rules     | [Config](screens/Config.dc.html)             | brain preferences, policy | T211 builds the part that exists today at `/businesses/<id>/receptionist` (below, "The receptionist settings screen as built"); the rest is later                                                                                                                                                                                                                                                                                                                                                                           |
| 5   | Integrations: calendar, phone line, health checks | [Integrations](screens/Integrations.dc.html) | integrations | T303 builds the Google Calendar card at `/businesses/<id>/integrations` (below, "Integrations as built"); T318 adds the WhatsApp card; T390 draws the calendar as a choice of two where our diary is offered |
| 6   | Simulation: scenarios, transcript with tool calls, checks, fix proposal        | [Simulation](screens/Simulation.dc.html)     | simulation                | T105 builds the playground at `/businesses/<id>/playground` (the transcript, its action lines and folded technical details, with chat bubbles from the Setup screen, the receptionist's name above her bubbles and a status pill on an action line; the chat's version always shown, and whether it is the live one; no scenarios, checks or scores; T368: an owner or administrator can also pick "טיוטה", also before the first publish, and that chat's bar says so and that a change needs a new chat, which no design draws), Phase 2 the rest                                                                                                                                                      |
| 7   | Publish: gate checks, diff between versions, version history, rollback         | [Publish](screens/Publish.dc.html)           | snapshots                 | T307 (built: see "Publish as built"; T101 built the services and the version data it shows; T102 had the plain button)                                                                                                                                                                                                                                                                                                                                                                                                      |
| 8   | Overview after launch: KPIs, Brain health, recent calls, improvement queue     | [Overview](screens/Overview.dc.html)         | dashboard                 | T046, T218; T366 builds the dashboard at `/businesses/<id>` (below, "סקירה as built"): no income, Brain health or improvement queue                                                                                                                                                                                                                                                                                                                                                                                         |
| 9   | Call detail: call list, transcript with actions, outcome, metadata             | [Calls](screens/Calls.dc.html)               | conversations             | T309 builds the part that exists today at `/businesses/<id>/conversations` (below, "שיחות as built"); the rest is left out                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| –   | Staff of the booking diary: people, weekly hours, treatments, time off | no canvas screen (layout: `tasks/evidence/T348/demo-staff.png`) | diary (ADR-046) | T348 at `/businesses/<id>/diary/staff` ("צוות" in the sidebar with our own diary; the switch to it is on "חיבורים", "היומן לתורים", in the local setup only); screenshots `tasks/evidence/T348/`, the Hebrew is a draft |
| –   | The booking diary's day: the grid per person, on a phone a week strip and a list; one appointment, adding by hand, blocking time | no canvas screen (layout: `tasks/evidence/T349/demo-*.png`; no week view, notes or "booked by") | diary (ADR-046) | T349 at `/businesses/<id>/diary?day=YYYY-MM-DD` ("יומן" in the sidebar with our own diary); screenshots `tasks/evidence/T349/diary-*.png`, the Hebrew is a draft. T353 marks what the customer moved or cancelled (`tasks/evidence/T353/`) |
| –   | The booking settings: four ready templates, the review before one is applied, every rule in one form with an example chat beside it | no canvas screen (layout: `tasks/evidence/T350/demo-*.png`; no "save" in the header) | diary (ADR-046) | T350 at `/businesses/<id>/diary/settings` ("הגדרת התורים" in the sidebar with our own diary; the receptionist uses them since T352 and T353); screenshots `tasks/evidence/T350/settings-*.png`, the Hebrew is a draft |
| –   | The draft of our diary: the offer on the setup's last chapter (only when the API says so; no price), the check screen (what waits first, each beside the owner's words with "right" and "fix"; then team, treatments, rules, each saying where it came from), the confirmed view | no canvas screen (layout: `tasks/evidence/T351/demo-*.png`; no price, no "another template", no switch on this screen) | diary (ADR-046) | T351 at `/businesses/<id>/diary/draft` (linked from our diary's card on "חיבורים", from the page of the switch, which names what is still to check, and from "צוות" while somebody in the Brain is not in the diary, or while a draft is open); screenshots `tasks/evidence/T351/draft-*.png`, the Hebrew is a draft |
| –   | The regular customer's gift: the page (the number of visits, the gift, on or off, the suggestion from the diary and by AI), the "מתנה" mark in the day and its lines in the appointment window | no canvas screen (layout: `tasks/evidence/T373/design-*.png`; the AI and "given" buttons are secondary here) | diary (ADR-046) | T373 at `/businesses/<id>/diary/gift` ("מתנה ללקוח קבוע" in the sidebar with our own diary, on or off); screenshots `tasks/evidence/T373/`, the Hebrew is a draft |
| –   | The waiting list: who fits a free time now and who still waits, adding by hand, booking and moving from the row; the button in "יומן", the line in "מה מחכה לכם" and the switch on "הגדרת התורים" | no canvas screen (layout: `tasks/evidence/T394/design-*.png`; here each "we phoned" mark has its own undo, "תור חדש" stands beside "להעביר", and no "added by hand" mark, as everybody is) | diary (ADR-046) | T394 at `/businesses/<id>/diary/waitlist` (under "יומן" in the sidebar); screenshots `tasks/evidence/T394/built-*.png`, the Hebrew is a draft |
| –   | The switch between Google Calendar and our diary, both ways: a person for each appointment, whom each of the owner's events blocks, what changed meanwhile; back: the conflicts, the copy's progress, a copy that failed with "try again" and "stay", leaving without Google | no canvas screen (layout: the drawings the owner approved with the brief, T354-1; the cards of what was cancelled, removed or changed in Google are after the same pattern) | diary (ADR-046) | T354 at `/businesses/<id>/diary/switch` (owner and administrator; from the cards on "חיבורים", and from a paused diary's notice; it belongs to "חיבורים" in the sidebar); screenshots `tasks/evidence/T354/switch-*.png`, the Hebrew is a draft |

Screens not drawn yet (sign-in, sign-up, password recovery, account, business list, the
customer chat): build them from `docs/design-system.md` and the patterns below, and say in the task
file that no design exists so the owner can review the look.

## The Setup screen as built (T203)

The design's layout: the title with the step and the moves at the end, the stepper, then the chat (3 parts) beside the
Brain's panel (2 parts), which goes below the chat (on a phone, and up to 1280 px). The chat's bubbles are the design's,
in the look of `docs/design-system.md` (T219): the agent's on the neutral fill (`secondary`) with its name above in
cobalt, the owner's on the soft cobalt fill (`accent`) with its hairline; the playground draws the same chat from the
same component (`apps/web/src/components/chat-parts.tsx`). Differences, each decided by the brief:

- **The chapters (T224, replace the stepper; no design draws them, the owner reviews the look):** the header names the
  chapter, as a heading (`h2`), and "פרק N מתוך 7 · כדקה" (a fixed estimate per chapter), with a bar of seven segments
  (done: cobalt with a check mark; current: navy; next: muted; each segment's state is also in words for a screen reader). The seven are מקורות, פרטי העסק, שעות פתיחה, טיפולים מחירים וצוות, מדיניות, בדיקה, פרסום;
  "עוד כמה פרטים" (what was put off) is not one of them: no segment, no number, its header says its name only. "לפרק הקודם" is in the header;
  there is no "לשלב הבא", the way forward is "ממשיכים" inside the chat. After a move the focus goes to the line under the
  title, which a screen reader reads as "פרק N מתוך 7: <name>". The chat shows the current chapter only, opened by one line
  from the locale files; the chapters the owner is out of are one recap line each ("✓ 5 מתוך 6", "חסר 1": the total less the done) whose "פתיחה"
  unfolds their turns read-only, the undos still working. A chapter with nothing left to ask shows an end card ("הטיפולים
  מוכנים", "הבא: …", "ממשיכים") in place of the next question, which is still there after a reload; when only useful
  questions are left, an optional card ("עוד N שאלות קצרות (רשות)") offers "לענות עליהן" or "ממשיכים", which lets them go (they
  are listed "דילגתם" in the last chapter, where "להשלמה" opens one again). While a document or site that may answer hours or
  services is being read, the chapter shows a wait card ("לענות בעצמכם" opens the question). A running turn shows its
  stages (קורא את התשובה → רשמתי N פרטים → מכין את השאלה הבאה), each moved by a real event. Operator and viewer see all of
  it read-only: no "ממשיכים", "לפרק הקודם", pass or "לא עכשיו".
  The sources chapter's own two buttons ("ממשיכים", "אין לי, נמשיך") are unchanged.
- **D3, what an answer recorded:** under the owner's bubble, one pill ("נרשמו N פרטים", the region is named "נרשם במוח
  העסקי") that unfolds to each change and each "there is none" with the owner's words and its own "ביטול" (a native
  `details`: folded until opened). The design's "הצעות חדשות לאישור" cards are not built: what the owner
  said is recorded, and what the agent only inferred is a count with a link to "מוח עסקי".
- **The question:** "למה אני שואל" under each question, from the catalog, and "לא עכשיו" as a quiet button in the message row
  beside "שליחה" (disabled while a turn runs; not in "עוד כמה פרטים", where "ממשיכים" shows under the question instead). A step
  that asks nothing (בדיקה, פרסום, or a chapter with nothing left) has no open question and no "לא עכשיו". בדיקה and פרסום have the
  message box all the same, and once a version is live so has every chapter but מקורות (T370; no design draws it, the owner reviews
  the look): an answer there gets one line in the agent's bubble, written by the screen from what was stored, and once live the
  chat of פרסום stands above its cards. What was not recorded is a list in the echo: name, fields, reason, link.
  **v2 only (T237, `SETUP_AGENT_V2=1`):** a chapter with nothing left ends with a reply of the agent that answers and asks nothing, and
  the end card keeps the message box under it (no "לא עכשיו", no answer panel: nothing is open), so the owner may keep typing; the
  agent answers and asks nothing until "ממשיכים". After v1's `chapter_done` (no text) there is no message box before the first publish. The screen draws a
  question of another chapter, when the conversation leads there, as any question. No new text or layout beyond the box.
- **The panel (T224, smaller):** from 1024 px it stands beside the chat and shows the current chapter only: "בפרק הזה" with
  its count and bar (cobalt when the chapter is complete, amber otherwise), its missing items (critical first, each with
  "חשוב" in the danger colours; a folded "למה שואלים"; a waiting one links to "מוח עסקי"; the first eight show and "ועוד N
  פרטים" opens the rest) and one small line, "N% מכל ההקמה" (owner decision 4: no threshold). The whole "עדיין חסר" list
  is the last chapter's. Under 1024 px there is no panel under the chat: the header shows "N%" as a button (named "מוכנות
  N%, להצגת הפירוט") that opens the same panel in the kit's `Dialog` (Escape or "סגירה" closes it, the focus goes back to the button;
  every role has it; on the dialog it lists three items then "ועוד N" and scrolls inside, so "סגירה" stays in view). The
  chapters that ask nothing (מקורות, בדיקה, פרסום) have no panel and no "N%" button, and בדיקה and פרסום put their agent
  line above their own card.
- **Answer panels (T225, spec 5; no design draws them, the owner reviews the look):** under the open question, wherever
  it is drawn, a `fieldset` named by the question (the name is for a screen reader; the bubble above shows it) holds
  buttons or a short form instead of typing. Five kinds: `choice` (2 buttons, every one in the tab order, arrow keys also move between them), `choice_detail`
  (deposit, cancellation: "אין …" or "יש …" as a radio group, the second opens one number field with its unit, ₪ or hours), `multi` (payment
  methods: the catalog's five toggles plus up to 3 names the agent added, drawn as text with `dir="auto"`, and "אישור"),
  `week` (seven rows: open or closed, from and to as `type="time"` in 15-minute steps, "כמו ראשון"; filled from the Brain's weekday hours)
  and `services` (rows of name, price ₪ and minutes, "+ עוד טיפול", at most 6; for prices and durations the rows are the
  services that lack the value). Times and numbers are left to right inside RTL rows; controls are the kit's, 44 px at 375.
  What a tap sends is one plain sentence in a fixed form ("מקדמה 50 ₪", "ראשון עד חמישי 09:00 עד 19:00, שישי 09:00 עד 13:00,
  שבת סגור"), through the composer's own send, and it is the owner's bubble; a refusal ("המחיר של פן צריך להיות מספר
  שלם") names the row, moves the focus there and sends nothing. Under it "או כתבו חופשי…" puts the cursor in the composer;
  typing hides the panel until the field is empty; "לא עכשיו" stays in the composer row. No panel for an operator or a
  viewer, while a turn runs, on a chapter's end card, or for city, street, FAQs and staff. Hebrew is a draft for the owner.
- **Not built:** the attachment and voice buttons, the file chip, the conflict question with choice buttons (T207,
  T209), the sidebar's version status. T206 has the upload and the list of documents in the מקורות step (a button
  "העלאת מסמך" and a card per file with its status pill and what it found; no design draws them, the owner reviews
  the look); the same on "מוח עסקי" in a fourth tab, "מקורות", after "שינויים אחרונים". Since T378 the file goes from the
  browser straight to storage: a line with its name, a bar and a percentage (a screen reader hears each quarter), one
  file at a time; a lost connection or a failed send is a red line with "לנסות להעלות שוב", a refusal a red line. A
  file the reading refuses keeps its reason and next step in the upload card; the setup's other steps show an upload that goes on, stopped or was refused. The
  upload goes on while the owner moves by the side menu, between the tabs and sections of "מוח עסקי", from a fact or a
  section to its form, and between the setup's steps. A full load would end it (the publish links, the way back at the
  top of a section's form, Back to another page of the menu, a reload or close are some): the browser asks first. Signed out in the middle of it, the screen stays with
  the upload's words. The row's pill can
  also say "בהעלאה"; after 15 minutes with no "finished" it is "לא נקרא" with why. A duplicate's chat bubble says the
  file was received before. T207 adds, below the
  upload and above the list, a card "קריאת אתר" (owner and administrator: an address field, always left to right,
  and "קריאת האתר"; a refusal is a red line under the field with the focus on it, and the field keeps what was
  typed); a website's row shows the host (not a link), "אתר · N עמודים · נקרא היום", what it found, or why it
  failed and what to do. **The chat:** each source done or failed, a file or a website, is a bubble of the agent
  at the time it finished, among the turns ("קראתי N עמודים באתר ...", "מצאתי ...", a link "לבדיקת ההצעות", or the
  reason it failed); written by code from the row, never by the model, and still there after a reload. A website
  suggestion in "מוח עסקי" shows the host and the path of its page as plain text (no link) and the quote. No design
  draws any of it; the owner reviews the look.
- **The sources step (T223):** the chat's first lines are the agent's intro ("נתחיל ממה שכבר כתוב ..."); under them the website
  card and the upload (the same panel as on "מוח עסקי") sit in the chat as one card, then "ממשיכים" (primary once a website or a
  file in the list was read or is on its way; a failed or stuck one does not count) and "אין לי, נמשיך". Both write `has_sources` and open the interview in one action; there is no
  message box and no "לא עכשיו" on this step. A reader sees the intro and the list, no form, upload or buttons.
- **The ready step (T223):** "מה עוד חסר" (the critical first), each item with its fix: "להשלמה עם סוכן ההקמה" for what the agent asks,
  "מוח עסקי" for what waits there, "הגדרות המזכירה" (at the field's card) for tone, greeting and handoff; then the settings card
  and the publish button. No design draws the list; the owner reviews the look.
- **The publish warning is gone (T307).** The publish button no longer opens a box; the publish is its own screen,
  "פרסום", described next.

## Publish as built (T307)

"פרסום" (`/businesses/<id>/publish`, the last item of the sidebar's "המזכירה" group, after "סימולציה") is design row 7 with
what the server holds built: gates, the changes since the live version, the history with a restore. Not built, on
purpose: an approval flow with a second person, a scheduled publish, a "send for review" state, a diff of the whole
document (the table shows the fields that differ).

- **Nothing waits to be published (T363):** the live bar says "אין מה לפרסם. גרסה N כוללת את כל מה ששמרתם במוח העסקי." in
  place of "הטיוטה תהיה גרסה N"; the conditions, the changes and the approval are not drawn; the history, "שיחת ניסיון"
  and what the last publish said stay, and that message takes the focus of the button that left. A calendar or WhatsApp
  connection that needs reconnecting is still said, as a warning with its link to "חיבורים".
- **A simulation that is running (T363):** its condition's badge is a neutral "רצה עכשיו", not "לא עבר"; the screen
  follows the run and draws itself again when it ends or stalls, and says so.
- **Top to bottom:** the title and the line "שום שינוי לא מגיע ללקוחות עד שאתם מאשרים במפורש."; the live bar (version, "חיה",
  when, "הטיוטה תהיה גרסה N", or "עוד לא פורסמה גרסה"); "תנאים לפרסום" (one row per gate: its title, "עבר" or "לא עבר",
  and when it fails what is missing, with a link to where it is put right); "מה משתנה מגרסה N" (or "מה יפורסם" for the
  first version); "היסטוריית גרסאות"; and the publish card.
- **The four gates** (the server decides; the screen only shows; T303 adds a fifth, "יומן Google לא דורש חיבור מחדש", see "Integrations as built"): "המסמך שהמזכירה תענה ממנו תקין", "כל העובדות הקריטיות מולאו",
  "אין סתירה בעובדה קריטית" and "כללי ההעברה לאדם מוגדרים". A critical fact the owner said there is none of passes and is
  listed apart under "אמרתם שאין:". A conflict about a critical fact (a price, hours, a policy) fails the third gate and
  names it; a conflict about anything else does not. The fourth gate reads the receptionist's typed configuration (T301,
  ADR-030): handing over is on, and there is a "when" to do it, a typed rule that hands over or the owner's own words. The
  defaults (a person asked for, a complaint) hand over, so it passes until the owner switches handing over off or leaves
  only rules that take a message. Its two items, "ההעברה של שיחה לאדם כבויה" and "לא נקבע מתי להעביר שיחה לאדם", link to the
  settings card (`#receptionist-permissions`, `#receptionist-rules`).
- **The changes table:** kind (נוסף, שונה, הוסר), the item (section and name), the field, before and after. The
  receptionist's configuration (schema version 2) is worded as its own screen words it: section "מה המזכירה רשאית לעשות",
  the switch labels with "פעיל / כבוי" ("תמיד פעיל" for the message), each handoff rule by its case and its action, "כרגיל /
  הודעה בלבד"; the strings are `Receptionist.configuration.*`. A version published before it has none, so the first
  publish after T301 lists all of it as added. Raw values the catalog has no label for show as they are. At 390 px the table scrolls inside its card; the page never does.
- **The publish card:** a checkbox "קראתי את השינויים ואני מאשר/ת שהמזכירה תענה לפיהם" (the first version: "קראתי את הטיוטה ..."),
  then "פרסום גרסה N". The button waits for the gates, for something to change, and for the box. The box belongs to
  the draft and the live version it was ticked on: a draft that changed, or a restore, and the box is empty again; and
  any answer empties it. A draft that changed since the page was read is refused ("הטיוטה השתנתה ...") and shown again.
- **The history:** version, "חיה" or "לא חיה", when, and "אתם" or "חבר צוות אחר". The owner gets "שחזור" on every version
  but the live one; it opens a dialog ("לשחזר את גרסה N?") that Escape and the backdrop cannot close while it runs.
  Restoring copies nothing: the pointer moves, and the next version is still numbered after the highest. A reader of
  the business sees the table and no control.
- **Elsewhere:** the version bar of "מוח עסקי" and the setup's ready step link here instead of publishing; the dashboard
  says "המוח העסקי מלא ב-N%" until the setup is complete, and "ההקמה הושלמה" only at 100%.
- Screenshots: `tasks/evidence/T307/` (he at 390 and 1280 px, en at 1280 px, a failing gate, the changes, the restore dialog).

## Simulation as built (T306)

"סימולציה" (`/businesses/<id>/simulation`, in the sidebar between "שיחת ניסיון" and "פרסום") is design row 6 with what the
server holds built: scenarios made by code from the draft, a run of them, the reason for each failure, and the gate on
"פרסום". Not built, on purpose: a scenario the owner writes ("תרחיש חדש"), "תיקון מוצע" / "החלת התיקון", rerunning one
scenario, voice, cancellation and move scenarios, the sidebar's status line. Strings are `Simulation.*`; the Hebrew is a
draft for the owner.

- **Top to bottom:** the header line "שיחות מדומות מול הטיוטה · בודקים מה המזכירה עשתה בפועל, לא רק מה אמרה"; "הרצת כל
  התרחישים" with a טקסט / וואטסאפ `SegmentedControl` and "לפרסום" (one primary button: the run, while this draft has no
  result, so never run or stale, and the person may run; else "לפרסום"; T345); five counters (עברו, נכשלו, רצים, סף לפרסום 90%,
  תרחישים); the scenario list, each row with its title and a pill (לא הורץ, ממתין, רץ, עבר, נכשל; "בטיחות" on a failed safety
  check); beside it the chosen scenario (`?scenario=`).
- **The chosen scenario:** the run's date and time (the contract carries no run number), "טיוטה" or "גרסה N", the transcript
  (the playground's bubbles and action lines; in WhatsApp mode her buttons and list rows exactly as sent, rendered on
  every read from the stored reply), "בדיקות" N/M, "למה זה נכשל" (one plain-Hebrew reason per failed check from its code
  and parameters, a safety check marked), "הרצה חוזרת של כל
  התרחישים" (it reruns every scenario, and says so; a draft of the Hebrew, T345-1) and the run's cost in USD.
- **States:** never run, running (polls every 3 s through a server action, stops when finished, stalled or unmounted),
  finished with a failure, stale ("הטיוטה השתנתה מאז ההרצה הזאת"), stalled, a viewer (no run button), refused (cap, a run
  still going, no model, the draft not ready with its blockers) and unreadable.
- **The gate on "פרסום":** "תרחישי החובה עברו (לפחות 90%)" with one item for missing, stale, running, below the mark (N/M)
  and a failed safety check (one per scenario); each links here.
- Screenshots: `tasks/evidence/T306/` (he at 1280 and 390 px for a finished run with a failure; never run; passed; WhatsApp).

## The receptionist settings screen as built (T211)

"הגדרות המזכירה" (`/businesses/<id>/receptionist`, sidebar between "מוח עסקי" and "שיחת ניסיון") is the design's Config screen
with only what the Brain holds built; what is not built is left out, not drawn disabled. It replaces T102's style form:
`/details/preferences` redirects here and every link to the preferences section points here.

- **Built:** the page header, the draft banner (the live version or none), card "קול וסגנון" (tone as one free-text line, reply
  length as a `SegmentedControl` קצר / רגיל / מפורט, greeting), card "שפות" (Hebrew always, "שפה ראשית"; English as a `Switch`; any other
  stored code is kept on save), card "מתי להעביר לאדם" (one text field) and a card "נושאים שהמזכירה לא מדברת עליהם" (one text field; the
  canvas has none). Each field has a hint saying what it means: topics are subjects the owner does not want discussed, not rules about
  prices or data; handoff is when to pass a customer to a person, and who is told comes later (IN-4). One Save for the form is one change
  of the Brain with an undo (the existing `PUT /brain/preferences`).
- **What she may do (T301, above the agent's suggestion):** a form of four cards, the page's Config canvas in the kit: "מה המזכירה
  רשאית לעשות" (a `Switch` each: take a message, always on and locked; hand over to a person; keep a lead; book, with a line saying
  what is behind it: "יומן הדגמה" or "אין יומן", then she takes a message), "הצעת שירותים נוספים" (one `Switch`), "מחוץ לשעות
  הפעילות" (a `SegmentedControl`: כרגיל / הודעה בלבד) and "מתי להעביר לאדם" with the typed rules ("כש ... אז ...", one per condition,
  "הוספת כלל", "הסרה") above T211's text, relabelled "עוד מקרים, במילים שלכם". It is the Brain's `configuration` (ADR-030),
  written only here. **One Save for the page** (the owner's choice, 2026-12-10): the two forms stay two forms with their own
  `PUT`s; the page's Save at the bottom sends only the parts that changed, says "נשמר." for one part or "{part}: נשמר." for two, a
  failed part keeps its edits and says "לא נשמר" while the other's "נשמר" stays true, and there is one undo for each part saved. An
  operator and a viewer read it. A change reaches customers at the next publish, in a new chat.
- **In the playground (T301):** a booking and a lead are action lines like a message: "המזכירה קבעה תור ביומן" with the pill "נקבע",
  and "המזכירה רשמה פנייה של לקוח פוטנציאלי לבעל העסק" with "נרשמה"; the details (service, time, name, phone) are not on the line
  (the stored record holds none), and the folded technical line reads `create_booking.v1 → booked`. The times she offers are
  choice buttons.
- **The agent's suggestion (T211, changed by T227):** a card "הצעה מהסוכן" holds the box "תארו את המזכירה שאתם רוצים" with
  the primary button "הצעה מהתיאור" (no design exists for it: the kit's label, textarea and hint), and below a line, "הצעה מתוך
  הראיון" as the secondary button (owner, administrator). One press makes one open `preferences` suggestion, in the card under it.
  Each field of it is a row: its name and source label ("מהתיאור שלכם", "שיחת ההקמה", "הצעה רגילה" for code's fixed text, or "ניחוש של
  הסוכן" for a field with none of the owner's words behind it: the API marks those in `source_place` as `inferred:<fields>`), what is
  written now (only when something is) beside what is proposed, a one-line reason made by code only where the label does not say it
  ("טקסט רגיל, כי לא כתבתם על זה", "זה ניחוש של הסוכן...", "מחליף את מה שכתוב עכשיו, רק אם תאשרו"), and three choices as a `SegmentedControl`: אישור / עריכה / דחייה. "עריכה" opens
  the screen's own control for that field (the text field, the length segments, the English switch) started from the suggestion.
  A field that would replace a value that is written now says "מחליף את מה שכתוב עכשיו, רק אם תאשרו" and starts with no choice;
  every other field starts approved. The owner's quote is shown once under the rows. "שמירת ההחלטות" commits the choices through
  T201's routes (all approved: the plain approval; all rejected: the rejection; mixed: one approval with the stored values and the
  chosen ones, as an edit, so it is the owner's save); "אישור הכול" is the plain approval and is offered only when no field replaces
  a held value and no choice differs from where it started. A save with a field unchosen names it, marks its row (`aria-invalid`, "עוד לא
  בחרתם") and moves the focus to the first such row; the inline edits keep what was typed through a failed save. Approving a suggestion is not undoable (T211 and T227: undo reads only the owner's own saves). The press' answer
  ("יש הצעה חדשה...") goes away once that suggestion is decided. States: while a press runs the box's button is busy, the other
  button waits and the rest of the page is usable; no model wired in is an information line (the form works by hand); a refused
  description, a failed model, a busy agent, no permission and a lost network each say so in words, keep the typed text and leave
  the button usable; "nothing to suggest" and "all set" are information. Two suggestions that disagree are shown with a link to
  "מוח עסקי" and settled there. The suggestion page of T201 is still there for the Business Brain's list.
- **Left out** (not drawn disabled): voice (קול), "מה המזכירה יודעת לטפל בו", Arabic, "מעבירים אל" with its contact (IN-4, `BEFORE_PILOT`),
  "הרצת סימולציה", the header's "בטל שינויים" /
  "שמירה" draft model and "4 שינויים" (we save at once, with an undo), the sidebar's status and version line, the tone's three segments
  and the greeting's "הלקוח תמיד שומע שמדובר במזכירה דיגיטלית" line (owner Q1, Q2: tone is free text; the agent's greeting always says
  so, and an owner's own greeting is not checked).
- **Roles:** an operator and a viewer see the values and what waits (each field with its source and reason), with no box, button,
  field, switch or choice.

## Integrations as built (T303)

"חיבורים" (`/businesses/<id>/integrations`, in the sidebar's "העסק" group, before "חיוב") is design row 5 with the one card that exists today: Google Calendar. Not built, on purpose (the brief's
"left out", not drawn disabled): the phone-line card's telephony rows (routing, recording notice, caller ID, test call; T318 builds only the WhatsApp card), the health table and "פרטים טכניים", "בשלב הבא" (WhatsApp, CRM,
Outlook), the header's "חיבור ספק", "תורים חוזרים" and the calendar's name "תורים" (we use the account's `primary` calendar and
call it "יומן ראשי"); no periodic health check ("רצות כל 5 דקות"): "בדיקת חיבור" is a button.

- **Top to bottom:** the title and the line that secrets are kept encrypted and not shown; a notice when a connect has just
  ended (good: "היומן חובר" or "היומן חובר מחדש"; refused: a plain-Hebrew notice for each cause, for example "חסרה הרשאה" when one of
  the two permissions was unticked); the Google Calendar card.
- **The card has four states:** "מחובר" (the account's address, "יומן ראשי", "מחובר מאז", "מה המזכירה יכולה לעשות ביומן": check free
  times and book, then "ביטול והזזה של תורים: עדיין לא נתמך", the line that each event carries the service and the customer's
  name, "בדיקה אחרונה" with its result, and the buttons "בדיקת חיבור" and "ניתוק"); "צריך חיבור מחדש" (what it means for the
  receptionist, "חיבור מחדש" as the main button, "ניתוק"); "לא מחובר" ("חיבור ל-Google"); "לא מוגדר" (no key or no Google client on
  this machine: the card says so and has no button).
- **"ניתוק"** asks first, in a dialog that Escape and the backdrop cannot close while it runs; it says booked events stay in the
  calendar. After it the card says whether Google confirmed the revoke.
- **Roles:** an owner and an administrator have the buttons; an operator and a viewer read the card ("רק בעלי העסק ומנהלים ...").
- **Elsewhere:** the receptionist settings' calendar line shows "Google Calendar" or "צריך חיבור מחדש" with a link here; the
  publish page has a fifth gate, "יומן Google לא דורש חיבור מחדש" (fails only when booking is on and the connection needs
  reconnect; passes with no connection; a restore is never gated).
- Screenshots: `tasks/evidence/T303/integrations-*.png` (he at 390 and 1280 px for every state, en connected). The Hebrew is the
  builder's draft, for the owner to approve.
- Where the owner browses matters: Google returns to `http://127.0.0.1:3000/auth/google-calendar`, so the app must be opened at
  `127.0.0.1:3000` (`docs/runbooks/connect-google-calendar.md`).

### The calendar as one choice (T390)

Where our own diary is offered (T348: the local setup, an owner or an administrator); elsewhere the two connection cards stand side by side as before. The owner approved
the layout on 2027-01-01.

- **"היומן לתורים":** Google Calendar and "היומן שלנו" are two matching cards, side by side from 1024 px. A strip at the top of each says whether the appointments are booked
  there: "בשימוש" (cobalt, a check mark and a cobalt edge), "לא בשימוש" (grey), or, for Google chosen without a working connection, a warning.
- **The switch** is a link, on the card not in use, to a page of its own (T354), which shows what would happen before anything moves. While a copy back to Google is not
  finished the strips say so: "ההעתקה לכאן התחילה ועוד לא הסתיימה" on Google's card, "בהפסקה" on ours, and the link becomes "המשך החזרה ל-Google".
- **While our diary is in use** Google's card says what she would do there, and its state, notice and disconnect question say that the appointments are not affected. With the
  choice unread there is no strip and no switch, and nothing takes a side.
- **"איפה הלקוחות כותבים":** the WhatsApp card has a row of its own, what she does beside what she does not do.
- Pictures: `tasks/evidence/T390/`, the strips of a copy in `tasks/evidence/T354/switch-card-paused-*.png`. The Hebrew is a draft.

### The WhatsApp card (T318)

Under the calendar card, after its pattern (no WhatsApp card is drawn in the canvas; the canvas's "בשלב הבא" WhatsApp tile is not
this card). It is the business's own Meta number, connected with the phone number ID and an access token; the simulator's
connection never shows here.

- **Four states:** "מחובר" (the number as Meta shows it on two lines, the name then the number, "מזהה המספר", "בדיקה אחרונה" with its
  result, one line that a published version and Meta's callback with `messages` are also needed, what she does on WhatsApp: text,
  reply buttons, lists, booking when Google is connected; and what she does not yet: understand voice notes and pictures, write
  after 24 hours, see replies written in the WhatsApp app; "בדיקת חיבור", "החלפת אסימון" (opens the token form for the same number,
  read only, with "ביטול"), "ניתוק"); "צריך חיבור מחדש" (Meta refuses the token or
  the number, so she does not answer; "חיבור מחדש" with a new token, the number shown once, read only: another number is a
  disconnect and a new connect); "לא מחובר" (the form: "מזהה מספר הטלפון", digits
  only, and "אסימון גישה", a password field that is kept sealed, never shown again and never sent back); "לא מוגדר" (no
  credentials key on this machine: no button).
- **Connecting** (the form has no browser validation bubble: the app's own sentence says what is wrong) asks Meta about that number with that token; the answer sits right under the form's button and takes the focus; a refusal is a plain sentence per cause (token not accepted, number
  unknown, Meta not answering, the number is another business's, the business has another number) and stores nothing.
  "ניתוק" asks first, deletes the token here and says to delete it in Meta's dashboard too.
- **Roles:** owner and administrator act; an operator and a viewer read ("רק בעלי העסק ומנהלים ...").
- **Elsewhere:** the publish page has a further gate, "מספר הוואטסאפ לא דורש חיבור מחדש" (fails only when the real number's last check
  says reconnect; passes with no number or only the simulator's; a restore is never gated).
- Screenshots: `tasks/evidence/T318/` (the card's states at 390 and 1280 px). The Hebrew is the builder's draft, for the owner to
  approve. The owner's own run with a phone: `docs/runbooks/whatsapp-phone.md`.

## שיחות as built (T309)

"שיחות" (`/businesses/<id>/conversations`, in the sidebar's daily pages after "סקירה") is design row 9 (Calls) for
WhatsApp only, and the owner's place to answer a customer after a handoff (ADR-042). Not built, on purpose: call recordings,
the transcript export, "הוספה לסימולציות", "סימון כבעייתית", "פתיחה ביומן", voice, durations and the model's cost (T362:
it is not the owner's concern here; "סימולציה" and "שיחת ניסיון" show theirs). Test chats from "שיחת ניסיון" and simulations are never listed.

- **Layout (T325, the owner's plan and picture of 2026-12-17):** a workspace of three white panels from 1360 px, in reading
  order the customers (320 px at most; its title "שיחות" is the page's heading, there is no page header), "פרטי שיחה" (the
  same) and the chat, which takes the rest and is the widest; each panel scrolls on its own and the row fills the window's
  height. From 1024 to 1359 px the list and the chat; the details open in a dialog from the chat's header ("פרטי שיחה").
  On a phone (below 1024 px) see the next line; the details are in the same dialog. The list is one row
  per customer, not per chat: the masked number (`•••-1234`) or "ללא מספר", the time and a preview of her last message,
  the outcome in words, the counts (chats, bookings, messages taken, leads, handoffs, questions without an answer,
  failures); the chosen row on the soft cobalt fill. Those who wait for a person come first, marked
  "ממתינה לך" with an amber edge, then the paused ones the team answered ("עניתם", T360); the filters "הכול", "ממתינות לך" and "שאלה ללא מענה" show their counts; "עוד לקוחות" is a cursor
  link. "נקבע תור" is cobalt, not green.
- **The name and the search (T367):** the newest name she gave stands beside the masked number in the row, the chat's
  header and the phone's bar; a long name is cut, never the number. The box above the filters searches every customer of
  the chosen tab by a name, her number (all digits for owner and administrator, the last four for others) or her last
  message, a short pause after typing; the words are in no address. While something is typed the list is the answer, with
  "עוד לקוחות" as a button; one line says how many, "מחפשים", that nothing was found (naming the tab, and pointing to
  "חסומים" when someone is blocked) or that it could not search. T360's redraw asks again and keeps the last answer if it
  cannot. The box is there whenever the business has customers.
- **Calling her (T367):** owner and administrator have "הצגת המספר" in the chat's header and in the customer fold; it
  becomes a `tel:` link, held on the screen only until another chat is opened. A number she left in a message or a lead
  is a `tel:` link for them, and its last four digits for everyone else (and where it is her own WhatsApp number).
- **On a phone (T362):** one thing at a time: the list, or, once the address names a chat, only the chat (one that is gone
  or could not be read too), under a slim sticky bar with "חזרה לרשימה" and the customer's masked number. The page scrolls,
  not a box in it; the reply box sticks to the foot of the window and is short (the hint is for a screen reader, the
  counter shows from 80% of the limit). A chat opens at its newest line, and T360's following rule is the window's. Going
  back, by the link or the browser's Back, puts the list where it was with the focus on that customer's row. No sideways
  scroll at 375 px.
- **Who waits (T360):** how many, on "שיחות" in the sidebar (on a phone also on the closed "תפריט" button) and before the tab's title, for owner and
  administrator, asked every 30 seconds while the tab is seen, and at once when it is seen again (T380). The open inbox draws itself every 15 seconds while seen and leaves what is typed,
  the focus, a dialog and the reading place alone (unsent text is each chat's own, held in the page only); if it cannot, the last draw stays with one line that it is not current.
- **פרטי שיחה (T325):** read only from the chat the API returns and the customer's list row: the status first (when paused,
  "נדרשת התערבות" on the amber soft fill, or "עניתם" on a plain box once the team answered, the latest handoff's reason and summary; then "הפעולה הבאה" in words for the
  chat's state and the reader's role), then five folds (native `details`, each with a one-line digest): customer (masked
  number, the names she gave in a booking, message or lead, her other chats), activity (counts, last activity, messages
  taken, leads), appointments, business context (services named in bookings and leads, the pinned version), handoff
  history (open while paused). Not built: a name or photo the data lacks, unread state, the Brain's hours or prices.
- **The chat:** one timeline of the customer's texts, her replies and actions, the owner's replies (each with its delivery
  word: "ממתינה לשליחה / בשליחה / נשלחה / נמסרה / נקראה / לא נשלחה", and "לא נשלחה: חלון ה-24 שעות נסגר" when the window
  closed at the send), the silent turns while she was paused, and a voice note or a picture as a marker. What T309's outcome
  card held (the handoff, messages taken, leads, bookings, the pinned version, her other chats) is now in "פרטי
  שיחה" (T325, below).
- **A paused chat** shows the banner "המזכירה מושהית בשיחה הזאת", the reply box (4,096 characters, "אפשר לכתוב ללקוח עד ...")
  and "החזרת השיחה למזכירה". When the 24-hour window has closed, a notice takes the box's place; the owner can still give the
  chat back. After a resume the banner says the customer's next message starts a new chat and she will not see what was
  written during the pause. "השתלטות" (on a chat that is not paused and whose window is open) pauses her on any WhatsApp
  chat.
- **Roles:** an owner and an administrator have the box and the header's one control; every member, a viewer included, reads the
  conversations (a line says who may answer). The service and the database both refuse an operator or a viewer.
- **States:** a reply that is waiting makes the page draw again every 3 seconds, at most 20 times; empty, filtered-empty,
  error and "the chat is gone" states; the four refusals (`not_paused`, `window_closed`, `already_paused`, `chat_over`) have
  their own words. `he` (RTL) and `en`.
- Screenshots: `tasks/evidence/T367/` (the search, the names and the number), `tasks/evidence/T309/conversations-*.png` (T309's two panels) and `tasks/evidence/T325/conversations-*.png`
  (the workspace: he at 1440, 1024 and 375 px with the details dialog, en at 1440 and 375 px). The Hebrew is
  the builder's draft, for the owner to approve (the whole `Conversations` namespace in `apps/web/messages/he.json`).
- **Blocking a contact (T321, ADR-043; no canvas screen covers it, so it follows this section):** in the customer fold of "פרטי
  שיחה" (and the details dialog below 1360 px), owner and administrator only, "חסימת איש קשר" opens the dialog "לחסום את איש
  הקשר?": the sentence that her messages are kept and nothing is sent to her, "סיבה (לא חובה)" with the four reasons
  (ספאם או הודעות חוזרות, הטרדה או שפה פוגענית, לא לקוח של העסק, אחר) and "בלי סיבה" chosen, then "חסימה" and "ביטול". The chat
  header keeps its one control. A blocked contact carries the badge "חסום" on her list row (in place of "ממתינה לך") and in
  the chat header, and is listed only under the fourth tab "חסומים" with its count (empty: "אין אנשי קשר חסומים."); she is out
  of "הכול", "ממתינות לך" and "שאלה ללא מענה" and of their counts, and "הכול" says so with a link when it is empty only because
  of blocked contacts. In her chat the reply box is replaced by a notice ("איש הקשר חסום. כדי לכתוב לו צריך לבטל את
  החסימה."), "השתלטות" is hidden (giving a paused chat back still works), the status box shows the badge in place of "הפעולה
  הבאה", and the customer fold is open with "ביטול חסימה" (no confirmation, no reason) where the block control was; a status
  line takes the focus because the pressed button is gone. Two folds: "היסטוריית חסימות" (every period, newest first: "נחסם
  {date} · {who} · {reason}", "החסימה בוטלה {date} · {who}", "חסימה פעילה"; {who} is "אתם" or "משתמש אחר בעסק", as no member
  names exist) and "הודעות שהתקבלו בזמן חסימה". Her held messages also show in the timeline, marked "לא נענתה: איש הקשר חסום";
  a staff reply the worker did not send because she was blocked says "לא נשלחה: איש הקשר חסום". A viewer or operator sees the
  badge, the history and the held messages and no control. Not built: blocking a number nobody wrote from, an automatic
  block, a message telling the customer.
- **The chat's frame (T325):** a header with a neutral avatar, the number, the status ("ממתינה לך" in amber, else the
  outcome) and "פעילות אחרונה", and exactly ONE control at its end: "החזרת השיחה למזכירה" on a paused chat, "השתלטות" on
  one that may be taken over, none for a viewer or a chat that is over. The timeline sits on the page's cool background
  and opens at its newest line: the customer's message white on the end side with its time under it, the receptionist's
  on the soft cobalt fill, the team's white with a cobalt hairline and its delivery word. The paused banner sits above
  the composer: one box across the chat's width and "שליחה ללקוח" beside it, the hint and the count under it; no
  attachment and no button under it. On a chat she is answering, the composer's place says to press "השתלטות" first.

## סקירה as built (T366)

The business's home, after the drawing the owner approved on 2026-12-31 rather than the canvas. Top to bottom:

- **The title** ("סקירה · name") and today's date by the business's clock.
- **Before the first publish** there is one card, the go-live checklist (T365): a title, how many steps are done with a bar,
  and a row a step (a check or its number, the name, one line, the way there); the first open step has the primary
  button. "Should she book?" is a question with two buttons in its row. Below it, "מה מחכה לכם" only if something waits or could
  not be read, and "התורים היום" only with our diary, for appointments today (or a failed read). The setup's last chapter
  opens with the same card (`components/go-live.tsx`).
- **The setup card**, after a publish, below the status card, until the setup is READY; a setup that never started has no card.
  A setup that could not be read is one quiet line with the way there.
- **The status card:** "פעילה" only with a published version and WhatsApp connected (or the local simulator, which the chip
  names); otherwise the first thing missing with one link, or "could not check". Chips: WhatsApp, the calendar, the version.
- **Two cards side by side from `lg`:** "מה מחכה לכם" (up to three waiting customers, each with how long ago and two lines of
  her message at most; suggestions, unpublished changes; the last two for an owner or an administrator) and "התורים היום"
  (the first 6 of the day and how many more; our diary's booked appointments; with Google only what she booked, said so,
  with a link to Google Calendar and no end time; with no calendar connected, or one that needs reconnecting, a line that
  she cannot book and the way to "חיבורים" instead of the link; with the local demo calendar or the calendar unread,
  neither). The calendar is what the Brain says is behind booking. With the gift on (T373), a due appointment has the
  "מתנה" mark, and one line under the list counts the customers due today, those past the shown rows included.
- **"7 הימים האחרונים":** four numbers, two to a row on a phone, each with the change in per cent (only when the week before had
  at least 5), the week before and a plain meaning, then one bar a day. Not drawn before the first publish.
- **A quiet line:** time zone (Israel's by its name), category, role. The sidebar holds the links to the pages.
- Every read but the business's own can fail alone, and its card says so. The page draws itself again every 45 seconds while
  seen. Screenshots `tasks/evidence/T366/`; the Hebrew is a draft.

## Recurring patterns

- **Fact row:** fact name, value, source and confidence ("ודאות גבוהה" / "כדאי לבדוק"), status
  pill (מוצע, מאושר, סתירה, חסר פרט, הוחלף בגרסה N), one action (אישור, פתרון, השלמה).
- **Suggestion** (T201, from the fact row): the design's checkbox only where it may be approved with others; the
  value, or "כתוב עכשיו" beside "אחרי האישור"; the source with its quote; a line that says why it is approved
  alone; three actions (approve, edit and approve, reject). The groups are prices (what states a price), hours and
  policies, each marked "חשוב במיוחד", and the rest. "אישור נבחרים" is a bar at the bottom of the list, there while
  something is chosen, and not in the page's header: the list is long, and the header is then out of sight.
- **Conflict card (built, T209; `components/conflict-card.tsx`):** one card for every set of suggestions that differ and for every lone
  suggestion that replaces a known value. Each distinct value appears once as a radio row, with all its sources under it
  ("נמצא גם ב־"): the source's name and place, the quoted excerpt, and its date with its kind ("תאריך המסמך", shown as month
  and year, or "נקרא ב־"). When the set is about a Brain entry the Brain's value is the first row ("במוח העסקי עכשיו", with its
  origin, or "הוזן על ידך ב־{date}"). Nothing is chosen at first, nothing is marked "newer", and the one button
  ("אישור הערך שנבחר", "להשאיר את מה שכתוב" when the Brain's row is chosen) is off until a row is. "ערך אחר" opens the edit page of
  one suggestion of the set, which lists the others. A value that is not a whole entry has no radio. The line "אצל המזכירה
  שום דבר לא משתנה עד הפרסום" is in the hint; the canvas's "המזכירה לא תענה ... עד שתבחרו" and the out-of-date footnote are left out.
  A viewer sees the card with no control. The same fact found twice is one row (not two), and a near name is a question on
  the line ("אולי זה אותו שירות?", "זה אותו שירות" or "שירות נפרד"); a description that names another amount than the price
  has "כדאי לבדוק". The page, the tab and the sidebar count a card or a merged line once.
- **Action in a transcript:** a line between bubbles saying what the receptionist did, a status
  pill (הצליח / failure), and a collapsed "פרטים טכניים" with the tool call in IBM Plex Mono.
- **Checklist with status:** gate checks and simulation checks, each with a pass / warning /
  fail pill and a one-line reason.
- **Readiness meter:** percentage with the threshold to publish, and per-category counts (6/6,
  14/18).
- **Segmented toggle:** two to four exclusive options as one control; built as the kit's
  `SegmentedControl` (44 px segments, the chosen one navy; `docs/design-system.md`).
