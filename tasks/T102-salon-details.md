---
id: T102
title: Fill in the salon's details and publish them: the Brain API, the Hebrew edit screens, the publish button with the live version
group: phase-1
track: full
tags: ui, security
depends: T101 (done). Runs beside T105, which holds the migration slot; T105's playground page waits for this
touches:
status: done
lane:
branch: task/T102-salon-details
pr: 89
done: 2026-12-03
waits:
spend:
---
# T102 — Fill in the salon's details and publish them

| | |
|---|---|
| Phase | 1 — Walking skeleton (old T102 + T060) |
| Track | `full` |
| Tags | `ui` `security` |
| Depends on | T101 (done). Runs beside T105, which holds the migration slot; T105's playground page waits for this |
| Branch | `task/T102-salon-details` |
| Status | see `tasks/BOARD.md` |

## Brief — written by `planner`

### Goal
The owner fills in the salon on plain Hebrew screens and publishes it with one button that shows the live version number. Without it an edit never reaches T105's receptionist, so the owner cannot judge answers about their own data (exit criterion "the owner asks ten questions in Hebrew").

### In scope
**Routes**, all under `/v1/businesses/{business_id}`, thin, over the services:

| Route | Does |
|---|---|
| `GET /brain` | the whole Brain (`read_brain`) |
| `POST /brain/<list>` (201) · `PUT` and `DELETE /brain/<list>/{entry_id}` (200, 204) | `<list>` = `services`, `employees`, `faqs`, `hours` (the screens use `hours` for dated days). `PUT` replaces all fields |
| `PUT /brain/location`, `PUT /brain/preferences` | create or replace the one row |
| `PUT /brain/weekly-hours` `{days}`, `PUT /brain/policies` `{policies}` | the whole week, the whole list of topics, in one transaction: a weekday or topic not sent is "not known" and its row goes |
| `GET /snapshots/live` → `{live: SnapshotSummary or null}` · `POST /snapshots` → `PublishResult` (200) | the live version without its document; publish |

**Screens** under `/businesses/<id>/details`: a landing page (publish panel, then one row per section with a count or "not filled in"), and `/details/<section>` for `contact`, `hours` (the week, then dated days), `services`, `staff`, `policies`, `faqs`, `preferences`; lists also have `/<section>/new` and `/<section>/<entry id>` (edit, with delete). Look: cards, rows, page header and draft banner of `Knowledge`, `Config` and `Publish`.

**Every board note:**

| Note | Here |
|---|---|
| Publish button, live version | in; the owner only |
| `DuplicateEntry`, `PublishRefused` are a 500 today | in (decision 2) |
| Delete with its audit action; cap per kind (E5) | in: `brain_entry.deleted`; caps: services 200, employees 50, FAQs 100, hours 100, in the table spec |
| Employee notes may be heard by customers | in: a hint at the field |
| N1 last write wins | stays; proposed `BEFORE_PILOT` line. An expected `updated_at` is not free: the two whole-set saves have none |
| N3 policy topics are add-only | in: fixed list of the contract's 8; a map keyed by the contract type fails `tsc` on a topic with no label; no topic is renamed or removed |
| `aria-current` from the path; stale layout (R2); phone collapse (UX-4, T075) | in (decisions 5, 6) |
| T060: route walk over query, body, header, WebSocket, Mount | in (criterion 8) |
| T093: real-browser status checks | in, first thing in step 2, before the frames change |
| T074: city in the sidebar | in: the city replaces the category once there is one |

### Decisions
1. **One route factory for the four lists**, driven by a small table (path, `*Data`, `*Entry`, explicit `operation_id`). The body is the plain `*Data` model, so 422 `loc` is `["body", "name"]` and the generated types have readable names. Rejected: one union body with `kind` (wrapper models, `kind` in every `loc`, an awkward DELETE) and 12 handwritten handlers.
2. **`DuplicateEntry` and `PublishRefused` become `AppError`s** (keep `.kind`, `.field`, `.reasons`), so no route has a `try`. `AppError` gets optional `details`. New codes, all 409: `duplicate_entry` (detail `loc` names the field), `entry_limit_reached`, `publish_refused` (one detail per reason, `type` = the reason code).
3. **Whole-set saves compare by weekday or topic** and reuse create, update and delete per row: ids stay, an unchanged row writes nothing, each change has its audit event. Every save that may insert first takes one advisory lock per business, with its own key (pattern: `take_publish_lock`), which makes the cap, the one-row saves and the sets safe under concurrency.
4. **The API holds the rules; the web does not copy them.** The server action builds the body (empty → `null`, numbers parsed, an amount only for `fixed`/`from`, times only for an open day) and turns `loc` into one message per field. An error with no field name is the price group (service) or that day's times (hours), the only cross-field rules. The API's `msg` is never read. The answer's guard is shallow (right business, lists are lists); the generated types do the rest.
5. **Links between pages of one business are plain anchors**, as "סקירה" is today, so the layout and every check run again. A successful save calls `refresh()` (as `signOutAction`), or the sidebar and the publish panel keep old data.
6. **Sidebar items are one list** (address, label key, icon) and exactly one is current, from the path; T105 adds one entry. The new item "פרטי העסק" is in the group "הקמה והגדרות". Below `md` only the mark, the business and a "תפריט" button (`aria-expanded`) show; the rest opens under it.
7. After a save: a list entry goes back to its list; contact, week, policies and preferences stay on the page and say "נשמר". Delete sits on the edit page in its own form, behind a native `<details>` with the question and the button: no `window.confirm`, no dialog library.
8. Languages: Hebrew always, English optional; other codes are not offered (design README: beyond the MVP).

