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
Silent in the brief, decided: no check inside `suggested` (the service validates it); `approved` needs no before or after (approving what the Brain says writes nothing); `decided_by` is free only for `superseded`; UPDATE is table-wide.
`test_brain.py` changed in one case: `'website'` is a legal source now, so the refused value is `'crawler'`.

---

## Review — one round

One heading per reviewer. The orchestrator fills Status after the fix pass (`fixed in <commit>`, `not
fixed`, `before pilot` or `dropped`).

Step 1 (the migration, `94058e0..fa099d8`) was reviewed when it was ready; the end review covers the rest.

### Step 1 · Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|

Verdict:

### Step 1 · Security — `security-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|

Verdict:

### Step 1 · QA — `qa-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|

Verdict:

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
