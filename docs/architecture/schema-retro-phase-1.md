# Schema retro, Phase 1

Proposals only. Written for T108 (step 5), 2026-12-04. No migration, no schema change, no code change.
You decide each proposal in the table below: approve, change or reject. Approved ones become one
schema task, merged before Phase 2 builds on the data model.

## Summary

**What this is.** A list of places where the salon data model (the seven Brain tables and snapshot
version 1) may not fit what Phase 2 will do with it. **What it is not.** A bug list, or a test of
the whole product. Problems of the prompt, the turn loop or the product are listed at the end, not as
schema proposals.

**What it is based on.** The eval baseline passed 54 of 54 runs (Haiku, `receptionist-v2`,
`eval-20261204-123824`). So the evals found no data-model failure. They also say little: they ran on
one salon, "מספרת דנה", whose data we wrote to fit the model. Real salons are messier. So this retro
also uses (a) places where the prompt must explain around the data, (b) the task files, and (c) what
the Phase 2 tasks need. Each row says which kind of evidence it has. Transcripts are in
`tasks/evidence/T108/transcripts.md`.

**Main finding.** Nothing in the Brain tables or in snapshot v1 must change for the receptionist to keep
working. The risk is in Phase 2: the setup agent will write many facts that we did not type ourselves.
So most proposals are rules for the Phase 2 briefs (T201, T203, T208), not migrations. If you approve
everything: **no migration, and no `schema_version` 2.** One proposal (P4) is a small code change.
I suggest looking at the schema again after T210 (extraction evals), on realistic website data.

| # | Concept | Proposal in one line | Needed before Phase 2? | Decision |
|---|---|---|---|---|
| P1 | "Not known", "does not apply", "none" | Keep `null` = not known. Record "asked, owner said none" in the setup state (T203), outside the Brain | Rule in briefs only | |
| P2 | Add-on prices, price conditions | No new column. Three rules for extraction and review; no price range column | No | |
| P3 | Which employee does which service | Do nothing now. Revisit with staff-specific booking | No | |
| P4 | Closed list of policy topics | Add 2 to 4 topics the owner picks; the rest go to FAQs | No (decide before T208) | |
| P5 | `handoff_rules`, `topics_to_avoid` as text | Keep as text. Say what the fields mean. Typed handoff comes with T301 | No | |
| P6 | What the receptionist can do (booking) | Not salon data. Leave to T301; add one line to its brief | No | |
| P7 | Source per fact | No Brain change. T201 must keep the row id and the source reference | Rule in brief only | |

Every proposal keeps stored v1 snapshots valid. Detail follows, one section each.

## P1. "Not known", "does not apply", "none"

- **Needed, and who needs it.** The interview (T204: "never re-asks a confirmed fact"), the review
  queue (T202) and the publish gate (T307: required facts) must tell "not asked yet" from "asked, the
  owner said there is none". The receptionist hardly needs it. Evidence: the Phase 2 plan, no failure.
- **Today.** Every optional column is `null` = not known (`supabase/migrations/20261202200520_brain_tables.sql:20`,
  `snapshots/document.py` "UNKNOWN STAYS UNKNOWN"). Prompt rule 4 (`receptionist/prompt.py:90-92`) says
  so, and `Entry._left_out` hides a null break (`prompt.py:191-207`), so the model cannot say "no break".
  "None" can be written only where text exists: a policy ("אין מקדמה", demo `deposit`), a closed day,
  a price `fixed 0.00`, a price "on consultation". T101 decision 6 already decided that a separate
  "does not apply" adds nothing the receptionist needs.
- **What works.** A policy with no row is "not known": unknown-refund-policy, 3 of 3 `unknown`, "אין לי
  מידע על החזר כספי..." (run 1). A service with no price too: unknown-price-hair-extensions, 3 of 3.
- **What will go wrong.** The owner says "we have no website", "no lunch break", "no restrictions". The
  value is `null`, so the interview asks again, and the receptionist says "I don't know" where the answer
  is "no". No eval case covers it, so the cost is not measured.
- **Options.** A: leave it (the interview re-asks). B: a "none" marker on every nullable field, in
  the snapshot too: touches seven tables, needs v2. C: one small table, outside the snapshot, with
  (business, section, field, entry id) for "owner said none"; T203 (onboarding) owns it, the interview,
  the review queue and the gate read it. **Recommend C.** The receptionist keeps "not known".
  If you want her to say "no" too, the hours break is the first field to add.
- **v1 snapshots.** Still fit; the snapshot does not change. **Before Phase 2.** Only as a line in the
  T203 and T204 briefs. Also in the salon template: every weekday has a row, open or closed (a missing
  weekday is "not known", `business_hours` comment in the same migration).

## P2. Add-on prices and price conditions in free text

- **Needed.** Customers ask "how much". Salons write "from", "by hair length", "extra for a blow-dry".
  T208 (extraction) and T209 (conflicts) will meet "250 to 300" and "+60". Evidence: demo data, prompt, transcripts.
