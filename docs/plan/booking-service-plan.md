# Our own booking service: build plan

**Status, 30 December 2026.** The owner approved the scope (section 5), the order, and **T347**, by a typed message in T347's thread at 22:48
Israel time. **T348 to T356 are proposed.** Their numbers are reserved here, and each gets a task file from its section when it starts;
`schema`, `security`, `paid` and `owner` tasks need the owner's own yes first.

**31 December 2026:** T347 to T350 are merged; T352 is in build ([its task](../../tasks/T352-receptionist-books-in-diary.md)).

Decided by the owner on 2026-12-30: Google Calendar is the default way to book; our own booking system is an add-on at
an extra price; ready templates per kind of business, with a place to adjust them ("not fully"); the setup agent may
recommend the add-on and fill the template. Customers book on WhatsApp only. The owner's diary is inside this app, and
there is no public booking page.

- For the owner: [the plan in plain words](https://claude.ai/artifact/WMCiJqhtytwLebFcNFSzt7) and
  [13 demo screens](https://claude.ai/artifact/357c2HnNvUrEkKP3fyLoSn) (private). Screen numbers below are theirs. They
  are drawings with draft Hebrew, and follow `docs/design-system.md` for the look.
- The decision record: [ADR-046](../decisions/ADR-046-our-own-booking-diary-as-an-add-on.md).
- Read for this plan: ADR-014, 021, 030, 031, 036 to 038 and 040; overview §3 and §6; the booking tools, the calendar
  port, the billing catalog and T344's brief.

## 1. How it fits what exists

| Topic | What the code does today | What the plan does |
|---|---|---|
| Same hour | One booking for the whole business (`free_busy` of one calendar) | Unchanged on Google. In the diary, one booking per person, refused by the database |
| Booking write | Two phases around `CalendarPort`; "booked" is said after a confirmed read | The diary becomes one more adapter of that port, so there is one booking path for both |
| Which calendar | `CalendarDirectory.prepare()` picks Google, then the local demo | It reads the business's mode first (T352) |
| Treatments and lengths | The Brain (`services.duration_minutes` may be empty) | Stay in the Brain. A treatment with no length cannot be booked in the diary |
| Staff | Free text in the Brain | The diary has its own staff rows, with an optional link to the Brain's employee |
| Rules | 14 days ahead, set in code | Per business in the diary: notice, days ahead, gap, cancel limit |
| Returning customer | Bookings are read back through the port | Works for the diary through the adapter |
| Paying for it | The placeholder add-on `receptionist.booking` covers any booking; limits are only recorded | T355 splits it, so Google booking stays in the basic plan |

**Module `diary`** (`apps/api/src/aibos_api/modules/diary/`) owns the tables, the free times and every change to an
appointment. It may import `identity`, `audit`, `brain` (read) and `integrations` (the free-time rules). It never imports `tools`, `receptionist` or
`channels`: they come to it. This is trigger D of the
[modular concept](../architecture/modular-business-os.md) (an action needed outside a chat).

**Tables**, all with `business_id` and forced RLS:

| Table | Holds |
|---|---|
| `diary_settings` | One row a business: mode (`google` by default, or `own`), template, rules, up to three questions |
| `diary_staff` | Name, active, optional link to the Brain's employee |
| `diary_staff_services` | Which treatments each person does |
| `diary_staff_hours` | Weekday, start and end; a break is the space between two rows |
| `diary_time_off` | A person, or everyone, blocked from one moment to another |
| `diary_appointments` | Person, times, treatment id and name, customer name and phone, status (booked, cancelled, no-show), the caller's own key. T352 adds the salon's questions with the answers, and no contact, source or event id column: the `bookings` row holds the contact and the event id, and the key is made from the event id. T357 adds "waiting for approval" |
| `diary_waitlist` | T394: who waits for a time, for which treatment, days and hours, and the free stretches they were already phoned about. Open requests only; one that ends is deleted |

An exclusion constraint on `diary_appointments` (business, person, time range; booked rows only) is what
prevents a double booking. `btree_gist` is already installed.

## 2. Order and lanes

T344 (the simpler receptionist) is changing `tools/`, `receptionist/`, `llm/`, `simulation/` and `channels/turn.py`.
So the owner's side is built first, in files T344 does not touch, and the receptionist joins after T344 is merged.

| Task | What the owner can try at the end | Track, tags | Depends | Lane |
|---|---|---|---|---|
| T347 | Nothing on screen; the tests prove it | full, `schema` `security` | the owner's yes | A |
| T348 | Add three staff with days, breaks and days off (screen 6) | fast, `ui` | T347 | A |
| T349 | See the day, add, block, move, cancel, no-show (5, 9, 10, 11) | fast, `ui` | T348 | A |
| T350 | Pick a template and adjust it (7, 8) | fast, `ui` | T349 | A |
| T351 | Finish a setup, get the suggestion and a filled template (2, 3) | full, `ai` `schema` `ui` | T350 | A |
| T352 | Three customers book three people at the same hour by WhatsApp (12) | full, `ai` `schema` | T347, T344 | B |
| T353 | A customer moves or cancels (13) | full, `ai` `schema` `security` `ui` | T349, T352 | B |
| T357 | The owner approves a booking; the customer hears of a change at the desk (13) | full, `ai` `schema` `ui` | T353 | B |
| T354 | Switch a salon with bookings on, then off; the copy to Google (4) | full, `schema` `security` `ui` | T351, T353 | A |
| T355 | The add-on on the bill, opening only for who has it (1) | full, `owner` `ui`, perhaps `schema` | T354, price | A |
| T356 | A reminder the day before | full, `paid` `owner` | T353, the pilot | later |
| T373 | A small gift for a regular customer: the diary counts and marks who is due ([task](../../tasks/T373-regular-customer-gift.md)) | full, `ai` `schema` `ui` | T349, T353 | A |
| T394 | The salon keeps a waiting list in "יומן", sees who fits a free time and books them from the row ([task](../../tasks/T394-waitlist-list.md), [plan](waitlist-plan.md)) | full, `schema` `security` `ui` | T354, T373, T384 | later |
| T374 | On WhatsApp she tells a customer that a gift is near or due ([row](../../tasks/T374-tell-customers-about-gift.md), not approved) | full, `ai` `paid` | T373 | later |

- **Side by side:** lane A (screens, from T348) and lane B (T352) share no files. T353 adds buttons to T349's screen
  and T351 adds a setup step, so these two run side by side only if T353's web part waits for T351. T354 waits for both.
- **One after another:** T348 to T351 share `messages/he.json`, `messages/en.json` and the sidebar.
- **One migration at a time** (since 2027-01-01 only for applying and merging; `workflow.md`, "Working in parallel", rule 2)**:** T347, then T351 and T352 in either order, then T353 and T354. T347 holds only what T347 to T350 use.
  T352 needs one because the worker, which answers WhatsApp, may not write here yet; the owner decides that grant.
- **While T347 is built,** no other booking task can run beside it: they all need its API.

## 3. The tasks

"Guarded" means the pull request changes the checks or rules, so a different thread reads and merges it.

### T347: the diary's foundation

- **Goal:** the app can store a salon's staff, hours and appointments, and say when each person is free.
- **Scope:** the tables above; the `diary` module (settings, staff, time off, appointments, free times); its
  routes and generated contracts. Add, move, cancel and no-show, each with an audit event. Mode `own` is refused
  unless `APP_ENV=local`.
- **Not in it:** screens, the receptionist, Google, templates, price, reminders, the approval of a booking.
- **Acceptance criteria:**
  1. Two appointments for one person never overlap, also when two requests arrive together (a test with two connections).
  2. Three people can each have an appointment at the same hour.
  3. Free times respect hours, breaks, time off, who does the treatment, its length, notice, days ahead, the gap, and
     the days the clock changes.
  4. A move is one step: if the new time is refused, the old one stands.
  5. Adding time off returns the appointments it affects and moves none.
  6. No table can be read or changed from another business (the isolation matrix covers all six).
  7. Owners, administrators and operators change appointments; only owners and administrators change staff, hours,
     time off, rules and mode; viewers read. Tested per role.
  8. A repeated add with the same key makes one appointment.
  9. No customer name or phone is in an audit event or a log.
  10. A new business is on `google`, and every existing booking test passes with its file unchanged.
  11. The migration only adds, and `make verify` and CI are green.
- **Files:** `supabase/migrations/<new>`, `modules/diary/**`, the router list, `core/errors.py`,
  `packages/api-contracts/**`, `docs/architecture/overview.md` (§3 row),
  `pyproject.toml` (import contract), `tests/tenant-isolation/conftest.py`, new tests. **Guarded.** The overview is
  the one file T344's brief also lists; different rows.
- **Stops for the owner:** the yes (given); the Mac for steps 6 to 8 of `land` (the migration).

### T348: staff, days and days off

- **Goal:** the owner says who works, when, and what each person does.
- **Scope:** "צוות" (screen 6): add, rename and deactivate a person; treatments; weekly hours with breaks; a day off for
  one person or for all, with the list of affected appointments. A sidebar entry, shown when the mode is `own`. A switch
  to `own` that exists only on the local setup, so this can be tried before T354.
- **Acceptance criteria:** three staff can be set up on a phone and a computer; a day off shows the affected appointments
  before it is saved; deactivating a person with upcoming appointments says so and deletes nothing; an operator sees
  the page without the controls; loading, empty, error and lost-connection states; Hebrew keys marked for the owner.
- **Files:** `apps/web/src/app/[locale]/businesses/[id]/diary/staff/**`, new `diary-staff-*` components, `sidebar-items.tsx`,
  `messages/*.json`, `apps/web/src/api/**`, `tests/e2e/diary-staff.spec.ts`.

### T349: the diary

- **Goal:** the owner runs the day from the app.
- **Scope:** the day by person on a computer (5) and a list on a phone (9); one appointment (10); add by hand (11),
  offering only free times; block time; move, cancel, no-show.
- **Not in it:** a message to the customer (T353): the screen says that the customer was not told.
- **Acceptance criteria:** a phone appointment can be added in one form, and shows at once; if the time was taken
  meanwhile, the owner is told and the form keeps what was typed; move and cancel ask first; times are the business's
  time zone; keyboard and screen reader work; right-to-left at phone and computer widths.
- **Files:** `.../diary/**`, new `diary-*` components, `messages/*.json`, `sidebar-items.tsx`, `tests/e2e/diary.spec.ts`.

### T350: templates and booking settings

- **Goal:** a salon starts from a ready template and changes what it needs.
- **Scope:** four templates as a data file with a schema (section 4); a route that lists them; the choice (7) and the
  settings screen with a preview (8). Applying one fills rules and questions, and suggests lengths only for treatments
  that have none, saved through the Brain's own route.
- **Acceptance criteria:** applying a template never overwrites something the owner set, and says what it changed; no
  template holds a price; no code branches on the business type; values outside the limits are refused by the API, not
  only the screen; questions are at most three, and the screen says not to ask about health.
- **Files:** `packages/domain-schemas/booking-templates*.json`, `modules/diary/templates.py` and its router,
  `packages/api-contracts/**`, `.../diary/settings/**`, `messages/*.json`, tests.

### T351: the setup agent recommends and fills in

- **Goal:** an owner who finished the setup does not type the same facts again.
- **Scope:** a fixed rule in code (more than one active person serves customers) offers the add-on once, at the end of
  the setup, with the reason and an easy no (2). Known facts are copied. Free text about staff days and cancelling is
  read by the model into a typed draft, shown beside the owner's words, marked "to check" (3).
- **Acceptance criteria:** the model never writes to the diary: its output is validated and waits for the owner; mode
  `own` is refused while an item is "to check"; a no is remembered and never asked again; one person means no offer; text
  inside a document cannot change the draft's rules; the interview sets do not drop below their baseline.
- **Files:** `modules/onboarding/**`, `modules/diary/draft.py`, a small migration (marks, the remembered no),
  the setup components, `packages/eval-datasets/**`, `messages/*.json`.
- **Stops for the owner:** a yes (`schema`); the Mac for the migration and the paid recording and evals (Haiku, within budget).

### T352: the receptionist books in the diary

- **Status (31 December 2026):** in build. Today's receptionist only: whether the simple one (T344) books in the diary
  too is open (question T352-6); until then it takes a message in a salon on `own`.
- **Goal:** a customer books a person, or whoever is free, on WhatsApp.
- **Scope:** a `CalendarPort` adapter over the diary; the directory reads the mode; an availability answer per person; the
  business's questions asked before the summary; both receptionists (v1 and T344's) through the same create path. The
  `bookings` row stays the record of what she did.
- **Acceptance criteria:** three customers book three people at the same hour; two who want the same person get one booking
  and one refusal with other times; "booked" is said only after the diary confirmed it; an answer to a question reaches
  the owner and no log; an unknown result is never written twice; with mode `google` the recorded conversations replay
  unchanged; the booking and WhatsApp sets keep their marks.
- **Files:** a migration (the worker's grants and the answers column), `modules/diary/**`, `modules/tools/**`,
  `modules/receptionist/**`, `modules/integrations/**`, evals, cassettes; no new import contract. **Guarded.** The brief
  is in the task file.
- **Stops for the owner:** a yes (`schema`: the worker may write appointments); the Mac for the migration and paid evals.

### T353: customers move and cancel

- **Goal:** a change does not need a phone call.
- **Scope:** find upcoming appointments by the contact who writes, never by a typed phone number or name (13); move and
  cancel after a clear yes, which code reads; only an appointment she booked herself; inside the cancel limit, a message.
  The diary marks what the customer changed. The brief is in [its task](../../tasks/T353-move-and-cancel.md).
- **Acceptance criteria:** nobody can see, move or cancel another contact's appointment, also when they give its details;
  a refused new time keeps the old one; a stale "yes" changes nothing; with mode `google` nothing changes (she still
  takes a message).
- **Files:** `modules/tools/**`, `modules/receptionist/**`, `modules/diary/**`, the diary's components, a migration, evals.
- **Stops for the owner:** a yes (the worker may change appointments); the Mac for the migration and paid evals.

### T357: the owner approves, and the customer hears of a change

Split from T353 on 31 December (the owner's yes): an approval is worth nothing until the customer hears of it.

- **Goal:** a salon approves a booking itself, and nobody has to phone about a change made at the desk.
- **Scope:** the optional approval (a pending booking holds the time); when the owner approves, refuses or changes
  something, the message to the customer is shown first and sent only inside WhatsApp's 24 hours.
- **Acceptance criteria:** a held time cannot be booked by another; the customer is told "booked" only after the approval;
  outside the 24 hours the owner is told to call.
- **Files:** `modules/diary/**`, `modules/channels/**`, `modules/tools/**`, the diary's components, a migration, evals.
- **Stops for the owner:** a yes; the Mac for a small migration ("waiting for approval") and paid evals.

### T354: switching on and off, and the copy to Google

- **Goal:** a working salon can move in either direction without losing an appointment.
- **Scope:** before switching on, the list of upcoming appointments and Google events, each given to a person or left
  blocking everyone (4); a one-way copy to Google when connected, and busy time there blocks time here; switching off
  copies what is ahead to Google first. The local-only limit is replaced by the add-on check in T355.
- **Acceptance criteria:** no appointment is deleted in either direction and no customer gets a message; a copy that
  fails is shown and retried, and never makes a second event; our own copies do not block time twice; switching off
  without Google keeps the diary readable and she takes messages.
- **Files:** `modules/diary/**`, `modules/integrations/**`, `apps/workers/**`, a migration, `.../diary/switch/**`, `messages/*.json`.
- **Open:** reading event titles with the permission we already ask for looks possible and is not tested. A wider
  permission would be a new question to the owner.
- **Stops for the owner:** a yes; the Mac; a Google test account.

### T355: the add-on on the bill

- **Goal:** the add-on costs extra, and opens only for who has it.
- **Scope:** Google booking moves to the basic plan; a new add-on for the diary; the choice screen (1); mode `own` asks
  billing whether the business has it; when it ends, the diary works to the end of the paid month.
- **Acceptance criteria:** the demo salon's statement shows the add-on and the agreed price; without it, `own` is refused by
  the server; an old statement does not change; a Google business is not marked as missing a feature.
- **Files:** `packages/domain-schemas/billing-catalog*`, `modules/billing/**`, `modules/diary/**`, the billing and choice screens.
- **Not in it:** charging a real card. That needs a payment provider, which is separate work.

### T356: reminders

- **Goal:** fewer people forget. Needs a WhatsApp template approved by Meta, real spending and the customer's consent.
- **Scope and criteria** are written at the pilot, with the cost then. It is not part of this build.

## 4. The four templates (proposed values)

No salon has been asked about these.

| | Hair salon | Men's barbershop | Nail studio | Cosmetics and care |
|---|---|---|---|---|
| Customer picks the person | yes | yes | no | yes |
| Shortest notice | 2 hours | 1 hour | 2 hours | 24 hours |
| Days ahead | 30 | 14 | 30 | 60 |
| Gap after | 0 | 0 | 10 minutes | 10 minutes |
| Cancel alone until | 24 hours before | 2 hours before | 24 hours before | 48 hours before |
| Question | How long is your hair? | none | Is there polish to remove? | Is this your first visit? |
| Owner approves | no | no | no | first visit only |

**Always fixed:** no double booking of a person; name and phone kept with every booking; a clear yes before any change;
"booked" only after it is saved; no questions about health; the order of the steps.

## 5. The product plan change (v1.9, in the same pull request as this plan)

- **New IN-7, "M3":** our own appointment diary, an optional paid add-on beside Google Calendar (the default): staff, hours,
  time off and rules, starting from a template.
- **WF-7:** from "Later" to "M3, only for a business with the add-on". The customer is recognised by the WhatsApp contact.
- **Booking scope:** add "a business with the add-on books per person". The rest stays true for Google.
- **RC-8 and IN-5** do not change: reminders, other calendars and other booking systems stay "Later".

## 6. Tonight (30 to 31 December)

| Task | Built | Merged | What decides it |
|---|---|---|---|
| T347 | Possible, about even | Only with a session left running on the owner's Mac | The migration. An overnight Mac session has not been tried |
| T348 | Possible, only partly | Only if T347 is merged | Its API. With the owner's exception it can start on T347's branch, and its pull request waits |
| T349, T350 | Unlikely | No | They follow T348 one by one |
| T351 to T354 | No | No | Paid runs on the Mac; T352 and T353 also wait for T344 |

For scale: the median planned task of Phase 3 took 609 minutes from start to merge, which is a whole night, and the median of
all tasks 201 (`docs/process/workflow.md`). T347 has no screens, no prompts and no paid runs, so it should be on the short side.

**Before sleeping, the owner** opens one session in the desktop app with the landing text that was sent in T347's thread, and keeps
the Mac awake. T344 runs on.

**If T347 is stuck behind its migration,** still useful: a fresh review of it, the briefs of T348 to T350, and T348 on its branch
if the owner allowed that. Not useful: starting T352 before T344 is merged.

**T344:** no migration, not on GitHub at 22:44 Israel time, step 2 of 5. Whoever merges second brings `main` in. The Mac session must not
apply T347's migration while T344 runs tests on the shared database.

## 7. Every question

Questions 1 to 5 were answered yes on 30 December. The rest are open.

| # | Question | Recommendation | Needed |
|---|---|---|---|
| 1 | Put the add-on, and moving and cancelling by customers, into the product plan? | Yes, section 5 | Answered: yes |
| 2 | Does this go before trial tasks 3 to 5 and the Phase 4 plan? | Yes | Answered: yes |
| 3 | May T348 start on T347's unmerged branch? | Yes, tonight only; its pull request waits | Answered: yes |
| 4 | Who may change what? | Operators: appointments. Owners and administrators: also staff and rules | Answered: yes, in T347's criteria |
| 5 | Is ADR-046 accepted? | Yes. ADR-014 stays for Google | Answered: yes |
| 6 | Are the templates and the fixed list right? | Start with them; correct after a real salon tries | T350 |
| 7 | Is the Hebrew on the screens right? | The owner corrects on the working screens | T348 on |
| 8 | How late may a customer change alone? | 24 hours, each owner can change it | T353 |
| 9 | Should Google booking keep one booking at a time? | Yes, and the app says so clearly | T355 |
| 10 | Is Google booking in the basic price? | Yes | T355 |
| 11 | What does the add-on cost? | ₪49 a month before VAT, any number of staff. No salon was asked | T355 |
| 12 | Does the pilot wait for the add-on? | No. Start with one-person businesses on Google | Pilot |
| 13 | Reminders, only in the add-on? | Yes to both, with a separate yes to the cost | Pilot |

## 8. Risks

- **Two ways to book, for good.** Every later change to booking is built and tested for both. One port and one create path keep it small.
- **Salons with several staff start on the weaker option.** The app must say that Google means one booking an hour.
- **Appointments kept elsewhere** (paper, another app) make our diary show time that is not free.
- **T344 may change the tools' shape.** T352's brief is written after it, and may change.
- **Health answers in free text.** Questions are the owner's own; the screen warns, but code cannot fully prevent it.
