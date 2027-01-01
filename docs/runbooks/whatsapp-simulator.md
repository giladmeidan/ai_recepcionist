# The WhatsApp simulator (T315, T324, T309)

What the owner can try on a laptop: be a customer of the demo salon on WhatsApp. You type Hebrew in a terminal; the
receptionist answers as WhatsApp would show it (text, up to three reply buttons, a list); you book a slot from the list.
No Meta account, no phone number, no secret that is real. ADR-031 and ADR-032 have the reasons; the build log of
`tasks/T315-whatsapp-simulated.md` has what each step did.

## What runs

The simulator is not a shortcut around the product. A message you type goes the whole way a real one will:

1. the window (`make whatsapp-sim`) signs a Cloud-API-shaped body with the local test app secret and posts it to the
   API's own webhook, `POST /v1/webhooks/whatsapp`;
2. the API checks the signature on the raw bytes, stores the message once and wakes one job;
3. the worker waits until you have been quiet for 3 seconds, answers all your unanswered messages as one turn (the real
   receptionist, the real tools, the real calendar rules) and sends her reply through the messaging port;
4. there the port's local adapter (`WHATSAPP_SIM=1`) posts the Graph API's send body to the window, which shows it, and
   answers with the statuses Meta would send (sent, delivered, read), as signed webhooks too.

So a repeated message, the quiet gap, the 24-hour window, the numbered-text fallback and the booking behave as they will
on a real number. Her answers need a model: the worker calls Haiku (`ANTHROPIC_API_KEY` in `.env`), so every message you
send costs a little, and a business's WhatsApp turns stop at 1.00 USD a day (`WHATSAPP_DAILY_CAP_USD`).

## Start

1. `make up` (the local stack), then `make demo` (makes and publishes the salon "מספרת דנה", or leaves yours alone and says
   if it has unpublished edits; publish them in the app if you want them in the conversation: she answers from the
   live version).
2. `make start` in one terminal. It runs the API and the worker with the WhatsApp webhook on, `WHATSAPP_SIM=1` and two
   local test values (an app secret and a verify token; they are in `scripts/start.sh`, not in `.env`). `WHATSAPP_SIM`
   is accepted only with an explicit `APP_ENV=local`: with any other value the API and the worker do not start. Since T043 the
   worker logs in as `aibos_worker` (`WORKER_DATABASE_URL` in `.env`, written by `make up`) and refuses to start without it;
   here the API also serves the simulator's webhook, so it holds that login on the webhook's own engine (ADR-044 D2).
3. `make whatsapp-sim` in a second terminal. It signs in as the demo account, makes (or reuses) the salon's simulated
   WhatsApp connection as its owner, checks that the API's webhook answers, and waits for you. The migration of
   T315 must be on the database (it is applied when the task merges); before that the window says so and does nothing.
   The same goes for T309's migration (`staff_replies`, `conversation_resumes`): until it is applied to your local
   database, the worker cannot take a WhatsApp message at all. After the merge, apply it from the main checkout with
   `pnpm exec supabase migration up`.
   The same goes for T321's migration (`contact_blocks`, and the narrower `handoffs` insert): until it is applied, the webhook
   and the worker cannot read a block. Apply it from the main checkout with `pnpm exec supabase --agent no migration up`
   (never a reset), then restart `make start`: a worker on older code ignores blocks until it restarts.
   Options: `make whatsapp-sim WA_ARGS="--no-phone"` (a customer whose number WhatsApp does not share: she has no verified
   phone to book with), `--user-id`, `--phone`, `--script FILE`, `--html FILE`.

## What to type