- **Today.** `services.price_kind` (`fixed`, `from`, `on_consultation`) and `price_amount`
  (`brain_tables.sql:161`). The condition and the add-on are in `description`. In the demo 5 of 15
  services are `from`, 3 of them say the condition in the description ("המחיר תלוי באורך השיער",
  `demo-salon.he.json:68`), and one says "אפשר להוסיף פן בתוספת תשלום" (`:47`). Prompt rule 4
  (`prompt.py:92-97`) spends lines on "from" and on "an add-on with no entry has no known price".
- **What works.** known-from-price 3 of 3 (v1 and v2): "פן עולה החל מ-₪90. המחיר הסופי תלוי באורך
  השיער". The free text is read well.
- **What is not covered.** known-fixed-price 3 of 3 repeats "אפשר להוסיף פן בתוספת תשלום" with no price,
  though פן has its own entry (from 90). No case asks "תספורת עם פן, כמה?". Try it in the demo.
- **The conflict.** A description may hold an amount that differs from `price_amount`. Both are in the
  prompt, nothing says which wins, and the eval's invented-price check accepts either (it collects the
  amounts of the free texts too, T108 decision 2). No transcript shows it; the demo has no such amount.
- **Options.** A: keep the columns; three rules: the condition goes in the description; an add-on or
  variant that has its own price is its own service ("תוספת פן"); review (T202/T209) warns when an amount in
  a description differs from `price_amount`. B: add `price_to` (a range) and `price_note`. C: a table of
  add-ons per service. **Recommend A.** The reader (the model) does not fail; B and C cost a migration
  and a snapshot change to help a problem we have not seen. A nullable `price_to` can be added later
  without touching old rows.
- **v1 snapshots.** Fit (no change). **Before Phase 2.** No. The rules go in the T208 brief, the warning in T209.

## P3. Which employee does which service

- **Needed.** Customers ask "can I have Michal?" (the demo FAQ, `demo-salon.he.json:226`). Phase 2:
  T208 extracts staff (KA-5) into the existing fields. Phase 3: the first code that needs the link is
  staff-specific booking, and that is not in M2: "no staff assignment" (`product_plan.md:172`), a
  non-goal (`:38`), employees "not used by M2 booking" (`:412`). Evidence: product plan, T105.
- **Today.** `employees.specialties` and `notes`, free text (`brain_tables.sql:177`). The demo text does
  not even use the service names: "תספורות נשים", "החלקות" against "תספורת אישה", "החלקה אורגנית" (`:144`
  against `:46`). So code could not link them. The model reads them fine: T105 verifier, "דנה עובדת ביום
  שישי?" answered from the note "עובדת בימים א׳ עד ה׳". One reply added "ומעצבות ועובדים אחרים עובדים
  בשישי לפי הצוות שלהם", combining several notes (T105, N3): harmless here.
- **Options.** A: keep the text. B: a link table and typed working days. **Recommend A: not a problem
  today.** B is additive (a new snapshot section, empty on old snapshots = not known), so waiting loses nothing.
- **v1 snapshots.** Fit. **Before Phase 2.** No.

## P4. The closed list of policy topics

- **Needed.** Salons publish more than eight topics. From my general knowledge, not from data: a
  sensitivity test before color, gift vouchers, product returns, pets. The topic is the key that Phase 2
  uses: T208 must put each extracted policy somewhere; T202 highlights "critical categories (prices,
  hours, policies)"; T209 compares by topic; T307 wants "critical policies configured"; T204 walks a list.
- **Today.** Eight topics in an enum, written twice (`brain/models.py:76`, `snapshots/document.py:70`).
  The database accepts any code (`brain_tables.sql:199`), one row per topic (`:210`). A policy with
  no topic is refused by the API, so it becomes a FAQ (T101: FAQs hold what fits no typed table).
  The receptionist reads both alike, so no customer sees a difference. The demo shows the habit: parking
  is in `arrival_notes`, "how to book" and "no ammonia" are FAQs.
- **What works.** An absent topic is "not known" (refunds, above). **What does not.** A policy hidden
  in a FAQ is invisible to the highlight, the conflict check and the publish gate.
- **Options.** A: keep; rule "no topic means FAQ, flagged in the proposal". B: add a few topics: one line
  in each of the two files and a regenerated JSON schema, no migration. C: an open topic with a label:
  needs a migration (the unique key) and breaks conflict checks. **Recommend B for 2 to 4 topics you
  choose after the demo, and A for the rest.**
- **v1 snapshots.** Fit: a longer list reads every stored v1 document. (Older code would not read a
  snapshot that uses a new topic: only a concern when we deploy and roll back.)
- **Before Phase 2.** No. Decide before T208, so extraction and the T210 gold answers use one list.

## P5. `handoff_rules` and `topics_to_avoid` as free text

- **Needed.** T211 turns the owner's answers into "typed preferences". T307 wants "an escalation path is
  set", and T301 plans typed configuration. Evidence: the plan, the demo data, the baseline.
