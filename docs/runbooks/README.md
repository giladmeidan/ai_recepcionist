# Runbooks

Step-by-step scripts a person follows.

- `demo-phase-N.md` — the demo the owner runs at the end of phase N, written by the `phase-demo` skill. `demo-phase-1.md` (T108): about ten conversations with the receptionist to judge, run after `make demo`.
- `demo-phase-2.md` (T212): the Brain demo of Phase 2, timed: a new salon from interview to a published receptionist, run after `make demo-brain` (`FRESH=1` starts over).
- `demo-phase-3.md` (T313): the MVP demo of Phase 3, in two modes: a rehearsal (`make start`, the demo calendar, `make whatsapp-sim`) and live (`make start-live`, `make whatsapp-tunnel`, Google Calendar, your phone). Sign-up to a published receptionist, a booking on WhatsApp and a refused second try, a handoff answered in "שיחות" and given back; what it proves, what is not built, the cost.
- `review-suggestions.md` — the review of suggested facts (T201) with sample suggestions (`make demo-proposals`).
- `upload-documents.md` — uploaded documents (T206): what happens to a file, the failure codes, how to look at a reading and what it cost.
- `setup-agent.md` — the setup agent (T203): the interview, what it records with undo, the steps, and the publish warning.
- `book-in-playground.md` — booking and keeping a lead in the playground (T301): the demo calendar, the conversation step by step, what was written, the booking evals.
- `whatsapp-simulator.md` — a WhatsApp customer of the demo salon on the laptop (T315): `make start`, `make whatsapp-sim`, the commands, what is written, and what stays unverified until the real number (T318).
- `whatsapp-phone.md` — the real WhatsApp test number from your own phone (T318): connect it on "חיבורים", `make start-live`, `make whatsapp-tunnel` and the callback URL for Meta, the phone chat and the booking in Google Calendar, the token's expiry, and what each failure means.
- `connect-google-calendar.md` — connecting the business's real Google Calendar (T303): the owner's one-time Google steps, the try at `127.0.0.1:3000`, the weekly reconnect while in Testing, what each error means, and the owner's manual check (criterion 16).
- `simulation.md` — the simulation of the draft (T306): `make start`, the screen, the scenarios and their checks, the "פרסום" gate, the local skip of the scripts, the cost and its daily cap, and the cassettes (`make record-simulation`).
- `billing.md` — the owner's billing screen, an adjustment and the close on the laptop (T455): `make billing-adjust`, `make billing-close`, the tick, reconciliation, and when a period does not close.
- `local-stack.md` — the local Supabase stack: per-machine secrets, Studio on and off, rotating, recovering, restarting.
- `evals-on-github.md` — the real-model evals started by hand on GitHub (T339): the key and where it goes, start, read and book a run, the money rule, the lock.
- `cloud-sessions.md` — the project on a Claude Code cloud machine (T336): the setup script, and a go or no-go for every stage.
- `switch-diary.md` — the one try of the switch to our diary and back on a real Google Calendar (T354): what keeps the calendar safe, the owner's steps, the Mac's checks and the clean-up.
- `google-sign-in.md` — "Continue with Google" (T215): the owner's Google client, the two values in `.env`, the try, and what each error means.
- `alerts.md` — being told when something stops (T381): each alert and what to do, the fixed log names, the mail settings, trying it on the laptop, and what an outside monitor must cover.
- `job-queue.md` — the queue's migrations on the shared local database, a Procrastinate upgrade, reading a job's status.
- `keeping-data.md` — how long data is kept, the switch that deletes old data (off), and erasing one customer on request (T384): `scripts/retention.py`.
- `large-tables.md` — changing a large table without holding its writes up (T384): an index built `concurrently` in a migration of its own, `scripts/check_indexes.py`, repairing an interrupted build, and the other changes that lock.
- Operational runbooks (deploy, rollback, incident) arrive in Phase 5.

The first demo script is written at the end of Phase 0.