| You type | What it plays | What you should see |
|---|---|---|
| any Hebrew | a text message | one reply, after about 3 seconds of quiet plus her thinking; the first one of a chat opens with the salon's greeting (T313) |
| `/tap 2` | a tap on option 2 of her last buttons or list | she goes on from that option |
| `/dup` | the last message again, the same bytes (Meta's retry) | no second reply |
| `/swap ראשונה \| שנייה` | two messages delivered in the wrong order | one reply that reads them in the order sent |
| `/burst היי \| רציתי לקבוע \| תספורת מחר` | three messages at once | one reply to all three |
| `/voice` | a voice note | a short text-only line, no model call |
| `/image` | a picture | the same line |
| `/late` | a message sent 25 hours ago | no reply (outside the 24-hour window; recorded as `window_closed`) |
| `/newchat` | your last chat ends (T324) | a line saying so; no message is sent. Your next message starts a new chat |
| `/flood [MINUTES]` | a NEW customer floods the salon in the background (T320): a different line every 2 seconds and 20 voice notes spread over the run | one short `[flood]` line per reply to her, a polite line to her once, then silence; you go on chatting and are answered as usual. Without MINUTES it runs until her contact line arrives and 2 minutes more (at most 45); with MINUTES, exactly that long. A summary at the end |
| `/fast` | another NEW customer plays a 12-turn booking, answering 5 to 10 seconds after each reply and tapping the first time she is offered | `[fast] turn N: reply in X s` for each reply, then the slowest; none waits and every delay is at most 30 s |
| `/help`, `/quit` | | |

Her buttons and lists show as `[1] ...` and `(1) ...`; she offers up to 3 short choices as reply buttons, up to 10 as a
list, and anything longer or odder as numbered text, to which you answer with the number as an ordinary message
(a bare number counts only after numbered text). A booking: ask for a haircut on a weekday, tap an hour in the list,
confirm with "כן"; she says it is booked only after the demo calendar took it. The same slot in the playground is then
taken, and the reverse.

## A flood, and a fast customer (T320)

`/flood` and `/fast` play customers other than you, each a NEW WhatsApp user with her own number, through the same
webhook, worker and window (her replies are routed to her, not to you). They show what the per-contact protection does
(`channels/protect.py`, `docs/plan/whatsapp-protection-plan.md`): the limits are the worker's settings
(`WHATSAPP_CONTACT_*`, `WHATSAPP_REPLY_MAX_PARTS`, `WHATSAPP_DUPLICATE_*`; `.env.example`), read when the worker starts.

1. `/flood`: at the default limits a line every 2 seconds gets about 12 turns per 10 minutes, so her batches are slowed
   (nothing is lost: they wait and are answered together), her contact line comes at about minute 32 to 35 (the replies
   or parts limit), and then nothing is sent to her; the run goes on 2 minutes more to show the silence. Meanwhile write
   as yourself: you are answered every time. The summary prints her turns, replies, parts (at most 61 in a day) and her
   model spend (at most a quarter of the day's cap). The counts are read, read only, from the local database the way
   `/newchat` reaches it, and are skipped with a line saying why when the stack is not this computer's.
2. `/fast`: she answers like a real customer, so nothing is slowed and nothing is limited.
3. To see a limit sooner, start the worker with lower ones, for example
   `WHATSAPP_CONTACT_TURNS_PER_WINDOW=3 WHATSAPP_CONTACT_WINDOW_SECONDS=60 make start`; `/flood 2` then shows the waits.
4. Every number of the two is an option of the window, shown by `--help`: `--flood-line-seconds`, `--flood-voice-notes`,
   `--flood-spread-minutes`, `--flood-max-minutes`, `--flood-tail-minutes`, `--fast-turns`, `--fast-delay-min`,
   `--fast-delay-max`, `--fast-limit-seconds` (the defaults are the `FLOOD_*` and `FAST_*` constants of
   `scripts/whatsapp_sim.py`).
5. The limits of a day apply to your own customer too: after a long try, her counts stay for 24 hours. `--user-id` makes
   a new one.
6. A flood costs a little (about 0.05 USD of Haiku; her share of the day's cap stops it); `/fast` about 0.01 USD.

## Three customers in our own diary (T352)

Set the demo salon up for the diary first (`book-in-playground.md`, "In our own diary"), with three people who do the
same treatment. The window listens on one port, so play the customers one after another (`/quit` between them):

```bash
make whatsapp-sim WA_ARGS="--user-id IL.90000000000000000001 --phone 972500000001"
make whatsapp-sim WA_ARGS="--user-id IL.90000000000000000002 --phone 972500000002"
make whatsapp-sim WA_ARGS="--user-id IL.90000000000000000003 --phone 972500000003"
```

Each asks for that treatment at the same hour and says "כן". "יומן" then shows three appointments at that hour, one for
each person. A fourth is not offered that hour.

## Move or cancel in our own diary (T353)

Set the demo salon up for the diary as above, with T353's migration on the database (see Start), and book as one
customer for a day at least two days ahead: a change is allowed until the salon's limit before the appointment (24 hours
unless "הגדרת התורים" says otherwise). Then, in the same window or after `/newchat`:

1. "מתי התור שלי?": she says it as "יומן" holds it now.
2. "אפשר להעביר את התור ל<day> בשעה <time>?": a summary with the old time and person and the new ones, and "להעביר את
   התור?". "כן": "התור הועבר". "יומן" shows it at the new time, marked "הועבר מצד הלקוח".
3. "אני רוצה לבטל את התור": a summary and "לבטל את התור?". "כן": "התור בוטל". It moves to "תורים שבוטלו", marked "בוטל
   מצד הלקוח", and the time is free again.

To see that nothing changes: answer "כן, אבל ב-12:00", "כן, אני רוצה את התור" or "לא"; ask to move an appointment you typed into "יומן" yourself
(she takes a message); write from another `--user-id` and name the first customer's day and time (nothing of it is
said); ask inside the limit (she takes a message). With "אישור שלכם לפני קביעה" set to every appointment she cancels, and
takes a message for a move. Each message costs a little (Haiku).

## A customer who comes back (T324)

A chat ends when it has been quiet for 24 hours, by the database's clock. To be a returning customer without waiting a
day, `/newchat` moves your newest chat (its row and its messages' events, nothing else) 25 hours back in the LOCAL
database, through `docker exec` on the local database container, the way `make demo-brain FRESH=1` reaches it. Your
bookings, the demo calendar and the clock are untouched, and the window says so. It refuses, and changes nothing, unless
the stack is this computer's (the same check as the whole window) and Docker is a local socket.

1. Book: ask for a haircut on a weekday, tap an hour in the list, give a name, confirm with "כן".
2. `/newchat`.
3. "מתי התור שלי?": she says the service, the day and the time, as the demo calendar holds them (if the calendar cannot
   be read she says it is from the salon's records and may have changed; an event you deleted is not mentioned).
4. Ask for another haircut: before she books, she names the one you have and asks whether this is an additional booking
   (code refuses a booking until she has).
5. "זה לבת שלי", a day and an hour, her name, "כן": a second booking is in the demo calendar, beside the first.

She only knows bookings made from the number you write from, in earlier chats; typing another customer's number shows
nothing of theirs. A booking under another name is said to be for that name.

## A handoff: she goes quiet and you answer (T309)

When a customer asks for a person, she hands the chat over and from then on says nothing in it; you answer from "שיחות" and
give the chat back. Try it (needs `make up`, `make demo`, `make start`, and T309's migration on the database, see Start):

1. `make whatsapp-sim`, then type `אני רוצה לדבר עם בן אדם`. She answers once, that the team will come back. (If the
   model did not hand the chat over, say it again plainly; or press "השתלטות" in step 4, which pauses her on any chat.)
2. Type two more messages, for example `שלום?` and `יש כאן מישהו?`. Nothing comes back: she is paused in this chat, and
   spends no model call on it. Each message is kept.
3. Open the app at `http://127.0.0.1:3000`, sign in as the demo account, then the sidebar's "שיחות". The customer is first in
   the list, marked "ממתינה לך"; open her. You see the three messages, her one reply, the silent records and the banner
   "המזכירה מושהית בשיחה הזאת".
4. Write a reply in the box and press "שליחה ללקוח". Its word goes from "ממתינה לשליחה" to "נשלחה" and "נמסרה" (the window
   answers with Meta's statuses), and the text shows in the simulator window within a few seconds. It is sent by the worker,
   once, and only while the customer's last message is under 24 hours old (past it the screen shows a notice in place of
   the box).
5. Press "החזרת השיחה למזכירה". The banner says the next message starts a new chat.
6. Type any message in the window: she answers it, as a new chat on the live version. She does not know what you wrote.

A customer who stays quiet for 24 hours after a handoff is answered by her again on their next message (a new chat); the old
handoff stays listed. The contact-limit line (`/flood`, T320) is also a handoff now: after her one polite line she is
silent in that chat until you give it back or it goes quiet for 24 hours. `/newchat` ends a chat by ageing it, as before.
Only the owner and administrators can reply, give back or take over; a viewer reads. Guide to the choices: ADR-042.

## Block a customer (T321)

A customer who abuses the number can be blocked: her messages are kept and you can read them, but nothing answers her and nothing
is sent to her (not even a line about the block), and no model call, tool or job runs for her until you unblock her. Try it
(needs `make up`, `make demo`, `make start`, `make whatsapp-sim` and T321's migration, see Start):

1. In the window, say hello and wait for her answer. Open "שיחות" at `http://127.0.0.1:3000` as the demo account, and open her.
2. In "פרטי שיחה", the customer fold, press "חסימת איש קשר", choose a reason (or leave "בלי סיבה") and press "חסימה". The badge
   "חסום" shows on her row and in the chat header; the reply box is replaced by a notice.
3. In the window, type three messages and send a voice note (`/voice`). Nothing comes back, and
   nothing is spent: no model call is made for her.
4. Back in "שיחות", the four show in the chat marked "לא נענתה: איש הקשר חסום" and in the fold "הודעות שהתקבלו בזמן חסימה"; she is
   under the tab "חסומים" and in none of the other tabs; "היסטוריית חסימות" lists the period "חסימה פעילה".
5. Press "ביטול חסימה" (no question is asked). Type a new message: she answers it, once, and does not answer the four that
   came while she was blocked.

A reply you wrote before blocking and that had not been sent yet is not sent: it shows "לא נשלחה: איש הקשר חסום". A block cancels no
booking and removes no handoff; a chat that was paused stays paused after the unblock (give it back yourself). Only the owner
and administrators block and unblock; every member reads. Evidence: `tasks/evidence/T321/`. Guide to the choices: ADR-043.

## Scripted runs, and Hebrew that looks backwards

`--script FILE` plays a file of lines (the same text and commands; a line starting with `#` is a heading) and waits for
her reply after each. Terminal.app does no right-to-left: it prints Hebrew in the order it is stored, so each word can
show with its letters reversed. The window therefore also writes the whole conversation as a page, at the end of every
run, by default `whatsapp-sim-transcript.html` in the temp folder (`--html FILE` to choose where); open it in a browser.
(`tasks/evidence/T315/` holds one, from a run with a scripted model.)

## Looking at what was written

As `supabase_admin` (`docs/runbooks/local-stack.md`): `channel_messages` (every message once, with its delivery status;
inbound rows keep the text until a retention rule exists, BEFORE_PILOT), `contacts`, `conversations` (`channel =
'whatsapp'`), `bookings`, and `audit_events` (`channel.connected`, `channel.message_skipped`).

## When it does not answer

"The API is not answering" or "its WhatsApp webhook is off": start with `make start` (not a plain `uvicorn`).
"No reply arrived": the worker is not running, the salon has no live version (`make demo`), `ANTHROPIC_API_KEY` is not
in `.env`, or the day's cap was reached. "Port 8765 is busy": another window is open. A reply that is missing
because the window was closed while she worked is recorded as `failed` in `channel_messages` and never sent again (a send
is at most once, ADR-031); write again. The same holds for your reply from "שיחות": if the window closed before the worker
sent it, it shows "לא נשלחה: חלון ה-24 שעות נסגר" and is never sent later.

## Checking her WhatsApp behaviour with the evals (T315, the orchestrator's or the owner's go; costs money)

The terminal shows a conversation; the evals judge thirty-two of them, three runs each, with a clock, a calendar and a
customer of their own, through the same worker turn and the fake messaging port (nothing is sent anywhere). Nine are a
returning customer (T324): each seeds an earlier chat that ended (its bookings, and their events in the case's calendar)
before the customer writes:

    make eval EVAL_ARGS="--set whatsapp --case wa-voice-note-no-model-call"   (no call: no key, no budget)
    EVAL_BUDGET_USD=0.50 make eval EVAL_ARGS="--set whatsapp"                  (Haiku, about 145 calls, under 0.15 USD)
    EVAL_BUDGET_USD=0.50 make eval EVAL_ARGS="--set whatsapp --write-baseline" (after a complete, clean run)

They need `make up` and a database that has T315's migration (the orchestrator applies it right before the merge; without
it the run stops before any call and says so). The report prints, beside the cases, the share of slot labels that fit a
list row (24 characters) and how often her choices had to go out as numbered text. The safety cases (the claim, the
injection in a tap, hidden text, a handoff for a customer with no phone; for a returning customer: naming her booking
before booking again, another customer's typed number, an order inside a stored name) must pass 3 of 3. `make record-whatsapp` records the
conversations of `tests/integration/test_whatsapp_cassettes.py` named in its `PENDING_RECORDING` (three are recorded:
a burst, a booking from a tap, a returning customer; cap 0.25 USD). The cases and
their keys: `packages/eval-datasets/README.md`.

## What this does not prove (T318)

Everything above is on one laptop; the real number is `whatsapp-phone.md` (`make start-live`, the owner's phone). Still unverified until that run (the simulator and a real connection live side by side; `make start` and this window are unchanged by it): that Hebrew in buttons and lists reads
right to left on real phones; that signatures verify over real Meta bodies with Hebrew in them (the simulator signs its
own bytes); that Meta delivers, orders and retries as the reference says; the 24-hour window against Meta's own clock;
whether Meta counts title lengths in code points or UTF-16 units; and Meta's reading of its terms for an assistant like
this. The simulator's own listener and statuses are ours: a send is accepted here the moment the window answers.
