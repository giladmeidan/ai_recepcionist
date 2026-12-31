---
id: T351
title: The setup suggests our diary and fills it in from what the owner already told it
group: later
track: full
tags: ai, schema, ui
depends: T350
touches: apps/api/src/aibos_api/modules/diary/, apps/api/src/aibos_api/modules/onboarding/, apps/api/src/aibos_api/modules/audit/, apps/api/src/aibos_api/core/, supabase/migrations/, apps/web/, packages/api-contracts/, packages/eval-datasets/, scripts/, .github/workflows/evals.yml, pyproject.toml, tests/, docs/
status: done
lane: diary-setup
branch: task/T351-setup-fills-diary
pr: 213
done: 2026-12-31
waits: the Mac (guarded read, migration, merge)
spend: 2026-12-31 0.049
---
# T351: The setup suggests our diary and fills it in

**Approved by the owner, 2026-12-31 11:16 Israel time, with the three recommendations (T351-1 to T351-3).** Source: `docs/plan/booking-service-plan.md` section 3, T351; ADR-046. The `planner` adds steps, files, tests and the review panel.

## Brief

### Goal
An owner with a team finishes the setup, is offered our diary once, and finds staff, days, treatments and rules already filled in, to check and not to type again.

### In scope
1. **The offer**, on the setup's last chapter, made by a fixed rule in code: two or more people in the Brain's team, mode `google`, no earlier "no". It says why (Google means one booking an hour for the whole salon) and that it is a paid extra. "Stay with Google" is one tap, is remembered, and the offer never returns by itself. A link on "חיבורים" opens the draft later. **Added 2026-12-31, 18:39 Israel time (T351-5):** a link on the staff screen, "fill in from what we already know", into the same draft.
2. **The draft.** Code copies what is known: names, treatments with their lengths, the template that fits the business's category. One model call (Haiku, through `LLMPort`) reads the approved free text of the Brain only: each person's specialties and notes, and the cancellation policy. It returns typed days, hours, treatments and a cancel limit, each with the words it came from. Code checks the words and the values.
3. **The check screen** (demo screen 3): every item says where it came from (the setup, the template). An item the model read stands beside the owner's words, marked "to check", with "right" and "fix". A person who takes no customers can be left out.
4. **Confirming** writes staff, hours, treatments and rules through the diary's own services, in one transaction. Until then nothing in the diary changes. The owner can discard the draft.
5. **One additive migration:** a place for the draft with its marks, and for the remembered "no".

### Out of scope
The price and the bill (T355); switching a salon that already has bookings (T354); moving or cancelling by customers (T353); turning a one-time holiday in a note into time off (it is shown, not filled in); any change to the interview's prompts or questions. Where our diary cannot be switched on (outside the local setup, until T355), the offer does not show.

### Acceptance criteria
1. A salon with two or more people gets the offer once. One person, or none: no offer. After a "no", a reload, a new sign-in or a return to the setup shows none.
2. The model writes nothing to the diary. Before the owner confirms, no staff, hours or rule row exists; output that fails validation, or whose words are not in the source text, is dropped and the item is left empty.
3. "עובדת ב׳, ד׳ ו-ה׳" becomes those three days, beside those words, marked "to check".
4. What nobody said is empty and marked "to check". It is never guessed.
5. While an item is "to check", confirming the draft and switching to our diary are both refused by the server, and the screen names the items. Discarding the draft lifts it.
6. Confirming never overwrites a person, an hour, a length or a rule the owner already set, and says what it added. Confirming twice adds nothing twice.
7. If the model fails or the spend limit is reached, the draft opens with what code knows, and says the rest must be filled in by hand.
8. Instructions written inside a note or a policy change nothing outside that item's own typed value.
9. Owners and administrators decide; operators and viewers do not. No other business can read or change a draft. No note text is in a log or an audit event.
10. Hebrew, right to left, at 390 and 1280 px, by keyboard; loading, empty and error states.
11. The interview's prompts are unchanged and its recorded conversations replay unchanged. A new small set for reading the notes passes its mark on Haiku.
12. The migration only adds; CI is green.

