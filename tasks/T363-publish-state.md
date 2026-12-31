---
id: T363
title: "פרסום" and "מוח עסקי" say exactly whether something waits to be published, and "פרסום" follows a running simulation by itself
group: upgrades
track: fast
tags: ui
depends: T228
touches: `apps/web`, `tests`
status: todo
lane:
branch:
pr:
done:
waits:
spend:
---
# T363

Number 4 of 12 in the order of T360 to T371 (owner, 2026-12-31). A row for the queue, not yet a brief: whoever takes it writes the brief from
[TEMPLATE.md](TEMPLATE.md) and reads the code first.

**Goal.** The owner knows at a glance whether their last change has reached customers.

**In scope**
- The banner on "מוח עסקי" shows only when the draft differs from the live version, and links to "פרסום"
- With nothing to publish, "פרסום" says so in one neutral line
- "פרסום" notices by itself that a simulation ended

**Out of scope**
- The conditions themselves (T369)

**Files likely touched:** `draft-banner.tsx`, `publish-*.tsx`, `src/simulation/poll.ts`

**Needs from the owner:** None.

**Waits for:** T228 (#214): both change `publish-gates.tsx`.
