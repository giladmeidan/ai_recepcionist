---
id: T051-1
kind: check
asked: 2026-12-17T15:43Z
stops: T051's last criterion
go_after:
status: open
answered:
answer:
---
Try the business, save and body-size limits with low values, on a desktop and a phone width.

**Recommendation:** Run it when you next start the stack.

The row as the board had it:

- What: T051 criterion 9: `MAX_BUSINESSES_PER_ACCOUNT=2 BRAIN_WRITE_RATE_LIMIT=3 make start`, then a third business shows "הגעתם למספר העסקים המרבי…" on the create form (look at RTL and phone width), a fourth quick save on "פרטי העסק" shows its error, and `curl` of a 300 KB body to the API gets 413
- Needed for: T051's last criterion
- Status: open
