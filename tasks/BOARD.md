# Task board

What is open, and what is done. Only the orchestrator edits this file.
Route and exit criteria: [dev plan](../docs/plan/mvp_dev_plan.md) · Rules: [workflow](../docs/process/workflow.md) ·
Work we chose to leave for later: [BEFORE_PILOT](BEFORE_PILOT.md)

States: `todo` → `planned` → `building` → `review` → `verifying` → `done` · `blocked` (say why) · `dropped` (say why)
Track: `fast` or `full` (workflow, "Two tracks") · Tags: `schema` `security` `ai` `ui` `owner` `paid` `spike`

**Current phase: 3 — Receptionist that books, on WhatsApp (MVP).** Planned on 2026-12-10 (owner: "approve all"). Phase 0 closed on 2026-12-02. Phase 1 (Walking skeleton) closed on 2026-12-04. Phase 2 (Setup agent and knowledge) closed on 2026-12-10: the owner said the demo went well (retro in `tasks/T212-judge-and-demo.md`).
**In progress:** T459 (its review fixes are not merged). Setup Agent v2: T229 (#135), T230 (#134), T231 (#136, the design) merged 2026-12-12; the owner approved the design with its §16.3 defaults on 2026-12-12; T233 (#140, row V1) and T234 (#142, row V2), behind `SETUP_AGENT_V2`, T235 (#143, row V3) merged 2026-12-13, T237 (#144, row V4) merged 2026-12-14; next T236, or V5/V6 as the owner decides. Phase 3: T306 (#145) merged 2026-12-14; T324 (#153) merged 2026-12-15; T320 (#155, WhatsApp protection) and T323 (#158, spend caps, gate G1) merged 2026-12-16; T309 (#165, "שיחות", pause and take over), T325 (#167, "שיחות" as a workspace) and T318 (#166, the WhatsApp test number and the phone) merged 2026-12-17; next T313 (T318's phone run first); T321 (block a contact) merged 2026-12-17 (#169); T322 is briefed before the first real salon.

## Waiting on the owner

| What | Needed for | Status |
|---|---|---|
| Connecting salons' own numbers (T232) for the pilot: (1) the salon pays 360dialog about €49 a month per number, or you do; (2) later, once you have a registered business (an עוסק פטור is enough to try), our own Tech Provider app removes the partner. No business is needed for Phase 3 (the test number) | T232, before the pilot (T407) | open: updated 2026-12-13, no business yet; research in `docs/references/whatsapp-cloud-api.md`, "Connecting a salon's own number" |
| GitGuardian: mark incidents 42404184, 42549701 to 42549704, 41732732 and 43551138 (T043, #179) as false positives (test values and names, no real secret) | Quiet pull requests; the check is not required | open |
| The account page shows the raw time zone and user ID (from T216–T221): keep or change? | One screen; nothing waits for it | open |
| T320 criterion 19: stop any running `make start`, then `WHATSAPP_CONTACT_TURNS_PER_WINDOW=3 WHATSAPP_CONTACT_WINDOW_SECONDS=60 make start`, `make whatsapp-sim`, `/fast`, then `/flood 2` while you chat as yourself (guide `docs/runbooks/whatsapp-simulator.md`, about 10 minutes, ~0.05 USD); and the contact line's Hebrew | T320's evidence (the verifier could not: a `make start` from the main checkout held port 8010) | open |
| T323 criterion 12, the live paths: the migration is on the local database (2026-12-17): pull `main` and restart `make start`, then run a setup turn, a preferences suggestion, a document and the `dana-salon.example` website, and a `make whatsapp-sim` turn, each answered (local caps: 5.00 USD platform, 0.50 playground and sources, 0.10 preferences) | T323's evidence (the verifier ran the playground live; the rest was waiting for the migration, now applied) | open |
| T309 criterion 20 and its drafts: the migration is on the local database (2026-12-17): pull `main` and restart `make start`, then `make whatsapp-sim`: "אני רוצה לדבר עם בן אדם", two more messages (silence), answer on "שיחות" and see it in the sim window, "החזרת השיחה למזכירה", the next message is answered (guide `docs/runbooks/whatsapp-simulator.md`). The Hebrew drafts are listed in `tasks/T309-conversations-inbox.md` (Build log, Step 5 and Fix pass), with the two handoff summaries written by code and the reviewers' notes (the model cost in USD, "ממתינה/ממתינות לך") | T309's last criterion | open |
| **The live demo (T313 criterion 14)**, guide `docs/runbooks/demo-phase-3.md` in live mode, about 40 minutes: sign-up to a booking from your phone in your Google Calendar, the same slot refused, a handoff answered in "שיחות". Then your verdict, and what Meta did. It can also close T309 20, T323 12 and T326 6 | Closing Phase 3 | open |
| T326 criterion 6, your phone: pull `main`, `make start-live` and `make whatsapp-tunnel`, write "שלום" and see "מקליד/ה…" (and blue ticks) before her reply; with T318's run | T326's last criterion | open |
| T318 criteria 9–13, your phone (guide `docs/runbooks/whatsapp-phone.md`): pull `main`; a verify token in `.env`; `make start-live`, `make whatsapp-tunnel`, paste the URL in Meta's dashboard and subscribe `messages`; connect the number on "חיבורים" ("בדיקת חיבור" says ok); Google Calendar connected; publish; write "שלום" from your phone, book a slot and see it in the calendar; optionally a handoff answered from "שיחות". Tell me what you see (what Meta answers, RTL in the list and buttons). Then the Hebrew drafts listed in `tasks/T318-whatsapp-phone.md` (Build log, step 5 and the fix pass) | T318's last criteria; T313's demo | done: owner, 2026-12-17 (Meta details read in T313 step 8) |
| T051 criterion 9: `MAX_BUSINESSES_PER_ACCOUNT=2 BRAIN_WRITE_RATE_LIMIT=3 make start`, then a third business shows "הגעתם למספר העסקים המרבי…" on the create form (look at RTL and phone width), a fourth quick save on "פרטי העסק" shows its error, and `curl` of a 300 KB body to the API gets 413 | T051's last criterion | open |
| T321 criterion 19: apply the migration (`pnpm exec supabase --agent no migration up`), restart `make start`, then `make whatsapp-sim`: block her in "שיחות", send three messages and a voice note (nothing comes back, all four show as held), unblock, and the next message is answered (guide `docs/runbooks/whatsapp-simulator.md`, "Block a customer (T321)"). Hebrew to approve, new since the brief: "חוסמים…" / "מבטלים…" while a press runs; on "הכול" when every contact is blocked "{count, plural, one {איש קשר אחד חסום} other {# אנשי קשר חסומים}}", "הם לא מופיעים ברשימה הזאת.", "לאנשי הקשר החסומים" | T321's last criterion | open |
| T328 criterion 10, with Google connected (guide `docs/runbooks/connect-google-calendar.md`): book once in "שיחת ניסיון" and once from `make whatsapp-sim`, and see `טלפון: 05X-XXX-XXXX` in each event's description, the title unchanged. Then: the Hebrew of that line and of the card's "כל תור נרשם ביומן…"; should events stay visible in full to people the calendar is shared with; should the privacy policy name the phone | T328's last criterion | open |
| Optional: a real salon website (T207) and real salon documents (T206) to try locally | Nothing waits for it | not now (2026-12-11) |
| Phase 2: the fixes you saw in the demo ("some stuff to fix but not for now") | Board rows when you name them | not now (2026-12-11) |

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

## Phase 1 — Walking skeleton

Closed on 2026-12-04. Every task is done.

Regrouped on 2026-12-02 (owner): one task is one thing the owner can try. The eight core tasks that were left are four.

| ID | What the owner can do when it is done | Track | Tags | Depends on | Touches | Status |
|---|---|---|---|---|---|---|

The migration slot is free.

Dropped: T110, the free-tier voice sanity check (2026-12-01, ADR-021: WhatsApp first, voice moves to Phase 5).

## Phase 2 — Setup agent and knowledge

Closed on 2026-12-10. Every task is done; `knowledge_facts` (BB-3) stays in Later (D8, the owner's call).

Planned on 2026-12-04 (owner): the dev plan's twelve sketched tasks are seven, each one thing the owner can try. The owner's
decisions for the phase, why the tasks were merged this way, and **the notes each brief must take in**:
[Phase 2 plan](../docs/plan/phase-2-plan.md), section 2.

| ID | What the owner can do when it is done | Track | Tags | Depends on | Touches | Status |
|---|---|---|---|---|---|---|

Order: T201 (done) → T203 (done) → T206 (done) → T207 (done) → T209 (done), T211 (done) → T212 (done). T211 may run beside T206 or T207, and T209 beside T211, when their briefs
list disjoint files. T201, T203 and T206 each write a migration, one at a time.

## Upgrades and additions

Work the owner adds outside the phases (owner, 2026-12-07). Rows here follow the same tracks and rules; they never take the
migration slot from a phase task without the owner's word.

| ID | What the owner can do when it is done | Track | Tags | Depends on | Touches | Status |
|---|---|---|---|---|---|---|
| T228 | "הגדרות המזכירה" is the screen's name in the sidebar, links and page title; a signed-in owner on `/` lands on the businesses list | full (the redirect reads the session) | `ui` `security` | — | `apps/web`, `tests` | todo: not started, the owner said not now (2026-12-11) |
| T236 | Setup Agent v2: a partial hours change completes from the Brain ("בחמישי סוגרים ב-17:00" moves only the closing time; "שישי בדיוק כמו חמישי" copies Thursday), and a value the Brain already holds is not dropped as window-only (T229 checks 11–12; owner's Q1, 2026-12-13) | full | `ai` `security` | T235 | `apps/api` (onboarding, proposals: `suggest.stated_fields`), `packages/eval-datasets`, `tests`, docs | todo |

Setup Agent v2 (owner, 2026-12-12): Phase 0 audit `docs/plan/setup-agent-v2-audit.md` (lands with T229). T229 (benchmark, baseline `docs/plan/setup-agent-v2-baseline.md`), T230 (spend cap) and T231 (design `docs/plan/setup-agent-v2-design.md`, ADR-035 Proposed) done; its build rows V1–V7 (design §16) replace the audit's T4–T9; the owner approved them on 2026-12-12. V1 is T233 (done, #140); V2 is T234 (done, #142); V3 is T235 (done, #143); V4 is T237 (done, #144); T236 is V3's follow-up (owner's Q1).

Setup UX (owner, 2026-12-09): spec in [`docs/plan/setup-ux-plan.md`](../docs/plan/setup-ux-plan.md). T223 → T224 → T225, one
after another (each writes a migration and builds on the screen before it). T226 is the receptionist-settings upgrade's
(another session); it shares only `messages/{he,en}.json` and `Receptionist.setupCard` (spec O3).

Redesign (owner, 2026-12-08): done; T216 to T221 merged. No migration, no API change.

Order: T214 → T215. They touch the same screens and auth code, so they never run side by side. Both may run beside a phase
task whose files are disjoint (only `messages/{he,en}.json` is shared, which needs a rebase).

## Phase 3 — Receptionist that books, on WhatsApp (MVP)

Planned on 2026-12-10 (owner: "approve all"): the dev plan's nineteen sketched tasks are eight rows. The owner's seven
decisions, why the tasks were merged, the exit-criteria check and **the notes each brief must take in**:
[Phase 3 plan](../docs/plan/phase-3-plan.md). Cut: T308 web chat link (Later), T310 improvement loop (pilot), T311's
model comparison (start of Phase 4). Every row is on the full track; the owner sees each new screen before the next row
builds on it.

| ID | What the owner can do when it is done | Track | Tags | Depends on | Touches | Status |
|---|---|---|---|---|---|---|
| [T313](T313-judge-and-demo.md) | Judge it and run the MVP demo: `--set all` against the marks (booking ≥ 98%), the screen and security reviews, `docs/runbooks/demo-phase-3.md`, a booking from your phone (was T311 marks, T312, T313) | full | `ai` `security` `owner` | all | `packages/eval-datasets`, `scripts`, `Makefile`, `docs/runbooks`, `apps/web`, `tasks/evidence` | verifying: built, reviewed and rehearsed, merged by #177 on 2026-12-19 with the WhatsApp booking mark NOT MET (owner: "Approve option A"); open: the owner's live demo (criterion 14) and the phase close (15) |

Order: T301 beside T307 → T315 → T303 → T306 → T309, one migration at a time; T318 beside any of them once T303 and
T315 are merged and the Meta app exists; T313 last. Added 2026-12-14 (owner, [WhatsApp protection plan](../docs/plan/whatsapp-protection-plan.md)):
T320, then T323, neither with a migration; each brief takes in the plan's sections 3 to 6 and its acceptance criteria.
Added 2026-12-14 (owner, [customer context plan](../docs/plan/customer-context-plan.md)): T324 first, before T320 (both change the
worker's turn) and T309 (one migration at a time); its brief takes in the plan's sections 3 to 7.

## Billing track (owner's go 2026-12-16)

Plan: [billing foundation](../docs/plan/billing-foundation-plan.md), from the [payment provider assessment](../docs/plan/payment-provider-assessment.md). Engine only: the fake provider, nothing paid. Built on `claude/beautiful-archimedes-r9cpcu`; each row on a local `task/` branch the orchestrator merges.

| ID | What the owner can do when it is done | Track | Tags | Depends on | Touches | Status |
|---|---|---|---|---|---|---|
| [T459](T459-billing-page-redesign.md) | "חיוב ומנוי" laid out after the owner's mockup: a blue banner (plan, price, trial, estimate), usage bars, the expected charge, card, statements and invoice details; what is not built yet disabled and marked "בקרוב"; no price id shown | fast | ui | T452–T458 | web, messages, design-system | in progress: #164 merged 2026-12-17 (styling approved); its review fixes (32b81682) are on `task/T459-billing-page-redesign`, not merged |

## Later phases

Phases 4 and 5 are sketched in the dev plan and get their rows here when each phase starts (`plan-phase` skill), merged to the
same size as Phase 1's. New IDs outside a phase's own numbers take the next free number (T214 on, 2026-12-07).

Written early, for Phase 4 (owner, 2026-12-12: connecting a salon's number must be as simple as it can be). Taken out of
T407, which keeps owner notifications. The owner has no registered business (2026-12-13), so we cannot be a Meta Tech
Provider: T232 is planned through 360dialog, where the salon is the client (the fee waits for the owner's yes) (research in `docs/references/whatsapp-cloud-api.md`).
Planned and briefed when Phase 4 starts. T321 and T322 (2026-12-14, the [WhatsApp protection plan](../docs/plan/whatsapp-protection-plan.md))
are written early the same way: before the first real salon, after T309 and T318.

| ID | What the owner can do when it is done | Track | Tags | Depends on | Touches | Status |
|---|---|---|---|---|---|---|
| T322 | See what WhatsApp costs: step 0 verifies Meta's `pricing` object in Meta's own documentation (stop and ask if it cannot support the counts); then sent, delivered and billable messages this month against the 1,000 free, model cost, the five most expensive conversations, a dollar estimate only from an entered rate with source and date (none in code), warnings at 80 % and on payment failures (plan section 4) | full | `schema` `ui` | T318, T309, T321 (migration slot); step 0 none | `supabase/migrations`, `apps/api` (channels), `apps/web`, `packages/api-contracts`, `docs/references`, `tests` | todo |
| T232 | A salon owner connects the salon's own WhatsApp number on "חיבורים" with no developer screens: they sign up as a 360dialog client (its Meta popup; a salon on the WhatsApp Business app keeps its number and app by coexistence), paste the one API key, and the receptionist answers on it; the owner's own replies from the app pause her. A 360dialog adapter behind `MessagingPort` (fake included) and its webhook, authenticated by the header we set; the key proves the number before a `channel_connections` row is written (BEFORE_PILOT, T315 N1); the key sealed like the calendar's token; "בדיקת חיבור" and "ניתוק" as on the calendar card. A step-by-step guide for the salon | full | `security` `ui` `owner` `paid` | T318, T309 (pause on the owner's reply), T323 (gate G1), the owner's yes on the 360dialog fee | `apps/api` (channels, integrations), `apps/web`, `supabase/migrations`, `packages/api-contracts`, `docs/references`, `docs/runbooks`, `tests` | todo |

## Done

How each task went is in its task file and pull request.

| ID | Task | Merged |
|---|---|---|
| T001 | Repo tooling | 2026-11-27, pull request #2 |
| T002 | Local stack | 2026-11-28, pull request #3 |
| T004 | Web skeleton | 2026-11-28, pull request #6 |
| T003 | API skeleton | 2026-11-28, pull request #7 |
| T012 | Contract pipeline | 2026-11-28, pull request #10 |
| T014 | API database session | 2026-11-28, pull request #12 |
| T015 | Web edge cases | 2026-11-28, pull request #14 |
| T005 | CI | 2026-11-28, pull request #13 |
| T018 | Web follow-ups from T015 | 2026-11-28, pull request #16 |
| T011 | Job queue spike | 2026-11-28, pull request #18 |
| T006 | Spike: RLS from FastAPI | 2026-11-28, pull request #19 |
| T016 | API import-boundary check | 2026-11-28, pull request #20 |
| T017 | Truthful error contract | 2026-11-28, pull request #21 |
| T007 | Identity API | 2026-11-28, pull request #23 |
| T021 | Secret scan fails on a shallow clone | 2026-11-28, pull request #25 |
| T022 | Flaky correlation-ID test | 2026-11-28, pull request #26 |
| T030 | Identity API resilience | 2026-11-28, pull request #27 |
| T028 | Identity web | 2026-11-28, pull request #28 |
| T020 | Stack access surface | 2026-11-28, pull request #29 |
| T019 | Job queue in the dev database | 2026-11-28, pull request #30 |
| T033 | Job business scope | 2026-11-28, pull request #33 |
| T039 | Stack hardening as `supabase_admin` | 2026-11-28, pull request #32 |
| T008 | Business workspace (migration and API) | 2026-11-28, pull request #34 |
| T024 | One URL, one page | 2026-11-28, pull request #35 |
| T044 | API engine refuses a login running as another role | 2026-11-28, pull request #37 |
| T034 | Runnable worker | 2026-11-28, pull request #38 |
| T009 | Tenant-isolation harness (part A) | 2026-11-29, pull request #39 |
| T050 | `tzdata` declared as a dependency | 2026-11-29, pull request #36 |
| T035 | Evidence files are unedited command output | 2026-11-29, pull request #43 |
| T023 | Tooling and gate hardening (with T026, T032, T058) | 2026-11-29, pull request #47 |
| T031 | Sign-up (WS-1) | 2026-11-29, pull request #49 |
| T052 | Drop `rls_probe`, throwaway-DB fixture hardening, `businesses.id` oracle (with T057) | 2026-11-29, pull request #51 |
| T053 | Worker shutdown, concurrency and runtime failure | 2026-11-29, pull request #54 |
| T063 | Design tokens and app shell (dark only) | 2026-11-29, pull request #56 |
| T010 | Audit module, append-only `audit_events` | 2026-11-29, pull request #58 |
| T036 | User-transaction deadline | 2026-11-29, pull request #60 |
| T067 | `make start` | 2026-11-29, pull request #62 |
| T049 | Shared-stack test reliability (with T059, T062) | 2026-12-01, pull request #64 |
| T047 | Job tenant security (with T045, T048) | 2026-12-01, pull request #65 |
| T046 | Business workspace web, part A: the businesses list and the read-only dashboard | 2026-12-01, pull request #68 |
| T068 | Server-side bounds behind the user-transaction deadline | 2026-12-01, pull request #69 |
| T070 | Queue retry clock | 2026-12-01, pull request #71 |
| T104 | `LLMPort`: Claude adapter, fake, record and replay, `llm_calls`, cost cap | 2026-12-01, pull request #73 |
| T076 | Job principal everywhere | 2026-12-01, pull request #76 |
| T072 | Create-business page | 2026-12-01, pull request #77 |
| T013 | E2E harness (Playwright), `make e2e` in CI | 2026-12-02, pull request #80 |
| T029 | Password recovery, part A: request and emailed link | 2026-12-02, pull request #81 |
| T092 | Password recovery, part B: link callback, new password, sign-in link, e2e journey | 2026-12-02, pull request #82 |
| T073 | App-shell sidebar, and the way back to the businesses list | 2026-12-02, pull request #83 |
| T075 | Account and sign-out on every signed-in page; the language switch keeps the create form | 2026-12-02, pull request #84 |
| T096 | Faster CI: the gate in five parallel legs, 9 min 25 s down to 3 min 36 s | 2026-12-02, pull requests #86 and #87 |
| T101 | The Brain exists: typed Brain tables, immutable snapshots, publish and roll back, the Hebrew demo salon | 2026-12-03, pull request #88 |
| T102 | Fill in the salon's details and publish them: the Brain API, the Hebrew edit screens, the publish button with the live version | 2026-12-03, pull request #89 |
| T105 | Chat with the receptionist in a Hebrew playground: answers from the pinned version, takes a message, hands off, shows its facts and actions | 2026-12-03, pull request #90 |
| T108 | Judge it: light evals with a baseline, `make demo`, the schema retro | 2026-12-04, pull request #91 |
| T097 | One name for the receptionist: "המזכירה", and "המזכירה הדיגיטלית" to customers | 2026-12-04, pull request #92 |
| T098 | Four more policy topics, and the owner's schema-retro decisions | 2026-12-04, pull request #93 |
| T201 | Review suggested facts on "מוח עסקי": every fact with its source, approve, edit, reject or approve many at once, undo of the owner's own changes | 2026-12-05, pull request #95 |
| T213 | A calmer "מוח עסקי": tabs, folded suggestions, one facts section at a time, search | 2026-12-05, pull request #96 |
| T203 | Be interviewed: "סוכן הקמה" asks in Hebrew, records each answer with the owner's words and an undo, readiness and "עדיין חסר" beside the chat, resume later, a publish warning for missing critical facts (ADR-025) | 2026-12-06, pull request #98 |
| T206 | Upload business documents (PDF, DOCX, TXT, CSV) from "מוח עסקי" → "מקורות" or the setup chat; suggestions with the file, page and quoted words, checked by code against the quote (ADR-026) | 2026-12-06, pull request #99 |
| T214 | Sign in with an emailed 6-digit code beside the password (sign in only, 10 minutes, one mail a minute); a new look for sign-in, sign-up and recovery with "show password" | 2026-12-07, pull request #102 |
| T215 | Continue with Google on sign-in and sign-up: a new account or the existing one with the same address, through Auth's Google provider (ADR-028); shown only when the owner's Google client is in `.env`. The owner's real try (criterion 11) waits for the stack restart | 2026-12-07, pull request #103 |
| T207 | Have the website read: "קריאת אתר" in the setup's מקורות step and on "מוח עסקי" → "מקורות"; the worker reads the owner's site only (public addresses checked at connect, 20 pages, 60 requests, robots.txt), suggestions with the page and quote, the setup chat says what each source found, stalled jobs run again (T066), a local demo site (ADR-027) | 2026-12-07, pull request #101 |
| T216 | The new look everywhere: light navy-and-cobalt tokens, Inter and Heebo, the two-facet logo and favicon, the kit in `packages/ui` (buttons, fields, badge, alert, tabs, segmented control, dialog, empty state, skeleton, page header), the sidebar and header, AuthFrame, `docs/design-system.md` (ADR-029) | 2026-12-08, pull request #107 |
| T219 | Setup agent, sources and playground chat in the new look: one shared chat (bubbles, action lines, composer), the stepper, readiness bars cobalt and amber, sources as one card | 2026-12-08, pull request #109 |
| T220 | The Business Brain in the new look: version bar and draft banner, counters, kit tabs, waiting suggestions (conflicts first, folded groups, sticky bulk bar), the facts table that scrolls in its box on a phone with a sticky name column, changes and undo, the section, entry and suggestion forms on kit fields; status pills are the kit Badge | 2026-12-08, pull request #108 |
| T218 | Businesses list as a structured list, the create-business form as a guided setup, the overview led by setup progress and the next step, and the account page, in the new look | 2026-12-08, pull request #110 |
| T217 | The signed-out pages in the new look: sign-in, sign-up, recovery and home in AuthFrame (editorial headline, panel after the mockup, an SVG tower), segmented sign-in ways, field icons, the eye in the field, a chevron on submit, the 404 | 2026-12-08, pull request #111 |
| T221 | The redesign checked: every route in Hebrew and English at phone, tablet and desktop; one primary per view, kit errors and cues everywhere, a full-height sidebar, the eye at the field's end, folded sources in setup, two-column setup from `lg`, an open create form, wrapping Brain tabs, shared icons in the kit | 2026-12-08, pull request #112 |
| T209 | Settle a disagreement on "מוח עסקי": values that differ are one card with each value's sources, quotes and dates, the owner picks one and the rest close; a fact found twice is one line; near names ask "אולי זה אותו שירות?"; a price against an amount in the description warns; a file's own date shown when code confirms it (prompt `document-extract-v3`); `make eval EVAL_ARGS="--set conflicts"` | 2026-12-08, pull request #113 |
| T211 | Set how the receptionist speaks: "הגדרות מזכירה" with tone, reply length, greeting, languages, topics to avoid and when to hand off, one Save with undo; "הצעה מתוך הראיון" suggests the empty ones from the interview (prompt `preferences-suggest-v2`, code checks every field, fixed defaults for handoff and topics); the published settings reach the playground; `make eval EVAL_ARGS="--set preferences"` | 2026-12-08, pull request #115 |
| T212 | Judge Phase 2: `make eval EVAL_ARGS="--set all"` runs every set under one cap against pass marks (conflicts, interview and preferences 0.90, page attribution 0.95) with the D8 count; on Haiku every set passed; "no landline, only WhatsApp" no longer a none (`interview-extract-v5` and a phone-only check); the setup screen's empty red alert gone; `make demo-brain` and `docs/runbooks/demo-phase-2.md`, rehearsed | 2026-12-09, pull request #116 |
| T222 | A fact the owner typed or said shows "אתם" ("You") as its source on the facts tab, so every fact shows its source (owner, 2026-12-09) | 2026-12-09, pull request #117 |
| T226 | The receptionist's profile on "הגדרות מזכירה": a summary built by code from the saved settings, what is missing and what to improve, three groups with a greeting preview, saved vs published in one line (owner's plan `docs/plan/receptionist-settings-plan.md`) | 2026-12-09, pull request #120 |
| T227 | Describe the receptionist in your own words on "הגדרות מזכירה": per-field suggestions with current vs proposed, reason, source and the verified quote; approve, edit or reject each, or approve all; a held value changes only by its own approval; a declined value is not suggested again (prompt `preferences-suggest-v3`) | 2026-12-09, pull request #122 |
| T223 | Setup starts on מקורות: the website field and the drop zone in the chat, "ממשיכים" / "אין לי, נמשיך" (the only writer of `has_sources`); the agent never asks how the receptionist speaks, and the ready step's "מה עוד חסר" links those to "הגדרות מזכירה"; four states, one migration that moves old sessions with an audit row each; prompts `interview-ask-v7`, `interview-extract-v6` | 2026-12-09, pull request #121 |
| T224 | Setup in short chapters: a chapter header and bar, a clean chat per chapter with recaps whose undos work, thinking stages moved by a real `recorded` event, end cards with "ממשיכים", optional questions passed, "לפרק הקודם", "להשלמה" asks the clicked item first, a smaller readiness panel and the phone "N%" `Dialog`; one migration (`chapter`, `passed`, backfill); prompts unchanged, cassette re-recorded | 2026-12-10, pull request #124 |
| T225 | Answer with a tap under the setup agent's question: two-button choices, a choice with an amount (deposit, cancellation), ways to pay with up to 3 checked extras the owner named, the week's hours and a services list, each sent as one fixed sentence through the existing extraction; free text always open; model options checked by code (no action words, no conditions); prompt `interview-ask-v8`; one migration (`panel`, `panel_dropped`) | 2026-12-10, pull request #125 |
| T301 | Book in the playground: "הגדרות מזכירה" sets what she may do (booking, leads, upselling, outside hours, typed handoff rules, one Save); she offers the demo calendar's free slots as choices, reads back and books only after a yes (checked in code), says "booked" only after the calendar confirmed, takes a lead when nothing suits; snapshot schema v2, `bookings` and `leads`, prompt `receptionist-v7`, ADR-030 | 2026-12-11, pull request #130 |
| T307 | "פרסום": publish is blocked by four gates (a document, critical facts, an open critical conflict, a handoff with no "when"), shows what changed against the live version in owner words, publishes only the draft the owner saw (`draft_changed`), history and restore; "מוח עסקי" links to it | 2026-12-11, pull request #129 |
| T315 | A customer on WhatsApp, simulated on the laptop: `make whatsapp-sim` plays a customer through the real path (signed webhook, stored once, worker turn after a 3 s quiet gap, rendered send at most once): text, reply buttons, a list, booking from a list with the verified phone; duplicates, out-of-order and bursts get one reply, a voice note or image one fixed line, nothing outside the 24 h window, 1.00 USD a day per business on WhatsApp turns; `channels` module, ADR-031, ADR-032, WhatsApp eval set (17 cases) | 2026-12-12, pull request #132 |
| T303 | Connect Google Calendar on "חיבורים" (OAuth through the web, state + PKCE, fixed redirect `127.0.0.1:3000/auth/google-calendar`): the card shows the account, what she can do, "בדיקת חיבור" and "ניתוק"; bookings from the playground (owner and administrator only) and the WhatsApp worker land in Google (free/busy, insert with the booking key's id, read back on retry), a database claim stops two chats double-booking; an expired or revoked connection says "צריך חיבור מחדש" and she takes a message; the `calendar` publish gate; the refresh token sealed with AES-256-GCM bound to its row, the key made by `make up`; four tables, ADR-033, ADR-034; CI on a fake Google | 2026-12-12, pull request #133 |
| T230 | The setup interview stops at 0.50 USD a day per business (rolling 24 h, `SETUP_DAILY_CAP_USD`): the next message gets the approved Hebrew line, no model call, nothing written, the message kept; checked on the server at each turn's start, turns of one business serialised, failed and re-sent turns counted, read through `llm.spent_since` | 2026-12-12, pull request #134 |
| T229 | `make eval EVAL_ARGS="--set conversation"`: 12 multi-turn Hebrew scenarios against today's setup agent, unchanged; per-dimension rates beside the owner's targets, each failure labelled model vs architecture/prompt, blind transcripts to rate, `--estimate` and an owner-approved `--model` comparison. Haiku baseline: retention 47 %, owner questions 0/21, unnecessary questions 15 %; Sonnet 5.5 (owner's yes) turns no failure into a pass: the gap is architecture and prompts. Paid $0.70 | 2026-12-12, pull request #135 |
| T231 | Read the Setup Agent v2 design: six Hebrew example conversations (drafts), D1–D7 decided against the code, a confirmation rule where code picks the value and writes the question and a bare "כן" approves only that, context blocks instead of tools, limits and cost against the 0.50 USD cap, rollback by flag, a case-by-case eval plan, the property-management paper test, and build rows V1–V7; ADR-035 (Proposed): plain code, no LangGraph. Docs only | 2026-12-12, pull request #136 |
| T233 | Setup Agent v2, row V1, behind `SETUP_AGENT_V2=1`: the setup chat remembers the last 8 exchanges (a price the owner was unsure of, confirmed turns later, lands on the right service), says only what this turn recorded (code checks every sentence against the rows written, the Brain and the owner's words; links only if given), answers the owner's own questions from the Brain or with "עוד לא נרשם", and "תודה" gets no question and no end card. Flag off: v1 unchanged. Owner questions 21/21 (T229: 0/21), retention 80 % (47 %). ADR-035 Accepted; Hebrew drafts | 2026-12-13, pull request #140 |
| T234 | Setup Agent v2, row V2, behind `SETUP_AGENT_V2=1`: "תדלגו על המייל" passes an optional item for good, "שישי עוד לא החלטנו" or a critical decline puts it off (back in השלמות), facts said beside a decline still land, no question is asked a third time running; code keeps a set-aside only when the words name its topic and a decline (template data); prompts extract-v8, reply-v3; merged without a new eval baseline (criterion 12 not met, owner's call) | 2026-12-13, pull request #142 |
| T235 | Setup Agent v2, row V3, behind `SETUP_AGENT_V2=1`: the agent offers one waiting suggestion in code's words ("תספורת גברים: מחיר 70 ₪ (מחושב ממה שאמרתם). לאשר?") and a bare "כן" approves exactly it (interview, website or file); anything else fails closed; the model never writes the offer; a refused reply is retried once; reply-v5; new interview v2 baseline | 2026-12-13, pull request #143 |
| T237 | Setup Agent v2, row V4, behind `SETUP_AGENT_V2=1`: the chapters stay on the screen, but the agent is not held to them: it asks an earlier (or later) chapter's missing item when the owner just spoke of it, a bare answer is read against that question, and the turn that ends a chapter answers and asks nothing, with the end card, "ממשיכים" and the message box under it; candidates ranked across chapters (up to 6); prompt `interview-reply-v7`; interview v2 baseline from a clean run (safety 27/27 at 3/3, 170/174); 11 unused locale keys removed | 2026-12-14, pull request #144 |
| T306 | "סימולציה": scenarios made by code from the draft (each service, policy, typed handoff rule, unknown, out of policy, language switch, booking free/busy), as text or WhatsApp (burst, taps), pass or fail by code checks with the reason in plain Hebrew, cost, rerun; "פרסום" gate: ≥ 90% and no failed safety check on this draft and prompt; drafts stored (ADR-036), simulated bookings marked in the database and take no real slot; `make record-simulation` | 2026-12-14, pull request #145 |
| T324 | A returning WhatsApp customer's bookings (customer context phase 1): `bookings.contact_id`; code reads the contact's upcoming bookings into the prompt, checked against the calendar once per chat; code refuses a second booking until she has named the first by day and time; `/newchat` in `make whatsapp-sim`; `receptionist-v8`; ADR-037 | 2026-12-15, pull request #153 |
| T320 | One customer cannot silence the salon: per contact, a rolling day's spend share, outbound parts, replies and a 12-turns-in-10-minutes wait that loses nothing; a third identical text in a row is ignored; a per-reply part ceiling; one polite line then silence; every limit a bounded setting (owner's rule); `/flood` and `/fast` in `make whatsapp-sim` | 2026-12-16, pull request #155 |
| T323 | One business's spend cannot stop another's (gate G1): a platform-wide rolling cap read from `llm_calls` through one definer (each business at most a ceiling of it), failing closed; per-business caps on the playground, sources and preferences; only a turn's first call meets the platform cap; every cap and window a bounded setting; ADR-039 | 2026-12-16, pull request #158 |
| T238 | Faster CI: ten legs instead of five (integration in six groups by file family, tenant-isolation in two, e2e alone), every test still run once (guarded by `test_ci_workflow.py`); 30 min down to 10.8 min on the pull request's run | 2026-12-14, pull request #146 |
| T239 | Faster CI: the test helpers' `psql()` runs each statement over a kept local connection as `postgres` (identity checked, PG* env shut out, COPY and backslash commands refused) instead of a `docker exec psql` per call; migrations, `-1` and `\warn` scripts stay on docker; `isolation-matrix` 11.8 → 3.1 min, CI 12.0 → 8.2 min | 2026-12-14, pull request #147 |
| T240 | Faster CI: Playwright runs spec files on 3 workers (`E2E_WORKERS` overrides; files keep their order, no retries), shared e2e state audited and documented, two specs now write SQL where the API reads it; Playwright 5.8 → 2.8 min on CI, `e2e` leg 7.7 → 5.0 min, CI 7.9 → 6.8 min | 2026-12-14, pull request #148 |
| T241 | CI keeps the five Supabase images in GitHub's Actions cache: `ci-images.yml` (push to `main` on image changes, dispatch, Mondays) saves them once, the nine stack legs load them before `make up` and pull only on a miss; pull requests may only read the cache (`cache-mode: read`); `details` e2e gets a 90 s budget under parallel files | 2026-12-14, pull request #149 |
| T309 | "שיחות": every WhatsApp conversation; a handoff pauses her, the owner answers and gives it back | 2026-12-17, pull request #165 |
| T451 (B1) | `make billing-catalog` prints the placeholder catalog and the next periods; money and the price lock (ADR-038) | 2026-12-16, pull request #156 |
| [T452](T452-billing-account-and-subscription.md) (B2) | "חיוב" shows the demo salon's trial and its period; billing details saved | 2026-12-16, pull request #156 |
| [T453](T453-billing-usage-ledger.md) (B3) | Usage this period on "חיוב" after `make whatsapp-sim` | 2026-12-16, pull request #157 |
| [T454](T454-billing-rating-engine.md) (B4a) | The pure rating engine (statement lines from plan, usage and credits) | 2026-12-16, pull request #156 |
| [T455](T455-billing-statements-and-close.md) (B4b+B5) | The statement preview, adjustments, period close and the cross-tenant tick (ADR-040) | 2026-12-16, pull request #159 |
| [T456](T456-billing-payment-port.md) (B6a) | `PaymentPort` and a fake that plays approve, decline and "charged then timed out" | 2026-12-16, pull request #156 |
| [T457](T457-billing-charges-and-dunning.md) (B6b) | Charges on the fake: a card on file, a closed statement charged, dunning to suspended, an unusual bill held for review (ADR-041) | 2026-12-16, pull request #160 |
| [T458](T458-billing-limits-in-shadow.md) (B6c) | Limits in shadow: with `BILLING_ENFORCEMENT=shadow` a customer's turn that would have been limited (suspended, no subscription, a feature not included, an allowance used with no overage price) is recorded as an audit event, never enforced; `make billing-shadow` prints it with new contacts a day | 2026-12-16, pull request #161 |
| [T325](T325-conversations-workspace.md) | "שיחות" as a three-panel workspace after the owner's plan and picture: the customers, "פרטי שיחה" (status, why it waits, next step, customer, activity, appointments, context, handoffs, cost) and the chat, the widest, with ONE control in its header and the box across it; no attachment; a dialog for the details below 1360 px | 2026-12-17, pull request #167 |
| [T318](T318-whatsapp-phone.md) | Connect the WhatsApp test number and chat from your own phone through a tunnel; the booking lands in Google Calendar | 2026-12-17, pull request #166 |
| [T038](T038-web-proxy-hardening.md) | No page can be framed by another site; odd URL spellings (`/EN/`, `/%65n/`) get the 404 in the right language; the language switch drops an unsafe `next` | 2026-12-17, pull request #168 |
| [T051](T051-request-limits.md) | A request body over 256 KB is refused before it is read; per account 120 Brain writes a minute and 20 publishes or rollbacks in 10 minutes; at most 10 businesses per account (a Hebrew line on the create form); a failed source's bytes count in the daily upload cap; a Storage refusal is a 403 | 2026-12-17, pull request #170 |
| [T321](T321-block-contact.md) | Block a contact in "שיחות": a confirmation and optional reason, a badge, "ביטול חסימה", "חסומים", the block history and held messages; a blocked contact's messages are stored but queue no job and nothing is sent; owner and administrator only, audited; the handoffs insert narrowed for WhatsApp chats (T309 S3) | 2026-12-17, pull request #169 |
| [T326](T326-whatsapp-typing.md) | She shows "מקליד/ה…" on WhatsApp while she writes: the turn marks the customer's newest message read with Meta's typing indicator before the model runs (best effort, `WHATSAPP_GRAPH_TYPING_SECONDS`; never on a turn that asks no model) | 2026-12-17, pull request #173 |
| [T327](T327-conversations-quieter.md) | "שיחות" opens no chat by itself: the list and one soft line beside it ("בחרו שיחה מהרשימה כדי לפתוח אותה."), no details panel until a chat is chosen; an open chat spreads to the left edge (the page is not held to 1200 px) | in review |
| [T329](T329-connector-logos.md) | Each card on "חיבורים" starts its heading with its connector's official logo (Google Calendar from Google's Workspace pack, the WhatsApp glyph from Meta's), unchanged, 32 px, in place of the grey "G" / "WA"; sources and rules in `docs/references/connector-logos.md` | 2026-12-17, pull request #175 |
| [T328](T328-calendar-phone.md) | A booking's Google Calendar event shows the customer's phone: `טלפון: 050-123-4567` in its description (the title stays service and name; no phone, no line); the "חיבורים" calendar card and ADR-030 say so | 2026-12-17, pull request #176 |
| [T043](T043-worker-login.md) | The worker's own login: `aibos_worker` is the only login that can become the job and queue roles, `aibos_api` holds `authenticated` only, and the sealed WhatsApp token is read through one function (ADR-044) | 2026-12-19, pull request #179 |
| [T331](T331-calendar-reliability.md) | The worker removes a Google Calendar event our booking made but never recorded, only while nobody has changed it, and deletes old booking claims (`calendar.reconcile`, every 5 minutes; ADR-030 and ADR-034 notes) | 2026-12-20, pull request #181; the owner's try on a real calendar (criterion 14) is open |
| [T330](T330-receptionist-rules.md) | She says only what is true: code decides the customer agreed to exactly this booking (a full read-back, then a plain yes beside known harmless words only), a clear yes books at once, and after a calendar failure she says neither "booked" nor "not booked" (`receptionist-v10`; ADR-023 and ADR-030 notes) | 2026-12-28, pull request #180; the WhatsApp baseline is still v8's |
