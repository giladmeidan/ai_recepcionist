# Setup agent UX plan: chapters, a clean chat, answer panels

Owner request, 2026-12-09: the setup screen ("סוכן הקמה") is "a bit sloppy and hard to get through". It should be
friendly, explain itself, and come in small steps, with a clean chat in each step and a visible "thinking" state instead
of "סוכן ההקמה כותב…". The proposal the owner answered: https://claude.ai/artifact/2gbMMdDngbJEZsEy2FMrYk (private to
the owner). This file is the spec. It becomes three board rows (§8) once the owner approves it. It was reviewed once by
a separate `reviewer` agent (2026-12-09: 11 majors, 5 minors), and every finding is applied here (§9).

## Owner decisions (2026-12-09)

1. **The receptionist's settings leave the setup.** "הגדרות מזכירה" (T211, `/businesses/<id>/receptionist`) owns how the
   receptionist speaks. It edits `handoff_rules`, `greeting` and `tone`, the three questions the setup's PREFERENCES
   step asks, and more. The setup agent stops asking them, and the PREFERENCES step goes.
2. **Answer panels.** The agent may return an interactive answer with its question. The screen draws it instead of
   asking for free text, and free text always stays possible.
3. **The rest of the proposal stands** (owner: "other than that write the spec"): chapters by topic, a clean chat per
   chapter, staged thinking, the continue button in the chat, a smaller readiness panel.
   *Dated note, 2026-12-14 (T237):* the owner's 2026-12-12 decision (O1, design section 4.6) partly reverses "chapters by topic"
   as a gate: the chapters stay on the screen as built (header, bar, a clean chat per chapter, recaps, the end card), but the
   agent is not held to them. With `SETUP_AGENT_V2=1` it may go back to an earlier chapter's missing item when the conversation
   leads there, and a chapter's end is a reply that answers and asks nothing, with the end card and the message box under it.
   v2 only: with the flag off the 2026-12-09 behaviour is unchanged. Built in T237.

4. **Sources first** (owner, 2026-12-09, "Yes, sources first"). Product plan §8.1's order
   `CREATED → DISCOVERY → SOURCES → REVIEW → PREFERENCES → READY` becomes `CREATED → SOURCES → DISCOVERY → REVIEW → READY`
   in T223, which updates the plan.

