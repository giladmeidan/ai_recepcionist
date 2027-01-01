---
id: T381
title: Somebody is told when the receptionist stops working
group: later
track: full
tags: ai, schema, security, ui
depends: T353, T379, T380
touches: `apps/api` (`channels`, a little of `receptionist` and `core`), `apps/workers`, a migration, the words of one handoff reason in `apps/web`, runbook, an ADR
status: done
lane: project thread
branch: task/T381-no-silent-failures
pr: 248
done: 2027-01-01
waits: the Mac (migrations, a look at the mailbox, merge)
spend:
---
# T381: Somebody is told when the receptionist stops working

## Brief (plan of 2027-01-01, read at 81ececc; nothing is built; no vendor is assumed)

### Goal
A customer who wrote during a fault still gets a real answer, or a person who sees that they wait. And we hear of a fault in minutes, not from a customer.

### Today, read in the code
| Fault | What happens | Who hears |
|---|---|---|
| The model is down, slow or refuses our key | The turn ends failed, the customer is asked to write again, and the message counts as answered (`channels/inbox.py`, "UNANSWERED"). No second try | Nobody; a log line, and a count inside that chat |
| A spending cap of the platform or of the model account is reached | Every customer gets "not available right now" | Nobody |
| Meta refuses the token while sending | The part is marked failed. The card on "חיבורים" still says connected, until "בדיקת חיבור" is pressed. Each new message still pays for an answer nobody gets | Nobody |
| The worker is dead, or a turn's job failed three times | The message stays stored and unanswered, until the customer writes again | Nobody; `/health` checks the API's database only |

Works already: Google refusing the calendar's access marks that card by itself. "סקירה" already says "צריך לחבר מחדש את וואטסאפ" when the WhatsApp card does.

### In scope
**A. The customer**
1. **Tried again.** When the model was down, slow, too busy or refused our key, the message stays unanswered and the job comes back: after 30 s, then with growing gaps up to 8 minutes, for one hour.
   At the first failure the customer gets one line, once: she received it, has a short problem and will answer here, no need to write again. What they write meanwhile is answered together, in one reply.
2. **Only when it is safe:** nothing was booked, moved, cancelled or taken as a message in that turn. Otherwise no second try: point 3 at once.
3. **Then a person.** After the hour, after a second failure in a row of another kind, or when Meta refused the reply for the token or the account, the chat is handed to a person by code,
   as the message limit does today (`record_code_handoff`): it is in "ממתינות", in the badge and on "סקירה", with the reason "היא לא הצליחה לענות".
4. **A lost message is picked up.** One unanswered for 5 minutes with no job waiting gets its job again, at most three times.

**B. The connection**
5. When Meta refuses the token on a send, the worker confirms it with the same free read as "בדיקת חיבור" and marks the card. "חיבורים" and "סקירה" then say so with no press.
   While it is marked, a new message repeats the read first: still refused, no model is paid and the chat waits for a person; fine again, the mark goes and she answers.

**C. We are told**
6. **The watch**, once a minute in each worker process: a lane that went silent (2 minutes), the oldest unanswered message (5 minutes), the model failing (at least 3 failures and half of the calls in
   10 minutes, or one refused key), a platform cap reached, a connection refused, a job that failed for good. Each is a setting.
7. **One alert when it starts, one when it ends**, and a reminder every 6 hours; never one per customer. Kept as rows, so the history can be read.
8. **Where it arrives:** always a log line with a fixed name; and an email through `AlertPort`, by the standard mail protocol any mail provider speaks. Tried in the local mailbox that is part of the stack.
   Nothing leaves the machine and no account is needed. A real mail account comes with hosting (T382), with its own yes.
9. **An address for any outside monitor:** ok, or not ok with which part, for when everything of ours is down. Closed unless its key is set; no number, name or id in it.
10. A runbook: each alert, what it means, what to do; and the fixed names of the log lines, so any log service can read them.

