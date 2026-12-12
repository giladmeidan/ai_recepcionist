# ADR-024: Proposals: one table for suggestions and the owner's changes

## Status

Accepted, 4 December 2026 (approved with the T201 brief). Builds on ADR-004 and ADR-010 (which carry a dated note) and
ADR-022 (the Brain's `source` widens, as it said it would; note there).

T203, 6 December 2026 (ADR-025): the "Revisit when" about T203 is answered. T203 adds no second write path: the
interview writes what the owner said through `proposals/owner.py` (`say_facts`, the quote kept on each row, decision 6)
and what it inferred through `proposals/suggest.py` from `onboarding/inferred.py`, which joins the `owner-path` contract.
The one exception is the "owner said none" record (`brain_nones`): written and undone through `proposals/owner.py` with
an audit event each way, it leaves no `proposals` row (ADR-025, decision 4).

T209, 8 December 2026 (settling a disagreement; no migration, as decision 6 said). (a) **Link**: `POST /proposals/{id}/link`
(owner and administrator; one open suggestion of a service or an employee; body `entry_id` or `proposal_id`) moves the
suggestion's `entry_id` and `match_key` onto that entry, or onto the other suggestion's key, with the audit action
`proposal.linked`. It is the only place a near name becomes a target (decision 10 stands: an approval never renames, and
`rules.target` never uses near names); "not the same" stores nothing. (b) **Settle**: approve, approve edited and reject take
`also_close` (the ids of the set's other suggestions the person was shown, at most 50). In one transaction the chosen is
applied as before, then each other is approved with no change when the Brain now says all of it, else marked
`rejected` by the person, never `superseded` (the owner's answer to the brief's Q2, 2026-12-08: this note replaces the
guess "marks `superseded`" in decision 6). So reading the same old file again does not raise the same disagreement, as a
rejected value is not suggested again from a file or a website (ADR-026). Each row has its audit event naming the chosen
(`chosen`, or `none` when the Brain's value was kept; that check sends the entry's `updated_at`). (c) **Duplicates and near
names are computed live, never stored** (`proposals/rules.py`, `similar.py`): open suggestions about the same key or entry
with the same fields and values list each other in `same_as` and are one line, decided together; a service or employee
suggestion with no entry of its exact name lists the entries and other suggestions whose name is near its own in `similar`,
and is never in bulk (`similar_name`). The model matches no names (a page's text could steer which entry a fact is about):
what code misses ("צבע שורשים" and "צביעת שורשים") is counted by `make eval EVAL_ARGS="--set conflicts"` for T212.

T206, 6 December 2026 (ADR-026): the job's grants the note in Decision 3's migration promised are in `20261206100000_knowledge_sources.sql`: INSERT of named columns (no `status`, `created_by`, `decided_by`, `before`, `after`), UPDATE of `status` and `decided_at` only, SELECT; and `proposals.note`. The job's two policies are narrower than ADR-020's one shape (ADR-026 decision 4): INSERT only from `file` or `website`, `proposed`, no person; UPDATE only of an open such row, only to `superseded`. `owner` as a source is also impossible by the checks (a row that is not `approved` or `undone`). The job's `created_by` default is `auth.uid()` spelled with `pg_catalog` names.

T231, 12 December 2026 (ADR-035, proposed): Setup Agent v2 adds one caller of `proposals/review.py` `approve`, `onboarding/confirm.py` (rule C), always with no edit and an empty `settle`, so the approved row keeps the suggestion's source. A new `protected` import contract (`review-importers`) names `proposals` and `onboarding.confirm` as the only importers of `review`, as `brain-writes` does for the Brain's writes; the reply stage (`onboarding/reply.py`) joins `owner-path` and cannot import it. Decision 8 stands: an approval from the chat has no undo (ADR-035 OD-11). The split of the owner's path (`owner.py`) and review (`review.py`) is unchanged; the interview path still cannot reach `owner.py` with an inferred value.

## Context

T201 lets the owner review what the setup agent suggests and see where every fact came from. Suggestions come from a
website, a file or the interview (T206 to T211); the owner's own saves must leave the same kind of row, so the Brain
can say who stands behind a fact and a change can be undone. A model's output must never take the owner's path
(ADR-010). The checks live in the database because the service is the only other guard.

## Decision

1. **One table, `proposals`**, key `(business_id, id)`, RLS enabled and forced (ADR-019). One row per suggestion and one
   per Brain row an owner's save changed. `kind` is the Brain's `EntryKind`; `entry_id` is the row it was applied to,
   with no foreign key (the row may be deleted). `status` is `proposed`, `approved`, `rejected`, `superseded` or `undone`.
2. **`source` is `owner`, `website`, `file` or `interview`.** `interview` is what the setup agent infers, never what the
   owner said (that is `owner`). The seven Brain tables take the same four. A Brain row's `source` says who stands behind
   its present values: the suggestion's source when approved as suggested, `owner` once an owner edits or saves it. The
   suggestion and its quote stay readable from the row.
3. **An extracted fact cannot take the owner's path, by checks that hold for INSERT and UPDATE alike.** `owner` is only
   `approved` or `undone`; any other source always has `suggested` (an owner's row never has one) and is never `undone`;
   `approved` needs `decided_by`; `change_id` is on an owner's row and only there. A decision has its time and, but
   for `superseded`, a person; a proposed row has neither. `before` and `after` are empty until a row is approved;
   then an owner's row has at least one and an approved suggestion has `after`; an approved or undone row of a kind
   with ids has `entry_id`, the two one-row kinds never. A check never passes on NULL. **The check takes any uuid in
   `decided_by`**, so it stops a job that has no user only together with the grant: T206's `aibos_job` policy and
   column grant must themselves require status `proposed` (it is the column's default), a source that is not `owner`,
   and no `decided_by`, `change_id`, `before` or `after` (and the `superseded` case, if a job needs it).
4. **Never deleted.** `authenticated` holds SELECT, INSERT and UPDATE; no DELETE grant or policy. Nothing for `anon`,
   `aibos_job` or the service role: a job that writes suggestions gets its grant in its own task (ADR-020).
5. **`before` and `after`** hold the whole entry with its `source`; NULL `before` is a new row, NULL `after` a deleted
   one. `suggested` holds only the fields suggested and is never edited later. All three are JSON objects of at most
   32,768 bytes and not empty, about twice the largest legal entry; texts are trimmed, not blank and bounded
   (`match_key` 600, twice the longest key, as normalising can lengthen it). `created_at` is `clock_timestamp()`, so
   the order of saves is the order of their locks.
6. **`match_key`, `source_name`, `source_place`, `quote`, `source_date` and its kind** (`document` or `read`, retro P8),
   and a `confidence` hint (`high`, `check`, never read by a rule) are what a person and T209 compare. T209 needs no
   migration: it moves `entry_id` and `match_key` and marks `superseded`. `quote` may sit on an owner's row (T203).
7. **A new suggestion closes an older open one only from the same place** (source, name, page), with the same key and the
   same fields, not "any" (ADR-004): the rule would hide the disagreement ADR-010 wants shown. This is the service's rule.
8. **Undo** takes an owner's change by `change_id` (a week or all policies are one change) and marks it `undone`. Approvals
   and rejections have no undo.
9. **The code has the same wall, checked by import contracts.** The functions that change a Brain table are
   `brain/writes.py`, which only `proposals` imports, and each takes `source` as a required argument. `sources` and the
   worker cannot reach that file, the owner's path (`proposals/owner.py`) or an approval (`proposals/review.py`),
   even through another file, and neither can `proposals/suggest.py`, the one file they use.
10. **The entry a suggestion is about is found by `entry_id`, then by `match_key`** (the same words, not the same
    letters, so "gel" is about "Gel"), each time it is read or approved, by one function (`proposals/rules.py`). With
    several entries of that key the one of the same letters is taken, else none: the suggestion is then a new entry,
    decided alone, and never overwrites one of them. A day or a topic must still be that day or topic. An approval sends
    the `updated_at` it was shown.

## Consequences

Good: the Brain answers "where did this come from" from a row; an extracted fact cannot reach the Brain as `owner` or
`approved` without a person, given the grant above; undo needs no second history table.

Bad: UPDATE is table-wide, and a CHECK cannot see the old row, so a member's own SQL through the API's role could
rewrite `source`, `suggested` or `quote` of a row and stay inside the checks. Only our API runs SQL and the service
never does it; the Brain tables already allow as much, and the audit events are the record. `created_by` and
`decided_by` are the caller's word, like `updated_by`; a deleted fact's text and a rejected suggestion are kept for ever until a retention rule exists;
an older version of the code cannot read a Brain row whose `source` is new; the checks name the Brain's kinds, so a
new kind is a migration.

## Alternatives considered

- **A status column on Brain rows.** Rejected in ADR-022.
- **Two tables, one for suggestions and one for owner changes.** Two places to read a fact's history, and bulk and undo
  need both.
- **A trigger to guard the owner path.** Rule T6; `postgres` and the cascade bypass it.
- **Column grants to freeze `source` and `suggested`.** Would close the gap above, but the Brain tables already grant
  UPDATE table-wide and the service is the only writer; chosen: keep it, say the limit.

## Revisit when

A second write path to `proposals` appears (T203, T206), a retention rule for kept text is decided (before the pilot), or
the table passes a few hundred rows per business and a list needs paging.
