# What the owner has decided

Moved word for word from the board on 2026-12-28 (T332). Newest first.
Standing answers that hold until changed: [standing answers](../docs/process/standing-answers.md).

Decided by the owner on 2026-12-17:
- T309 brief approved with all six recommendations: Q1 reply, resume and take-over for owner and administrator only; Q2 a resume starts a new chat (she never sees the owner's replies); Q3 the pause ends with the chat after 24 h of quiet; Q4 the contact-limit line writes a handoff and pauses her (changes O2); Q5 "השתלטות" is built; Q6 only WhatsApp chats are listed.

Decided by the owner on 2026-12-14:
- T324, persistent customer context phase 1 (existing bookings): the owner's brief, adjusted to the code ([plan](../docs/plan/customer-context-plan.md)): a booking gets `contact_id` (option B), code reads the contact's upcoming bookings into her prompt (no read tool), each read back from the calendar, and code refuses a second booking until she has named the first. Ordered before T320 and T309.
- The WhatsApp abuse and cost protection plan (`docs/plan/whatsapp-protection-plan.md`, revision 2, after the owner's review of revision 1): its architecture (Postgres counts under the contact's lock, no Redis; block by contact, not phone; checks in the worker's claim) and O1: T320 and T323 join Phase 3, T321 and T322 are written early for Phase 4. Gate G1: T323 is merged before any phone other than the owner's test recipients can reach the receptionist (T232 depends on it).
- The same plan's O2, O3 and O5, as recommended ("approve all"): at a contact's daily cap one polite line once per 24 h, then silence (the handoff joins it with T309); the line is "קיבלתי את ההודעות שלך ואעביר אותן לצוות. נחזור אלייך בהקדם."; the section 3 defaults (25 % of the business cap, 60 outbound parts, 40 replies a contact a day, a wait after 12 turns in 10 minutes, a 4-part ceiling confirmed from the cassettes) as settings.

Decided by the owner on 2026-12-13:
- T235 (V3) brief approved as written. Q1: T229 checks 11–12 (Thursday/Friday hours) are reported "not passing, architecture" in V3; a follow-up row (a value the Brain already holds is not window-only; a partial hours change completed from the Brain), with its own security review, gets a board row when T235 ships.
- T234 merges without a new interview v2 baseline: criterion 12 not met (two safety cases 2/3, each a refused reply, nothing unsafe shown); the reply retry and a clean baseline go to V3 (BEFORE_PILOT).

Decided by the owner on 2026-12-12:
- Setup Agent v2: the design is approved with its §16.3 defaults (OD-2 option 1, OD-3 no, OD-4 one flag per process, OD-5 no, OD-6 not built, OD-7/OD-8 reported only, OD-9 leave it, OD-10 context not tools, OD-11 no undo, O3 Haiku); O4: §14's Hebrew is used as drafts, wording decided later; ADR-035 Accepted (T233).
- Setup Agent v2, O1: keep the chapters on the screen (nicer for owners: header, clean chat, end card, "ממשיכים"), but the server stops enforcing them; the agent may go back to an earlier chapter when the conversation leads there. This partly reverses 2026-12-09 decision 3 of `docs/plan/setup-ux-plan.md`. Row V4 of the design (§4.6, §16) builds it after V2 and records the note in `setup-ux-plan.md`.

Decided by the owner on 2026-12-11:
- The monthly API spend limit is 10 USD (to revisit before deploy and real users). Google sign-in tried: it works.
- Every Hebrew and English draft up to and including T307 is approved, with the choices marked in the build logs.
- The two slow CI legs are not split for now.
- Every team member, a viewer included, may try the receptionist and read the others' test chats (as built).
- The screen is called "הגדרות המזכירה" everywhere, and a signed-in owner on `/` goes to the businesses list (T228).
- The lock icon in the password field stays.
- The old screens with no canvas design (T063, T092, T075) need no look: the redesign replaced them.
