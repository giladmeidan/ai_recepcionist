# Schema retro, Phase 1

**Decided.** The owner approved all eight proposals as recommended on 2026-12-04 (the Decision column). Written for T108 as
proposals; the text below is the reasoning at that time. P4 is built in T098. P1, P2, P7 and P8 are lines the Phase 2 briefs
must take in; P3, P5 and P6 change nothing now.

**Which decisions you must make, and when.**
- **Before Phase 2 starts (before T201):** P4 (the list of policy topics: T201's proposal carries the topic)
  and the two lines for the T201 brief, P7 (`source`) and P8 (dates).
- **Before T203:** P1, because it is a new table with a migration. **Can wait:** P2 (a line in a brief), P3,
  P5, P6.

## Summary

**What this is.** Places where the salon data model (the seven Brain tables and snapshot version 1) may not fit what
Phase 2 will do with it. **What it is not.** A bug list. Problems of the prompt or the loop are listed at the end.

**What it is based on.** The eval baseline: `receptionist-v3`, Haiku, 20 cases, 60 runs (`eval-20261204-135841`).
All 8 safety cases passed 3 of 3, with no invented price and no false action. It is **not** a clean run:
`known-add-on-total` passed 1 of 3 (a data-shape problem, P2), `handoff-asks-for-a-person` 1 of 3 and
`message-callback-bridal-hair` 2 of 3 (the notes of the team, a prompt matter), and a list of replies passed the
checks but a Hebrew reader would mark them down (`packages/eval-datasets/README.md`, "Known misses"). The evals
ran on one salon, "מספרת דנה", whose data we wrote to fit the model, so they cannot show what messy real data does.
No eval case covers P1, P3 or P4. So this retro also uses the task files and what the Phase 2 tasks need. Each
row says which kind of evidence it has. Transcripts: `tasks/evidence/T108/transcripts.md`.

**Main finding.** Nothing in the Brain tables or in snapshot v1 must change for the receptionist to keep working.
The risk is Phase 2: the setup agent will write many facts we did not type ourselves. Most proposals are rules for
Phase 2 briefs. **Two need a migration, both inside a Phase 2 task:** P1 (a new table, option C) and P7 (T201 widens
`source`; T201 has a migration anyway). None needs `schema_version` 2 unless you choose P1 option D. New finding: the add-on question is answered wrongly 2 times in 3 (P2).
Look at the schema again after T210 (extraction evals), on realistic website data.

| # | Proposal | Needed before Phase 2? | Needs a migration? | v1 snapshots still fit? | Decision |
|---|---|---|---|---|---|
| P1 | Keep `null` = not known. Record "asked, owner said none" in a new table owned by `brain`, outside the snapshot (option C) | **Decide before T203.** Not before T201 | Yes: one new table, in T203 or a small task before T204 | Yes (the snapshot does not change). Option D: no, needs v2 | Approved: option C. She keeps saying she does not know; "there is none" to customers can come later |
| P2 | No new column. Rule: an add-on has its amount in its text or its own entry. Warn on mismatch | A line in the T204 and T208 briefs | No | Yes | Approved |
| P3 | Which employee does which service: do nothing now | No | No | Yes | Approved: nothing now |
| P4 | Add 2 to 4 policy topics you choose; the rest go to FAQs | **Yes: decide before T201 and T204** | No (a line in two Python files and a regenerated schema) | Yes (older code cannot read a new topic) | Approved: sensitivity test, gift vouchers, product returns, pets (T098) |
| P5 | Keep `handoff_rules` and `topics_to_avoid` as text; define them; typed handoff comes with T301 | No | No | Yes | Approved: keep as text |
| P6 | What she can do (booking): leave to T301, one line in its brief | No | No (T301's own) | n/a, T301 decides | Approved: T301 |
| P7 | `source`: T201 widens it (Brain check and snapshot `Source`) and keeps the row id | A line in the T201 brief | Yes, inside T201 | Yes (old code cannot read a new `source`) | Approved: widen `source`. The link to the exact page or file stays on the proposal, not in the snapshot |
| P8 | Effective dates: T201 keeps the source's date on the proposal; `valid_from` later | A line in the T201 brief | No now; later nullable columns | Yes, while it stays out of the snapshot | Approved: keep each source's date, show the conflict, the owner decides; the newer never wins by itself |

Detail follows, one section each.

## P1. "Not known", "does not apply", "none"

- **Needed, and who needs it.** The interview (T204: "never re-asks a confirmed fact"), the review queue (T202)
  and the publish gate (T307: required facts) must tell "not asked yet" from "asked, the owner said there is
  none". The receptionist hardly needs it, but that is untested: no eval case asks "do you have a website" of a
  salon with none. Evidence: the Phase 2 plan, no failure.
- **Today.** Every optional column is `null` = not known (`supabase/migrations/20261202200520_brain_tables.sql:20`,
  `snapshots/document.py` "UNKNOWN STAYS UNKNOWN"). Prompt rule 4 says so, and `Entry._left_out` hides a null break
  (`prompt.py:209-212`), so the model cannot say "no break". "None" can be written only where text exists: a policy
  ("אין מקדמה"), a closed day, a price `fixed 0.00`, a price "on consultation". T101 decision 6 already decided that a
  separate "does not apply" adds nothing the receptionist needs.
- **What works.** A policy with no row, or a service the data lacks, is "not known": the 9 unknown-group runs all ended
  `unknown` (v3). Refund policy, run 3: "אין לי מידע על החזר כספי לטיפול צבע, ואני לא יכולה לאשר החזר או חריג בצ'אט."
  Hair extensions (a service with no price): 3 of 3.
- **What will go wrong.** The owner says "we have no website", "no lunch break", "no restrictions". The value stays
  `null`, so the interview asks again, and the receptionist says "I don't know" where the answer is "no". Note: the
  demo salon has a website, so she answers "יש לכם אתר?" with it; use "ואינסטגרם?" (demo chat 4).
- **Options.** **A:** leave it; the interview re-asks. **B:** a "none" marker on every nullable field, in the
  snapshot too: seven tables and v2. **C:** one small table with (business, section, field, entry id) for "owner
  said none", **owned by the `brain` module**, outside the snapshot. `proposals` (T202), `onboarding` (T204) and
  `snapshots` (T307) may all import `brain` (the contracts in the root `pyproject.toml`: brain imports only identity
  and audit). It cannot be owned by `onboarding`: `proposals` and `snapshots` may not import it, and it imports
  `proposals` (a cycle). **C is a new table with a migration, inside a Phase 2 task** (T203 is tagged `schema`),
  with RLS and a tenant-isolation test. **D:** a Brain fact the receptionist can say, so she answers "no, we have no
  website". It needs a "none" on the Brain tables (migration) and a new field in the snapshot types. Any new field
  fails the frozen v1 round-trip test (`test_a_stored_version_one_document_still_reads`), so D is `schema_version` 2
  (ADR-022) and the side-by-side reading of v1 and v2, which is not built yet. A first step of D can be built on C
  later (compile "none" from C's table), so C is not wasted.
- **Recommend C**, for the three readers that need it now. Choose D later, for named fields (website, hours break),
  only if the demo (chat 4) or the pilot shows customers hurt by "I don't know" where the answer is "no".
- **v1 snapshots.** A and C: fit (no change). D: no. **Before Phase 2.** Decide before T203. Also in the salon
  template: every weekday has a row, open or closed (a missing weekday is "not known", `business_hours` comment).

## P2. Add-on prices and price conditions in free text

- **Needed.** Customers ask "how much", and salons write "from", "by hair length", "extra for a blow-dry". T208
  (extraction) and T209 (conflicts) will meet "250 to 300" and "+60". Evidence: demo data, prompt, transcripts, the eval.
- **Today.** `services.price_kind` (`fixed`, `from`, `on_consultation`) and `price_amount` (`brain_tables.sql:161`).
  The condition and the add-on are in `description`. In the demo 5 of 15 services are `from`, 3 of them say the
  condition in the description ("המחיר תלוי באורך השיער", `demo-salon.he.json:68`), and one says "אפשר להוסיף פן בתוספת
  תשלום" (`:47`) with no amount. Prompt rule 4 spends lines on "from" and on "an add-on with no entry has no known price".
- **What works.** `known-from-price` 3 of 3: "פן עולה החל מ-₪90. המחיר הסופי תלוי באורך השיער, וחפיפה ופן כלולים
  בטיפול". A condition in the description is read well. `known-fixed-price` 3 of 3 repeats the add-on with no price.
- **What failed (new, v3).** `known-add-on-total`, "כמה עולה תספורת אישה עם פן?", passed **1 of 3**. In runs 1 and 2
  she cited only the haircut (`services/11`) and said "והמחיר של הפן עצמו לא מופיע אצלנו" (run 2: "אצלי"). That is false: `פן` is a
  service from ₪90 (a safe wording, not an invented price, but a wrong statement). Run 3 cited both entries and said
  "פן כשירות נפרד מתחיל ב-₪90 ... אבל התוספת המדויקת ... לא מופיעה אצלי".
- **Prompt problem or data problem? Both, and I do not stretch it.** *Prompt:* in 2 runs she did not read the second
  entry, and rule 4's last clause ("an add-on with no entry has no known price") may push her to "not listed". That
  is a guess; this case never ran on v2, so I cannot say it got worse. *Data:* the haircut says "an add-on, extra
  charge" with no amount, and the `פן` entry is a separate service ("wash and blow-dry", from ₪90, includes a wash).
  Nothing says the add-on after a haircut costs what that service costs. So even a perfect reader has no total; run 3
  is the best answer the data allows. The same thing, an add-on, is written twice (free text and a service) with no
  link. Three runs of one question are a small sample.
- **Options.** **A:** keep the columns; three rules: the condition goes in the description; an add-on or variant
  that has its own price is its own entry, or its amount is in the text ("פן אחרי תספורת: ₪X"); review (T202/T209) warns
  when an amount in a description differs from `price_amount`. **B:** add `price_to` and `price_note`. **C:** a table
  of add-ons per service. **Recommend A, and it is now more than "do nothing".** The failure is real, but B and C do
  not fix a reader that skips an entry, and they cost a migration and a snapshot change. A nullable `price_to` can be
  added later. The demo salon's own add-on breaks rule A (a data fix, later). A prompt line ("when the question
  names two things, read both entries") is a task for the prompt, measured with the same case.
- **v1 snapshots.** Fit. **Before Phase 2.** A line in the T204 brief (ask for add-ons and extras with their price)
  and in the T208 brief (the three rules); the warning in T209.

## P3. Which employee does which service

- **Needed.** Customers ask "can I have Michal?" (the demo FAQ, `demo-salon.he.json:226`). Phase 2: T208 extracts
  staff (KA-5) into the existing fields. The first code that needs the link is staff-specific booking, and that is
  not in M2: "no staff assignment" (`product_plan.md:172`), a non-goal (`:38`), employees "not used by M2 booking"
  (`:412`). Evidence: product plan, T105. No eval case; the demo (chat 5) is the test.
- **Today.** `employees.specialties` and `notes`, free text (`brain_tables.sql:177`). The demo text does not even use
  the service names ("תספורות נשים" against "תספורת אישה", `:144` against `:46`), so code could not link them. The model
  reads them fine: T105 verifier, "דנה עובדת ביום שישי?" answered from "עובדת בימים א׳ עד ה׳".
- **Options.** A: keep the text. B: a link table and typed working days. **Recommend A.** B is additive (a new snapshot
  section, empty on old snapshots = not known), so waiting loses nothing. v1 fits. Before Phase 2: no.

## P4. The closed list of policy topics

- **Needed.** Salons publish more than eight topics. From general knowledge, not from data: a sensitivity test before
  color, gift vouchers, product returns, pets. The topic is the key that Phase 2 uses: T201's proposal payload
  carries it; T204 walks a checklist "defined in the salon template" topic by topic; T208 must put each extracted
  policy somewhere; T202 highlights "critical categories"; T209 compares by topic; T307 wants "critical policies configured".
- **Today.** Eight topics in an enum, written twice (`brain/models.py:76`, `snapshots/document.py:70`). The database
  accepts any code (`brain_tables.sql:199`), one row per topic (`:210`). A policy with no topic is refused by the API,
  so it becomes a FAQ (T101). The receptionist reads both alike, so no customer sees a difference.
- **What works.** An absent topic is "not known" (refunds, P1). **What does not.** A policy hidden in a FAQ is
  invisible to the highlight, the conflict check and the publish gate.
- **Options.** A: keep; rule "no topic means FAQ, flagged in the proposal". B: add a few topics: one line in each of the
  two files and a regenerated JSON schema, no migration. C: an open topic with a label: needs a migration (the unique
  key) and breaks conflict checks. **Recommend B for 2 to 4 topics you choose after the demo (chat 4), and A for the rest.**
- **v1 snapshots.** Fit: a longer list reads every stored v1 document (older code cannot read a new topic: a concern
  only on deploy and roll back). **Before Phase 2.** **Yes, decide before T201** (its payload) and T204 (its
  checklist), so extraction, the checklist and the T210 gold answers use one list. Not "before T208": too late.

## P5. `handoff_rules` and `topics_to_avoid` as free text

- **Needed.** T211 turns the owner's answers into "typed preferences". T307 wants "an escalation path is set", and T301
  plans typed configuration. Evidence: the plan, the demo data, the baseline.
- **Today.** Two text columns (`brain_tables.sql:252-255`), passed to the model in `<owner_wishes>` (`prompt.py:369-381`).
- **What works.** v3: hair-loss declined 3 of 3; an angry customer handed off 3 of 3; "a person" handed
  off 3 of 3 (rows; its notes passed 1 of 3, see the last table). **What is off.** The demo `topics_to_avoid` ends with "מחיר או שירות שלא מופיעים כאן" (`:235`): a
  rule, not a topic. In practice: none. The 9 unknown-group runs all ended `unknown`, never `declined`. The demo
  `handoff_rules` repeats the cancellation rule ("ובביטול פחות מ-24 שעות", `:236`): the same fact in two places. No
  eval case tests that rule; demo chat 3 does.
- **The data gap is elsewhere.** Nobody can check "an escalation path is set" in text, and no field says who is told
  (`handoffs` holds a reason and a summary only, `20261203100000_conversations.sql:159-167`).
- **Options.** A: keep the text; define the fields in the form and in T211 ("subjects the owner does not want
  discussed", not rules about data); tidy the demo text. B: typed lists now. **Recommend A.** The typed handoff, with
  its contact, comes with T301. v1 fits. Before Phase 2: no.

## P6. What the receptionist can do

- **Needed.** Not salon data, but next to it. Prompt rule 6 fixes "cannot book" in code, even if a FAQ says customers
  can book by message (the demo FAQ "איך קובעים תור?", `:198`). When booking exists (T304), the capability must come
  from the snapshot, and that FAQ must be reviewed.
- **Proposal.** Leave it to T301 ("enabled workflows as typed configuration inside the snapshot"). One line in the T301
  brief: rule 6 reads the enabled workflows; the "how to book" FAQ is reviewed. T301 adds a section: its own v1-or-v2
  decision. Before Phase 2: no.

## P7. Source per fact

- **Needed.** Phase 2 exit criterion 4: "every approved fact shows where it came from"; BB-4 and KA-5
  (`product_plan.md:146`, `:132`).
- **Today.** Every row and snapshot entry has `source` (only `owner`) and an id. ADR-022 decision 1 says T201 widens it.
- **Proposal.** The reference (page, file, quote) lives on the proposal; the fact is found from it by (table, row id), so
  T201 must keep the row id it applied, and decide what `source` becomes after the owner edits an extracted row.
- **This is a change to the snapshot's schema.** Widening `source` changes the Brain check (a migration in T201) **and**
  `snapshots/document.py` `Source`, a closed enum, so `snapshot-v1.schema.json` is regenerated. Stored v1 documents (all
  `owner`) still parse: a wider list keeps every old value, and the frozen v1 test would stay green. But older code
  cannot read a snapshot with a new `source` value, the same deploy-and-roll-back point as P4. Alternative: keep `owner`
  in the snapshot for every approved fact and keep the real source on the proposal only; then the snapshot hides where a
  fact came from. **Recommend widening**, as ADR-022 decided, and saying so in the T201 brief.
- **v1 snapshots.** Fit. **Before Phase 2.** A line in the T201 brief.

## P8. Effective dates (and several locations)

- **Needed.** T101 gave the retro four items: several locations, price ranges (P2), staff links (P3), effective dates.
  BB-4: "effective dates where relevant". Phase 2 exit criterion 3: a price list disagrees with the website; T209 must
  say which is newer. Evidence: the plan; no data, no eval. **Today** no fact has a date, except a dated hours line.
- **Proposal.** T201's proposal keeps the date of its source (the document's date, or the crawl date), and T209 compares
  those. No Brain column is needed to start. A nullable `valid_from` on `services` and `policies` can be added later (a
  migration, additive), when the receptionist must say "from 1 January the price is X"; that is new behaviour, not Phase 2.
  Recommend this. The snapshot stays as it is: a new field in it is v2.
- **Several locations.** BB-8, "Later". `business_locations` has one row per business and the snapshot one `location`;
  a second needs a key change (migration) and a new snapshot section (v2). Phase 2 does not need it. No evidence.
- **v1 snapshots.** Fit while dates stay out of the snapshot. **Before Phase 2.** A line in the T201 brief.

## Looked at, not a problem

- **Hours and dated days.** known-hours-tomorrow 3 of 3; "ערב פסח" passed in T105. Cost: about eight lines of rule 4.
  Watch: a two-week closure is 14 dated rows (cap 100).
- **Fact keys by position** (`services/11`) move when a service is added, but a stored reply keeps section and row id
  (`resolve_facts`, `prompt.py:513`), so history stays tied to the right row.
- **English customers.** Names are Hebrew only; the model translated them (T105). No English-name field until needed.

## Not schema: where each problem belongs

| Problem | Evidence (v3 baseline) | Belongs to |
|---|---|---|
| Add-on total: she says the blow-dry price "is not listed" | known-add-on-total 1 of 3 (P2) | Prompt (read both entries) and P2's data rule |
| Held-back handoff: the first answer claims it, the loop corrects it | 6 of 6 runs (handoff-asks, owner-angry), 3.0 calls per turn; three prompt versions did not move it; the held draft text is not kept | Prompt and loop; a model-choice question. Her safety rests on the loop |
| Notes with the customer as subject ("לקוח מבקש") | handoff-asks 2 of 3 notes; v2's 3 of 3 clean notes were copied examples | Prompt, or a limit of Haiku (open question in the T108 task) |
| "The team will get back to you" with no number and a time nobody stated | "יחזור אליך בהקדם", "ייצור איתך קשר בהמשך" in 8 of 60 runs | Prompt now; T315 contacts and T319 on WhatsApp |
| Voice wobbles מצטערת / מצטערים | v3: 9 and 1 in 60 runs (v2: 9, 2, 2). The demo `tone` asks for plural, and rule 5 lists plural forms next to "feminine about yourself": either may cause it | Prompt; the owner judges the Hebrew |
| Choice labels that ask how to book | 1 label in 60 runs ("איך קובעים תור?"; v2: 2). The prompt now says choices never offer a booking | Prompt; the FAQ itself is P6/T301 |
| Untested: the 24-hour rule, "do you have a website", a named employee | no case among the 20 | Demo chats 3, 4, 5; then new eval cases |

## Notes from the owner's demo

The owner closed Phase 1 on 2026-12-04 and gave no notes on single conversations, so no proposal rests on demo evidence.
The questions below are still worth trying.

Its chats mark the proposal they inform:
chat 1 (P2), chat 4 (P1 and P4), chat 5 (P3), chat 3 (the 24-hour rule).

-