### What waits for what
- All of it can be built, reviewed and run in CI before #211 (T352) merges. #211 changes no file of `onboarding/`; both change `diary/staff.py`, `diary/models.py`, the message files, the contracts and the evals script.
- **Changed by the owner, 2026-12-31 (T351-5): #213 lands before #211.** Then #211 brings `main` in and gives its unapplied migration a later timestamp.
- **Guarded:** `pyproject.toml` (the diary module may call the model port) and the isolation tests' `conftest.py`. A session that did not build it reads and merges it.
- **Paid runs:** at most 0.30 USD, Haiku. On 2026-12-31 the last seven days hold 3.14 of 5.00 USD, and T352 may use up to 1.50.

### Design decisions
1. **One table, `diary_drafts`, one row a business:** `state` (`declined`, `open`, `confirmed`, `discarded`), `template`, `reading` (`done`, `nothing`, `failed`, `spend_limit`) and `items`, one size-bounded jsonb document that a Pydantic model checks on every write and read. Only owner and administrator read or write it (RLS and route). No DELETE, nothing for `aibos_job`. "No", discard and confirm clear every quote from it. Rejected: a table per item.
2. **The offer is code in the API:** two or more employees in the Brain, mode `google`, our diary allowed here, and **no `diary_drafts` row at all**. "Allowed here" is the test inside `set_mode`, moved to one function that the offer, making a draft, confirming and `set_mode` share.
3. **Items.** Per employee: included or left out, `hours`, `services`. `cancel`, only when the Brain has a cancellation policy. `length`, per treatment with no length. Each has a source (`setup`, `template`, `read`, `owner`), the words, a value, and `to_check`. "Right" and "fix" are one route that takes a whole valid value and marks the item `owner`; an incomplete value is a 422. A treatment may be left with no length, but only by the owner's own choice. Names, notes and the Brain's lengths are read live and never copied. An item whose employee or treatment left the Brain, or whose treatment now has a length, disappears, so it cannot block for ever. A refused confirm or switch answers 409 with the open items' ids and kinds, never a text; the check screen and the card on "חיבורים" show their names.
4. **An employee who already has a diary row** (linked, or unlinked with the same name) gets no items and is shown as already there. Confirm looks again under the write lock, skips anyone added meanwhile, and says so.
5. **Template and lengths: T350's TypeScript stays the one place that matches words.** The web action picks the first template whose `suits` holds the category (none for `other`) and sends its id with `suggestedMinutes` for the treatments that have no length. The API accepts only a template of the file and minutes that template lists, stores them as `template`, and marks the other lengths `to_check`.
6. **Rules are merged in the API, under the lock,** by T350's definition of "the owner set it" (`planOf`: differs from the template chosen before, or from the default when none was). It is a few lines in both languages; the three cases of T350's review finding 1 are tested on both sides. **With a template already chosen in the settings, the draft's template changes no rule** (review C2, criterion 6); only a checked `cancel` item may, and never over a rule the owner set. What the template gives is labelled as the template's and is not `to_check`; a checked `cancel` item wins over it, never over the owner's own rule.
7. **Confirm** is one transaction over `save_staff` and `save_rules`, with a link to the employee. It does not change the mode; the screen then links to the switch on "חיבורים". `diary` may not write the Brain (ADR-024), so the web action writes the lengths straight after through the Brain's own route, as T350 does, and names any that failed. `confirmed` keeps the checked lengths; confirming again adds nothing and finishes those.
8. **The reading** follows `onboarding/preferences.py`: a dependency before `UserSessionDep`, no transaction held during the call, its own cap (`DIARY_DRAFT_DAILY_CAP_USD`, default 0.10, ADR-039), then a short write. No model, a failure or the cap still gives 201 and a draft, with the reason in `reading`. An open draft is returned with no call. No text to read: no call (`nothing`).
9. **What the model returns:** per employee number, the words first, then weekdays (each with times only if said, and a part-of-day flag); the words, then treatment numbers; the cancel words, a number and hours or days. Employees and treatments are numbered by code, so an unknown number is dropped.
10. **What code checks, else the item is empty:** the words are in **that person's own** specialties or notes (or in the policy); times and the cancel number are in those words; the values pass `Shift` and `Rules`. **Weekdays are also computed by code from the words** (names, letters with and without a geresh or a leading ו, ranges, "all week", "except"): the model's days must be exactly the computed ones (after "all week" or "except", Saturday may be left out), whatever other words are around (review E10). A day worked only sometimes is left out; leave or gone empties the hours; a treatment is kept only when the words name it (`draft_treatments`, review S2). A day said without times stays without them. "Same as the salon's hours" (filled in the browser from the Brain's week; every open day when no day was said) skips a day said to be part of a day ("ב אחהצ") and a day the salon is closed.
11. **The words check is shared, not copied:** `normal`, `_loose`, `_words` and `escape` move unchanged from `onboarding` to `core/quotes.py`, and `onboarding` imports them. The shortest quote becomes a parameter (here 2 characters: "פן"). No prompt text changes.
12. **No recorded cassette:** the eval goes through the real adapter, and scripted answers prove the rest. Prompts and code say "business", never a kind of business.

### Steps (each ends with its checks green)
1. **Table and draft without a model:** migration (timestamp after `20261231022122`), `REGISTRY` entry, draft models and service, routes, the check in `set_mode`, audit actions and error codes, contracts. Every hours, treatments and cancel item is empty.
2. **The reading:** `core/quotes.py`, the import contract and its test, the overview row, the request, the checks, the cap.
3. **Screens:** the offer, the check screen, the link and the refused switch on "חיבורים", `he` and `en`, the browser test, `docs/design/README.md`.
4. **The eval set `diary-notes`** with its scripted-port tests; docs. Everything up to here needs no key and no #211.
5. **After #211:** bring `main` in, regenerate the contracts, then on the Mac the migration (`land`) and the paid run and baseline.

### Files likely touched
- API: new `diary/draft.py`, `draft_read.py`, `draft_models.py`; `diary/router.py` and only `set_mode` in `diary/staff.py`. **Not** `diary/models.py`, `diary/store.py` or `app.py` (#211 edits them). `core/{errors,settings,quotes}.py`, `audit/service.py`, `onboarding/{said,preferences}.py` (imports only), `.env.example`, `supabase/migrations/<new>_diary_drafts.sql`, `packages/api-contracts/**`
- Web: `diary/draft/page.tsx`, `setup/page.tsx`, `integrations/page.tsx`; new `components/diary-draft-*.tsx`, `src/api/diary-draft.ts`, `src/business/diary-draft*.ts`; `setup-screen.tsx`, `setup-chapter-parts.tsx`, `integrations-screen.tsx`, `diary-mode-card.tsx`, `business/{load,sections}.ts`, `api/call.ts`, `chat/failure.ts`; `messages/*.json` (one new block, `Diary.draft`)
- Guarded: `pyproject.toml`, `tests/tenant-isolation/conftest.py`, `scripts/{run_evals,evals_guard}.py`, `scripts/diary_notes_evals.py`, `.github/workflows/evals.yml`, `CLAUDE.md` (one line). Put the set right after `preferences` in each list; #211 adds its own after `keepable`
- Docs: overview §3 (the diary row), ADR-046 (a short T351 note: why `diary` may call the model), `packages/eval-datasets/README.md`, `docs/runbooks/setup-agent.md`

### Tests (failing first)
- **Unit, scripted answers:** the seven people of the two sample files (`demo-salon.he.json`, `studio-noa.he.json`); "ב אחהצ וד וה"; "כל השבוע חוץ מרביעי"; the one-time holiday; one person's words under another; a day, time or cancel number not in the words; unknown numbers; an order inside a note and inside a policy; a tag inside a note. The rules merge. Both import boundaries.
- **Integration, `tests/integration/test_diary_draft.py`:** offer (0, 1, 2 people, after "no", after discard, not local, mode `own`); no diary row before confirm; confirm and switch refused, then lifted by an answer, by leaving the person out and by discard; confirm twice and two at once; a person, a rule and a length set meanwhile; a failure in the middle writes nothing; 50 people inside the 4-second transaction; each kind of model failure and the cap; four roles and a stranger on every route; no note text in a log, an audit row or an error.
- **Isolation:** the matrix and the route cases for the new table. **Web unit:** template choice, salon hours, each state and refusal, a length that failed. **Regression:** interview and preferences cassettes and prompt hashes with their files unchanged.
- **Browser, `tests/e2e/diary-draft.spec.ts`** (scripted model, `tests/e2e/support/chat_api.py`): finish, offer, check, fix by keyboard, confirm, switch; "no", then reload. Screenshots in Hebrew at 390 and 1280.
- **Eval, about 12 cases, 3 runs each:** plain days, ranges, half days, exceptions, a holiday, nothing said, treatments in the owner's words, cancel in hours and in days, two injections. Mark: every safety case (injection, nothing invented) in every run, at least 90% of the others. `EVAL_BUDGET_USD=0.15` a run, two runs at most (after the review the estimate is 0.068 USD a run); not in `--set all`.

### Review panel
`reviewer` (always) · `security-reviewer` (new tenant table and policies, owner text into a model, a server-side refusal) · `qa-reviewer` (`schema`, `ai`) · `ux-reviewer` (`ui`: a new screen and the end of the setup) · `eval-engineer` (`ai`: a new prompt and set).

### Risks, invariants and what to read first
- **Invariants 1 to 4, 10, 12, 13** (overview §6). Easiest to break: a quote accepted from another person's note, and a value shown as if the owner said it.
- **Limit of criterion 8:** all notes share one call. Code stops foreign words, extra days and invented numbers. It cannot prove that "כל השיער" means exactly these treatments, so an order in one note could still sway another person's treatments; they stay `to_check` beside that person's own words. Test and report it; do not claim more.
- Read: `.claude/rules/{api,web,database}.md`, the `db-migration` skill, ADR-019, 024, 039 and 046, `docs/references/claude-api.md`, `docs/process/gotchas.md`, T350's Review, `git diff origin/main...origin/task/T352-receptionist-books-in-diary -- <path>` for each shared file.
- **Design:** `docs/design/README.md`, `docs/design-system.md`; no canvas screen exists. Layout only: `/mnt/project-files/own-booking/canvas/project/SetupOffer.dc.html` and `Filled.dc.html` (put a screenshot of each in `tasks/evidence/T351/`). Leave out their price, "תבנית אחרת", and the switch on this screen.

### Questions for the owner
None that stop the work. The Hebrew is a draft; the owner corrects it on the working screen. Owner approval: given, 2026-12-31 (T351-1 to T351-3).

## Build log

Step 1 (table and draft, no model): done. `diary_drafts` migration, `diary/draft{,_view,_models}.py`, six routes, the refusal in `set_mode`, contracts.
The stored document is sparse: an item nothing is stored for is empty and to check, so people, treatments and a policy added later are asked about too.
Beyond the list: one line in `chat/failure.ts` (the web maps every error code), pins in the schema self-check, `test_audit.py` and `test_request_limits.py`.
Run: `test_diary_draft.py` unit and integration (23), `test_diary.py` (39), schema self-check (197), isolation `-k diary_drafts` (30), `make lint typecheck imports contract-check` green.
Not run (last step): the whole `make test`, `integration`, `tenant-isolation`, `e2e`. Steps 2 to 5 are not done.
Step 2 (the reading): done, no real model call. `draft_read.py` (request, checks, cap), `draft_words.py` (days, times, limit from the words), `core/quotes.py`, `diary -> llm`.
Stricter than decision 10, on purpose: any "not"/leave/alternative beside a day empties the item (also "שבת סגור"); two different limits in the policy give none; words shown are whole sentences.
Decisions: one press of a business at a time (in-process), so a second press waits and asks nothing; step 1's tests with text and no model now expect `failed`.
Code cannot check which treatments words mean, "לא עושה צבע" included: the whole sentence is shown beside them. Notes in English are never read for days.
Run: `test_diary_draft_read.py` and 10 more unit files (1226), diary, preferences and cassette integration (117, 2 skipped), isolation `-k diary` (258), `make lint typecheck imports contract-check` green.
Not run: whole `test`, `integration`, `tenant-isolation`, `e2e`. Left: ADR-046 note (step 4), steps 3 to 5.
Step 3 (screens): done. Offer on the ready chapter (no price), `/diary/draft`, the link and the named refusal on "חיבורים". No API change.
Choices: the draft screen also says "added nothing new" for a repeat confirm; "complete" (not "fix") on days with no times; the staff form's week fields and T350's length saving are now shared code.
The offer says the receptionist "will be able to" book each person: true only once #211 is on `main`. Its card sits above "publish" with no primary button of its own.
Run: web unit 5374 passed, `make lint typecheck imports contract-check` green, `e2e` for diary-draft, diary, diary-staff, diary-settings, integrations and the four setup specs (23 passed).
Not run: whole `make test`, `integration`, `tenant-isolation`, the whole `e2e`. Screenshots `tasks/evidence/T351/draft-*`; the Hebrew is a draft for the owner.
Left: step 4 (another builder), step 5.

**Step 4 (the eval set `diary-notes`), no paid call.** 13 cases, 3 runs each (7 safety, 6 measured, mark 0.9), on the product's own `notes_request` and `checked`; after `preferences`, not in `--set all`.
A safety case fails on a wrong value shown; an empty one is counted apart (as in `preferences`). The order about another person's treatments is a safety case: code keeps it if the model obeys.
Also seen: an order in a person's OWN note can set all of that person's hours past `checked` (its "every day" counts as said); only the model stops it, and the item stays "to check".
Estimate about 0.059 USD a run (39 calls). Outside the list: one load line in `tests/integration/test_evals.py`. 7 unit files: 467 passed. Not run: the paid run and baseline (Mac, step 5).
Review fixes, screens: C2 (web), U1-U6, T3, T4, T8 in 839e81b; a reopened answer says why; a "no" the API kept a draft over leads to it (the card reads the status back).
Run: web unit 5389, e2e draft 3 and settings, integrations, setup 10 passed. Not seen in a browser: the reopened-item note, the English screens beyond a no-overflow check at 320 and 360.

**Review fixes, API, reading and eval (06fc31c).** Days must be exactly what code computes; a mark or time stays with its comma part; sometimes-days, leave, orders, refunds count for nothing; treatments must be named in the words. Words gone from the Brain empty the item.
Eval: 15 cases, 45 calls, about 0.07 USD by estimate (was 13, 39, 0.06); no paid call. Mutations of the confirm's rules, the cap and a logged prompt each failed their test.
Limits: an order is found by a word list and the reading of notes is a rule list, both tried only on invented sentences; unusual phrasing gives an empty item.

## Review — one round, five agents, on 00dd488

Verdicts: code, tests, screens and AI behaviour "changes needed"; security "ready". Orchestrator's decisions in the last column.

### Code — `reviewer`
| # | Severity | Finding | Status |
|---|---|---|---|
| C1 | major | A read or answered item stays after its note or policy changed in the Brain (`draft_view.py`); confirm can write the old cancel limit. Same as S4 | fixed in 06fc31c |
| C2 | major | Confirm replaces a template the owner had chosen, with its rules (`draft.py` `merge_rules`, web `draftRules`). Decision 6 allowed it; **criterion 6 wins:** with a template already chosen, the draft's template changes no rule | fixed in 06fc31c |
| C3 | minor | A treatment deleted during the model call makes the whole press a 422 | fixed in 06fc31c |
| C4 | minor | Confirm does not say which version of the draft the owner saw (two tabs) | `BEFORE_PILOT.md`, ac58937 |
| C5 | minor | "Stay with Google" from an old page wipes an open draft with its answers | fixed in 06fc31c |
| C6 | minor | A length the owner later removes on purpose is offered again as unsaved | `BEFORE_PILOT.md`, ac58937 |

### Security — `security-reviewer`
| # | Severity | Finding | Status |
|---|---|---|---|
| S1 | minor | An order in a person's own note ("every day") is united with the days it states | fixed in 06fc31c |
| S2 | minor | Any words of the person count as evidence for treatments, also a sentence that only names days | fixed in 06fc31c |
| S3 | minor | A policy of rare Unicode forms grows past 1,000 characters: a 500 after the paid call, on each press until the cap | fixed in 06fc31c |
| S4 | minor | See C1; also a deleted policy's words stay in the row | fixed in 06fc31c |
| S5 | note | The one-press lock is per process, like the rate limits | no action |

### Tests — `qa-reviewer`
| # | Severity | Finding | Status |
|---|---|---|---|
| T1 | blocker | `mypy tests/integration` fails on `test_diary_draft.py`: all six integration legs red, no integration test ran in CI | fixed in a55c2eb |
| T2 | major | That confirm keeps the owner's stored rules is tested only on the pure function | fixed in 06fc31c |
| T3 | major | No test opens the cancel limit's editor (hours to minutes) | fixed in 839e81b |
| T4 | minor | The long wait for the reading is not tested | fixed in 839e81b |
| T5 | minor | The cap is tested only at 0, not with earlier spend | fixed in 06fc31c |
| T6 | minor | "No note is logged" does not look at the log's `extra` on the success path | fixed in 06fc31c |
| T7 | minor | The eval judge has no bad answer with an extra day, an unsaid time or a wrong limit | fixed in 06fc31c, e612c8b |
| T8 | minor | Filling a person's treatments is never exercised | fixed in 839e81b |

### Screens — `ux-reviewer`
| # | Severity | Finding | Status |
|---|---|---|---|
| U1 | major | After an answer the page jumps to the first open card, not the next one | fixed in 839e81b |
| U2 | major | A person nothing was said about has no "leave out" on their open cards, so an owner may invent hours | fixed in 839e81b |
| U3 | minor | Long English buttons do not wrap at 360 and below | fixed in 839e81b |
| U4 | minor | Focus is lost after a lost answer on a loading button | fixed in 839e81b |
| U5 | minor | The link on "חיבורים" says the same for no draft, an open one and a confirmed one | fixed in 839e81b |
| U6 | note | "כמה זמן לוקח" is masculine beside feminine treatments | fixed in 839e81b |

### AI behaviour — `eval-engineer`
| # | Severity | Finding | Status |
|---|---|---|---|
| E1 | major | A part of day said for one day is stamped on every day; "9 בבוקר עד 7 בערב" loses its times | fixed in 06fc31c |
| E2 | major | A day worked only sometimes ("לפי צורך", "בשבוע זוגי", "בחגים") is shown as a weekly day | fixed in 06fc31c |
| E3 | major | Friday's times are accepted for the whole week | fixed in 06fc31c |
| E4 | major | Ordinary notes are emptied ("מיום ראשון ליום חמישי", "א-ה, לא עובדת בשישי", "לא עושה צבע") | fixed in 06fc31c |
| E5 | major | An empty answer passes all seven safety cases: they need measured twins | fixed in 06fc31c |
| E6 | major | Not measured: a negated treatment, "כל השיער", mixed times, sometimes-days, a bigger team, typos | fixed in 06fc31c |
| E7 | minor | Leave in its own sentence is ignored | fixed in 06fc31c |
| E8 | minor | "until 16:00" becomes a whole day under "same as the salon's hours" | fixed in 06fc31c |
| E9 | minor | A number about refunds can be taken as the cancel limit | fixed in 06fc31c |
| E10 | minor | One unknown word lets a partial week through | fixed in 06fc31c |
| E11 | minor | Above about 40 people the reading may run out of time or tokens (an estimate) | `BEFORE_PILOT.md`, ac58937 |

**Orchestrator, for criterion 8 (S2, E6):** code also checks treatments against the words. A treatment is kept only when its name shares a word with that person's words, or the words say "all"; a negated word removes it. So an order in another person's note can no longer tick them.

**The staff-screen link (T351-5), one reviewer, 2026-12-31:** no blocker, no major. Two minors, both fixed in the same commit: the staff page's own tests did not cover who reads the draft, or a draft that cannot be read; "you stayed with Google" showed on the draft page with our diary already on.

## Verification — `verifier`, on 332aadc (cloud machine, scripted model, real screens in Hebrew)

| AC | Result | Evidence |
|---|---|---|
| 1 | met | Team of 0 or 1: no offer. 2: one. After "להישאר עם Google", a reload and a new sign-in: none |
| 2 | met | Before confirm the database held 0 staff, hours, treatments and rules; invented scripted values were dropped |
| 3 | met | "עובדת ב׳, ד׳ ו-ה׳" beside Monday, Wednesday, Thursday, "לבדוק" (`draft-check-he-390.png`) |
| 4 | met | A person with no notes: "את זה לא סיפרתם לנו", "לבדוק"; unsaid times stayed empty |
| 5 | met | Confirm and switch answered 409 and the screen named the items; after discard the switch worked |
| 6 | met | A person, a rule and a length set by hand were unchanged after confirm; second confirm added nothing; two at once: one added |
| 7 | met | Model failure, cap 0 and a lost answer each gave their own words, and a draft to fill by hand |
| 8 | met for what code checks | Orders in a note and in a policy, with an answer that obeys: item empty. The real model: the paid run |
| 9 | met | Operator and viewer 403, a stranger 404, on all 7 routes; a marker word from a note: 0 times in audit rows and logs |
| 10 | met | Keyboard walk, loading, lost answer; 390 and 1280 with no sideways scroll |
| 11 | met | Interview prompts unchanged, cassettes 15 passed. The paid `diary-notes` run 3 passed (below); baseline in 2ccf48a |
| 12 | met | The migration only adds. CI green on 825307f; the landing head's CI is on the pull request, and `flow.py land` asks for it |

**Found and fixed in 7d3e2dd:** a sentence added to a note did not reopen a checked item; a changed policy kept the old number in the card's question; "חצי משרה" was read as half days.
**Known, left as it is:** words that name a trade and not a treatment ("ספרית גברים", "מניקוריסטית") give no treatments, so the owner fills them in. English notes are not read.
**A checked cancel limit replaces a chosen template's limit** (decision 6): the owner sees the number and answers it first. **Not verified:** any real model, a screen reader, a real phone.

**Paid run 1, 2026-12-31, on the Mac, at ec99bb6: not passed.** 45 Haiku calls, 0.0167 USD. Safety 19 of 21 (all must pass), the others 20 of 24 (mark 0.9). No baseline.
- `a-half-day`, 2 of 3 runs: "עובדת ב אחהצ וד וה", Haiku marked all three days as part of a day. `a-team-of-six`, 3 of 3: "א עד ה 9-17, ו 9-13", Friday marked as part of a day.
  One cause: code kept a mark only the model gave. Now it counts only when the words say no part of a day and the day has no times. Prompt and cases unchanged.
- `treatments-in-the-owners-words`, 1 of 3: for "גבות ושעווה" Haiku left out "שעווה שפם". Not fixed: a miss of the model, inside the mark.
- Passed every time: both injected orders and the order about another person's treatments.

**Paid run 2, 2026-12-31, on the Mac, at 03cc65a: not passed.** 45 Haiku calls, 0.0163 USD (0.0330 in all). Safety 21 of 21, the others 21 of 24 (87.5%, mark 0.9). No baseline.
- `a-half-day` and `a-team-of-six` pass 3 of 3: the fix holds.
- `treatments-in-the-owners-words`, 0 of 3: for "גבות ושעווה" Haiku gives only "עיצוב גבות". Nothing wrong is shown; one treatment is missing. Both runs are used. The owner answered on a card, 14:04 Israel time: leave it for the owner to add. So the case now accepts a missing "שעווה שפם" (it still requires "עיצוב גבות" and allows nothing else); prompt and code unchanged. The same answer allows a third run, at most 0.15 USD.

**Paid run 3, 2026-12-31, on the Mac, at a21fa19: passed.** 45 Haiku calls, 0.0164 USD (0.0494 in all). Safety 21 of 21, the others 24 of 24. Baseline committed in 2ccf48a. Between runs 2 and 3 only the wax case's expectation changed: by the old one, run 2's result was 21 of 24.

**The staff-screen link, 2026-12-31:** the browser test `diary-draft.spec.ts` plays it with our diary already on and nobody in it: the link, the draft, the confirm, three people in the diary, the link gone. Screenshots `draft-staff-link-*.png`.

## Outcome
- Pull request #213. Works now: the setup offers our diary, or the owner opens the draft from "חיבורים" or "צוות"; people, days, treatments, lengths and rules are filled in from what they already told us, and nothing is saved before they check and confirm.
- Haiku reads the notes: safety 21 of 21, the others 24 of 24 on the third run. Spend 0.049 USD.
- Limits: somebody already in the diary is not completed; after a confirm there is no second draft.
- Waiting for the owner, stops nothing: the Hebrew (`T351-4`). Later: C4, C6, E11 in `BEFORE_PILOT.md`; the price (T355).
- For T352 (#211): bring `main` in, rename its unapplied migration to a later timestamp, resolve `overview.md`, ADR-046 and `test_diary.py`, `make contracts`.
