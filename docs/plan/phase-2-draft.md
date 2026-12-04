# Phase 2 plan — draft

**Status: draft, not approved, not on the board.** Branch `docs/phase-2-plan`, on `main` at `0007116`. Written
2026-12-04. Since then T108 merged (pull request 91) and the owner closed Phase 1 the same day; the close is
recorded in pull request 92 (T097), still open when this was written.

Nothing here changes `tasks/BOARD.md`, `HANDOFF.md`, the product plan or the Phase 1 part of the dev plan. After
the owner's yes, `plan-phase` writes the rows to the board and the dev plan's Phase 2 section is replaced by
section 2.

**Provisional**, marked **[retro]**, is anything that depends on the owner's decisions on the Phase 1 schema
retro, `docs/architecture/schema-retro-phase-1.md` (eight proposals, P1 to P8). It is on `main` now, with the
same text this draft was checked against. The owner has decided none of it: **P4, P7 and P8 are needed before
T201, P1 before T203.** These parts stay provisional until the decisions are written in the retro's table. The
retro uses the dev plan's old task numbers; here T202 is T201, T204 is T203 and T208 is T206.

The second thing this draft waited for, the owner's Phase 1 demo, is over: Phase 1 is closed and the owner gave
no demo notes, so nothing here changed because of it.

Read for this draft: product plan v1.2, dev plan v1.2 (Phase 2), workflow "Sizing and slicing", the `plan-phase`
skill, ADR-004, ADR-010, ADR-022, the Setup, Knowledge, Config and flow-map screens, `tasks/BEFORE_PILOT.md`,
the Brain migration, and the parked note `docs/product/knowledge_acquisition_notes.md` (not committed).

## 1. Product decisions (owner, 2026-12-04)

| # | Decision | Decided |
|---|---|---|
| D1 | The knowledge acquisition note | **Adopted, in the narrow form of 1.1** |
| D2 | Order of setup | **Interview first; sources are brought in afterwards.** The agent may ask at the start whether there is a website or a price list, when it needs to: see 1.2 |
| D3 | What the owner says in the interview | **Recorded at once, shown back, with an undo** (ADR-010 as written) |
| D4 | Screens | **"מוח עסקי" replaces "פרטי העסק"**; the stepper shows the plan's states, not the design's nine |
| D5 | Preferences | **The Config screen ("הגדרות מזכירה") is built in Phase 2**, limited as in 1.5 |
| D6 | Readiness | **Shown in Phase 2, with a warning at publish. It blocks publishing later** (T307) |
| D7 | Source limits | **Plain HTTP fetch for now; improved later if needed.** Read as covering files too: see 1.7 |
| D8 | `knowledge_facts` (BB-3) | **Left out of Phase 2** (owner, after the check in 1.8). BB-3 moves to Later **[retro]** |
| D9 | Extraction evals | **As the plan has it.** What that means here: 1.9 |

### 1.1 D1 — the requirement catalog, narrow form

SA-2 already asks for "a missing-information checklist in the vertical template" and SA-5 for the template as
data. Each checklist entry becomes:

`id` · `tier` (`critical` or `useful`) · `depends_on` · `applies_if` (a named predicate or `field == value`, no
expression language) · the Brain facts that satisfy it · the text key for why we ask.

- **One pure function**, `coverage(brain, catalog)`, never stored. It feeds the readiness meter, the "עדיין חסר"
  list and the candidates for the next question. Code picks the candidates; the model picks the most natural of
  the top two or three and words it.
