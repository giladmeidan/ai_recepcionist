---
id: T321-1
kind: check
asked: 2026-12-17T17:03Z
stops: T321's last criterion
go_after:
status: open
answered:
answer:
---
Block and unblock a customer in `make whatsapp-sim`, and approve the new Hebrew.

**Recommendation:** Run it when you next start the stack; apply the migration first.

The row as the board had it:

- What: T321 criterion 19: apply the migration (`pnpm exec supabase --agent no migration up`), restart `make start`, then `make whatsapp-sim`: block her in "שיחות", send three messages and a voice note (nothing comes back, all four show as held), unblock, and the next message is answered (guide `docs/runbooks/whatsapp-simulator.md`, "Block a customer (T321)"). Hebrew to approve, new since the brief: "חוסמים…" / "מבטלים…" while a press runs; on "הכול" when every contact is blocked "{count, plural, one {איש קשר אחד חסום} other {# אנשי קשר חסומים}}", "הם לא מופיעים ברשימה הזאת.", "לאנשי הקשר החסומים"
- Needed for: T321's last criterion
- Status: open
