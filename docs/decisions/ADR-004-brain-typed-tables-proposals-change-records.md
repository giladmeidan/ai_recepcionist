# ADR-004: Business Brain: typed tables are canonical; proposals are change records

## Status

Accepted, 27 November 2026

T101, 2 December 2026 (ADR-022): until `proposals` exists (T201) the `brain` module is called directly: a row in a typed table is approved by definition (no `status` column) with `source = 'owner'`, and the audit event is the history. The bullet that every change leaves a proposal row holds from T201 on; `proposals` alone will carry `proposed` and `rejected`.

T201, 4 December 2026 (ADR-024): `proposals` exists. It also holds an owner's change (source `owner`, already approved, with its `before` and `after`), and adds the status `undone`. A new suggestion closes an older open one only when it comes from the same place (`source`, name and page), has the same key and covers the same fields, not "any" older one: the rule below would hide a disagreement between two sources, which ADR-010 wants shown.

## Context

v1.0 described both typed domain tables (`services`, `business_hours`, `employees`, `policies`, ...)
and a generic `knowledge_facts` table, with no stated relationship. That allows two sources of
truth that disagree. The system also needs provenance, owner approval and an audit trail for every
change, and the model must never decide what is true (review fix 4).

## Decision

- Typed domain tables (`services`, `business_hours`, `employees`, `policies`, `faqs`, and so on)
  are the canonical Business Brain. The set stays industry-agnostic; vertical knowledge (salons
  first) lives in template data, not in code branches.
- A `proposals` table records every suggested change: target entity, target field(s), proposed
  value, source reference, confidence, status (`proposed`, `approved`, `rejected`, `superseded`)
  and actor.
- Approving a proposal applies it to the typed table and writes an audit event in the same
  transaction. A new proposal for the same target supersedes older open ones.
- Every change to Brain data, including owner-entered values, goes through the proposals service
  and leaves a proposal row, so provenance and history are uniform (see ADR-010 for when
  approval is automatic).
- `knowledge_facts` exists only for long-tail free-form facts that fit no typed table.
- The `brain` module owns the typed tables and exposes read and apply-change interfaces. Only the
  `proposals` module calls apply-change.
- Snapshots are compiled from approved typed data only (ADR-005). Confidence never grants trust.
- Raw extracted document text is stored for provenance; no chunk or embedding tables (ADR-009).

## Consequences

Good:

- One place to read each fact, with typed validation instead of free-form JSON.
- Full history of who or what proposed each change, from which source, and who approved it.
- The model's output can only enter the Brain through a reviewable record.

Bad:

- Adding a new kind of knowledge means a migration and a new apply-change handler, not just a new row.
- Routing owner edits through proposals adds ceremony for trivial changes.
- Proposals can go stale when the target changes meanwhile; apply must check the current value
  and surface a conflict.
- Deciding what is "long-tail" for `knowledge_facts` needs discipline, or it becomes a dumping ground.

## Alternatives considered

- **Generic `knowledge_facts` as the only store.** Weak typing, hard to validate prices and hours.
- **Typed tables edited directly, with a separate suggestion list.** Loses a uniform change history.
- **Event sourcing for the Brain.** More machinery than a single owner and small data need.

## Revisit when

Long-tail facts exceed a small fraction of Brain content in real businesses (for example more than
a few dozen per business), or a vertical needs entity types that typed tables cannot express cleanly.