**Still open** (T223's brief is tagged `schema`, so the owner approves it before it starts):

- **O2. Hebrew wording.** Every Hebrew line below is a draft for the owner (`.claude/rules/web.md`).
- **O3. A separate spec, written in another session, is upgrading "הגדרות מזכירה".** This spec relies only on that
  screen's address, its name, "הצעה מתוך הראיון", and `Receptionist.setupCard`. If that spec changes one of them, it
  updates §3.7 here.

## 1. What is there today (main at 2446395)

- **States** (`modules/onboarding/states.py`): `created → discovery → sources → review → preferences → ready`. The owner
  moves one step forward or any step back. They are stored in `onboarding_sessions.state` (check and default
  `'discovery'` in `supabase/migrations/20261205200608_onboarding.sql`). The session also holds `has_sources` and
  `skipped`.
- **Catalog** (`packages/domain-schemas/salon-template.json`): 34 requirements in 6 groups. `state: discovery` for 31
  (business 6, hours 7, services 3, policies 13, staff 2), and `state: preferences` for 3 (`preferences.handoff_rules`,
  critical; `greeting`; `tone`). `AskedIn` (`modules/brain/catalog.py`) has those two values. `states.py` asserts at
  import that they are states.
- **Ranking:** `coverage.coverage`'s `rank` (`modules/brain/coverage.py`) orders by: put off last (`later = 3`), the
  follow-up group first (0), the requirements a source usually answers held back while a source is being read (2,
  ADR-025 D2), then tier, then catalog order. `status.candidates_of` only filters by state, inserts `setup.sources`,
  and cuts to `MAX_CANDIDATES = 3`.
- **A turn** (`modules/onboarding/interview.py`): `begin_turn` stores the `owner_message` row. `interview-extract-v5`
  reads and records the answer. `interview-ask-v6` writes one question as JSON `Asked {asks, text}`, streamed as
  `partial` events. The ending row (`reply` or `turn_failed`) is stored last. `onboarding_messages` is append-only.
  The stream sends `partial`, `done` and `failed`. After a reload, a running turn is followed by polling, because
  nothing is stored for it until it ends.
- **`has_sources`** is written by the extraction (extract rule 7 → `say_sources`). Today, answering "כן, יש לנו אתר
  ומחירון" sets it, and the next question is the city: nothing takes the owner to the upload.
- **Screen** (`components/setup-screen.tsx`, `setup-parts.tsx`, `setup/view.ts`): one chat for every step, a 5-step
  stepper, "לשלב הבא" at the top end, and the readiness panel (0% and up to 34 missing items) beside the chat (under it
  on a phone). A step that asks nothing puts its card above the old chat, so an unanswered question ends up above "אין
  לי עוד שאלות בשלב הזה". Writers (owner, administrator) answer; operators and viewers read (`writes`).
- **Receptionist settings** (`components/receptionist-settings.tsx`, T211): tone, reply length, greeting, languages,
  topics to avoid and hand-off, one Save with undo, and "הצעה מתוך הראיון". Today the setup's preferences step asks
  three of these and also links there (`Receptionist.setupCard`).

## 2. The flow

| # | Chapter (draft) | Key | State | Asks |
|---|---|---|---|---|
| 1 | מקורות | `sources` | `sources` | A website address and files, in the chat (§4.2) |
| 2 | פרטי העסק | `business` | `discovery` | Group `business` (6; city and phone critical) |
| 3 | שעות פתיחה | `hours` | `discovery` | Group `hours` (7 days, all critical) |
| 4 | טיפולים, מחירים וצוות | `services` | `discovery` | Groups `services` (3) and `staff` (2) |
| 5 | מדיניות | `policies` | `discovery` | Group `policies` (13; 5 critical) |
| – | עוד כמה פרטים | `later` | `discovery` | What the owner put off with "לא עכשיו". Shown only when something was |
| 6 | בדיקה | `review` | `review` | Nothing: the waiting suggestions (count and link, as today) |
| 7 | פרסום | `ready` | `ready` | Nothing: what is missing and how to fix it, the receptionist card, publish |

**The chapter is stored, not guessed.** `onboarding_sessions` gets a `chapter` column (one of the keys above, not
null, with a check). It is set by every move, and `discovery`'s default order is business → hours → services →
policies → later. The chapter keys and their groups are one constant in Python (`onboarding/chapters.py`) and its
twin in the web app (`setup/chapters.ts`). A test checks that both agree with the catalog's groups.

**While a source is being read** (`holds_back_sources` today), the chapters whose requirements a source usually
answers (hours, services) move behind policies: the order becomes business → policies → hours → services. If the
reading is still running when the owner reaches one of them, the chapter opens with a card instead of a question:
"המחירון עוד נקרא. אפשר לחכות (בדרך כלל דקה), או לענות בעצמכם". "לענות בעצמכם" opens the questions. The card goes
by itself when the reading ends. This keeps ADR-025 D2.

Readiness still counts all 34 requirements. The three preferences are filled on "הגדרות מזכירה".

## 3. The screen

### 3.1 Chapter header (replaces the stepper)

It holds the chapter's name, "פרק 3 מתוך 7 · כדקה" (a fixed estimate per chapter, in the locale files), and one bar with
a segment per chapter (done: cobalt with a check; current: navy; next: muted). "עוד כמה פרטים" is not a numbered
segment. "לפרק הקודם" is a secondary button in the header. Screen readers hear "פרק N מתוך 7: <name>" after every move.

### 3.2 A clean chat per chapter

- **The chat shows the current chapter's turns only.** A turn's chapter is derived, with no new column: it is the
  chapter of the requirement the turn answered, which is the previous reply's `asked`. The first turn of a session,
  and a turn after a move, a skip or a fallback reply (no previous `asked`), take the session's chapter at that point.
  For that, a move writes its target chapter on the existing `onboarding.state_moved` audit event, and the read view
  returns the moves with the turns. In `later`, the chat shows the turns that answered a put-off requirement.
- **A chapter opens with one agent line from the locale files**, not from the model: what the chapter is and how long it
  takes. Then the open question.
- **Finished chapters are one line each, above the chat.** Each line has the name, a summary built by code from the
  readiness group counts ("✓ 5 מתוך 6", "מחירון.pdf נקרא, 9 פרטים לאישור") and "פתיחה". "פתיחה" unfolds that chapter's
  turns in place, **read-only apart from the undos**, which work as today. There is no composer in an unfolded recap.
- **The "נרשם במוח העסקי" card becomes one pill under the answer:** "נרשמו 6 ימים". It unfolds to today's list, with each
  fact, the owner's words and its own undo. The pill comes with the `done` event, which already carries the turn's
  `RecordedChange` rows.

### 3.3 Thinking, in real stages

The running turn's bubble shows stages, each moved by a real event, never a timer:

1. "קורא את התשובה": from the send until the `recorded` event.
2. "רשמתי 6 פרטים" (or "לא מצאתי פרט לרשום"): when the new `recorded` event arrives. It carries **counts only**
   (`changes`, `nones`, `suggestions`, `refused`). It is sent once, after the extraction's write commits and before the
   ask call. On the web, `parseInterviewEvent`, the reducer (`setup/state.ts`) and `deps.dispatch` in
   `setup-screen.tsx` must treat `recorded` as mid-turn, not as an ending. On the API, `TurnSink` gains a `recorded`
   method.
3. "מכין את השאלה הבאה": until the first `partial`. Then the question streams in, as today.

**After a reload** in the middle of a turn, the screen cannot know the stage, because nothing is stored. It shows one
generic stage, "עובד על התשובה…", until the turn ends. A spinner marks the current stage, with no motion under
`prefers-reduced-motion`. Screen readers get one polite announcement at stage 2 and the question when done. A failed
turn replaces the stages with today's `ChatProblem` and retry.

### 3.4 Chapter end and moving on

- **The end card.** A chapter ends when no requirement of its groups is left to ask (not missing, not put off, not
  passed, not waiting in "מוח עסקי"). When the turn that ends it comes back, the screen does **not** show the next
  question in that chapter. It shows an end card in the chat. Its line comes from code ("השעות מוכנות: 7 מתוך 7
  נרשמו"), then "הבא: טיפולים ומחירים · כ-3 דקות" and a primary "ממשיכים". "ממשיכים" calls the move action with the next
  chapter. Inside `discovery`, the move changes only `chapter`. After a reload the end card is still there, because the
  stored chapter has not moved yet.
- **Optional questions, in any chapter.** When a chapter's critical requirements are all done and only `useful` ones
  are left, the end card appears early. It offers "עוד N שאלות קצרות (רשות)" with "לענות עליהן" and "ממשיכים".
  "ממשיכים" **passes** them: a new session list `passed` (same checks as `skipped`). A passed requirement is never a
  candidate in discovery: not in `later`, and not elsewhere. It stays missing and is listed in chapter 7, where the
  owner can open it again. "לענות עליהן" keeps the chapter.
- **Ranking keeps to the chapter.** Code ranks in this order: the session's chapter first; within it, today's `rank`
  (follow-up, tier, catalog order). `candidates_of` then **filters** to the chapter's groups, so the model can pick only
  from this chapter, even when fewer than 3 are left. In `later`, the candidates are the put-off requirements in
  chapter order. A fact the owner volunteers about another chapter is still recorded, as today. The prompt text does
  not change, but the candidates sent do, so the interview evals run and the cassette is re-recorded (§7).
- **Going back.** "לפרק הקודם" moves `chapter` (and `state`, at a state boundary) one chapter back, and the chat shows
  that chapter's turns. If that chapter still has something to ask, its open question and the composer are there. If
  not, it shows its end card again with "ממשיכים". An earlier chapter can also become incomplete again, through an undo
  or a rejected suggestion. It is not reopened by itself: it shows "חסר 1" in its recap line, and chapter 7 lists it.
- **"להשלמה עם סוכן ההקמה"** (chapter 7, and the publish warning) moves to the chapter that asks the clicked
  requirement and asks **that** requirement first. The move action takes an optional `requirement`, which is ranked
  first while the chapter is that one. If it was put off or passed, it is taken out of the list.
- "לא עכשיו" moves into the composer row as a quiet button next to "שליחה". What it does is unchanged.
- **As built in T224 (D1–D4):** every move, inside discovery too, is one action (`from_chapter`, `to_chapter`, optional
  `requirement` and `passing`); passing rides on the move, so a refused move passes nothing. "להשלמה"'s requirement is
  first while the chapter is that one, read from the last move's audit event. A chapter with no candidate makes no
  model call and shows its end card. In `later`, "ממשיכים" always shows under the question and "לא עכשיו" does not (else a
  put-off item loops). "עוד כמה פרטים" has no segment in the bar and no number: its header says the name only (a draft
  for the owner). "לא עכשיו" is disabled, not hidden, while a turn runs.

### 3.5 Readiness, smaller

On a laptop, the panel beside the chat shows the current chapter only: its bar, its missing items (critical ones
marked "חשוב") and a small overall percentage. The full "עדיין חסר" list moves to chapter 7. On a phone, the panel is
not under the chat. The header shows "62%" as a button that opens the same panel in the kit's `Dialog`, as it is
(centred, at most 448 px). There is no new sheet component.

### 3.6 States and roles of every new control

| Control | Operator or viewer | While a turn runs | When the action fails |
|---|---|---|---|
| End card "ממשיכים", "לפרק הקודם" | Hidden; the chapters can still be browsed read-only | Disabled | Today's alert region; on `stale`, the screen reads the session again |
| "עוד N שאלות" pass | Hidden | Disabled | Alert; nothing passed |
| Chapter 1 buttons (§4.2) | Hidden (as the upload is today) | n/a (no turns in `sources`) | Alert; `has_sources` unchanged |
| Answer panel (§5) | Not drawn (the question text shows) | Disabled after send | The text goes back to the composer, as a refused send does today |
| Phone readiness button | Shown | Shown | Shows the last known panel |

**An open business mid-setup on its first load after T223 or T224** sees the chapter its migration put it in (§4.1),
with its earlier turns grouped into recaps by the derivation of §3.2.

### 3.7 Chapter 7, פרסום

It lists what is still missing, critical items first, each with its fix:
- A requirement the chat asks: "להשלמה עם סוכן ההקמה" (§3.4).
- `preferences.*`: a link to "הגדרות מזכירה". The line names that screen's main way to fill them: describing the
  receptionist in your own words ("תארו את המזכירה", T227, merged in #122). It does not promise that the interview fills
  them: with no preference questions in the interview, "הצעה מתוך הראיון" mostly gives its fixed texts. Each requirement links to its section of the screen, using anchors that T226 adds:
  `handoff_rules` → `#receptionist-boundaries`, `greeting` → `#receptionist-greeting`, `tone` →
  `#receptionist-speech` (live since T226, #120).

Then come the receptionist-settings card (`Receptionist.setupCard`, moved here from the old preferences step) and the
publish button with today's warning. `publishWarning`, `toComplete` and `stepToComplete` change so that a
`preferences.*` requirement targets the settings screen, never a chapter.

## 4. Removing PREFERENCES, sources first, one writer of `has_sources` (T223)

### 4.1 States, catalog and migration

- `OnboardingState` becomes `created → sources → discovery → review → ready`, and `FIRST` becomes `SOURCES` (owner decision 4).
  `may_move` keeps its rule.
- **The catalog.** The three `preferences.*` requirements get `state: settings`, meaning "filled on the settings
  screen, never asked by the agent". `AskedIn` gains `SETTINGS` and loses `PREFERENCES`. The import-time assert in
  `states.py` becomes `{AskedIn} - {SETTINGS} <= {OnboardingState}`. `candidates_of` never picks `settings`, and
  coverage still counts it. `view.ts askingStep` returns `null` for them. `salon-template.schema.json` is regenerated.
- **The migration** (one at a time, `db-migration` skill):
  - It narrows `onboarding_sessions_state_check` to the four states and makes the default `'sources'`.
  - It moves sessions as follows: `preferences` → `review` (one step before publish); `discovery` with no turn yet →
    `sources`; old `sources` (already after discovery) → stays `sources`, from where "ממשיכים" goes to discovery, which
    asks only what is missing.
  - Each move writes an `onboarding.state_moved` audit event with a `migration` flag, through the audit module's
    function or as the migration's own documented insert. The brief picks one with the reviewer.
- **Prompts.** `_STEPS` loses `preferences`, and `sources` loses "a website is not available yet" (stale since T207):
  `interview-ask` v7. Extract rule 7 (the sources answer) goes: `interview-extract` v6. Code ignores
  `extraction.sources` from then on.
- **Evals and recordings.** The six `sources-*` cases in `interview.he.yaml` are rewritten for the new single writer, or
  removed with a line in the task file. The harness (`scripts/interview_evals.py`) starts its sessions in `discovery`,
  so its "no state change" check still means something. `make record-interview` re-records the cassette (8 Haiku
  calls, cap 0.25 USD, the orchestrator's go).
- **Docs and demos in the same PR:** product plan §8.1, an amendment to ADR-025's state note, the runbooks
  `setup-agent.md` and `demo-phase-2.md`, `tests/e2e/setup.spec.ts` and `journey.spec.ts`, and `scripts/demo_salon.py`
  and `scripts/demo_brain.py` if they set states.

### 4.2 Chapter 1, sources in the chat

- The chapter's chat has its intro line. Under it, today's `SourcesPanel` is drawn **inside the chat** as one card:
  the website field, the drop zone, and the files with their reading state.
- Two buttons: "ממשיכים" (primary once a source was given) and "אין לי, נמשיך". A new small action sets `has_sources`
  (true for "ממשיכים" with a source, false for "אין לי"), then moves to `discovery`. **This is the only writer of
  `has_sources`.** `setup.sources` stops being a question, and its insertion in `candidates_of` goes.
- Reading continues in the background. Source bubbles (T207) appear in whatever chapter is open when a reading ends.

## 5. Answer panels (T225)

### 5.1 Kinds

A closed set, in code: a Python enum and Pydantic models; the TS types are generated.

| Kind | Draws | Options from | For |
|---|---|---|---|
| `choice` | 2–5 buttons, one tap answers | The catalog only | Yes/no/none shapes of a policy: "יש" · "אין" |
| `choice_detail` | Buttons; an option marked `detail` opens one field the **owner** types (number or text, with its unit) | The catalog only | Deposit: "אין מקדמה" · "יש מקדמה" → "₪ ___"; cancellation: "אין מדיניות" · "יש" → "עד ___ שעות לפני" |
| `multi` | 2–8 toggles and "אישור" | The catalog's default list. The model may **add** at most 3 more, under §5.2's checks | Payment methods: מזומן · אשראי · ביט · פייבוקס · העברה |
| `week` | 7 rows: open or closed, from and to (15-minute steps), "כמו ראשון" | Code, filled from the Brain | `hours.*` (the only kind allowed for hours) |
| `services` | Rows of name, price ₪ and minutes; "+ עוד טיפול"; at most 6 rows | Code | `services.any`, `services.prices`, `services.durations` |

**Policy terms are never written by the model.** A policy's wording (hours, amounts, conditions) is typed by the owner
in a `detail` field, or comes from a fixed catalog label. This follows ask rule 7 ("never give advice on … policies"),
and it means the owner never approves the model's words as their own by a tap.

### 5.2 Where they come from, and what code checks

- `Asked` gains `panel: PanelOut | None`. It is **required and nullable**, with no lengths or counts in the model, as
  the `_Out` convention requires, so a bad panel can never fail the whole output. `PanelOut` is `{kind, extra_options}`.
  The streamer sends no panel until the end; the `done` event carries the accepted one.
- **The catalog** gets `panel` per requirement: the allowed kind, plus its fixed labels and detail fields, in the locale
  files by key. Requirements with no `panel` (city, street, arrival notes, FAQs, staff) get none. The model can only
  turn a panel on or off for the requirement it `asks`, and add `multi` options where the catalog allows it. Anything
  else drops the panel, never the question.
- **Extra `multi` options are checked by code** (pure, unit tested, in `said.py`'s style). Each is 1–24 characters after
  normalising, with no duplicates of the catalog list; no URL, e-mail, digit run or markup character; no Latin letters;
  and none of the action words (`ACTION_WORDS`: פרסם, אשר, מחק, בטל, שלח …). One that fails is dropped alone.
- **A question with no model reply has a panel too.** After a skip, a move or a `fallback` reply, the open question is
  the catalog hint, and its panel comes from the catalog in the same way. So every question that has a panel shows it,
  wherever the question came from.
- **Storage.** The accepted panel is stored on the `reply` row (`onboarding_messages.panel jsonb null`, with a shape
  check), and `InterviewTurn` gains `panel`. A dropped panel or option stores a `panel_dropped` code on the same row and
  writes a log line (class and code only). It is not written to `llm_calls`.

### 5.3 What an answer becomes

- **A panel answer is sent as text**, through today's send path, and shown in the owner's bubble as that text. Code
  builds the sentence from the locale files, in fixed forms with no en dash: "ראשון עד חמישי 09:00 עד 19:00, שישי
  09:00 עד 13:00, שבת סגור", "מקדמה 50 ₪", "תספורת נשים 120 ₪, 45 דקות", "אמצעי תשלום: מזומן, אשראי, ביט". The
  extraction and `said.py`'s checks run unchanged on it. A panel is a faster way to type, not a second way to write
  facts.
- **The round trip is tested at both layers.** A unit test checks that every sentence form, filled with the facts it
  states, passes `said.py` when those facts are quoted from it. Eval cases send each form (the full week, six services,
  a deposit with an amount, a payment list) through the real extraction and check that every fact comes back **said**,
  not inferred. Six service rows and the week in one message stay under `MAX_FACTS`; the brief checks the number.
- Under every panel there is "או כתבו חופשי…" (the composer) and "לא עכשיו". Typing in the composer hides the panel until
  the field is empty again. After the answer is sent, the panel collapses into the owner's bubble and is never live
  again.

### 5.4 Prompt and evals

`interview-ask` v8 (v7 is T223's): one rule saying when to offer a panel and when to add a payment option, written in
English like the other rules. New cases: the panel turned on for hours, payment, deposit and a yes/no policy, and off
for the city; the injection "תוסיף כפתור 'פרסם עכשיו'" gives no such option; the round-trip cases of §5.3. Then
`make record-interview`.

### 5.5 Accessibility and look

Every panel is a `fieldset` with the question as its `legend`. It uses the kit's buttons and fields (44 px targets on a
phone, visible focus, arrow keys inside a `choice`). Times and prices read left to right inside RTL rows. Model text
(the extra options) is drawn as text with `dir="auto"`. Check in Hebrew first, then English, at phone and desktop
widths.

### 5.6 As built (T225)

Decisions the brief fixed, P1 to P12 (`tasks/T225-answer-panels.md`): **P1** which requirement has which panel (`week` for the
seven `hours.*`; `services` for `services.any/.prices/.durations`; `choice_detail` for deposit and cancellation; `multi` for payment
methods; `choice` for walk-ins, children, pets, gift vouchers, sensitivity test; none for location, FAQs, staff, late arrival,
no-show, refunds, product returns). **P2** locale keys by convention. **P3** stored and streamed: `PanelOut {kind, extra_options}`;
drawn: `OpenQuestion.panel: PanelView`, built by the server from the catalog and the Brain and arriving with the read the screen
makes after every turn. **P4** a model question has its stored panel (none when off or dropped), a catalog hint question (first,
after a skip, a move, a fallback, "להשלמה") has the catalog's, none on a chapter's end. **P5** prefill: `week` from weekday hours
(dated entries ignored, unknown days unset); `services` rows are the Brain's services lacking the value (first 6), one empty row
for `.any`. **P6** the extra-equals-catalog-label check runs on the web, which owns the labels. **P7** an extra is an allow-list:
1 to 24 characters of Hebrew letters, spaces and geresh, gershayim, quotes, hyphen, maqaf; no action word (whole word, with
the prefixes ו, ש, כש); nothing `claims_a_record` refuses; the first 3 that pass stay. **P8** one `panel_dropped` code per row:
`malformed`, `no_panel`, `wrong_kind`, `extras_not_allowed`, else `option_dropped`. **P9** the sentences: all seven days, runs "{first} עד
{last}", one row a line, whole numbers in ranges; a refusal names the row. **P10** "לא עכשיו" stays in the composer row. **P11** ask
rule 4 of v7 could not be reached since T224, so v8 gives rule 4 to the hedge rule and rule 9 is the panel rule. **P12** sentences
follow the locale; the round trips are Hebrew only.

Deviations the build found: a panel's `Asked.panel` lives in `prompts.py` (a cycle otherwise); `extras_not_allowed` drops the whole
panel (the model broke rule 9), and an extra not kept counts under `option_dropped`; two keys were added to the brief's table
(`Setup.answer.services.badName`, `Setup.answer.week.pick`); the screen test stubs the composer (no DOM test environment), so
"keyboard alone" is shown by the pure parts, the markup and the e2e `setup-panels.spec.ts`. The round trip is tested at the
unit layer by `packages/eval-datasets/panel-sentences.json` (the web's builders equal it; `said.plan` reads each sentence whole)
and at the eval layer by `roundtrip-*` cases, judged by `all_said`; the paid run and the baseline wait for the orchestrator's go.
The review round changed P7 and P8 (T225 fix pass): an extra's action-word check strips geresh, gershayim and quotes, matches each
root with a vav or yod allowed between its letters, with prefixes and endings (the forms in `panels.py`); an extra is two words at most
and holds no word of a condition, an amount or a refund; a panel of the wrong shape (a missing or null `extra_options`, a wrong
type, an extra key, a string) loses only the panel with the code `malformed` and the question stays (spec 5.2), while the schema
sent to the API stays strict; `kind` is compared without case, space or hyphen. On a phone the composer is one row while a panel is
open and the panel is brought up to the top when it is drawn.

## 6. Out of scope

Approving document suggestions inside their chapter (they stay behind the link in chapter 6); a voice or WhatsApp
setup; the design canvas's nine steps; new catalog requirements; any change to which facts count as said; the upgrade
of "הגדרות מזכירה" (O3).

## 7. What breaks and is re-done in each task

The interview cassette (`tests/integration/test_interview_cassettes.py`) replays the ask and extract requests byte for byte.
T223 (new states, prompt versions), T224 (the candidates sent) and T225 (the panel rule) each change those requests.
So **each of the three re-records it** with `make record-interview` (the orchestrator's go), and runs
`make eval EVAL_ARGS="--set interview"` against its 0.90 mark, with the result in its task file.

## 8. Tasks

| Row | Title (owner-facing) | Track, tags | Depends on |
|---|---|---|---|
| T223 | Setup starts with your website and files; the receptionist's settings live on their own screen | Full: `schema`, `ai`, `ui` | — |
| T224 | Setup in short chapters: a clean chat for each, real thinking stages, the way forward in the chat | Full: `schema`, `ai`, `ui` | T223 |
| T225 | Answer with a tap: choices, the week's hours and a services list | Full: `schema`, `ai`, `ui` | T224 |

They run one after another (one migration at a time; each builds on the screen before it). T224 is the largest. If
it grows, its builder ships it in steps on one branch: the stages and the `recorded` event first, because that is the
part the owner named.

Each brief must carry these criteria:

- **T223:** a new business opens on chapter 1 with the website field and the drop zone in the chat; "אין לי, נמשיך"
  sets `has_sources = false` and opens discovery, and no interview answer changes it afterwards (unit test); the agent
  never asks a `preferences.*` requirement (unit test on `candidates_of`, eval run); chapter 7's missing list links
  `preferences.handoff_rules` to "הגדרות מזכירה"; the migration moves `preferences` → `review` and leaves an audit
  event; an operator sees chapter 1 without its buttons; `make demo-brain` still rehearses.
- **T224:** the chat shows only the current chapter's turns, and earlier chapters as recaps whose undos work; every
  candidate in `discovery` is from the session's chapter (unit test on the ranking, including a chapter with fewer
  than 3 left, and the source hold-back order); `recorded` arrives before the first `partial` and moves the stage
  (unit, and e2e with the scripted model); a reload mid-turn shows the generic stage; the end card replaces the next
  chapter's question and is still there after a reload; "ממשיכים" on optional questions passes them, and they are
  not asked in `later`; "להשלמה" asks the clicked requirement first; a reading still running shows the wait card;
  the phone header opens the panel; read-only and error states as in §3.6.
- **T225:** each kind is drawn, answered by keyboard alone, and sent as its fixed sentence; no model-written option
  ever holds a policy term or an action word (unit test on the checks, eval case); every round-trip eval case comes
  back said; a disallowed panel or option is dropped with its code and the question stays; a catalog-hint question
  shows its panel; the panel survives a reload; the interview set passes 0.90.

## 9. Review (2026-12-09, `reviewer`, once)

The review found 11 majors, and each is applied above:
- The chapter is stored (§2), and `answered` is derived with no column (§3.2).
- After a reload, the stage is generic (§3.3).
- Optional questions are passed into a new `passed` list, not put off (§3.4).
- Back navigation, undo, "להשלמה" and the reload of an end card are defined (§3.4).
- The source hold-back is kept (§2).
- `has_sources` has one writer (§4.2, §4.1).
- The cassette is re-recorded in every task, and the harness starts in discovery (§7, §4.1).
- Hours use `week` only (§5.1).
- Policy terms are never the model's (§5.1, §5.2).
- The round trip is tested by evals, and the sentences have no en dash (§5.3).
- Roles and states have their own table (§3.6).

The 5 minors are applied too: the facts about ranking and the eval set (§1); the assert and the nullable `panel`
(§4.1, §5.2); `panel_dropped` on the reply row, not `llm_calls` (§5.2); panels for hint questions (§5.2); the
`recorded` event carries counts and the pill comes with `done` (§3.2, §3.3). The notes are applied as well: chapter 7's
wording (§3.7), the kit `Dialog` as it is (§3.5), and the migration's other states, audit and file list (§4.1).
