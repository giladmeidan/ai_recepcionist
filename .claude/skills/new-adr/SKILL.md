---
name: new-adr
description: Record an architecture decision that is expensive to reverse - a new dependency or provider, a data model rule, a security boundary, a deviation from an existing ADR. Use in the same pull request as the change.
argument-hint: "[short title]"
---
1. Read `docs/decisions/README.md` to find the next number and check no existing ADR already
   covers this. If one does and you are changing it, write a new ADR that supersedes it and set
   the old one's status to "Superseded by ADR-0NN". Do not rewrite history in the old file.
2. Copy `docs/decisions/TEMPLATE.md` to `docs/decisions/ADR-0NN-kebab-title.md`. Title: $ARGUMENTS
3. Fill it honestly: the context that forced a choice, the decision in one or two sentences, the
   consequences including the bad ones, the alternatives you rejected and why, and a concrete
   "revisit when" trigger.
4. Add the row to the index in `docs/decisions/README.md`.
5. If the decision changes a rule agents follow, update `CLAUDE.md`, the relevant file in
   `.claude/rules/`, or `docs/architecture/overview.md` in the same pull request.

Not everything is an ADR. A choice that is cheap to change later belongs in the task's build log.
