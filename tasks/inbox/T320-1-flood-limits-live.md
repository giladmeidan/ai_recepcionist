---
id: T320-1
kind: check
asked: 2026-12-16T13:16Z
stops: T320's evidence (criterion 19)
go_after:
status: open
answered:
answer:
---
Try the flood limits in `make whatsapp-sim` and approve the contact line's Hebrew (about 10 minutes, ~0.05 USD).

**Recommendation:** Run it when no other `make start` is using port 8010.

The row as the board had it:

- What: T320 criterion 19: stop any running `make start`, then `WHATSAPP_CONTACT_TURNS_PER_WINDOW=3 WHATSAPP_CONTACT_WINDOW_SECONDS=60 make start`, `make whatsapp-sim`, `/fast`, then `/flood 2` while you chat as yourself (guide `docs/runbooks/whatsapp-simulator.md`, about 10 minutes, ~0.05 USD); and the contact line's Hebrew
- Needed for: T320's evidence (the verifier could not: a `make start` from the main checkout held port 8010)
- Status: open