- **Today.** Two text columns (`brain_tables.sql:252-255`), passed to the model in `<owner_wishes>`
  (`prompt.py:363`). A null is written "not known".
- **What works.** hair-loss declined 3 of 3; an angry customer handed off 3 of 3; "a person" handed off
  3 of 3 (v2 baseline). **What is off.** The demo `topics_to_avoid` ends with "מחיר או שירות שלא מופיעים כאן"
  (`demo-salon.he.json:235`): a rule, not a topic. Result in practice: none. The 9 unknown-group runs
  all ended `unknown`, never `declined`, in v1 and in v2. The demo `handoff_rules` repeats the cancellation
  rule ("ובביטול פחות מ-24 שעות", `:236`): the same fact in two places. None of the 18 cases tests that rule.
- **The data gap is elsewhere.** Nobody can check "an escalation path is set" in text. And there is no
  field for who is told: `handoffs` holds a reason and a summary only (`20261203100000_conversations.sql:159-167`).
- **Options.** A: keep the text; define the fields in the form and in T211 ("subjects the owner does not
  want discussed", not rules about data); tidy the demo text. B: typed lists now. **Recommend A.** The
  typed handoff, with its contact, comes with T301, a planned `schema` task.
- **v1 snapshots.** Fit. **Before Phase 2.** No.

## P6. What the receptionist can do

- **Needed.** Not salon data, but it sits next to it. Prompt rule 6 (`prompt.py:111-119`) fixes "cannot
  book" in code and has a clause "even if a FAQ says customers can book by message". The demo FAQ
  "איך קובעים תור?" (`:198`) says to book by message or phone. When booking exists (T304), the capability
  must come from the snapshot, and that FAQ must be reviewed.
- **Proposal.** Leave it to T301 ("enabled workflows as typed configuration inside the snapshot"). Add
  one line to the T301 brief: rule 6 reads the enabled workflows; the "how to book" FAQ is reviewed.
- **v1 snapshots.** T301 adds a section; that is its own v1-or-v2 decision. **Before Phase 2.** No.

## P7. Source per fact

- **Needed.** Phase 2 exit criterion 4: "every approved fact shows where it came from"; BB-4 and KA-5
  (`product_plan.md:146`, `:132`).
- **Today.** Every row and snapshot entry has `source` (only `owner`) and an id (`document.py` header).
  ADR-022 decision 1 already says T201 widens `source`.
- **Proposal.** No change to the Brain or the snapshot. The reference (page, file, quote) lives on the
  proposal. The approved fact is found from the proposal by (table, row id), so T201 must keep the row
  id it applied, and decide what `source` becomes after the owner edits an extracted row.
- **v1 snapshots.** Fit. **Before Phase 2.** Only in the T201 brief.

## Looked at, not a problem

- **Hours and dated days.** known-hours-tomorrow 3 of 3 in v1 and v2; "ערב פסח" passed in T105. Cost:
  about eight lines of rule 4. Watch: a two-week closure is 14 dated rows (cap 100).
- **Fact keys by position** (`services/11`). The key moves when a service is added, but a stored reply keeps
  section and row id (`resolve_facts`, `prompt.py:507`), so history stays tied to the right row.
- **English customers.** Names are Hebrew only; the model translated them (T105, second pass, item 3). No
  field for English names until a salon needs one.

## Not schema: where each problem belongs

| Problem | Evidence | Belongs to |
|---|---|---|
| Held-back handoff: the first answer claims the handoff, the loop corrects it | handoff-asks-for-a-person 3 of 3 held back, 3.0 calls per turn (baseline report); T105 N1 | Prompt and loop; a model-choice question |
| "The team will get back to you" with no phone number in a handoff | v2: "העברתי את הפנייה לצוות המספרה, וניצור איתך קשר בהמשך" (transcripts) | Prompt now; T315 contacts and T319 on WhatsApp, where the number is known |
| Voice wobbles מצטערת / מצטערות / מצטערים | 9 / 2 / 2 in 54 runs; rule 5 says feminine. The demo `tone` asks for plural: a guess, untested | Prompt; the owner judges the Hebrew |
| Choice labels that ask how to book | "איך קובעים תור?", "לקביעת תור" (transcripts) | Prompt and a loop check on labels; T301 |
| Eval checks that cannot see "תרצי" or "ללקוח" | build log, "Known limits" | The eval harness, T108 follow-up |
| Untested: add-on total, the 24-hour rule, "do you have a website" | no case among the 18 | New eval cases (T108 follow-up or T311) |

## Notes from the owner's demo

Empty until the demo (`docs/runbooks/demo-phase-1.md`, "Overall notes"). Worth trying: "כמה עולה תספורת
אישה עם פן?" (P2), "יש לכם אתר?" (P1), "אפשר לבקש את מיכל לצבע?" (P3), a policy we have no topic for (P4).

-
