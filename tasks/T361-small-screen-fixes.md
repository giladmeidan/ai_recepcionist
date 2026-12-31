---
id: T361
title: Small screen improvements: the price line of "חיוב ומנוי" at laptop width, the welcome text, and Israel's time zone ready when a business is created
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
# T361

Number 2 of 12 in the order of T360 to T371 (owner, 2026-12-31). A row for the queue, not yet a brief: whoever takes it writes the brief from
[TEMPLATE.md](TEMPLATE.md) and reads the code first.

**Goal.** Three first-impression screens read well: billing, the welcome page and the create-business form.

**In scope**
- "חיוב ומנוי": price and unit fit their column at 1024, 1280 and 1440 px
- The welcome page says what the product does and for whom
- Creating a business starts from Israel's time zone; another one can still be chosen

**Out of scope**
- Prices, plans and payment
- The form's other fields

**Files likely touched:** `billing-screen.tsx`, `create-business-form.tsx`, `src/business/rules.ts`, `messages/{he,en}.json`

**Needs from the owner:** None. The welcome text is a draft in the inbox.

**Waits for:** Nothing. Can start now, beside T360. T228 changes other keys of `messages/he.json`.