### Out of scope
Choosing or paying for a monitoring, error-tracking or mail service; telling a salon's owner outside the app (T407); dashboards, traces and cost reports (the rest of T403); sending again a reply Meta refused, by itself,
after a reconnect; a second model provider; the setup agent, the practice chat and simulations, where the person sees the error; anything she says in a working turn (no prompt or tool changes).

### Design, for the builder
1. **No new state for a retry.** The ending is `turn_failed` with its code and `retry: true`; `NOT_TAKEN_SQL` and `_without_retaken` treat it as they treat `interrupted`, so the model reads the message once. Attempts and the first
   failure's time come from the events. The wait is `deps.defer`, so no place in T379's lane is held; a little randomness keeps all chats from coming back together.
   Attempts count neither toward the chat's 40 turns nor toward the customer's limits; both spend caps are read before each.
2. Codes tried again: `model_overloaded`, `model_timeout`, `model_rate_limited`, `model_unavailable`, `turn_timeout`, and `model_error` split so that only an unreachable provider counts. `budget_exhausted` is not (the cap lasts a day): alert only.
3. `MessagingCode` gets `TOKEN_REFUSED` and `ACCOUNT_REFUSED`; the other refusals stay `REFUSED`. At most once stays as it is: no part with a row is sent again.
4. **Migration, additive:** two small tables in `private` (each lane's last sign of life; the incidents, one open per kind and connection), two bounded functions for the worker's login (the watch's numbers; the messages to pick up) and
   one for the API's login (ok or not, no ids). The job role may update the two "last check" columns of its own business's connection (today read only; `integrations` has the same since T303). No customer text, phone or name in the tables, log, mail or address.

### Order with the work in progress
| Work | Meets T381 in | So |
|---|---|---|
| T353 (#228) | `channels/turn.py`, `receptionist/turn.py`, `loop.py`, `conversations.py` | Part A waits until it is merged |
| T379 | `worker.py`, new `lanes.py`, `core/settings.py`, the queue | Parts A4, B and C wait: the watch is per lane. T379 recovers jobs of a dead worker; T381 only notices, and picks up a message with no job |
| T380 (#240) | `inbox_reads.py`, which reads the "unanswered" rule | No shared file to change; T381 comes after, and its "same answers" test must pass |
| T373, T378 | Settings, texts | No clash: no dashboard file changes here |

Recommended: start when T353 and T379 are merged.

### Steps (each leaves the checks green)
1. Migration, and the security review of it. 2. Part A. 3. Part B. 4. Part C. 5. Runbook, ADR, a rehearsal of each fault on the local stack.

### Acceptance criteria (scripted model, fake Meta, local stack; no paid call)
1. The model is down for 10 minutes: the customer gets one line at once and a real answer within 10 minutes of its return. Three messages written meanwhile get one answer.
2. It is down for over an hour: the chat waits for a person in "שיחות", the badge and "סקירה", with the reason in Hebrew and English. She stays silent there until it is given back.
3. A turn that booked and then failed is never tried again: one booking, and the chat waits for a person.
4. A "כן" to a booking, a move or a cancellation that met a fault does, on the retry, exactly what it was a yes to, once, or asks again. Never twice and never something else.
5. Blocked, paused, past 24 hours or over a cap: no retry, as today.
6. Meta refuses the token on a send: within a minute the card and "סקירה" say so with no press. A refusal of one recipient or a rate limit does not mark it. The next message makes no model call. After a reconnect she answers new messages.
7. Kill one lane: the other raises the alert within 3 minutes, and one when it is back. Kill both: the monitor's address says not ok within 3 minutes.
8. 200 customers and 20 salons hit by one fault give one alert when it starts and one when it ends. Two watching processes send no double.
9. The email arrives in the local mailbox. A mail server that is down neither stops nor slows an answer, and the alert is sent later.
10. Planted names, phones, message texts and keys appear in no alert, log line, incident row or answer of the address. Without its key the address says nothing.
11. Tenant isolation: the job role marks only its own business's connection; the new functions refuse every other login and values outside their bounds.
12. A quiet day, a deploy of under 2 minutes, a salon with no live version and a customer who waits for a person raise no alert.
13. Her working turns are unchanged: the recorded conversations and prompt pins pass unedited.

### Files likely touched
`modules/channels/{turn,inbox,outbox,port,graph,fake_graph,whatsapp_connect}.py`; `modules/receptionist/{turn,loop,conversations,whatsapp_texts}.py`; `core/{health,settings}.py`; new `core/alerts.py` and `aibos_workers/watch.py`; `worker.py`, `lanes.py`, `whatsapp.py`;
`supabase/migrations/` (one or two files, later than T379's); `apps/web/src/conversations/view.ts`, `messages/{he,en}.json`; `.env.example`; one line in `supabase/config.jsonc` (opens the local mailbox's port); a new runbook, an ADR (our own watch and a mail port; what an outside monitor must still cover), `overview.md`. No Guarded file.

### Tests
Unit: which failure is tried again, the gaps, when an incident opens and closes, each Meta code. Integration: each criterion, with a moved clock instead of waiting. Isolation: the new grant and functions. One browser test: the reason in "שיחות".

### Review panel
`reviewer`; `security-reviewer` (a new right, functions across businesses, a new address); `qa-reviewer` (`schema`, `ai`; races and kills); `eval-engineer` (confirms that no request of a working turn changes); `ux-reviewer` (the line and the reason). Then `verifier`.

### Risks
- **A double action on a retry** is the worst case: points 2 and criteria 3 and 4, tested with T353's changes too.
- **Many chats wait for a person after a long fault**, and she is silent in each until it is given back. That is the price of not pretending; the hour is a setting.
- **All our processes down at once send no email.** Only an outside monitor that asks the address can tell; choosing one belongs to T382.
- **Too many alerts** are soon ignored: few kinds, limits as settings, one email per fault.
- **The Mac:** the migration, a look at the email in the local mailbox, the merge (standing yes). No paid test.

### Questions for the owner
One card (T381-1): the goal, scope and criteria, with these recommendations: email as the place where alerts arrive, tried locally first; one hour of retries, then a person; the narrow new right of point 4 of the design.
The new Hebrew (one line to customers, one reason) goes to the inbox as `wording` when it is built.

### Owner approval
Needed: yes (`schema`, `security`). Given on: 2027-01-01, 09:38 UTC, "Yes, build it, with email alerts" on the card for this plan (project thread "Notice failures nobody hears about").

---

## Build log

Two builders side by side: A1 to A3 and B; the migration, A4 and C. Started on the owner's yes before T353 merged, on top of its branch (the coordinator's ask); `main` with T353 is in since.
- **Retry:** `turn_failed` with `retry: true`; `NOT_TAKEN_SQL` and everything that reads the chat treat those tries as absent. Attempts, the first failure and the gap come from the events. Safe means: no succeeded tool row, no write attempt
  in the log, no writing call cut by the deadline (that one is known in memory only, as it leaves no row). `model_error` got no new code: `may_pass` decides by the kind of error.
- **Token and account:** `MessagingCode` names both. `reconnect.py` confirms with the button's read, locks the row and compares the sealed token. Marked and still refused: no model call, a person.
- **Watch:** every serving lane, three tables in `private` (the third counts pick-ups, at most 3 a message), bounded definer functions. It shares the ticks' two connections; the sum is 96 of 97.
- **Numbers:** migrations `20270101180000_watch.sql` and `20270101180001_watch_job_grants.sql`, ADR-051 (050 and 20270101170000 are T383's).
- Outside the list: `tools/service.py` (`turn_wrote`), `channels/inbox_reads.py`, `core/watch_store.py`, an index on the queue's failed events, the WhatsApp reference, `job-queue.md`.
- Old expectations changed on purpose: a refused token is `token_refused`; the job role may now write `last_check_code`, so the isolation test tries `verified_name`; `/health/service` joins the open routes.
- **Run:** WhatsApp files 464 passed (3 old expectations then fixed), receptionist 539, diary, inbox and simulation 508, unit tests of api and workers 9,945 (one timing test passed only alone), isolation and worker 1,215.
  On the joined tree with the real migration's grants: retry and reconnect 120 passed, watch and job role 62; lint, typecheck, imports clean. Cassettes and prompt pins unedited.
- By hand: a real customers process mailed "background lane silent" and its end to the local mailbox, through a forwarder (port 54325 opens at the stack's next restart).
- **Not verified:** real Meta, a real mail server, the mailbox port after a restart.
- **Limits:** a message near 24 hours old when a fault starts expires with no handoff; a member can raise a false `model_failing` through `llm_calls`, which tells only the operator; a send that Meta refuses for its token while its read still says ok hands the chat over with "reconnect first" while the card says connected; an existing `.env` has no `ALERT_*` lines, so mail is off there until they are copied.

---

## Review — one round

All five read 723bc54, once.

### Code: `reviewer` (changes needed, now made)

| # | Severity | Where | What is wrong | Status |
|---|---|---|---|---|
| C1 | major | `diary_change.py` `_held_before` | A refusal of a failed try held the same message on its retry | fixed in 938c7f4 |
| C2 | major | the watch, `job_failed` | Raised by a website or a file that cannot be read | fixed in 1c83d7d |
| C3 | major | `watch.py`, the lane beat | A beat once a minute: a deploy could raise a false alarm | fixed in 1c83d7d |
| C4 | minor | `channels/turn.py` | After the holding line, a failure of another kind left neither an answer nor a person | fixed in 9f36273 |
| C5 | minor | the credentials key | A wrong key raised a mail per connection (grouped now); an empty key raises none (before the pilot) | fixed in 1c83d7d |
| C6 | minor | `alerts`, the mail lease | Several mails on one lease could be sent twice | fixed in 1c83d7d |
| C7 | minor | `conversations.spec.ts` | The promised browser test was missing | fixed in 1693a23 |
| C8 | minor | `channels/turn.py` | `refused` was kept from one round to the next | fixed in 9f36273 |

### Security: `security-reviewer` (changes needed, now made)

| # | Severity | Where | What is wrong | Status |
|---|---|---|---|---|
| S1 | major | the watch, `job_failed` | The same as C2 | fixed in 1c83d7d |
| S2 | major | `watch_unanswered` | Its cost had no bound and could stop the whole look (now 0.2 to 0.5 s on the same data, each read with its own limit) | fixed in 1c83d7d |
| S3 | minor | `start.sh`, the API and the listener | They are given the mail password and the health key | before pilot |
| S4 | minor | the watch | One mail for each refused connection | fixed in 1c83d7d |
| S5 | minor | `/health/service` | Another method answered 405, so the address showed itself | fixed in 1c83d7d |
| S6 | note | ADR-051, the runbook | A member can raise a false model alert; only the operator is told | fixed in 1ed6297 |
| S7 | note | the watch | Small bounds and words | fixed in 1c83d7d |

### Tests: `qa-reviewer` (changes needed, now made)

| # | Severity | Where | What is wrong | Status |
|---|---|---|---|---|
| Q1 | blocker | CI, `checks` | A `delete` in the migration made the list of red migrations wrong (the delete is gone, the test is untouched) | fixed in 1c83d7d |
| Q2 | major | `test_whatsapp_retry.py` | No test with a real deadline that cuts a call | fixed in 9f36273 |
| Q3 | major | `test_whatsapp_retry_yes.py` | No test for a write whose result is unknown | fixed in 9f36273 |
| Q4 | minor | the same | No test for a tapped move or cancellation | fixed in 9f36273 |
| Q5 | minor | `worker.py` | Nothing proved that the worker starts the watch | fixed in 1c83d7d |
| Q6 | minor | the retry tests | Taking over and the 24 hours were not tested | fixed in 9f36273 |
| Q7 | minor | the watch tests | The pick-up was not tested to its end | fixed in 1c83d7d |
| Q8 | minor | `conversations.spec.ts` | The same as C7 | fixed in 1693a23 |
| Q9 | note | `channels/turn.py` | A write, then a failure that is not tried again: now a person | fixed in 9f36273 |
| Q10 | note | the tests | Three small gaps | fixed in 9f36273 |

### Screens: `ux-reviewer` (changes needed, now made)

| # | Severity | Where | What is wrong | Status |
|---|---|---|---|---|
| U1 | major | "שיחות" | A chat that waited for a retry was marked "נענתה" | fixed in 9f36273 |
| U2 | major | "שיחות" | A reply that WhatsApp refused looked sent | fixed in 9f36273 |
| U3 | major | "שיחות" | Nothing said to reconnect first | fixed in 9f36273 |
| U4 | minor | the transcript | The fixed lines are not shown in it | before pilot |
| U5 | minor | `messages/en.json` | The English reason was unclear | fixed in 9f36273 |
| U6 | note | the Hebrew reason | Another wording, in the inbox (T381-2) | note |
| U7 | note | the English screen | The summary is stored in Hebrew, like the others | note |

### Her answers: `eval-engineer` (changes needed, now made)

No cassette or prompt pin was edited; a working turn sends the same request. An hour's outage costs about 0.15 to 0.25 USD a chat at most, inside the caps.

| # | Severity | Where | What is wrong | Status |
|---|---|---|---|---|
| E1 | major | `diary_change.py` | The same as C1 | fixed in 938c7f4 |
| E2 | major | `channels/turn.py` | The same as C4, for a cap met between the tries | fixed in 9f36273 |
| E3 | minor | the spend | A call cut by the deadline is counted at its full reservation | before pilot |
| E4 | minor | `test_whatsapp_retry_requests.py` | Nothing held that a retry asks the model the same | fixed in 9f36273 |

**After the fixes, limits that stay:** a fault of ours that fails every reading of files, storage down included, raises no alert, only the owners see it; a look is now every 30 s and a beat every 15 s (the brief says once a minute); a chat that already waits for a person gets a second row with the refusal; an existing expectation changed on purpose: `test_over_the_cap_the_next_try_asks_no_model`.

---

## Verification

Verifier, 2027-01-01, 539b822. Rig: one throwaway database (`throwaway_run.py --cmd`), the API, the two lanes as two real processes, the web app, Mailpit through a local forwarder on 54325; scripted model, fake Meta, invented names. Times are UTC.
**CI on 539b822 was red**, 3 tests: the route walk had no case for the address's other methods (fixed in 261fee4); `test_user_transaction_deadline` (1.54 s against 1.5) and `diary-settings.spec.ts:47` (a dialog pressed while it closes), both in code this branch does not touch: the first passed 3 of 3 here, and both are run again by CI on the last commit.

AC 1: pass. Model down from 17:48:34 to 17:58:34: one line at 17:48:34, tries at 17:49:05, 17:50:09, 17:52:17, 17:56:21, one answer at 18:04:50 (6 min 16 s after the return) with all 3 messages (`sources` `a`, `b`, `c`). 12 messages from another customer also got one line and one reply (`12 msgs -> sources in answered turn: 12`).
AC 2: pass. The first failure moved back 3700 s (rows of the throwaway database): next try `{"code": "model_overloaded", "handoff": true}`, reason `receptionist_failed`; her next message `{"code": "paused"}`, no model call. Seen in "שיחות", the badge and "סקירה"; screenshots `tasks/evidence/T381/c2-handed-chat-{he-desktop,en-phone}.png`.
AC 3: pass. A turn that took a message and then failed (real worker): `action take_message` once, `turn_failed {"code": "model_overloaded", "handoff": true}`, no retry. A booking: `test_the_fault_after_the_booking_asks_a_person_and_books_no_more` passed.
AC 4: pass. `pytest -v test_whatsapp_retry_yes.py test_whatsapp_retry_requests.py test_whatsapp_retry.py` -> `56 passed in 63.05s` (typed and tapped yes: books, moves, cancels once; a later "no" books nothing; an old tap is `not_a_yes`).
AC 5: pass. While a retry waited: blocked -> no further model call; taken over -> `{"code": "paused"}`; message aged 25 h -> `window_closed`, no call; business cap -> `{"code": "budget_exhausted", "handoff": true}`, no call.
AC 6: pass. Token refused 17:50:50: same second `active|token_refused`, card "צריך חיבור מחדש" and "סקירה" with no press; next message, model calls `3 3`; reconnect 17:51:32 -> `model calls 3 4`, `sent`, `connected`. One recipient, rate limit, account: `test_whatsapp_reconnect.py` `16 passed`. Screenshots `c6-*.png`.
AC 7: pass. SIGKILL background 17:58:39 -> alert and mail 18:00:50 (131 s); restart -> end mail in 3 s. SIGKILL customers 18:13:47 -> mail 18:16:01 (134 s); restart -> end mail in 3 s. SIGKILL both 18:05:57 -> `/health/service` with the key `503` naming both lanes after 120 s; no key `404`.
AC 8: pass. `test_200_customers_of_20_salons_are_one_alert_at_the_start_and_one_at_the_end`, `test_two_watching_processes_send_one_alert` passed (`183 passed`, watch, alerts and health files). Live with two processes: one mail per start and per end.
AC 9: pass. Mail in Mailpit: `17:49:02 watch@aibos.localhost -> owner@aibos.localhost | [AI Business OS] Alert started: model_failing`. Server hanging: `answered and sent 0.4s after the webhook`, log `alert mail failed SMTPServerDisconnected`; the `job_failed` mail arrived 17:56:29, after the server was back.
AC 10: pass. Planted name, phone, text, `sk-` value, and the health key and test token: `mails searched 10 hits []`, three process logs `hits []`, `watch rows hits []`, address `503 hits []`; no key -> `404` to GET, HEAD, POST, DELETE, OPTIONS.
AC 11: pass. `test_the_worker_s_login_alone_calls_the_watch_s_functions`, `test_a_job_and_a_signed_in_user_may_call_none_of_them`, 31 out-of-range cases, `test_a_job_marks_its_own_business_s_connection_and_no_other` passed; `test_job_isolation.py` and `test_schema_self_check.py` `-k "not real"`: `499 passed`.
AC 12: pass. Both lanes stopped cleanly 18:08:47, started 18:10:27 (100 s): no lane mail by 18:13:38. Quiet day, no live version, waiting for a person: `test_a_quiet_day_with_customers_who_wait_for_a_reason_raises_nothing` passed.
AC 13: pass. `git diff origin/main` touches no cassette and no prompt pin; `pytest` of the LLM replay and the WhatsApp, receptionist and diary cassette files: `43 passed, 5 skipped` (the 5 are the record commands).

Unlisted, both fine: the owner took over and wrote while a retry waited -> only the owner's reply went out, the retry ended `paused`; reconnect with a wrong token -> `token_refused`, the card stays `needs_reconnect`.
Noticed: (a) a send Meta refuses for the token while the read still says ok hands the chat over with "reconnect WhatsApp first" while the card says connected (seen with a number the fake did not know for sends); (b) the holding line is not shown in the transcript (U4).
Out of reach here: real Meta, a real mail server, port 54325 after a stack restart.

Definition of done: `ai`: no `make eval`, as no prompt, schema or tool changed and no paid call was approved. The Hebrew wording waits in the inbox (T381-2) and stops nothing.

---

## Outcome

- Pull request: #248. A passing fault of the model no longer loses a customer's message, a refused WhatsApp token shows by itself, and one mail says when something stops and when it is back.
- For the Mac: apply `20270101180000_watch.sql` and `20270101180001_watch_job_grants.sql`; restart the stack once (opens the mailbox's port 54325); copy the `ALERT_*` lines of `.env.example` into `.env`.
- Added to `BEFORE_PILOT.md`: who is given the mail password and the health key; an empty credentials key raises no alert; the spend of a call cut by the deadline; the fixed lines in the transcript.
- A real mail account and an outside monitor belong to T382 and need the owner's yes.
- Docs: ADR-051, `docs/runbooks/alerts.md`, `job-queue.md`, `overview.md`.
