# T201 — Review suggested facts

| | |
|---|---|
| Phase | 2 — Setup agent and knowledge (was T201 + T202) |
| Track | `full` |
| Tags | `schema` `security` `ui` |
| Depends on | T098 (done). Holds the migration slot until it merges |
| Branch | `task/T201-review-suggested-facts` |
| Status | see `tasks/BOARD.md` |

## Brief — written by `planner`

### Goal
On "מוח עסקי" the owner sees every fact with its source and status, approves, edits or rejects what was suggested, one by one or many at once, and can undo a change they made. It delivers exit criterion 4 ("bulk-approves the rest; every approved fact shows where it came from"), and T203 to T211 write through it.

### In scope
**Table `proposals`** (module `proposals`), key `(business_id, id)`: one row per suggestion and per row an owner's save changed.

| Columns | Meaning |
|---|---|
| `kind`, `entry_id` | Brain table; the row it is about, then the row it was applied to (retro P7). No foreign key: the row may be deleted |
| `status` | `proposed`, `approved`, `rejected`, `superseded` (ADR-004), and `undone` (new) |
| `source` | `owner`, `website`, `file`, `interview` (what the setup agent infers, for T211; never what the owner said, which is `owner`) |
| `suggested` | only the fields suggested, never edited later. Null on an owner's change. It names its key (service, employee, topic, day or date, question), policies by one of the twelve topics (P4); price kind with amount, and all times of a day, go together |
| `before`, `after` | the whole entry with its `source` before and after it was applied; null = no row. Both null until applied |
| `change_id` | owner's changes only: groups the rows of one save (a week, all policies) |
| `match_key`, `source_name`, `source_place`, `quote`, `source_date` with its kind (document's date, or day read; P8), `confidence` (`high`, `check`, null) | what a person and T209 compare. `quote` may sit on an owner's row (T203 keeps the words said; nothing here sets it) |
| `created_by`, `created_at`, `decided_by`, `decided_at` | who and when |

**T209 needs no migration:** it uses `entry_id` and `match_key` (it may point them at a similar name), `source*`, `quote`, the date and `superseded`. `confidence` is a hint: shown, never read by a rule. T206's own migration adds the link to its document and D8's "policy without a topic" mark.
**Routes** under `/v1/businesses/{business_id}`: the Brain write routes keep their address, body, answer and operation id, but move to `proposals` (only it may write the Brain). New: `GET /proposals` (waiting, the origin of approved facts, the last owner changes), `GET /proposals/count`, `POST /proposals/{id}/approve`, `…/approve/<kind>` (edited; plain `*Data` body, one per kind, so a 422 names the field as today), `…/reject`, `POST /proposals/bulk-approve`, `POST /brain/changes/{change_id}/undo`. No route creates a suggestion.
**Screens, command, ADR-024** (this table and its rules; dated notes in ADR-004, 010, 022): below.

### Decisions (approving the brief approves them)
1. **`source` on a Brain row says who stands behind its present values.** Approved as suggested → the suggestion's source. Edited while approving, or any later owner save that changes the row → `owner`; the suggestion with its quote stays readable from the row ("נערך על ידכם, במקור מהאתר"). A save that changes nothing keeps the source.
2. **Undo** covers every owner save since T201: add, edit, delete of an entry, contact, preferences, and the whole week or all policies as one unit. It puts back every row of that `change_id` exactly (same id, same earlier `source`), or nothing. It works while each row still is what the change left; otherwise 409 and the screen says it changed again. No time limit and no step count: undoing the newest makes the one before it undoable. An undo is not itself undone. Owner and administrator may undo either's change. It touches the draft only: an undone published change reaches customers at the next publish. Approvals and rejections have no undo (edit, delete or type the fact). T203 reuses the same function and route.
3. **The target is found live**, at reading and at approving: `entry_id` if the row exists, else the same exact key, else a new row. On an existing row only the suggested non-key fields change, so approving never renames and never empties a field the source did not mention.
4. **Not in bulk**, computed and never stored: it replaces a known value; another open suggestion with the same key has a different value; its row was deleted since; the result would not be a valid entry (then only "edit and approve" works; as it is, 409 `proposal_incomplete`). Each of these is decided alone, with before and after shown. Filling a "not known" field is not a conflict. Approving what the Brain already says writes nothing to the row and keeps its source. Exact keys only: similar names, merging one fact found twice and the pick-one card are T209.
5. **Superseding:** a new suggestion closes an older open one only when it comes from the same place (`source`, name and page), has the same key and covers the same fields. ADR-004 says "any", which would hide the disagreement ADR-010 wants shown.
6. **Meanwhile.** Row edited: the suggestion stays and shows the new "before"; approve, edited or not, sends the `updated_at` it was shown, and a different one is 409 `proposal_changed`, nothing written. Row deleted: it says so, and approving alone adds it again. Decided in another tab: 409 `proposal_decided`; the screen says it was already handled and redraws, not an error. Every decision takes the Brain's write lock and re-reads.
7. **An extracted fact cannot take the owner's path.** (a) Three files: `suggest` (writes the literal `proposed`; its type has no `owner` and no status), `owner`, `review`; the Brain's write functions leave `brain.service` for a file of their own. (b) Import contracts: only `proposals` imports the Brain's write file; `sources` and `aibos_workers` cannot reach `owner`, `review` or that file, even indirectly. (c) Checks: `owner` is only `approved` or `undone`, any other source always has `suggested` and is never `undone`, and `approved` needs `decided_by`, which a job (no user) does not have.
8. **Roles as T102:** owner and administrator approve, edit, reject, bulk approve, undo; operator and viewer see all of it and get 403; only the owner publishes.
9. **Addresses stay `/details…`**, so every old link works; only the name and the first page change. Rejected: `/brain` with redirects, for no gain. `/details` becomes "המוח העסקי": live version and publish button on top as now (until T307), waiting suggestions, then every fact by section with its source and a link to its form. `/details/<section>`, `/new` and `/<entry>` stay the edit forms, the style form too (until T211). New: `/details/suggestions/<id>`, the suggestion beside its prefilled form.
10. **Snapshots stay version 1.** `Source` gains the three values, the schema file is regenerated, `snapshot-v1.frozen.json` and every stored version keep their bytes and hash. Code older than T201 cannot read a Brain row or version with a new value: nothing is deployed, and other worktrees bring `main` in.

### Out of scope
- T203: interview, readiness, missing facts, "owner said none". T206/T207: producing suggestions, uploads, sources, a cap on open ones, re-suggesting what was rejected, any `aibos_job` grant. T209: see 4. T211: style screen. T307: publish screen, diff, gates.
- From the Knowledge screen: "ייבוא מקור", sources panel and count, conflict card and count, search, "הוחלף בגרסה". History of rejected suggestions, expected-version checks on plain forms (`BEFORE_PILOT`), backfilling rows for facts that exist today (they show "אתם", with no undo).

### Steps (each a commit with its checks green, each for one fresh builder)
1. **Migration**: `proposals` (select, insert, update; no delete, no job grant), wider `source` checks on the seven tables, ADR-024, registry, self-check. Reviewed by the panel when ready.
2. **Owner path and undo (API)**: Brain writes through `proposals`, undo, import contracts, snapshot `Source`, `demo_salon.py` on the new functions.
3. **Suggestions (API)**: suggest, read with conflicts, approve, edited approve, reject, bulk, count.
4. **`make demo-proposals`** and its reviewed Hebrew data file.
5. **Screen, facts**: "מוח עסקי", sources, sidebar name and badge, undo.
6. **Screen, review**: approve, edit, reject, bulk; e2e, docs, screenshots, one `make verify`.

### Acceptance criteria
I = integration on a throwaway database, T = tenant isolation, U = unit, E = e2e, V = verifier looks.
1. `proposals` passes the matrix and self-check with RLS forced, and DELETE is refused; every check in 7c refuses a direct insert and update. Existing rows and the seven tables are otherwise untouched. [T, I]
2. Every T102 route answers as before (in its tests only import and patch paths change, no expectation) and leaves one `proposals` row per changed row, approved, by the caller, in the same transaction as the audit event; no change, no row; a failing audit write keeps nothing. [I]
3. Undo, for an edit, add, delete, contact, the week and the policies: the Brain compiles to the same bytes as before the change. Changed again, name taken, list full, already undone: 409 `undo_refused`, nothing written. Two edits are undone newest first. After a publish the live version is unchanged. [I]
4. A suggestion of each kind from each source leaves the Brain and the next snapshot byte-identical. Unknown field, unknown topic, `owner`, bad value: refused. Equal to the Brain, or to an open one from the same place: nothing is added. [I, U]
5. Approve writes row, proposal, `brain_entry.*` and `proposal.approved` together or not at all; payloads hold codes only. `source`, `entry_id`, `before` and `after` are as decisions 1 to 3 say, for a new row, a filled field, a replaced value and an edited approval. [I]
6. Each case of decisions 4, 5 and 6 has a test, with two real transactions for two approvals at once (one applies) and approve against edit. [I]
7. Bulk: 100 ids in one call finish inside the transaction limit. What may not go in bulk stays open with its reason, the rest is approved. An id that is foreign or missing: the same 404, nothing written. Over 100 or empty: 422. [I, T]
8. Planted imports of `owner`, `review` or the Brain's write file from `sources` and from the worker each break a contract, also through `suggest`; so does `snapshots` importing the write file. [U]
9. Roles as decision 8 on every new route, stranger 404, signed out 401; the route walk covers every new id, bulk's list included. [I, T]
10. The frozen version 1 document still reads unchanged; a document with `website` validates and its schema file is current; the recorded chats replay unchanged. [U, I]
11. `make demo-proposals` adds about 12 suggestions from a sample website and price list: at least six fit for bulk, one replaced price, two sources that differ, one filled field, two new policy topics, one staff, one FAQ, one date. It never edits the Brain or publishes. Twice: open ones are not doubled, those in the Brain are skipped, rejected ones come back; it prints the counts and the address. No salon: says `make demo-salon`, exit 1. Not local: the same refusal as the others, before anything is sent, exit 2. [I, V]
12. `make demo` and `make demo-salon` run twice still write nothing, with suggestions open. `make demo-versions` still ends with the Brain equal to the live version, also when its service came from a suggestion (it puts back by undo). The sample leaves that service, refunds and hair extensions alone (the demo guide and evals use them). [I]
13. In Hebrew the owner opens "מוח עסקי", sees before and after of a changed price, approves it, edits one and approves, rejects one, approves a whole group, publishes, and the badge falls to what is left; a reload shows the same. [E]
14. Waiting facts are grouped: prices, hours, policies (marked critical), then the rest, each with a count and "select all" that takes only what bulk may take. Each shows value, source name and place, date, quote, confidence and status. [U, V]
15. Every Brain row is on the page with its source; an approved one opens its quote. A section with nothing says so and links to its form. After a save or delete the page offers the undo; the last five changes are on the first page; the delete dialog no longer says it is final. [E, U]
16. Nothing waiting, API down on load, a refused action (409, 403, 503): a clear state, no lost typing, focus on the message. A failed count shows no badge and breaks no page. Viewer: no controls, no badge. [U]
17. 375 px and 1280 px, keyboard only, `he` and `en`: no sideways scroll, every checkbox and button has a name. A quote with HTML, a link or direction marks shows as plain text. [E for width, U, V]

### Files likely touched
- `supabase/migrations/<new>_proposals.sql`; `apps/api/src/aibos_api/modules/{proposals,brain,snapshots,audit}/`, `app.py`, `core/errors.py`, `apps/api/tests/`; root `pyproject.toml` (contracts; `test_import_boundaries.py` pins their number)
- `tests/integration/`, `tests/tenant-isolation/`, `tests/e2e/`, `tests/support/`; `packages/{api-contracts,domain-schemas}`; `scripts/demo_salon.py`, `Makefile`
- `apps/web/src/app/[locale]/businesses/[id]/`, `src/{api,business,components}/`, `messages/{he,en}.json`, `packages/ui` (checkbox)
- `docs/architecture/overview.md` (§3, invariant 5), ADRs, `docs/design/README.md` (Layout, screen 3), `docs/runbooks/` (short guide), READMEs of `apps/{api,web}`, `CLAUDE.md` (command)

### Tests
Each behaviour once, at the layer marked. No model call, so no replay or eval is new. E2e gets its suggestions from a helper in `tests/e2e/support` that calls `suggest` as the signed-up person: no test-only route, and `admin-sql.ts` stays for cleanup and counts; at most two new sign-ups.

### Review panel
`reviewer` (always) · `security-reviewer`: new tenant table, the trust boundary of decision 7, web text on screen · `qa-reviewer`: `schema`, `security`; races, undo and contracts need tests that can fail · `ux-reviewer`: `ui`; the phase's main screen. Then `verifier`. Not `eval-engineer`: no prompt.

### Risks, invariants and what to read first
- Invariants 1, 2, 4, 5, 6, 10, 13, 14 (overview §6). Riskiest: step 2 moves every Brain write; what T102's route tests expect must not change.
- **Never apply the migration to the shared stack.** `absent_on={"real"}` until the orchestrator's window; until then every Brain save on the shared stack fails for this branch, so `make e2e` and the demo run only in CI (a draft pull request after step 2) or in the window.
- A user transaction has 3 s per statement and about 4 s in all. Never commit in a service. No Brain text or quote in a log or audit payload.
- Read: `.claude/rules/{api,database,web}.md`, the `db-migration` skill, `docs/process/gotchas.md`, `docs/plan/phase-2-plan.md` §1 and T201's notes, ADR-004, 010, 019, 022, `docs/references/import-linter.md`, docstrings of `brain/service.py` and `demo_salon.py`, `docs/design/README.md` with `screens/Knowledge.dc.html`.

### Questions for the owner
1. Undoing a deletion means its text must be kept, and rejected suggestions are kept too. Is that fine until we decide, before real customers, how long to keep such text? **Recommended: yes.** Work can start; a "no" only takes undo away from deletions.
2. The new Hebrew and the sample suggestions are drafts to read when the screen is ready. Nothing waits for it.

### Owner approval
Needed: yes (`schema`, `security`; decisions 1 to 10) · Given on: 2026-12-04, question 1 included as recommended ("build it in a sub session")

---

## Build log — written by `builder`

What was built · decisions and deviations from the brief · commands run and their result lines · not
done and open questions.

**Step 1 (migration).** `20261204120000_proposals.sql`, ADR-024, registry entry (`absent_on={"real"}`) and `tests/integration/test_proposals.py`: each check by name, INSERT and UPDATE, as the signed-in owner; the worst entry fits; the seven `source` checks; old rows survive.
Silent in the brief, decided: no check inside `suggested` (the service validates it); an approved owner row has `before` or `after`, an approved suggestion has `after` (approving what the Brain says records the entry as both); an applied row has `entry_id` except for the two one-row kinds; `decided_by` is free only for `superseded`; UPDATE is table-wide (a CHECK cannot see the old row; ADR-024). Review fix pass: see the Step 1 tables.
`test_brain.py` changed in one case: `'website'` is a legal source now, so the refused value is `'crawler'`.

**Step 2 (owner path, undo).** `brain/writes.py` (every write, `source` required), `proposals/{owner,entries,router}.py`, contracts `brain-writes` and `owner-path` (19 in all; `review` and `suggest` join in step 3, a contract cannot name a missing file), `POST /brain/changes/{change_id}/undo` (204), `demo_salon.py` puts back by undo, after a killed run too. T102's tests: import and patch paths only.
Decided: `before`/`after` hold `updated_at` too (not compared); the undo's event is `brain_change.undone`; the two one-row kinds have their kind as `match_key`; a key is cut at 600; a deleted row that comes back has a new `created_at`.
Outside the list: `apps/web/src/chat/failure.ts` (its table names every error code). One anchor of `test_import_boundaries.py` was stale since step 1's overview edit.
Results: `make integration` is RED on this laptop: 1448 passed, 2 skipped, 26 failed, all in `test_evals.py`, which makes the demo salon on the shared stack (no `proposals` there until the window; CI has not run it yet); tenant isolation 768 passed, 32 skipped (all `proposals` on `real`, as declared; 17 are Brain write routes); `make test` 1557 + 2496 web passed; lint, typecheck, imports, contract-check, llm-replay pass. All twelve longest policies: save 0.09 s, undo 0.04 s. `make e2e` and the demo commands need the window.

**Step 3 (suggestions, API).** `proposals/{suggest,review,rules,schemas}.py`, the new routes in `router.py`, `owner-path` now also guards `review` and holds for `suggest`. `rules.foresee` is the one function the read, the approval and bulk ask.
Decided: the target is `entry_id`, else the same `match_key` (words, not letters); several with one name: none is taken, it is a new entry decided alone (block `several_entries`); a dated day moved to another date is not the day of the fact. `seen_updated_at` is a required query parameter, `none` for "there was no entry". An edit equal to the suggestion as applied keeps its source. Two values of one page in one call both wait; superseding needs exactly the same fields. Undone changes leave the last-five list.
For T206: `suggest` asks for no user outside the role `authenticated`; its docstring lists the grants. Not bounded until T206's cap: bulk and `suggest` read all the open ones of the kinds they touch (the list reads 200).
Results: `make test` 1611 + 2496 web passed; `make integration` 1473 passed, 26 failed, all `test_evals.py` (no `proposals` on this laptop's stack); tenant isolation: 769 passed, every throwaway case among them, and 55 `real` cases fail for the same reason; lint, typecheck, imports (19 kept), contract-check pass. 100 in one bulk call with 195 waiting: 0.28 s. Sixteen faults planted in `review` and `suggest` each turned a test red. Not run (need the window): `make e2e`, `make demo*`.

**Step 4 (`make demo-proposals`).** A fourth command of `scripts/demo_salon.py`, data in `demo-suggestions.he.json` (12: nine fit for bulk, a replaced price, two that differ); `suggest` as the demo user, never `make demo-salon`'s account. The address printed is `/businesses/<id>/details` (Hebrew has no prefix, `localePrefix: as-needed`). Decided: the dated day is the fixed erev Yom Kippur 2027-10-10 (a computed date would add a new suggestion on each day it runs); "read" sources carry the day it ran.
Results: unit `test_demo_suggestions.py` (cases computed with `rules`; five planted faults each turned it red), integration `test_demo_salon.py` 26 passed on a throwaway database; `make demo*` and `make e2e` need the window.

**Step 5 (screen, facts).** "מוח עסקי": the facts (`brain-facts.tsx`), sources and quotes, the last changes, the badge, undo on the page a save ends on. A save's change is found by reading the changes before and after it: the one that is new, by this person and of what was saved; none or two, no offer. Over the redirect it goes in a one-page cookie that the page deletes.
Decided: the count waits 2 s at most; `/proposals` down shows the facts with a note; a viewer sees the changes without buttons; undo messages take the focus and are no live region; a form shows what is stored after its undo. Outside the list: none.
Results: `make lint`, `typecheck`, `build` pass; `make test` 1625 + 2608 web passed. `details.spec.ts` and `details-refusals.spec.ts` passed in Chromium against a throwaway fake of Auth and the API (not the real ones; CI does that), and the screens were looked at on it at 375 and 1280 px, `he` and `en`.
Not here: opening a quote in e2e needs an approved suggestion (step 6's helper).

**Step 6 (screen, review).** Suggestions by group on "מוח עסקי": approve, reject, bulk, and `/details/suggestions/<id>` beside its form. `suggestions.spec.ts` with a helper that calls `suggest` (one sign-up).
Decided: "prices" is what states a price; prices, hours and policies are all marked (ADR-010); replacing a known value is also "סתירה"; at most 100 can be chosen; one decision runs at a time and its message takes the focus where the suggestion was. Outside the list: `docs/process/testing.md`.
Deviation: the API has no read of one suggestion, so an id that is unknown, foreign or decided gives one page, "not waiting any more" (200); only a malformed one is a 404.
Results: `make verify` is RED on this laptop, at integration: 1476 passed, 26 failed, all `test_evals.py` (no `proposals` on the shared stack); the stages before it pass (`make test` 1625 + 2705 web). Alone: tenant isolation 769 passed, 55 failed for the same reason; contract-check, llm-replay, build pass. The three specs of these pages passed in Chromium on this branch's real API and migrations, on a throwaway database with only Auth faked. Not run (need the window or CI): `make e2e`, `make demo*`.

---

## Review — one round

One heading per reviewer. The orchestrator fills Status after the fix pass (`fixed in <commit>`, `not
fixed`, `before pilot` or `dropped`).

Step 1 (the migration, `94058e0..fa099d8`) was reviewed when it was ready; the end review covers the rest.

### Step 1 · Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| C1 | minor | `20261204120000_proposals.sql:142` (`proposals_applied_check`), `test_proposals.py:533` | Two shapes of `before`/`after` that the brief rules out are taken. An owner's row with neither (a save that changed nothing leaves no row; undo would have nothing to put back). An approved suggestion with `before` and no `after`, which says that approving deleted the row (decision 3: approving only sets fields); the test `approved_deleted_row` pins it as legal. One more check closes both: an owner's row has at least one of the two; any other row has `after` whenever it has `before`. No legal state is lost (add, edit, delete, undone, approved with nothing written). Later it costs a migration | Insert `owner`/`approved` with both null: accepted. Insert `website`/`approved` with `before = '{}'`, `after` null: accepted | fixed in cb9ea73 |
| C2 | minor | `20261204120000_proposals.sql:74` (`entry_id`) | An applied row may lack the id of its row. For the five kinds with an id, an `approved` or `undone` row always has one ("the row it was applied to", retro P7), and the two one-row kinds never do. Without it the Brain row cannot find its origin or quote, and nothing fails. A check can say it: one-row kind means null, another kind that is `approved` or `undone` means not null. The `owner` and `approved` bases of the test and the registry's inserts are such rows (`service`, no `entry_id`) and need an id then | Insert `owner`/`approved`/`service` with `entry_id` null: accepted | fixed in cb9ea73 |
| C3 | minor | `20261204120000_proposals.sql:24`, `ADR-024:26` and `:45`, the note in ADR-010 | "`approved` names `decided_by`: a job has no user, so it cannot write one" is not true of the check. `decided_by` is any uuid, with no foreign key and nothing tied to the caller. Today a job is stopped by having no grant; from T206 on it is stopped only by T206's policy. Say so where T206 will read it: its `aibos_job` policy must itself hold `source <> 'owner'`, `status in ('proposed', 'superseded')` and `decided_by is null` in `with check`. No change to the table is needed | With no user in the session, insert `owner`/`approved` with `decided_by = gen_random_uuid()`: all checks pass | fixed in cb9ea73 |
| C4 | minor | `20261204120000_proposals.sql:114`, `proposals_owner_recent_idx` | `created_at` defaults to `now()`, the start of the transaction, which is before the Brain's write lock is taken. Two changes in one transaction tie (T203 records several facts of one message), and of two saves at once the one that waited for the lock can carry the earlier time. "The last five changes" and "undo the newest first" then offer a change that answers 409. Either the default is `clock_timestamp()`, or step 2 writes the time itself after the lock and once per `change_id` (the INSERT grant allows it, so no migration is needed). Decide it now | Two owner rows with two `change_id`s in one transaction, 0.1 s apart: one distinct `created_at` | fixed in cb9ea73 |
| C5 | minor | `20261204120000_proposals.sql:91` (`match_key`) | The key is "normalised by the service" and its bound, 300, is exactly the length of the longest key, a FAQ question. Normalising can lengthen text (NFC splits the pointed Hebrew presentation forms, lower-casing some letters doubles them), and any prefix does too. The result is a raw 23514, a 500, and T209 has no migration to widen it. 600 still fits the index | `match_key = normalize(repeat(U&'\FB2A', 200), NFC)`: 200 characters in, refused by the check | fixed in cb9ea73 |

Verdict: `ready`. 0 blockers, 0 majors, 5 minors. C1, C2 and C5 are cheap only before the file merges.
Checked: every state of decisions 1 to 7 against the checks (undo of add, edit, delete, a one-row kind, a set; approve as new, filled, replaced, edited, nothing written; superseded by a person and by a job), and what T203, T206, T209 and T211 need: none is blocked. The seven `source` checks on a database with rows, the lock order against `read_brain`, the JSON bound. `test_proposals.py`: 187 passed.

### Step 1 · Security — `security-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| S1 | minor | `…_proposals.sql:126` (and comment 3), `ADR-024` lines 26, 44-45 | "A job has no user, so it cannot write `approved`" is not what the check says: `decided_by` is any uuid, no link to the caller. No path today (no job grant). But T206 adding a plain `grant insert` with the only job policy the self-check (T5) accepts opens the owner's path, and the ADR tells it that is safe. Fix: ADR and comment say the job's INSERT must be a **column** grant without `status`, `change_id`, `decided_by`, `decided_at`, `before`, `after`, and no UPDATE of them; give `status` `default 'proposed'` now so that grant works. Drop "even through raw SQL" | Throwaway db, that grant and policy added: `aibos_job` inserted `owner`/`approved` with a random `decided_by`, and approved a `website` row by UPDATE | fixed in cb9ea73 |
| S2 | minor | `…_proposals.sql:17-18, 22-28, 203` | The checks hold for each row, not for the change: one UPDATE that sets `source`, `suggested`, `change_id`, `status` and the decider turns an open website suggestion into an owner's approved change, and `suggested` and `quote` can be rewritten. Only the API's own SQL could do it (PostgREST is off). Fix: either UPDATE on the columns a decision needs (not `source`, `suggested`, `kind`, `change_id`, `created_*`, the keys), or keep the table-wide grant ADR-024 chose and say this plainly in ADR and comment; then step 3 never puts those columns in a SET | As the signed-in member: `update … set source='owner', suggested=null, change_id=gen_random_uuid(), status='approved', decided_by=<random>, decided_at=now()` returned `owner, approved` | kept, see ADR-024 |
| S3 | minor | `…_proposals.sql:77-79, 124` | "Any other source always has `suggested`" is met by `'{}'`: a website row can be approved having suggested nothing. Every legal suggestion names at least one field. Fix: `and suggested <> '{}'::jsonb` in `proposals_suggested_json_check`; `an_empty_suggestion_object` moves to the refused cases | Insert `website`, `approved`, `suggested '{}'`: taken | fixed in cb9ea73 |
| S4 | note | `…_proposals.sql:114, 116` | `created_at` and `decided_at` take `infinity`, which the driver cannot read (`DataError`), as `source_date` is guarded against; so does a JSON number such as `1e5000` (`ValueError`). Own business only, and only by raw SQL (the API writes `now()` and JSON from Python) | Insert, then select | fixed in cb9ea73 |
| S5 | note, step 2 | the seven Brain tables | `source` keeps `default 'owner'`, and `brain/service.py`'s INSERT does not name it: an apply that forgets it files a website fact as the owner's. The write file must take `source` as a required argument and name it on every INSERT and UPDATE | `insert into services (business_id, name)` returned `owner` | for step 2 |

Tested on a throwaway database: B's insert into A's business and into one that does not exist get the same RLS refusal; RLS on and forced; the ACL is `authenticated=arw` only; NULL and JSON `null` do not pass a 7c check. `test_proposals.py` 187 passed; `tests/tenant-isolation` 783 passed, 15 skipped (all `proposals` on `real`, as declared). The registry entry runs the granted UPDATE branch, the refused DELETE, the id probe and the job cases on the throwaway target, and the self-check pins policy shape, key and grants.

Verdict: ready. 0 blockers, 0 majors, 3 minors (S1 to S3 are cheap now, and a new migration after the merge), 2 notes.

### Step 1 · QA — `qa-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | minor | `tests/integration/test_proposals.py:239-246`, migration `proposals_*_json_check` | The 32,768 bound is in BYTES (`octet_length`) but every oversize case is ASCII, so a check loosened to `char_length` stays green. A Hebrew or emoji payload could then be 2 to 4 times the bound. | In a copy, change `octet_length(suggested::text) <= 32768` to `char_length(...)`: all 187 tests pass. Add an over-bound case of multi-byte text (for example 10,000 x `"שלום"`, under 32,768 characters and over 32,768 bytes) for the three columns. | fixed in cb9ea73 |
| 2 | minor | `test_proposals.py:393-413` (`proposals_applied_check`) | Only 4 of the 6 refused combinations exist: proposed x before, proposed x after, rejected x before, superseded x after. `rejected` with `after` and `superseded` with `before` are never tried, so the check can be loosened for those two statuses unseen. | Copy: `(before is null and (after is null or status = 'rejected'))` and, separately, `((before is null or status = 'superseded') and after is null)`: both leave 187 green. Loop the two columns over the three statuses. | fixed in cb9ea73 |
| 3 | minor | `test_proposals.py:459-477` (the four text checks) | Whitespace is only ever a space or a line break. Trimmed and "not blank" are claimed for any whitespace, but a leading or trailing tab, a no-break space (U+00A0) and a trailing `\n` are never offered. A one-character legal value is not offered either (the `?` group). | Copy: `source_place ~ '^[^ ]([^\r\n]*[^ ])?$'` leaves 187 green. Add `"\tx"`, `"x\t"`, `" x"` and `"x\n"` to `bad`, and one single-character value to the accepted rows. | fixed in cb9ea73 |
| 4 | minor | `test_proposals.py:798-799` (`test_rows_that_exist_before_the_migration_are_the_same_after_it`) | "Every migration but this one" copies the migrations that sort AFTER it too. T206 and later add a migration that refers to `proposals`; then the "before" database fails to build and this test errors for a reason that has nothing to do with the rows. | Copy a later migration with `alter table public.proposals add column x int` next to the others and run the file: the test errors at build time. Copy only files whose name sorts before `MIGRATION.name`. | fixed in cb9ea73 |
| 5 | minor | `test_proposals.py:791-821`, criterion 1 ("the seven tables otherwise untouched") | Proved for the ROWS only (an md5 of each row). Nothing compares the tables' own definitions (columns, other constraints, indexes, policies) before and after, and nothing shows that deleting a business removes its proposals, the one legal way a proposal goes (decision 2); the teardown deletes businesses when no proposal is left, so a lost `on delete cascade` would not show. Other suites cover the grants, policies and the other checks indirectly, so this is the weakest link and not a hole. | Copy: also `alter table public.faqs drop constraint faqs_answer_check` (the existing `test_brain.py` catches that one), then a harmless `alter table public.services add column x int` (nothing catches it). Compare `pg_get_constraintdef` and `pg_attribute` of the seven tables before and after, and delete a business that holds a proposal and count. | fixed in cb9ea73 |
| 6 | note | `tests/integration/test_proposals.py`, migration `created_by`, `decided_by` | No test, and no check, ties `decided_by` or `created_by` to the caller: a member can write another user's id into either. Decision 7c rests on "approved names a decider", which any uuid satisfies. Fine while no job has a grant; the security reviewer owns whether it should be pinned (either way, a test should say it). | Insert as the owner with `decided_by = <another user's id>`: accepted. | note (a test and the migration comment say it) |

What I checked and found sound. The file runs in `make integration` (group `rest`, the whole directory minus the two named sets; `make integration` runs mypy first and that passes), and the proposals cases run in the `tenant-isolation` stage on the throwaway database: 187 passed, 0 skipped here; `tenant-isolation -k proposals` 15 passed and 15 skipped, all skips being the registry's declared `absent_on real`. Every refusal is read back as SQLSTATE plus the constraint name, and an UPDATE case also checks the row's md5 is unchanged, so no case passes for another's reason. I broke the migration in a copy outside the worktree and each of these went red: owner `rejected` allowed, `undone` allowed for a second source, `superseded` freed from the decider rule, applied check without `after`, bound raised to 65,536 and lowered to 14,000 (so the worst-entry test builds real 14 KB entries), `suggested` allowed as an array, `proposed` allowed a decider, a single-char text regex, a quote without line breaks, DELETE granted, `anon` granted SELECT, `force row level security` removed, `with check (true)` on UPDATE, `using (true)` on SELECT, primary key without `business_id`. The legal states are proven by INSERT (all kinds x three sources, every status, both job and person superseding, the limits and edge dates) and by UPDATE (approve, point at another entry, undo). DELETE is refused with 42501 and the row stays. The seven `source` checks have INSERT and UPDATE cases for four legal sources, six illegal ones and NULL, by constraint name. Nothing in the 821 lines tests the test; the helpers (`Refused`, `insert`, `update`) drive the cases and are not asserted on. The three stages that need the migrated shared stack (`make e2e`, `make demo*`) were not run: they need the window.

Verdict: ready. No blocker and no major. Five minors (1 to 5) and one note are cheap to fold into step 2's first commit; none is a reason to hold step 1.

### End · Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|

Verdict:

### End · Security — `security-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|

Verdict:

### End · QA — `qa-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|

Verdict:

### End · UI/UX — `ux-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|

Verdict:

---

## Verification — written by `verifier` (full track only)

Per acceptance criterion: the command or steps, and the output lines that prove it.

---

## Outcome — written by the orchestrator

- Pull request:
- Added to `BEFORE_PILOT.md`:
- Docs, rules or skills changed because of what we learned:
