---
id: T232
title: A salon owner connects the salon's own WhatsApp number on "חיבורים" with no developer screens: they sign up as a 360dialog client (its Meta popup; a salon on the WhatsApp Business app keeps its number and app by coexistence), paste the one API key, and the receptionist answers on it; the owner's own replies from the app pause her. A 360dialog adapter behind `MessagingPort` (fake included) and its webhook, authenticated by the header we set; the key proves the number before a `channel_connections` row is written (BEFORE_PILOT, T315 N1); the key sealed like the calendar's token; "בדיקת חיבור" and "ניתוק" as on the calendar card. A step-by-step guide for the salon
group: later
track: full
tags: security, ui, owner, paid
depends: T318, T309 (pause on the owner's reply), T323 (gate G1), the owner's yes on the 360dialog fee
touches: `apps/api` (channels, integrations), `apps/web`, `supabase/migrations`, `packages/api-contracts`, `docs/references`, `docs/runbooks`, `tests`
status: todo
lane:
branch:
pr:
done:
waits:
spend:
---
# T232

No brief yet: the row moved here from the board (T332). The title above is what the owner can do when it is done.