- **No pointless questions.** "How much is the deposit" is asked only after "do you take a deposit" is yes.
- **Confirm and ask are two question kinds.** A fact a source suggested is confirmed; a fact nobody has is asked.
- **"The owner said there is none"** is recorded and counts as answered. **[retro]** Where it lives, and whether
  the receptionist can say it, the owner decides with retro proposal P1, **before T203**. The retro's two
  live choices:
  - **Option C (the retro recommends it):** a separate record owned by the `brain` module, outside the snapshot
    (`onboarding`, `proposals` and `snapshots` may all import `brain`). A new tenant table, with its migration
    inside T203. The receptionist keeps saying "not known".
  - **Option D (the note's way):** a Brain fact the receptionist can say ("no, we have no website"). It needs a
    "none" on the Brain tables and a new snapshot field, so `schema_version` 2 and the side-by-side reading of
    v1 and v2, which is not built. D can be built on C later for named fields, so C is not wasted.
  Policies already work the note's way ("we take no deposit" is a `deposit` policy). The catalog fits either.
  With C, T203 is as sized here; with D, T203 grows by the snapshot version work, or that becomes its own row.

Left out of Phase 2 on purpose: the `consumer` field (one consumer today); a separate acquisition table ("skip
for now" lives on the onboarding session); scenario-based discovery and the "additional information" section
(Phase 3, with simulation and AN-3); adaptive question selection; any graph store or visualiser.

Paperwork, in T203's pull request: one ADR ("requirement catalog over the typed Brain; coverage is computed")
and an owner-approved product plan edit (SA-2, SA-5 and 12.4 wording, version bump).

### 1.2 D2 — interview first

The setup opens as a conversation, not as an upload form, and the sources are read and combined with it
afterwards (the plan's state order: discovery, then sources). Confirmed by the owner on 2026-12-04, with this
behaviour: the agent keeps back the questions a source usually answers (the list of services, prices, hours)
and asks what no source has (policies, how to speak, when to hand off). When it needs to know, it may ask at
the start whether there is a website or a price list; if the owner says there is none, it asks those
questions itself. Reason: an owner who types 14 prices and then gives a website that lists them has spent the
30 minutes twice, and every price arrives as a duplicate to review.

### 1.5 D5 — the Config screen in Phase 2

Built with what M1 owns (PP-1, PP-2): tone, reply length, greeting, languages (Hebrew, English), topics to
avoid, when to hand off. It replaces the style form of T102. What the agent suggests from the interview is a
suggestion the owner accepts or edits; what the owner types is saved at once.

Not on it until Phase 3 (T301, PP-3, BB-6) or later: what the receptionist may do, enabled workflows, outside
hours behaviour, voice, Arabic. Left out, not drawn disabled (`docs/design/README.md`). "When to hand off"
stays one text field in Phase 2 **[retro]** (P5: typed handoff rules come with T301).

### 1.7 D7 — source limits

- Websites: plain HTTP fetch of the owner's domain. No headless browser. A site that shows nothing without
  JavaScript is reported as unreadable, with the offer to upload a file.
- Files: PDF, DOCX, TXT, CSV with a text layer. A scanned or photographed price list is refused with a clear
  message. OCR stays Later (KA-10).

### 1.8 D8 — `knowledge_facts`: what the check found

- The table does not exist. T101 decided "FAQs carry the long tail until then"; snapshot v1 has no section for it.
- The retro draft found no need for it: a policy with no known topic becomes a FAQ, and the receptionist reads
  FAQs and policies alike (P4).
- Building it means a new table, a new snapshot section, and a rule for what is "long-tail" (ADR-004 already
  warns it becomes a dumping ground).

The evidence is weak, and the T108 orchestrator says so too: 18 eval cases on one salon whose data was written
to fit the model. Nothing argues for the table; nothing has tested a real salon's long tail either.

Decided (owner, 2026-12-04): not built in Phase 2. Extraction writes what fits no typed table as a FAQ
suggestion, marked "policy without a topic" when it reads like a rule. BB-3 and the 9.1 row move to Later in
the same product plan edit as D1 (T203's pull request). The trigger to build it: T212's eval report shows many
extracted facts that read badly as a question and an answer, or were dropped.

### 1.9 D9 — extraction evals

Haiku only (hard rule 7); every real run under `EVAL_BUDGET_USD`, as T108 built it; no comparison run on another
model. Thresholds for precision and recall on services, prices and hours are proposed in T206's brief from its
first baseline, approved by the owner there, and checked on the whole set in T212.

## 2. Tasks: twelve sketched, seven proposed

One row is one thing the owner can try. All seven are full track: each has a migration, a prompt, an upload or
a crawl.

| ID | What the owner can do when it is done | Was | Track | Tags | Depends on | Touches |
|---|---|---|---|---|---|---|
| T201 | **Review suggested facts.** "מוח עסקי" lists every fact with its source and status. Approve, edit then approve, reject, approve many at once. A change typed in a form is saved at once and can be undone. `make demo-proposals` puts sample suggestions in the demo salon | T201, T202 | full | `schema` `security` `ui` | The approved Phase 1 retro fixes, if any, merged (no ID yet; new IDs continue from T098) **[retro]** | `supabase/migrations`, `apps/api` (proposals, brain, snapshots), `apps/web`, `packages/api-contracts`, `packages/domain-schemas`, `tests`, `scripts`, `Makefile` |
| T203 | **Be interviewed.** Start setup, answer in Hebrew, watch the Brain fill beside the chat with a readiness number and what is still missing. Each answer is recorded and shown back with an undo. Close the browser and carry on later. Publishing warns about missing critical facts | T203, T204, T205, D1 | full | `schema` `security` `ai` `ui` | T201 | `supabase/migrations`, `apps/api` (onboarding, brain), `apps/web`, `packages/domain-schemas` (salon template), `packages/api-contracts`, `packages/eval-datasets`, `tests` |
| T206 | **Upload a price list.** From "מוח עסקי" or the setup chat. Suggestions appear with the file, the page and the quoted words; text hidden in the file cannot give orders | T206, T208, half of T210 | full | `schema` `security` `ai` `ui` | T201, T203 | `supabase` (migration, storage), `apps/api` (sources, proposals), `apps/workers`, `apps/web`, `packages/eval-datasets`, `pyproject.toml`, `tests` |
| T207 | **Have the website read.** Give the address; the agent reads the owner's domain only, says in the chat what it found, and the suggestions show the page and the quote | T207, half of T210 | full | `security` `ai` | T206 | `apps/api` (sources), `apps/workers`, `apps/web`, `packages/eval-datasets`, `scripts`, `Makefile` |
| T209 | **Settle a disagreement.** When two sources, or a source and an approved fact, differ, see both values with their quotes and pick one. The same fact found twice is shown once | T209, part of T202 | full | `ai` `ui` | T206 (T207 for the demo's case) | `apps/api` (proposals), `apps/web`, `packages/eval-datasets` |
| T211 | **Set how the receptionist speaks.** "הגדרות מזכירה" with the agent's suggestions from the interview for tone, greeting, languages, topics to avoid and when to hand off (1.5) | T211, D5 | full | `ai` `ui` | T203 | `apps/api` (onboarding, brain), `apps/web`, `packages/eval-datasets` |
| T212 | **Judge it and run the Brain demo.** `make eval` on the whole extraction and interview set against the thresholds; the review of all the phase's screens; the demo, timed against 30 minutes | T210 (thresholds), T212 | full | `ai` `owner` | all | `packages/eval-datasets`, `scripts`, `Makefile`, `docs/runbooks` |

### Why merged this way

- **T201 + T202.** A table of suggestions nobody can see is not something to try. The demo command stands in
  for the interview and the sources until they exist, as `make demo-salon` did for the forms.
- **T203 + T204 + T205 + the catalog.** A state machine, an interview with no screen and a screen with no
  interview are three halves. The biggest row; built in steps on one branch: template, catalog and coverage;
  session and states; the interview turn; the Setup screen.
- **T206 + T208.** An upload that produces nothing is not something to try. Extraction is built once here and
  T207 reuses it.
- **T210 is spread out.** The eval cases are written with the prompt they judge (product plan 12.2: "created
  before prompt tuning"): price lists in T206, websites in T207, conflicts in T209, the interview in T203. T212
  runs the whole set, as T108 did for Phase 1.
- **T209 stays its own row.** T201 already shows a suggestion that changes an existing row as before and
  after. T209 adds matching that is not exact ("תספורת גברים" and "תספורת גבר"), two sources against each
  other, and the conflict card. It can be shown on its own.
- **T207 stays its own row.** Crawling has its own security surface (SSRF) and its own thing to try.

### Order and parallel work

Migrations, one at a time: T201, then T203, then T206. T207, T209 and T211 are expected to need none
**[retro]** (P5 for T211; T209 only if T201's table already carries what a conflict needs).

T201 → T203 → T206 → T207 → T209 → T212, with T211 beside T206 or T207 if the briefs show disjoint files (the
Setup screen is the likely overlap). T209 may run beside T211.

### Notes the briefs must take in

- **T201.** ADR-022: `source` widens beyond `owner`; that also widens the snapshot's `Source` enum (a superset,
  still v1; older code cannot read a new value). Three retro proposals must be decided before this task
  **[retro]**. P4: the list of policy topics, because a suggestion carries the topic (the list grows in Python,
  no migration). P7: keep the id of the row a suggestion was applied to, and decide what `source` becomes when
  the owner edits an extracted row. P8: a suggestion keeps the date of its source, the document's date or the
  day it was read (T209 needs it). ADR-010: a suggestion that conflicts cannot be approved in
  bulk; no code path lets an extracted fact take the owner's path. The sidebar badge counts what is waiting.
- **T203.** D1, D2, D3, D6. States as product plan 8.1; code validates every move. **[retro]** P1 is decided before
  this task (1.1). P4: the catalog walks the policy topics, so it uses the list fixed before T201. P2: the
  interview asks for add-ons and extras with their price (the receptionist answered "a haircut with a blow-dry"
  wrongly in 2 of 3 eval runs, partly because the data gives the add-on no amount). Hebrew to be read by the owner: the setup agent's voice and name, and every "why we ask" text. The
  receptionist's own name is decided (T097): "המזכירה" on the owner's screens, "המזכירה הדיגיטלית" to customers.
- **T206.** `BEFORE_PILOT`: T091 (a queue timeout answers 503), T081 (the job principal may write its
  `llm_calls` row), T027 (import contracts once `sources` has real files), and T043's residual, decided again
  at the first write grant to `aibos_job`. New parser libraries for PDF and DOCX are new dependencies. Retro P2
  **[retro]**: the price condition goes in the description; an add-on or variant with its own price is its own
  service, or its amount is written in the text.
- **T207.** `BEFORE_PILOT`: T066 (stalled-job recovery before the first crawl job), and "`website` as a link" if
  the sources list shows the address as a link. The SSRF guard blocks
  localhost, so a local fake salon site for the demo and the evals needs a narrow, local-only allowance; the
  security reviewer decides its shape.
- **T209.** Which of two prices is newer **[retro]**: the Brain has no effective dates (BB-4) today, and
  retro P8 leaves a nullable `valid_from` for later. T209 compares the dates the
  suggestions and their sources carry. A missing date means the owner decides, never "newer wins". Retro P2: warn when an amount in a description differs from the price.
- **T211.** D5 and 1.5. Retro P5 **[retro]**.
- **T212.** D9. D8: the eval report counts the extracted facts that fit no typed table and shows
  where each landed (a FAQ, or dropped), so the `knowledge_facts` question is answered with numbers. The demo follows the dev plan's seven steps and product plan 3.2 step 5.

## 3. Exit criteria check

| Criterion (dev plan, Phase 2) | Delivered by |
|---|---|
| 1. Interviewed in Hebrew | T203 |
| 2. Website → suggestions with sources | T207 (on T201 and T206) |
| 3. A price list that disagrees; conflict shown and resolved | T209 (on T206 and T207) |
| 4. Bulk approve; every fact shows its source | T201 |
| 5. Publish; the playground answers from it | Exists (T102, T105); shown end to end in T212 |
| 6. Under 30 minutes of owner time | Measured in T212; D2's refinement and D3 exist for it |
| 7. Extraction thresholds; injection cases pass | Cases in T206, T207, T209; whole run in T212 |
| Product plan 3.2, step 5: preferences discovered | T211 |

No row delivers nothing a criterion needs. The Config screen is larger than criterion 5 of 3.2 strictly
requires; it is in by the owner's decision D5.

**Not in Phase 2:** `knowledge_facts` (D8), a headless browser, OCR, the enforced publish gate
(T307), the Config items of 1.5, scheduled re-reading of sources, marking a source as out of date, scenario-based
discovery.

## 4. What the owner must provide

| When | What | Cost |
|---|---|---|
| Before T201 | After the Phase 1 demo, decide retro P4 (which 2 to 4 policy topics to add), P7 and P8 | — |
| Before T203 | Decide retro P1: option C or option D (1.1) | — |
| With T203 | Approve the product plan edit (catalog; BB-3 to Later) and the catalog ADR | — |
| Each row | Approve the brief: every row is tagged `schema`, `security` or `ai` | — |
| T206 | Yes or no to write grants for the job role (ADR-020: its `llm_calls` row, the suggestions and extracted text it stores) | — |
| T206, T207 | A realistic salon price list and a website to try with, or agree to invented ones | Free |
| T203, T211 | Read the Hebrew: the setup agent's voice, the "why we ask" texts, the Config screen | — |
| T206 to T212 | Real Haiku calls in development and in eval runs, each run under `EVAL_BUDGET_USD` | Pay per use, small |
| Any time | The canvas differs from D3 (it draws an interview answer as "מוצע") and D4 (nine steps): update it or accept that the code differs | — |
| T212 | Run the demo, time it, judge it | — |

No new account, nothing paid beyond model usage.
