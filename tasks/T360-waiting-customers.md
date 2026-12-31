---
id: T360
title: "שיחות" shows how many customers wait for a person: a badge in the sidebar and the browser tab, a list that refreshes itself, and a status that follows the owner's reply
group: upgrades
track: fast
tags: ui
depends:
touches: `apps/web`, `tests`
status: todo
lane:
branch:
pr:
done:
waits:
spend:
---
# T360

Number 1 of 12 in the order of T360 to T371 (owner, 2026-12-31). A row for the queue, not yet a brief: whoever takes it writes the brief from
[TEMPLATE.md](TEMPLATE.md) and reads the code first.

**Goal.** The owner sees from any page that a customer waits for them, and an open inbox stays current by itself.

**In scope**
- A count badge on "שיחות" in the sidebar, and in the browser tab's title
- The list refreshes while the tab is visible, and never disturbs what is being typed
- After the owner replies, the row and the chat say that the owner answered

**Out of scope**
- Messages to the owner outside the app (T407)

**Files likely touched:** business layout, `app-sidebar.tsx`, `conversations-*.tsx`, `src/conversations/`

**Needs from the owner:** None. New Hebrew is a draft in the inbox.

**Waits for:** Nothing. Can start now, beside T361.
