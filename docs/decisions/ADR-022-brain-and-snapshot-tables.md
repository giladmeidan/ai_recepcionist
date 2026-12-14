# ADR-022: The Brain and snapshot tables: rows approved by definition, immutability by privilege

## Status

Accepted, 2 December 2026. Amends ADR-004 and ADR-010 (no `proposals` yet), ADR-005 (no guard trigger) and ADR-009
(size in characters, not tokens); each carries a dated note.

T201, 4 December 2026 (ADR-024): decision 1's "T201 widens `source`" is done. The seven Brain tables take `owner`, `website`, `file` and `interview`; a row's `source` says who stands behind its present values. `proposals` exists; the Brain's UPDATE and DELETE grants (decision 5) are unchanged.


T306, 14 December 2026 (ADR-036): decision 4's "drafts wait for Phase 3" is built: `snapshots.version` is nullable, a row with no version is a draft kept for a simulation, and `active_snapshots` references a generated key (`published_id`) that no draft has, so the pointer cannot name one.

## Context

T101 builds the first typed Brain tables and the snapshot tables they compile into. `proposals` (T201) and the
publish screen (T307) do not exist yet, the receptionist (T105) reads only a published snapshot, and the owner
approved the seven decisions below with the brief. The tenant rules (ADR-017, ADR-019) and the append-only shape of
`audit_events` (T010) are the starting point.

## Decision

1. **A row in a Brain table is approved by definition.** No `status` column. `proposed` and `rejected` live only on
   `proposals` (T201), so no query can compile an unapproved fact by forgetting a filter. `source` has one allowed
   value, `'owner'`; T201 widens it. Until T201 the `brain` module is called directly and the audit event is the history.
2. **Keys start with `business_id`.** A primary key `(business_id, id)` cannot say whether an `id` exists in another
   business, on insert or on update, so these tables need no column grants and stay out of the self-check's
   `COLUMN_GRANT_TABLES`. One-row tables (`business_locations`, `preferences`, `active_snapshots`) are keyed `business_id`.
3. **Immutability is a missing privilege, not a trigger.** `authenticated` holds SELECT and INSERT on `snapshots`;
   no role holds UPDATE, DELETE or TRUNCATE, and no such policy exists. The self-check's `APPEND_ONLY`
   (`audit_events`, `llm_calls`, `snapshots`) reads grants and policies. A trigger was rejected as for `audit_events`.
4. **A live pointer cannot leave its business.** `active_snapshots (business_id, snapshot_id)` has a composite foreign
   key to `snapshots (business_id, id)`, which holds for `postgres` too. No status column on snapshots: live is the
   pointer, superseded is the rest, history is the audit events.
5. **Who:** owner and administrator edit the Brain, only the owner publishes and rolls back, through `require_role`.
   The policies check membership only (ADR-019). The Brain tables grant UPDATE and DELETE (T102 has no migration slot);
   `active_snapshots` grants UPDATE, never DELETE. Nothing is granted to `aibos_job`, `anon` or the service role.
6. **Size, not tokens.** `size_chars` is the compiled document's length in characters, refused over 60,000. An exact
   token count needs a provider call, which `snapshots` may not make; T105 compares with `llm_calls` and corrects it.
   `size_chars` is written by the caller, so the database also bounds the stored document itself:
   `octet_length(document::text) <= 500000` (a legal 60,000-character document is at most 270,000 bytes, so it
   always fits).
7. **Two publishes of one business take turns.** The publisher has no row to lock on the first publish and no UPDATE on
   `businesses`, so publish and rollback begin with `pg_advisory_xact_lock(hashtext('snapshots.publish'),
   hashtext(<business id>))`. The version is then `max(version) + 1`, the pointer is inserted or moved, and the unique
   `(business_id, version)` stays as a backstop. The audit payload of a publish holds versions and codes, never Brain text.
8. **What the driver cannot read, the database refuses.** `business_hours` accepts no `24:00` (an open day's
   closing time is before it, so a day closes at 23:59 at the latest) and no date outside 2020-01-01 to 2100-12-31
   (no `infinity`), the limits of the typed models: one such row would break reading the whole Brain.

## Consequences

Good: a published snapshot cannot be edited by any API role; an unapproved fact cannot reach it; a pointer at another
business is impossible; no column grants to maintain on nine tables.

Bad: `source` and `updated_by` are written by the caller, so a member's own SQL could name another user there
(`audit_events` is the record); the Brain's UPDATE and DELETE policies repeat the membership subquery nine times; a
slow publish holds its business's lock and a second publish waits inside its 3 s statement timeout.

## Alternatives considered

- **A `status` column on Brain rows.** Every reader must filter it; one forgotten filter leaks an unapproved fact.
- **A guard trigger on `snapshots`.** Blocks the cascade from `businesses`, `postgres` can drop it, rule T6 forbids it.
- **A row lock or `serializable` isolation.** No row exists before the first publish; serialization failures need retries.
- **Counting tokens at publish.** Needs a model provider call from `snapshots`.

## Revisit when

`proposals` ships (T201), a second location or a price range is needed, or a publish regularly runs longer than the
statement timeout.
