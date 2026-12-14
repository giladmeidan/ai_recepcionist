# ADR-005: Immutable snapshots; every conversation pins one snapshot

## Status

Accepted, 27 November 2026

T101, 2 December 2026 (ADR-022): immutability is a missing privilege, not a guard trigger. `authenticated` holds SELECT and INSERT on `snapshots` and no role holds UPDATE, DELETE or TRUNCATE; no trigger exists (self-check rule T6 forbids one and it would block the cascade from `businesses`). The pointer's foreign key `(business_id, snapshot_id)` keeps it inside its business. There is no snapshot status column: live is the pointer, superseded is the rest, history is the audit events; drafts wait for Phase 3.

T307, 10 December 2026: publish is `POST /snapshots` with the content hash of the draft the owner read (`approved_hash`);
another hash is refused as `draft_changed`. A server-side list of gates (`document`, `critical_facts`, `critical_conflicts`,
`handoff`) runs after the lock and refuses with one detail per gate; rollback is never gated. The draft stays a computed
hash, not a stored row ("drafts wait for Phase 3" is now met by the hash alone). History shows who published
("you" or "another member"), never a name. Overview section 5(c) has the steps.

## Context

The receptionist must answer from approved information only, and the owner must be able to change
the Brain without altering conversations already in progress. Owners also need a safe way to
publish, test and roll back. v1.0 already required immutable configuration snapshots and call
pinning; the review keeps this unchanged ("What v1.0 gets right").

## Decision

- A snapshot is a compiled, self-contained JSON document of approved typed Brain data plus
  receptionist configuration (preferences, policies, enabled workflows). It carries a
  `schema_version` and a content hash.
- Snapshots are immutable. There is no update or delete path in code, and the database enforces
  it (no UPDATE or DELETE privilege for the application role, plus a guard trigger).
- Publishing compiles a new snapshot, validates it, runs required checks, and moves a per-business
  "active snapshot" pointer. The pointer is the only mutable state in this area.
- Rollback moves the pointer back to an earlier snapshot; it never edits one.
- A conversation records its `snapshot_id` when it starts and never changes it.
- The receptionist and `tools` validate against the pinned snapshot, not the live Brain. Live
  external state (calendar free/busy) is still read live.
- Simulations run against a specified snapshot, including an unpublished draft snapshot.

## Consequences

Good:

- Any answer can be reproduced from the conversation's snapshot and the recorded model calls.
- Publish and rollback are cheap and safe; in-flight conversations are unaffected.
- Evals and regression runs name the exact snapshot they used.

Bad:

- Owner edits do not reach customers until the next publish; the UI must make this obvious.
- A long conversation can use outdated information (for example a price changed an hour ago).
- Old snapshot schema versions must stay readable, or be migrated by an explicit process.
- Storage grows with every publish.

## Alternatives considered

- **Read the live Brain on every turn.** Edits change behaviour mid-conversation; no reproducibility.
- **Mutable draft/published flags on Brain rows.** Hard to roll back and to reproduce past answers.
- **Row-level temporal versioning only.** Reconstructing a consistent point-in-time view is complex.

## Revisit when

Snapshot storage or compile time becomes measurable (for example publish takes seconds or storage
cost is noticeable), or owners need mid-conversation updates for urgent facts (closures, for example).

T306, 14 December 2026 (ADR-036): a draft may be stored as a snapshot row with no version, so a simulation can pin it; it is never listed, numbered or made live (the pointer's key excludes it), and rows stay insert-only.