### Out of scope
- **Any migration**, and any change in `modules/{receptionist,tools,llm}` or `supabase/migrations` (T105's). The playground.
- Left out of the designs. Knowledge: sources, confidence, status pills, approvals, conflicts, search, import. Config: voice, permissions, skills, out-of-hours, rule builder (tone and handoff rules are plain text). Publish: gates, diff, checkbox, history, rollback and its route (T307); also "there are unpublished changes".
- Editing the business's name, category and time zone (no UPDATE grant). Roles management. Idempotency keys (T069). Reordering, bulk edit, a warning when leaving an unsaved form.

### Steps (each a commit with its checks green; step 1 may be reviewed when ready)
1. **API:** services, routes, codes, `make contracts`, isolation walk, integration and unit tests.
2. **Web frame:** T093's checks against today's frames; then shared API request helper, sidebar, landing, publish panel.
3. **Sections:** contact, services, staff, FAQs, then week and dated days, policies, preferences.
4. **`make e2e`, a few screenshots, docs, one `make verify`.**

### Acceptance criteria
I = integration through HTTP on a throwaway database, T = tenant isolation, U = unit (pytest or vitest), E = e2e.
1. Every section can be created, read, replaced and deleted as the table says. A field left out reads `null`. Each changed row has exactly one audit event (kind, count, field names; never text); no change, no event. A row stored before the text rules still reads through `GET /brain`. [I]
2. Week and policies: one bad day, the same weekday twice, a dated day, or more than 7 days is a 422 that names the place and changes nothing; the same for policies. Unchanged rows keep `id` and `updated_at`. An audit write that fails keeps nothing. Two saves at once both answer 200 and one whole set wins. [I]
3. Two first saves of `location` at once give one row and no 409 or 500. [I]
4. Taken service name, date or weekday: 409 `duplicate_entry` with the field. At the cap: 409 `entry_limit_reached`, also for two creates at once with one place left. `id`, `business_id` or `source` in a body: 422. Second delete: 404. [I]
5. Owner and administrator edit; operator and viewer read and get 403 on every write; only the owner publishes. Signed out: 401 everywhere. [I]
6. Never published: `live` is null. Publish gives version 1, then "nothing changed" (`created` false), then 2 after an edit. No services and no weekly hours: 409 with both reasons, nothing written; too large is the third. [I]
7. **Every** route with a path parameter, whatever its method, is attacked: B on A's business gets the same 404 as for a missing one, B on B's own business with A's `entry_id` the same 404 as a random id; A's rows and audit count do not change; the owner's own call succeeds (control). [T]
8. The walk also lists every query, header, cookie and (nested) body field that is a `UUID` or named `*_id`, every WebSocket and Mount, and routes hidden from the schema; each needs a case or it fails. One plant for each gives exactly one finding. [T]
9. `make contracts` is committed; operation IDs are unique; error bodies are the envelope. [U, `make contract-check`]
10. In Hebrew the owner opens "פרטי העסק", fills in contact, a service, a week and a policy, publishes, sees "version 1", raises the price, publishes, sees "version 2"; a reload shows the same. [E]
11. At 375 px the whole week is filled and saved with one button; a day is open, closed or not known, and reads back so. Times show for an open day only; break and note are optional. No sideways scroll on any section. [E for the week; verifier]
12. A refused save (bad field, taken name, cap, 403, API or Auth down) keeps everything typed, selects and day states included, shows the error at its field or above the button, and moves focus there. The exception is a session that has ended: sign-in, then back to the section (as the create form). [U per form; E for a 503 and a taken name]
13. Clearing an optional field and saving makes it "not known", shown so, never 0, "free" or "closed". Price: not known, fixed, from, on consultation. [U, E for one]
14. Delete asks first, works by keyboard and touch, and removes the row from the list. An entry that is already gone ends at the list, not at an error. [E, U]
15. Double click: one new staff member (no unique key there), and one version on publish. A save posted with a foreign `Origin` is refused and writes nothing. [E]
16. T093, all of it: real 404 for a random and a malformed id and for a second user (also on `/details` and its sections), real 307 to sign-in for `/businesses`, `/businesses/new`, `/account`; `/reset-password` signed out goes where it goes today; one `/en` address; double click and foreign `Origin` on create. A signed-out visit to a details page goes to sign-in (`next` may stay the overview, as the layout does today). Unknown section or entry id: real 404, so no `loading.tsx` under `[id]`. [E]
17. Publish refusals are explained in Hebrew and link to services or hours; too large says what to shorten. API down on load: an error state with a retry of the same page, whose heading no longer says "סקירה" for another page. [U, E for the refusal]
18. Sidebar: exactly one current item on every page under `[id]`; after the city is saved it shows without a reload; if the Brain cannot be read it shows the category. At 375 px closed it is at most 150 px tall; the menu opens by keyboard, and account, sign-out and language are in it. [U, E]
19. Administrator: can edit, sees who may publish, no button. Operator, viewer: values without add, save or delete. A role change behind the screen's back shows the 403 message. [U; verifier sets a role by SQL on a test user]

### Files likely touched
- `apps/api/src/aibos_api/modules/brain/{router,service,models}.py`, `modules/snapshots/{router,service}.py`, `apps/api/tests/`, `tests/integration/test_brain_routes.py` (new), `tests/tenant-isolation/test_isolation_matrix.py`
- **Shared with T105, small and additive only:** `app.py`, `core/errors.py`, `modules/audit/service.py` and its pin in `test_audit.py`, `packages/api-contracts/{openapi.json,src/schema.ts}`, `apps/web/messages/{he,en}.json` (own namespaces), `test_isolation_matrix.py`
- `apps/web/src/app/[locale]/businesses/[id]/`, `src/{api,business,components}/`, `packages/ui` (textarea, select), `tests/e2e/` (the 503 stub passes GETs to the real API and fails writes)
- `apps/web/README.md`, `docs/design/README.md` ("Layout", screen 3), `docs/process/testing.md` (walk, e2e). Not `tasks/BOARD.md`, `BEFORE_PILOT.md`, `HANDOFF.md`

### Tests
Each behaviour once, at the layer marked. Keep new e2e sign-ups to about three: local Auth allows 30 per 5 minutes for the whole machine.

### Review panel
`reviewer` (always) · `security-reviewer`: first routes that write tenant data, roles, isolation walk · `qa-reviewer`: `security`; the walk and the concurrency cases need tests that can fail · `ux-reviewer`: `ui`; first real forms, Hebrew, phone. Then `verifier`. Not `eval-engineer`: no prompt.

### Risks, invariants and what to read first
- Invariants 1, 2, 3, 13, 14 (overview §6). `business_id` is the checked path value; every service call keeps its own `business_id` filter. No Brain text in a log, and `logRoute` in the web must hide entry ids too.
- React 19 resets a form after its action, and an uncontrolled `<select>` does not follow a new default (the `key` in `create-business-form.tsx`). A user transaction has 3 s per statement, about 4 s in all. Never commit in a service.
- **Never `make down` or restart the stack; ports 3000 and 8010 belong to someone else's server:** `make e2e` picks its own, and for looking start the API and web by hand on other ports with `API_BASE_URL` set. No model calls, nothing paid.
- Read: `.claude/rules/{api,web}.md`, `docs/process/gotchas.md`, ADR-019, ADR-022, `docs/design/README.md` with screens `Knowledge`, `Config`, `Publish`, the docstrings of `brain/{models,service}.py` and `snapshots/service.py`, `business/actions.ts`, `create-business-form.tsx`, "The frame of a page" in `apps/web/README.md`. All new Hebrew is a draft, listed for the owner.

### Questions for the owner
1. The name, category and time zone of the business cannot be changed on these screens (it needs a database permission, and T105 holds the migration slot). Recommended: leave it for later (proposed line below). Work goes on either way.

### Owner approval
Needed: yes (`security`): who may edit and publish is ADR-022's, already approved; new are the caps and delete for good (the audit keeps that it happened, not the text) · Given on: 2026-12-03, by the orchestrator session, under the owner's "run independently, ask me only if it's really needed" of that day; the owner did not type a yes on this brief

---

## Build log — written by `builder`

### Step 1: API
**Built.** The routes of the brief's table, the three new codes, `brain_entry.deleted`, the caps, the widened walk, contracts.
**Decisions.** Every write takes the business's lock, `PUT` and `DELETE` too (the brief: saves that may insert): a `PUT /hours/{id}` can take a weekday that a week save is about to insert. The role is checked before the lock, so a stranger cannot hold it. A duplicate inside a set names the item (`["body", "days", 3, "weekday"]`). `GET /snapshots/live` does not read the document.
**Deviations.** `core/openapi.py` (not in the list) got two additive constants for the 403, 404 and 422 both routers declare; `apps/api/README.md` got the codes and routes. The hours cap counts weekly and dated rows together, so a salon with 100 dated days gets `entry_limit_reached` from `PUT /brain/weekly-hours` too. `languages` is a third cross-field rule with `loc` `["body"]`; the form cannot trigger it.
**Tests shown to fail:** without the lock, 4 of 4 races; without the set's savepoint, the audit case; without `business_id` in the delete, the two-businesses case.
**Results** (`make verify`, 2026-12-03, `RESULT: pass`): test 1247 passed, 1 skipped (the opt-in real-model recording), web 2002 passed; integration 838 passed, 1 skipped; tenant-isolation 605 passed; contract-check in sync; build done.
**Not done:** steps 2 to 4. The walk cannot see a handler that reads `Request` itself.

### Step 2: web frame
**Built.** T093's checks (`statuses.spec.ts`), the request helper and Brain client, the sidebar list with the city and the phone menu, the landing page with publish; `apps/web/README.md`, "Business details and publishing", is what step 3 builds on.
**Deviations.** Copy: `messages.test.ts` no longer says `Sidebar.*` has only T073's keys (its four stay pinned). `Select` and `Textarea` are in `packages/ui`; the create form now uses `Select`. The e2e fills the Brain through the API with the browser's token until step 3 has forms.
**Results** (2026-12-03): lint and typecheck pass; web 2103 and ui 112 unit tests pass; `make e2e` (builds the web app) 31 passed. `make verify` was not run (step 4).
**Not done:** steps 3 and 4; section links are a 404 until step 3. No e2e of the API-down pages (unit, and looked at once).

### Step 3: sections, with step 4's e2e
**Built.** The seven sections on one table of forms; the owner journey and the week through the real forms; the refusals, repeats, deletes and 404s of the brief.
**Decisions.** No `maxLength` and no number inputs (the browser cuts or drops text unseen); languages are a choice of two, so a stored third language is lost on save. A stale `PUT` (404) keeps the text and says it was deleted. "New" for a read-only role is the read-only line and no form.
**Deviations.** Sign-in after an ended session returns to the section, not to the entry.
**Results** (2026-12-03): lint and typecheck pass; web 2222 and ui 112 unit tests pass; build done; `make e2e` 32 passed; `make verify` `RESULT: pass` (a289e86 plus docs; integration 838 passed, 1 skipped; tenant-isolation 605 passed).
**Not done:** screenshots as evidence; no e2e of a role change (unit, and the viewer looked at once).

### Fix pass after the review
**Fixed:** R1, R2, Q8 `11e13dc`; U1, U2, U6 `da3a60f`; R3, U4 `25ce461`; R5, R6, Q6, Q7 `0e014df`; W1 `b7c46c0`. Two were partly there: the tap area of the back link was already 45 px (an invisible `::after`; now the box is 44 px), and email and website already had `inputMode` (now pinned by a test, with no automatic capital).
**Checked by hand, not kept as tests:** a choice made while every script was held back (hours and price), and delete and publish with no network.
**Results** (2026-12-03, `b7c46c0`): lint and typecheck pass; web 2235 and ui 112 unit tests pass; `make e2e` 32 passed. `make verify` ran on the commit of this log, `66c20e2` (copied from the builder's report by the orchestrator):
- First run `RESULT: fail at integration`: 606 passed, 238 errors, all the same "clock skew: the token was issued -953 s". The Mac had slept and the Docker clock was behind; nothing was restarted.
- Second run, Mac kept awake: `RESULT: pass`. pytest 1249 passed, 1 skipped; integration 844 passed, 1 skipped; tenant-isolation 608 passed; llm-replay 34 passed, 1 skipped; contract-check and build passed.

---

## Review — one round

One heading per reviewer. The orchestrator fills Status after the fix pass (`fixed in <commit>`, `not
fixed`, `before pilot` or `dropped`).

### QA, step 1 (API) at `01ecd14` — `qa-reviewer` (written down by the task's orchestrator from the report)

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| Q1 | minor | `brain/service.py` `update_entry`, `delete_entry` | That PUT and DELETE of one entry take the write lock is not tested | Replace `_begin_write` with `require_role` there: all green | fixed in `b3f43e6` |
| Q2 | minor | `_begin_write` | "The role before the lock" is not tested | Swap the two lines: all green | fixed in `b3f43e6` |
| Q3 | minor | `service.py` docstring | "A wait over the timeout is a 503" is not tested for this lock | Hold the lock, POST an employee | fixed in `b3f43e6` |
| Q4 | minor | `_insert`, `_save_set`, hours cap | Weekly and dated rows counting together, and changing a day of a full list, are not tested | Count only dated rows: all green | fixed in `b3f43e6` |
| Q5 | minor | `test_brain_routes.py` | `languages` is never sent over HTTP | Drop it from the update: all green | fixed in `b3f43e6` |

Verdict: ready, no blocker or major.

### Security, step 1 (API) at `01ecd14` — `security-reviewer` (written down by the task's orchestrator from the report)

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| S1 | minor | `test_isolation_matrix.py` `NAMED_ID`, `id_fields` | The walk misses a bare `id`, camelCase, aliases, and bodies it cannot open (dataclass, `TypedDict`, `dict`) | Plant one of each: no finding | fixed in `fb4533c` |
| S2 | minor | `test_brain_routes.py`, two-business case | The `business_id` filter of the set's first select has no test (the code is right; writes have their own filter) | Remove the filter: all green | fixed in `b3f43e6` |
| S3 | minor | `brain/models.py` `_CLOCK`, `price_amount` | Two inputs pass the model and are a 500: non-ASCII digits in a time, `0e-999999999` as a price | POST them | fixed in `92de895` |
| S4 | minor | `Text.clean`, no body cap in `app.py` | One huge request stalls the process for everyone (30 MB: 7 s) | POST a 20 MB FAQ answer | fixed in `92de895`; the request-body cap: before pilot |

Verdict: ready, no blocker or major. No hole between businesses, no data loss, no access without signing in.

### Code, whole diff at `eb257ec` — `reviewer` (written down by the task's orchestrator from the report)

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| R1 | **major** | `day-fields.tsx`, `details-fields.tsx` (price) | The hours or amount fields follow React state, not the select. After Back, or a choice made before the JavaScript loads, the select says "פתוח" and the hours stay hidden; saving is refused with nothing visible | `/details/hours`: set Sunday open, leave, press Back | fixed in `11e13dc` |
| R2 | minor | `details-form.tsx`, `publish-form.tsx` | With the phone offline, Save replaces the page with the error page and loses what was typed | Fill in Sunday, go offline, save | fixed in `11e13dc` |
| R3 | minor | `details-forms.ts`, `DetailsForm.problems` | Amount, minutes and date messages speak only of the format, also for a value out of range | Amount 150000 | fixed in `25ce461` |
| R4 | minor | this file, Outcome | No `BEFORE_PILOT` line for the body cap; no list of the draft Hebrew | Search the Outcome | fixed in the Outcome |
| R5 | minor | `app-sidebar.test.tsx` | A comment names the wrong e2e file | Read it | fixed in `0e014df` |
| R6 | minor | `sections.ts` `filledIn` | Preferences with every field empty count as "מולא" | Save an empty preferences form | fixed in `0e014df` |

Verdict: changes needed (R1). No invariant broken; criteria 1 to 9 covered.

### Security, web at `eb257ec` — `security-reviewer` (written down by the task's orchestrator from the report)

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| W1 | note | `next.config.ts` | `next dev` logs server action arguments; one key fewer in the form state and Brain text would be printed | Save a refused form twice under `next dev` | fixed in `b7c46c0` |
| W2 | note | contact, `website` | `javascript:` is stored. Nothing renders it as a link today; whoever does first allows only `http` and `https` | PUT it | before pilot |

Verdict: ready. Attacked with real forms and forged fields, ids, locales, origins and roles: nothing read or written across businesses.

### QA, web at `eb257ec` — `qa-reviewer` (written down by the task's orchestrator from the report)

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| Q6 | minor | `details/page.test.tsx` | The test of "in the business's time zone" cannot fail: business and provider use the same zone | Delete `timeZone:` in `details-overview.tsx`: all green | fixed in `0e014df` |
| Q7 | minor | `details-forms.ts` `storedValues` | "A new date starts as closed" has no test | Change the state: all green | fixed in `0e014df` |
| Q8 | minor | `tests/e2e` | The week's error mapping and dated days are not exercised against the real API | — | fixed in `11e13dc` |
| Q9 | minor | `messages.test.ts` | The three new `Sidebar` labels have no pin | Rename one in both catalogues | dropped: the Hebrew is a draft until the owner reads it |

Verdict: ready. 29 mutations tried.

### UX, all new screens at `eb257ec` — `ux-reviewer` (written down by the task's orchestrator from the report)

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| U1 | **major** | Section and entry pages at 375 px | The link back to the parent is 17 px tall; it is the main way out of a form | Measure the link above the title | fixed in `da3a60f` |
| U2 | minor | Contact | Email and website accept anything, and have no email or URL keyboard | Save "not-an-email" | keyboard fixed in `da3a60f`; format check: before pilot |
| U3 | minor | Lists | 25 services are 25 round trips: no "save and add another" | Add four services | before pilot |
| U4 | minor | Draft banner | Right after a publish it still reads as if there were unpublished changes | Publish, open a section | fixed in `25ce461` |
| U5 | minor | Section pages at 375 px | The banner takes 2 to 3 lines above every form | `/services/new` | dropped: the design has it on every configuration screen |
| U6 | minor | Forms at 1280 px | Fields stretch to about 940 px | `/details/contact` | fixed in `da3a60f` |

Verdict: changes needed (U1).

---

## Verification — written by `verifier` (full track only)

On 2026-12-03 at `2fb316e`, by `verifier`. **19 of 19 pass**, none failed, none unverified. I read each test named here
against its criterion. `pytest` is run as `uv run --locked --all-packages pytest`; the whole integration file is
`32 passed in 23.07s`, the isolation selection `54 passed, 242 deselected in 22.95s`, the e2e selection
`9 passed (15.9s)`.

`node sN.mjs` is my own throwaway Playwright script (not committed): real Chromium, Hebrew, the production build on port
3431 and the real API on 8431, with two small proxies between them and the API and Auth that I could stop. An `ok` line
is a comparison that held, with the value seen. Each command ran once with its output saved to a file; the `grep` shown ran on that file.
Four checks of mine failed, none of them the app's fault: a tab count compared with `true` (AC18: the menu button is the first Tab
stop), a wrong column and a wrong table name in two of my own queries (both asked again), and the first "Auth down" try (AC12).
The first special date was made through the API, because my script did not open the note; the second went through the form.

**AC1 pass.** Create, read, replace, delete; one audit event per change, with no text; an old row still reads.
The last two commands are over HTTP on my own salon, and its audit table.

```
$ pytest tests/integration/test_brain_routes.py -v | grep -E 'test_a_list_entry_is|location_and_the_pref|stored_before'
tests/integration/test_brain_routes.py::test_a_list_entry_is_created_replaced_and_deleted_with_one_event_each[services] PASSED [  3%]
tests/integration/test_brain_routes.py::test_a_list_entry_is_created_replaced_and_deleted_with_one_event_each[employees] PASSED [  6%]
tests/integration/test_brain_routes.py::test_a_list_entry_is_created_replaced_and_deleted_with_one_event_each[faqs] PASSED [  9%]
tests/integration/test_brain_routes.py::test_a_list_entry_is_created_replaced_and_deleted_with_one_event_each[hours] PASSED [ 12%]
tests/integration/test_brain_routes.py::test_the_location_and_the_preferences_are_created_then_replaced PASSED [ 15%]
tests/integration/test_brain_routes.py::test_a_row_that_was_stored_before_the_text_rules_still_reads PASSED [ 18%]
$ node s1.mjs | grep -E 'services (->|\{)|brain/services|DELETE'
POST /brain/services -> 201 ["תספורת אישה","180.00",45]
POST /brain/services -> 409 ["duplicate_entry",[["body","name"]]]
POST /brain/services -> 422 ["validation_error",[["body","business_id"]]]
PUT /brain/services/{id} -> 200 "190.00"
DELETE /brain/faqs/{id} -> 204
DELETE /brain/faqs/{id} -> 404
$ node s2.mjs | grep -E '^(brain_entry|snapshot)'
brain_entry.created {"kind": "service"}
brain_entry.created {"kind": "hours"}
brain_entry.created {"kind": "hours"}
snapshot.published {"version": 1, "size_chars": 802, "schema_version": 1, "previous_version": null}
brain_entry.updated {"kind": "service", "fields": "price_amount", "changed": 1}
snapshot.published {"version": 2, "size_chars": 802, "schema_version": 1, "previous_version": 1}
brain_entry.created {"kind": "faq"}
brain_entry.deleted {"kind": "faq"}
```

**AC2 pass. Whole sets**

```
$ pytest tests/integration/test_brain_routes.py -v | grep -E 'whole_set_is|bad_set|audit_write|two_sets'
tests/integration/test_brain_routes.py::test_a_whole_set_is_saved_by_comparing_and_touches_only_what_changed[week] PASSED [ 21%]
tests/integration/test_brain_routes.py::test_a_whole_set_is_saved_by_comparing_and_touches_only_what_changed[policies] PASSED [ 25%]
tests/integration/test_brain_routes.py::test_a_bad_set_names_the_place_and_changes_nothing[week] PASSED [ 28%]
tests/integration/test_brain_routes.py::test_a_bad_set_names_the_place_and_changes_nothing[policies] PASSED [ 31%]
tests/integration/test_brain_routes.py::test_an_audit_write_that_fails_keeps_nothing_of_the_set PASSED [ 34%]
tests/integration/test_brain_routes.py::test_two_sets_saved_at_once_both_work_and_one_whole_set_wins[week] PASSED [ 37%]
tests/integration/test_brain_routes.py::test_two_sets_saved_at_once_both_work_and_one_whole_set_wins[policies] PASSED [ 40%]
$ node s1.mjs | grep -E 'weekly-hours'
PUT /brain/weekly-hours -> 200 [[0,"09:00",false],[6,null,true]]
PUT /brain/weekly-hours -> 422 ["validation_error",[["body","days",0]]]
```

**AC3 pass. Two first saves of the location**

```
$ pytest tests/integration/test_brain_routes.py -v | grep -E 'two_first_saves'
tests/integration/test_brain_routes.py::test_two_first_saves_of_the_location_at_once_make_one_row PASSED [ 43%]
```

**AC4 pass. Taken, full, forbidden field, second delete (the second delete is in AC1's list test)**

```
$ pytest tests/integration/test_brain_routes.py -v | grep -E 'taken_key|full_list|one_place_left|may_not_name|fill_one_list'
tests/integration/test_brain_routes.py::test_two_creates_at_once_with_one_place_left_make_one_entry PASSED [ 46%]
tests/integration/test_brain_routes.py::test_a_taken_key_is_a_409_that_names_the_field PASSED [ 59%]
tests/integration/test_brain_routes.py::test_a_full_list_refuses_one_more_and_still_allows_an_edit PASSED [ 62%]
tests/integration/test_brain_routes.py::test_weekly_and_dated_days_fill_one_list_and_a_full_one_can_change_a_day PASSED [ 65%]
tests/integration/test_brain_routes.py::test_a_body_may_not_name_what_the_server_makes PASSED [ 68%]
```

**AC5 pass. Roles and signed out**

```
$ pytest tests/integration/test_brain_routes.py -v | grep -E 'administrator_edits|signed_out'
tests/integration/test_brain_routes.py::test_an_administrator_edits_the_others_only_read_and_only_the_owner_publishes[administrator] PASSED [ 75%]
tests/integration/test_brain_routes.py::test_an_administrator_edits_the_others_only_read_and_only_the_owner_publishes[operator] PASSED [ 78%]
tests/integration/test_brain_routes.py::test_an_administrator_edits_the_others_only_read_and_only_the_owner_publishes[viewer] PASSED [ 81%]
tests/integration/test_brain_routes.py::test_signed_out_is_401_everywhere PASSED [ 84%]
```

**AC6 pass. Publish**

```
$ pytest tests/integration/test_brain_routes.py -v | grep -E 'test_publish_makes|refused_publish'
tests/integration/test_brain_routes.py::test_publish_makes_a_version_only_when_something_changed PASSED [ 87%]
tests/integration/test_brain_routes.py::test_a_refused_publish_gives_every_reason_and_writes_nothing PASSED [ 90%]
$ node s1.mjs | grep -E 'snapshots'
GET /snapshots/live -> 200 {"live":null}
POST /snapshots -> 409 ["publish_refused",["no_services","no_weekly_hours"]]
POST /snapshots -> 200 [true,1]
POST /snapshots -> 200 [false,1]
POST /snapshots -> 200 [true,2]
GET /snapshots/live -> 200 [2,true]
```

**AC7 pass. Every route with a path parameter is attacked** (20 routes, each on the two targets of the suite)

```
$ pytest tests/tenant-isolation/test_isolation_matrix.py -v -k "walk or every_place or b_gets_the_same_404" > iso.txt; grep -c 'b_gets_the_same_404.*PASSED' iso.txt; grep -c FAILED iso.txt
40
0
```

**AC8 pass. The walk, and 13 plants with exactly one finding each**

```
$ grep -c 'walk_gives.*PASSED' iso.txt; grep 'every_place' iso.txt
13
tests/tenant-isolation/test_isolation_matrix.py::test_every_place_an_id_can_come_in_has_a_case PASSED [  1%]
```

**AC9 pass.** `test_openapi.py` fails on a duplicate operation ID and on an error body that is not the envelope

```
$ pytest apps/api/tests/test_openapi.py apps/api/tests/test_audit.py -v | tail -1
============================== 64 passed in 1.03s ==============================
$ make contract-check | tail -1
contract-check: in sync (openapi.json, src/schema.ts)
```

**AC10 pass. The owner's journey**

```
$ make e2e E2E_ARGS="details statuses" | grep -E 'owner fills in'
  ✓  2 [chromium] › tests/e2e/details.spec.ts:8:1 › details: the owner fills in the salon, publishes version 1, raises a price and publishes version 2 (4.6s)
$ node s5.mjs | grep -E 'live version after'
ok   10 live version after a reload: true
```

**AC11 pass. The week at 375 px, and no sideways scroll on any of 16 pages**

```
$ node s2.mjs | grep -E ' 11 |^11 '
ok   11 stored week reads back: ["open","","","","","","closed"]
ok   11 times hidden for a closed day: false
ok   11 times hidden for a day not known: false
ok   11 posts for the whole week: 1
ok   11 read back after a reload: ["open","closed","","open","open","open","closed"]
ok   11 Friday, the break and the note: ["08:30","14:00","תספורות ילדים עד 16:00"]
11 in the API: [[0,"09:00-19:00",null,null],[1,"closed",null,null],[3,"09:00-19:00","13:00","תספורות ילדים עד 16:00"],[4,"09:00-19:00",null,null],[5,"08:30-14:00",null,null],[6,"closed",null,null]]
$ node s3.mjs | grep -E ' 11 '
ok   11 landing 200 scrollWidth/clientWidth: [375,375]
ok   11 /contact 200 scrollWidth/clientWidth: [375,375]
ok   11 /hours 200 scrollWidth/clientWidth: [375,375]
ok   11 /services 200 scrollWidth/clientWidth: [375,375]
ok   11 /staff 200 scrollWidth/clientWidth: [375,375]
ok   11 /policies 200 scrollWidth/clientWidth: [375,375]
ok   11 /faqs 200 scrollWidth/clientWidth: [375,375]
ok   11 /preferences 200 scrollWidth/clientWidth: [375,375]
ok   11 /hours/new 200 scrollWidth/clientWidth: [375,375]
ok   11 /services/new 200 scrollWidth/clientWidth: [375,375]
ok   11 /staff/new 200 scrollWidth/clientWidth: [375,375]
ok   11 /faqs/new 200 scrollWidth/clientWidth: [375,375]
ok   11 /services/<id> 200 scrollWidth/clientWidth: [375,375]
ok   11 /staff/<id> 200 scrollWidth/clientWidth: [375,375]
ok   11 /faqs/<id> 200 scrollWidth/clientWidth: [375,375]
ok   11 /hours/<id> 200 scrollWidth/clientWidth: [375,375]
$ node s6.mjs | grep -E 'special date'
11 special date: ["יום רביעי, 21 באפריל 2027\nסגור · ערב חג","יום רביעי, 12 במאי 2027\n09:00–13:00 · יום קצר"]
```

**AC12 pass. A refused save keeps everything and moves the focus.** A first try with Auth stopped and a session still valid was
*saved*, not refused: it was stored, so the web app did not need Auth for it. With a session that has to be renewed it is
refused, as below. The 403 is in AC19.

```
$ make e2e E2E_ARGS="details statuses" | grep -E 'refused saves'
  ✓  1 [chromium] › tests/e2e/details-refusals.spec.ts:19:1 › details: refused saves keep what was typed, a repeated one counts once, and delete asks first (4.8s)
$ node s3.mjs | grep -E '^(ok  |) ?12 '
12 messages: ["צריך סכום במספרים, עד 100,000 שקלים. למשל 180 או 180.50.","צריך מספר שלם של דקות, מ־1 עד 1,440. למשל 45."]
ok   12 bad amount and minutes: focus: "input[price_amount]"
ok   12 everything typed is kept: ["גוונים","כולל טונר","from","150000","שעתיים"]
12 filled the staff list to 50
ok   12 cap: kept, focus: ["שירה","חדשה","button שמירהשומרים…"]
ok   12 API not listening: day states and times kept: ["open","10:00","16:00","closed",""]
ok   12 API not listening: focus: "button שמירהשומרים…"
ok   12 API not listening: nothing written: true
ok   12 ended session: "/sign-in?next=/businesses/a51fb1b5-ced3-4a1f-b445-3c17d47cd165/details/contact"
ok   12 after sign-in, back at the section: true
$ node s4.mjs | grep -E '^ok   12'
ok   12 Auth not listening, session to be renewed: kept: ["open","09:00","closed"]
ok   12 focus: "button שמירהשומרים…"
ok   12 nothing written: true
ok   12 the same form saves once Auth is back: "09:00"
$ node s5.mjs | grep -E '12 taken'
ok   12 taken name: focus and choices: ["input[name]","fixed","300"]
```

**AC13 pass. Cleared is "not known", and the four kinds of price**

```
$ node s2.mjs | grep -E '^13 '
13 services in the API: [["החלקה","on_consultation",null,180],["צבע שורשים","from","260.00",90],["תספורת אישה","fixed","190.00",45],["תספורת ילדים עד גיל 12",null,null,null]]
13 services in the list: ["החלקה\nאחרי ייעוץ · 180 דקות","צבע שורשים\nהחל מ־‏260 ‏₪ · 90 דקות","תספורת אישה\n‏190 ‏₪ · 45 דקות","תספורת ילדים עד גיל 12\nהמחיר לא מולא"]
13 preferences: [["he","en"],"short",null]
$ node s6.mjs | grep -E ' 13 '
ok   13 cleared phone: [API, field, placeholder]: [null,"","לא מולא"]
$ make e2e E2E_ARGS="details statuses" | grep -E 'refused saves'
  ✓  1 [chromium] › tests/e2e/details-refusals.spec.ts:19:1 › details: refused saves keep what was typed, a repeated one counts once, and delete asks first (4.8s)
```

**AC14 pass. Delete by touch (touch emulation) and by keyboard, in all four lists; gone already is in the e2e**

```
$ node s3.mjs | grep -E ' 14 '
ok   14 touch services: [in the list, confirm visible before asking, still there after asking, link after delete]: [1,false,true,0]
ok   14 touch staff: [in the list, confirm visible before asking, still there after asking, link after delete]: [1,false,true,0]
ok   14 touch faqs: [in the list, confirm visible before asking, still there after asking, link after delete]: [1,false,true,0]
ok   14 touch hours: [in the list, confirm visible before asking, still there after asking, link after delete]: [1,false,true,0]
ok   14 keyboard services: [in the list, confirm visible before asking, still there after asking, link after delete]: [1,false,true,0]
ok   14 keyboard staff: [in the list, confirm visible before asking, still there after asking, link after delete]: [1,false,true,0]
ok   14 keyboard faqs: [in the list, confirm visible before asking, still there after asking, link after delete]: [1,false,true,0]
ok   14 keyboard hours: [in the list, confirm visible before asking, still there after asking, link after delete]: [1,false,true,0]
$ make e2e E2E_ARGS="details statuses" | grep -E 'refused saves'
  ✓  1 [chromium] › tests/e2e/details-refusals.spec.ts:19:1 › details: refused saves keep what was typed, a repeated one counts once, and delete asks first (4.8s)
```

**AC15 pass. The e2e counts one person after a double click and refuses a foreign `Origin`; on publish:**

```
$ node s5.mjs | grep -E 'versions'
versions before: 1,2,3
10/15 after a double click on publish: ["גרסה 4 פורסמה. מעכשיו המזכירה עונה לפיה."] versions: 1,2,3,4
$ make e2e E2E_ARGS="details statuses" | grep -E 'refused saves'
  ✓  1 [chromium] › tests/e2e/details-refusals.spec.ts:19:1 › details: refused saves keep what was typed, a repeated one counts once, and delete asks first (4.8s)
```

**AC16 pass. T093's statuses**

```
$ make e2e E2E_ARGS="details statuses" | grep -E 'statuses:'
  ✓  3 [chromium] › tests/e2e/statuses.spec.ts:23:3 › statuses: /businesses signed out is a real 307 to /sign-in?next=%2Fbusinesses (36ms)
  ✓  4 [chromium] › tests/e2e/statuses.spec.ts:23:3 › statuses: /businesses/new signed out is a real 307 to /sign-in?next=%2Fbusinesses%2Fnew (13ms)
  ✓  5 [chromium] › tests/e2e/statuses.spec.ts:23:3 › statuses: /account signed out is a real 307 to /sign-in?next=%2Faccount (9ms)
  ✓  6 [chromium] › tests/e2e/statuses.spec.ts:23:3 › statuses: /en/account signed out is a real 307 to /en/sign-in?next=%2Faccount (11ms)
  ✓  7 [chromium] › tests/e2e/statuses.spec.ts:23:3 › statuses: /reset-password signed out is a real 307 to /forgot-password?error=link (15ms)
  ✓  8 [chromium] › tests/e2e/statuses.spec.ts:30:1 › statuses: a business page signed out is a 307 to sign-in, and a malformed id a 404 (40ms)
  ✓  9 [chromium] › tests/e2e/statuses.spec.ts:59:1 › statuses: create refuses a foreign Origin, a double click makes one business, and nobody else finds it (3.2s)
```

**AC17 pass. Refusals and API down on load (the two links are in the e2e of AC10)**

```
$ node s4.mjs | grep -E '17 too'
17 too large: ["אי אפשר לפרסם עדיין:יש יותר מדי טקסט לגרסה אחת. קצרו את התיאורים של השירותים, את התשובות לשאלות הנפוצות או את המדיניות."]
$ node s3.mjs | grep -E '17 '
17 status 200
ok   17 API down landing: heading: "פרטי העסק"
ok   17 alert: ["לא הצלחנו לטעון את פרטי העסק."]
ok   17 retry address: "/businesses/a51fb1b5-ced3-4a1f-b445-3c17d47cd165/details"
ok   17 retry works once the API is back: true
17 status 200
ok   17 API down /services: heading: "פרטי העסק"
ok   17 alert: ["לא הצלחנו לטעון את פרטי העסק."]
ok   17 retry address: "/businesses/a51fb1b5-ced3-4a1f-b445-3c17d47cd165/details/services"
ok   17 retry works once the API is back: true
ok   17 only the Brain fails: heading: "שירותים ומחירים"
ok   17 retry address: "/businesses/a51fb1b5-ced3-4a1f-b445-3c17d47cd165/details/services"
```

**AC18 pass. Sidebar and phone menu**

```
$ node s2.mjs | grep -E 'ok   18|^18 '
ok   18 category before a city: true
ok   18 closed menu at 375 px is 139 px tall, at most 150: true
ok   18 city in the closed menu right after the save, no reload: true
ok   18 the category is gone: false
ok   18 aria-expanded before: "false"
ok   18 account hidden while closed: false
ok   18 aria-expanded after Enter: "true"
18 Tab order in the open menu: סקירה | פרטי העסק | כל העסקים | החשבון שלי | התנתקותמתנתקים… | English | פרסוםמפרסמים… | כתובת ופרטי קשראיפה העסק נמצא ואיך יוצרים קשרמולא
ok   18 exactly one current: ["פרטי העסק"]
ok   18 Space closes: "false"
$ node s3.mjs | grep -E 'ok   18'
ok   18 the Brain cannot be read: the category shows: true
$ node s5.mjs | grep -E 'ok   18'
ok   18 current items on the overview: ["סקירה"]
ok   18 current items on /details: ["פרטי העסק"]
ok   18 current items on /details/contact: ["פרטי העסק"]
ok   18 current items on /details/hours: ["פרטי העסק"]
ok   18 current items on /details/services: ["פרטי העסק"]
ok   18 current items on /details/staff: ["פרטי העסק"]
ok   18 current items on /details/policies: ["פרטי העסק"]
ok   18 current items on /details/faqs: ["פרטי העסק"]
ok   18 current items on /details/preferences: ["פרטי העסק"]
ok   18 current items on /details/services/new: ["פרטי העסק"]
ok   18 current items on /details/services/<id>: ["פרטי העסק"]
```

**AC19 pass. Roles set by SQL on my test user.** `inputs` counts what can be typed in or chosen.

```
$ node s4.mjs | grep -E '19 (role|403|noth|publish|delete|admin.*(landing|contact|saves|<id>)|operator|viewer (landing|hours|services))'
19 role changed behind an open form: viewer
ok   19 403 message, choice kept, focus: [["אין לכם הרשאה לערוך. רק בעלים ומנהלים יכולים לערוך את הפרטים."],"closed","button שמירהשומרים…"]
ok   19 nothing written: true
19 publish after the role changed: ["רק הבעלים של העסק יכולים לפרסם."]
ok   19 delete after the role changed: refused, still there: [["אין לכם הרשאה לערוך. רק בעלים ומנהלים יכולים לערוך את הפרטים."],true]
19 administrator landing: publish button 0, "רק הבעלים של העסק יכולים לפרסם." 1, read-only line 0
19 administrator contact: save 1, inputs 6, delete 0, add links 0, filled text true
19 administrator services/<id>: save 1, inputs 5, delete 1, add links 0, filled text true
ok   19 administrator saves: "03-5550143"
19 operator landing: publish button 0, "רק הבעלים של העסק יכולים לפרסם." 1, read-only line 1
19 operator contact: save 0, inputs 0, delete 0, add links 0, filled text true
19 operator hours: save 0, inputs 0, delete 0, add links 0, filled text true
19 operator services: save 0, inputs 0, delete 0, add links 0, filled text true
19 operator staff: save 0, inputs 0, delete 0, add links 0, filled text true
19 operator policies: save 0, inputs 0, delete 0, add links 0, filled text true
19 operator faqs: save 0, inputs 0, delete 0, add links 0, filled text true
19 operator preferences: save 0, inputs 0, delete 0, add links 0, filled text true
19 operator services/<id>: save 0, inputs 0, delete 0, add links 0, filled text true
19 operator services/new: save 0, inputs 0, delete 0, add links 0, filled text true
19 viewer landing: publish button 0, "רק הבעלים של העסק יכולים לפרסם." 1, read-only line 1
19 viewer hours: save 0, inputs 0, delete 0, add links 0, filled text true
19 viewer services: save 0, inputs 0, delete 0, add links 0, filled text true
19 viewer services/<id>: save 0, inputs 0, delete 0, add links 0, filled text true
19 viewer services/new: save 0, inputs 0, delete 0, add links 0, filled text true
```

**Not in the brief, tried as a user would**

```
$ node s4.mjs | grep -E 'extra|English'
ok   extra: Enter in a field saves; a long link does not widen the list: 375
ok   extra: saving what another tab deleted keeps the text: "30"
ok   English 375 landing [lang, dir, overflow, Hebrew in labels]: ["en","ltr",0,false]
ok   English 375 /hours [lang, dir, overflow, Hebrew in labels]: ["en","ltr",0,false]
ok   English 1280 landing [lang, dir, overflow, Hebrew in labels]: ["en","ltr",0,false]
ok   English 1280 /hours [lang, dir, overflow, Hebrew in labels]: ["en","ltr",0,false]
ok   English 1280 /services [lang, dir, overflow, Hebrew in labels]: ["en","ltr",0,false]
```

Seen on the way, none a failure: when the API is down the page answers status 200 with the error state, and for a
section its heading is "פרטי העסק", not the section's name (by design: the business itself could not be read). No Brain
text in the logs: `grep -cE "סטודיו|צבע|תספורת|5550142"` gives 0 in my API log and in my web log.

**Screenshots** (`tasks/evidence/T102/`, all opened and looked at; an invented salon): `01` landing with the live version, `02` contact,
`03` the week on a phone, `04` a service with two errors, `05` services, `06` policies, `07` phone menu open,
`08` a taken name, `09` a role changed behind an open form, `10` API down, `11` the week as a viewer sees it.

**Definition of done.** Met: criteria, tests for new behaviour, one review round with no open blocker or major, docs in
the branch, no secrets, `security` (reviewed, wrong user and wrong business tested), `ui` (Hebrew and English, 375 and 1280,
empty and error states, labels, keyboard; the "שומרים…" state of the button I did not capture on screen; `make e2e` in full is the builder's run, 32 passed). Not yet, they come with the pull
request: green CI on the latest push, the board's Done row, the Outcome section, `HANDOFF.md`.

**Left behind:** nothing. My user and salon are deleted, and my two servers are stopped.

---

## Outcome — written by the orchestrator

- Pull request: #89.
- **Works now:** the owner or an administrator fills in contact, hours, services, staff, policies, FAQs and style under "פרטי העסק"; the owner publishes and sees the live version number. Try it: `make up`, `make start`, sign in, open a business.
- **Evidence:** 19 of 19 criteria verified; the review panel's 2 majors (R1, U1) and the minors are fixed, except those below and the two dropped (Q9, U5).
- **Not checked:** a real phone, Safari or Firefox. Only Chromium ran.
- **Owner approval:** the orchestrator session approved the brief; the owner did not type a yes on it.
- **For T105:** one entry in `components/sidebar-items.tsx` and a `Sidebar.*` label add the playground to the menu.
- Docs changed: `apps/web/README.md`, `apps/api/README.md`, `docs/design/README.md`, `docs/process/testing.md`.

### Proposed lines for the orchestrator (all applied in the last commit, shortened)

**`tasks/BOARD.md`:** move T102 to Done: "T102 | Fill in the salon's details and publish them: Brain API, edit screens, publish button with the live version | <merge date>, pull request #<N>". Take T102's notes out; T105's playground page is no longer waiting.

**`HANDOFF.md`:** "T102 is merged: the salon's details are edited on Hebrew screens under `/businesses/<id>/details` and published by the owner. The receptionist does not exist yet (T105)." Replace "There is no screen or route for any of it yet (T102)". New under "Waiting on the owner": the draft Hebrew of these screens (below).

**`tasks/BEFORE_PILOT.md`, take out:** T093 and T074 (both done here).

**`tasks/BEFORE_PILOT.md`, add:**
- *Before a second person can edit a business (WS-6):* saves of the Brain are last write wins; a stale week or policies page also undoes changes to the other days or topics. Send back the `updated_at` (or a hash of the set) that was read and answer 409.
- *Before anything renders `website` as a link:* allow only `http` and `https`; `javascript:` can be stored today (W2).
- *Before the pilot*, `schema`: the owner can change the business's name, category and time zone (WS-4); needs an UPDATE grant and policy on `businesses`, an audit action and a form.
- *Before the pilot*, `security`: a request-body cap before JSON parsing (for example 256 KB), a cap on the error `details`, and rate limits on Brain writes and publish (S4).
- *Before the pilot*, add to T069: staff and FAQs have no unique key, so a retry after an ambiguous 503 can add one twice.
- *Polish*, `ui`: email and website are checked for format (U2); "save and add another" in the lists (U3); text typed in a details form is lost on the language switch, on leaving the page and when the session has ended.

### Draft Hebrew for the owner to judge

All of it is in `apps/web/messages/he.json`: `Details`, `DetailsForm`, `Publish`, and `Sidebar.menu`, `.groupSetup`, `.details`. Screenshots: `tasks/evidence/T102/`. Worth a decision:
1. These screens say "המזכירה"; the home page says "פקידת הקבלה הדיגיטלית". One name for both?
2. "לא מולא" for everything not filled in, also as the grey text inside an empty field.
3. The names of the eight policy topics, and the hint that customers may hear the notes on a staff member.
4. The banner on every section: "המזכירה עונה לפי גרסה {version}. מה שמשנים כאן יגיע אליה רק אחרי פרסום."
5. The messages for a price, a duration or a date that is out of range.
