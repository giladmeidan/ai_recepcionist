# ADR-010: Risk-tiered approval of facts

## Status

Accepted, 27 November 2026

T101, 2 December 2026 (ADR-022): until `proposals` exists (T201) an owner-stated fact is a row in a Brain table, approved by definition: "source = owner, status = approved" means `source = 'owner'` and being in the table. The proposal row and the undo it allows arrive with T201.

T201, 4 December 2026 (ADR-024): the proposal row and the undo exist. "The application, not the model, sets source and status" is now also kept by the database: a row whose source is not `owner` always has `suggested` and is never `undone`, `owner` is only `approved` or `undone`, and `approved` names `decided_by`. The check takes any uuid there, so a job is kept out only with its grant: T206's policy and column grant must require status `proposed`, no `owner` source and no `decided_by`. The checks are in ADR-024.

T203, 6 December 2026 (ADR-025): "facts the owner states directly in the interview" means facts whose quote is found verbatim in that turn's message (NFC, invisible marks removed, white space collapsed). Any other fact the interview gives is an `interview` suggestion that needs review, and a hedged one records nothing. What the owner said there is none of (`brain_nones`) is trusted the same way, outside the Brain's tables and the snapshot. The risk above is narrowed, not removed: a verbatim quote proves the words were said, not that the model read them right, so the echo and the undo stay the defence.

T231, 12 December 2026 (ADR-035, proposed): Setup Agent v2's rule C lets a bare "yes" approve one suggestion that code offered in its own fixed line (the model does not write the question). That is tier 2 (a member approves, through `proposals/review.py`) reached from the interview, not a widening of tier 1: the Brain row keeps the suggestion's own source (`interview`, `website` or `file`), the owner is `decided_by`, and "owner-stated" still means a verbatim quote of this turn's message (ADR-025 decision 5, unchanged). The agent's own arithmetic ("like women, minus 50") is therefore never an owner-stated fact. Like every approval, it has no undo (ADR-024 decision 8); a wrong one is fixed by the owner stating the right value.

## Context

v1.0 required owner approval of every fact. For facts the owner has just said or typed, that is
friction with no safety gain: the owner is the authority. For facts extracted from a website or
file, the opposite holds: the source may be stale, wrong or hostile, and the model may misread
it. The review resolves this (fix 9): trust follows the source, never model confidence.

## Decision

Two tiers, decided by the source recorded on the proposal:

1. **Owner-stated.** Facts the owner states in the setup interview or enters in a form are
   trusted on entry: source = owner, status = approved. A proposal row is still written, already
   approved with the owner as actor, so history and audit are uniform (ADR-004). The UI shows
   what was recorded and offers undo; the original owner utterance is kept as the source reference.
2. **Extracted.** Facts from websites, uploaded files and any model inference from them start as
   `proposed` and affect nothing until a member with approval permission approves them.

Review UI rules:

- Bulk approval is supported.
- Critical categories (prices, hours, policies) are highlighted and shown as separate groups with counts.
- Proposals that conflict with an existing value or with each other are flagged and cannot be
  bulk-approved; the reviewer must pick one.
- Model confidence is displayed as a hint and never changes status.

The application, not the model, sets source and status. The model cannot mark its own output approved.

## Consequences

Good:

- Interviews feel fast; only untrusted material waits for review.
- The review queue stays small enough to be read, with attention directed to high-risk items.
- Provenance is kept for every fact either way.

Bad:

- A model misreading an owner's sentence becomes trusted data; the echo-and-undo step is the only
  defence, and owners may not notice.
- Bulk approval invites rubber-stamping; the highlighting reduces this but does not remove it.
- Two paths to approved status need testing, including that no code path lets extracted facts take the first.

## Alternatives considered

- **Approve everything, always (v1.0).** Safe but slows owners and trains them to click through.
- **Auto-approve above a confidence threshold.** Confidence is not truth; rejected in v1.0 principles.
- **Approval per category only.** Does not distinguish owner words from scraped pages.

## Revisit when

Pilot data (M4) shows a meaningful rate of wrong owner-stated facts reaching customers, or that
extracted facts are approved without edit at a rate high enough to justify a lighter tier.
