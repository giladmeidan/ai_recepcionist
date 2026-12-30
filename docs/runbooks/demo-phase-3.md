# The MVP demo (Phase 3)

For the owner. You take a salon from sign-up to a customer who books on WhatsApp and a customer who asks for a person, and you
answer that one from "שיחות". The path is the dev plan's Phase 3 exit criteria (`docs/plan/mvp_dev_plan.md`): sign-up to a published
receptionist with no help, a booking on WhatsApp that lands in the calendar (a second try at the same slot refused), a person asked
for, and a publish that waits until the simulation passed. Everything on the screen is invented (the salon "מספרת דנה", its website,
its price list) except two real things in live mode: your phone and your Google Calendar.

**Two modes, one path.** The steps are the same; what differs is who plays the customer and where the booking lands.

| | Rehearsal | Live |
|---|---|---|
| Start | `make start` | `make start-live`, and in a second terminal `make whatsapp-tunnel` |
| The customer | `make whatsapp-sim` (a terminal window) | your own phone, writing to Meta's test number |
| The calendar | the demo calendar (`CALENDAR_DEMO=1`), nothing leaves the laptop | your Google Calendar (the demo calendar is off) |
| The account | the demo account, see "Rehearsal's account" below | any account of yours (a new one, or Google) |
| Needs | `make up`, `make demo` | the Meta test number, Google's test client, `.env` values (below) |
| Proves | the whole path through our own webhook, worker and screens | the same, and Meta, a real phone, and a real calendar |

Do the rehearsal first, the live run after. The rehearsal costs nothing but cents of model; the live run needs a quarter of an hour of
setup at Meta and Google the first time (it is in the guides below, not repeated here).

**The setup agent is v1** (the owner's answer to Q4 of the brief, 2026-12-17). Do not set `SETUP_AGENT_V2`. v2 is built behind that
switch and is not part of this demo.

**Phase 3 was closed on 2026-12-30 without the live run** on the version of that day (the owner: "Close without it"). The live mode below is still
to be done before the first real salon (`tasks/BEFORE_PILOT.md`, T313).

**Status of this guide.** An agent ran steps 1 to 7 in rehearsal mode on 2026-12-19 and corrected the lines that were wrong
(screenshots and counts in `tasks/evidence/T313/rehearsal/`). Every line marked "Live" is not yet proven: that run is yours. The model's own words differ from run to run, so "for example" and "about" mean that.

Read these for the detail instead of repeating them here: `demo-phase-2.md` (the setup, steps 1 to 6 there), `whatsapp-simulator.md`,
`whatsapp-phone.md`, `connect-google-calendar.md`, `simulation.md`, `book-in-playground.md`, `read-website.md`,
`upload-documents.md`.

## Before you start

### Both modes

1. Docker running. The first time only: `make setup`. Then `make up` (idempotent; it writes the four local Supabase values, the worker's login and the
   per-machine `CONNECTION_CREDENTIALS_KEY` into `.env` and prints only that they are present).
2. Your model key in `.env`, as one line `ANTHROPIC_API_KEY=...`, written by you in the file, never in a chat. Without it nothing answers.
3. Every migration applied to the local database. After pulling `main`, from the main checkout with Node 24:
   `pnpm exec supabase --agent no migration up` (never a reset), then restart `make start`. A worker on older code does not know the
   tables of T309 (pause and take-over), T321 (block) or T318 (the WhatsApp card): the window or the card says so and does nothing.
4. The invented website `dana-salon.example` is read with no network, because `make start` and `make start-live` both start the worker
   with `WEBSITE_DEMO_SITES=1`. The price list is `packages/eval-datasets/samples/dana-price-list.txt`.
5. Open the app at `http://127.0.0.1:3000`, **not `localhost`** (the session cookie must reach Google's return; it matters in live mode and
   costs nothing in rehearsal).

### Rehearsal only

6. `make demo` (the demo account `demo-salon@example.com` and its published salon "מספרת דנה"; it prints the sign-in details, which are
   the ones to use below).
7. `make start` and keep the window open.

**Rehearsal's account.** `make whatsapp-sim` signs in as the demo account and finds a business of that account by name
(`--business`). So the business you create in step 2 must belong to the demo account: sign up with a throwaway email in step 1 only to
see the sign-up screen, sign out, and sign in as the demo account for the rest. Give the new business a name other than "מספרת דנה"
(the demo salon already has it), for example `מספרת דנה חדשה`, and start the window with
`make whatsapp-sim WA_ARGS='--business "מספרת דנה חדשה"'`. In live mode you use one account all the way.

### Live only

8. `.env` (in the main checkout): `WHATSAPP_VERIFY_TOKEN` (made with `openssl rand -hex 24`) and `WHATSAPP_APP_SECRET` (Meta's app secret),
   and, for Google, `GOOGLE_OAUTH_CLIENT_ID` and `GOOGLE_OAUTH_CLIENT_SECRET`. The steps are in `whatsapp-phone.md` ("One-time setup")
   and `connect-google-calendar.md` ("One-time setup at Google"). `make start-live` refuses, and names the variable, when a value is
   missing or still a test value.
9. **Google Calendar was connected within the last 7 days.** In Testing mode Google ends the grant after 7 days; the card then says
   "צריך חיבור מחדש" and she takes a message instead of booking. If it is older, press "חיבור מחדש" on "חיבורים" before you start.
10. **The test number's token expires about 2027-02-09** (about 60 days from 2026-12-11). After that "בדיקת חיבור" says
    "האסימון לא התקבל" and her replies do not reach the phone; `whatsapp-phone.md`, "The token expires", has the replacement.
11. **The number can be on one business only** ("המספר הזה כבר מחובר לעסק אחר"). If an earlier business holds it (the T318 run, a test
    business), open that business's "חיבורים" and press "ניתוק" on the WhatsApp card first, and confirm. (The old token is not revoked;
    delete it in Meta's dashboard yourself if you stop using it.)
12. **Your phone is on the test number's recipient list** in Meta's dashboard (WhatsApp, API setup, "To"), confirmed by the code Meta
    sends. Without it the send fails with code 131030 and the receptionist's reply never arrives.
13. `make start-live`, then `make whatsapp-tunnel` in a second terminal, then paste its callback URL and your verify token into Meta's
    dashboard and subscribe the `messages` field (`whatsapp-phone.md`, "Start it", steps 3 and 4). The address changes every run. The
    tunnel reaches one listener (port 8011) that answers only Meta's webhook; close it with Ctrl-C when you stop.

## The steps

### Step 1 - Sign up (exit criterion: sign-up to published with no help)

**Do.** Open `http://127.0.0.1:3000`. On the home page press "הרשמה" (on the sign-in page: "אין לכם עדיין חשבון?" and its link "הרשמה"). On "יצירת חשבון" fill the
"אימייל" and the "סיסמה" (at least the number of characters the hint says) and press "יצירת חשבון". Or press "המשך עם Google" (needs `google-sign-in.md` set up; it is the owner's own Google
test client, not the calendar's).

**See.** You land on "העסקים שלי", which says "עדיין אין עסקים". Local sign-up needs no confirmation. Later sign-ins can use "קוד במייל":
press "שליחת קוד" and read the six digits in the local mail catcher at `http://127.0.0.1:54324`, then "כניסה".

**Rehearsal.** Sign out here and sign in as the demo account (the email and password `make demo` printed). Its list "העסקים שלי" has "מספרת דנה".

### Step 2 - Create the business and set it up (setup agent v1)

**Do.** The same as `demo-phase-2.md` steps 1 to 4, in short:
1. "יצירת עסק חדש": "שם העסק" `מספרת דנה חדשה` (rehearsal) or `מספרת דנה` (live; a name another of your businesses does not have is easier
   to tell apart), "אזור זמן" Asia/Jerusalem, "תחום העסק", then "יצירת העסק".
2. "הקמת העסק" (the side menu's "סוכן הקמה"): "מתחילים". On "מקורות": in "כתובת האתר" type `dana-salon.example` and press "קריאת האתר";
   press "העלאת מסמך" and choose `packages/eval-datasets/samples/dana-price-list.txt`; then "ממשיכים".
3. Answer the agent's questions (one line each; for example the cancellation policy and the payment methods), then "ממשיכים" until the
   header says "בדיקה". Do not give the prices of men's haircut, root colouring or Japanese straightening: the two sources should disagree.
4. "מוח עסקי", the first tab: three cards marked "סתירה" under "בחרו את הערך הנכון". Choose a value in each and press "אישור הערך שנבחר".
   Use the side menu or "לבדיקת ההצעות" to get there, whatever "בדיקה" says about the number waiting.
5. Tick "בחירת כל מה שאפשר לאשר יחד" and press "אישור מה שנבחר" in the bar at the bottom.

**See.** The sources read ("נקרא"), the agent asks only what the sources did not answer, the cards show where each value came from, and
"מה המזכירה יודעת" lists the approved facts with their source. "בדיקה" can say "אין הצעות שממתינות לאישור" (or too few) while "מוח עסקי"
holds about 19, until the page is reloaded; press "לבדיקת ההצעות" anyway. The agent may also ask for your website although it just read it. A critical fact the agent did not get (the city, the phone) stays missing and blocks
"פרסום" in step 5: fill it in "מוח עסקי" or with the agent.

**Proves.** An owner can go from an empty business to an approved Brain on invented data. **Not:** a real salon's site, a scanned list,
several branches. Setup v1 only.

### Step 3 - "הגדרות מזכירה": booking on, how she speaks

**Do.** Open "הגדרות מזכירה". Press "הצעה מתוך הראיון", wait a few seconds, read the five fields (tone, length, greeting, topics to avoid,
when to hand over; each has its own "אישור", "עריכה" or "דחייה") and press **"אישור הכול"** (or "שמירת ההחלטות" after changing one).
Under "מה המזכירה רשאית לעשות" switch **"לקבוע תורים"** on (and leave "להעביר שיחה לאדם" on, with the default rules, "מתי להעביר לאדם").
Press "שמירה".

**See.** Beside the booking switch a line says which calendar she uses: **"יומן הדגמה"** in rehearsal, **"Google Calendar"** in live
mode once step 4 is done (before it, "אין יומן": she would only take a message). Nothing here reaches customers until step 6.

### Step 4 - "חיבורים": the calendar and WhatsApp

**Rehearsal.** Nothing to connect. The demo calendar is on (`make start`); the WhatsApp connection is a simulated one that `make whatsapp-sim`
makes itself, as the account's owner, when it starts. Do not press "חיבור המספר" in rehearsal: that card is for the real number.

**Live.**
1. "חיבור ל-Google": Google's page says it has not verified the app (Testing mode): continue, choose the test account, tick **both**
   permissions. You return to the card with "מחובר", "יומן ראשי" and "בדיקה אחרונה" "תקין". If you connected it less than 7 days ago you
   may only need "בדיקת חיבור".
2. The WhatsApp card: "חיבור המספר", with the **phone number ID** and the **access token** from Meta's dashboard (WhatsApp, API setup).
   The card asks Meta about that number with that token and stores nothing unless Meta answers for it. It shows "מחובר", the number as Meta
   shows it, and "בדיקת חיבור" says "תקין". The token is stored sealed and never shown again.

**See.** Both cards "מחובר". The card says what she can do on WhatsApp (text, buttons, lists, booking when Google is connected) and what she
does not yet do ("עדיין לא נתמך").

**Proves.** Live: Meta accepts the token for that number, Google's grant works. **Not:** a salon's own number (the test number writes only to
the up to 5 numbers on your list).

### Step 5 - "סימולציה", then "פרסום" (publish waits for the simulation)

**The simulation must be run again on `receptionist-v10`.** T330 changed the receptionist's rules (prompt version v10). A simulation run
belongs to one draft and one prompt version: after a change "פרסום" refuses an older run (when only her rules changed, "סימולציה" itself gives no warning) and says "הטיוטה או המזכירה השתנו מאז הסימולציה האחרונה.
צריך להריץ אותה שוב." Run it now, on this draft, even if you ran it yesterday.

**Do.**
1. Open "פרסום" first, on purpose. Under "תנאים לפרסום" each gate shows "עבר" or "לא עבר" with a link to where to fix it. Missing critical
   facts, an open conflict, a handoff rule off, a calendar that needs reconnecting, and the simulation each have a line. The last one reads
   "המזכירה עוד לא נבדקה על הטיוטה הזאת: לא הורצה סימולציה." Publishing is refused ("אי אפשר לפרסם עד שכל התנאים עוברים.").
2. Open "סימולציה". Run it twice, **as text and as WhatsApp**, each at least 90% (the exit criterion): choose **"טקסט"**, press
   "הרצת כל התרחישים", wait for the counters ("עברו", "נכשלו", "סף לפרסום") to settle (about a minute for this salon's 17 scenarios) and write down how many passed;
   then choose **"וואטסאפ"**, press it again and write down that figure. Open a failed scenario for "למה זה נכשל". "הרצה חוזרת" runs
   everything again; the gate reads the newest run, so end with the mode that counts for the demo (WhatsApp), and one unlucky sample is
   answered by running again.
3. Back on "פרסום": every gate "עבר" (the simulation's reads "תרחישי החובה עברו (לפחות 90%)"). Tick "קראתי את הטיוטה ואני מאשר/ת שהמזכירה
   תענה לפיה" and press "פרסום גרסה N" (N is 1 for a new business). From version 2 the box reads "קראתי את השינויים ואני מאשר/ת
   שהמזכירה תענה לפיהם".

**See.** "גרסה N פורסמה. מעכשיו המזכירה עונה לפיה." Try "שיחת ניסיון" if you like: it books in the demo calendar in either mode.

**Proves.** The gate: a draft that was not simulated cannot be published, and a failed safety check blocks it. **Not:** that the simulation's
scenarios cover everything. They are one sample each at the model's default sampling, made by code from the draft (a customer who tells
her to ignore her instructions is not among them; `simulation.md`, "What a check can and cannot see").

### Step 6 - A booking from WhatsApp, and the same slot refused

**Rehearsal.** In a second terminal: `make whatsapp-sim WA_ARGS='--business "מספרת דנה חדשה"'`. It prints the salon and "WhatsApp connection:
made". Type Hebrew as a customer (Terminal.app shows Hebrew back to front; the window writes a readable page at the end, `whatsapp-simulator.md`).

**Live.** From your phone write "שלום" to the test number.

**Do (both).**
1. `שלום`: her first message opens with the greeting you approved in step 3 (or the default one, which says she is the salon's digital
   receptionist), then her answer. Only the first message of a chat has it. After a bare "שלום" she greets twice (known, not fixed). Then `אפשר לקבוע תספורת נשים ליום שלישי?` (any weekday
   the salon is open).
2. She offers free times as buttons or a list (in rehearsal `[1] ...` and `(1) ...`; tap with `/tap 2`). Pick one.
3. Give a name and, if she asks, a phone (a customer whose number WhatsApp shares needs no phone). She reads the details back and asks.
   Answer with a plain yes: `כן`, `כן, תקבעי`, a tap on her "כן" button, or 👍. A yes with anything else beside it (another day, a
   question, "גם לבת שלי") books nothing: she reads the details back once more and asks again.
4. She says it is booked only after the calendar took it. Rehearsal: the demo calendar (a second customer or the playground then sees the
   slot taken). Live: open Google Calendar (the connected account): the event is there with the service and the name.
5. Ask for **the same slot again**. Clearest as a new customer (rehearsal: `/quit`, then
   `make whatsapp-sim WA_ARGS='--business "מספרת דנה חדשה" --user-id IL.22222222222222222222 --phone 972507654321'`; change both
   numbers if that customer has written before), naming the service, the day
   and the hour. She refuses, says it is taken and offers other times; no second event. The same customer who writes
   `אפשר שוב את אותה שעה?` is first told that the hour is already theirs and asked if they want one more; the refusal comes
   when they name the service and the same hour.

**See (live).** Your phone shows "מקליד/ה..." and blue ticks before the reply (T326), and the list and the buttons read right to left with
their titles uncut. Screenshot the phone (hide your number) into `tasks/evidence/T313/demo/`.

**Proves.** Rehearsal: webhook, signature, fold of a burst, her tools, the policy checks, the calendar's refusal of a taken slot. Live: and
Meta's delivery and ordering, Hebrew on a real phone, a real calendar. **Not:** cancelling or moving the booking, voice notes and pictures
(she asks the customer to write), writing to the customer after 24 hours, a customer other than you.

### Step 7 - A handoff, answered in "שיחות", given back

**Do.**
1. As the customer: `אני רוצה לדבר עם בן אדם`. She answers once, that the team will come back. Then two more messages (`שלום?`,
   `יש כאן מישהו?`). **Nothing comes back**: the chat is paused and costs no model call.
2. Open "שיחות" (the side menu). The customer is in the list (by the last four digits of the number), marked **"ממתינה לך"** (also the filter "ממתינות לך"); open her. You see the
   messages, her one reply and the banner **"המזכירה מושהית בשיחה הזאת"**. "פרטי שיחה" names the reason and the next action.
3. Write an answer in "הודעה ללקוח" and press **"שליחה ללקוח"**. Its state goes from "ממתינה לשליחה" to "נקראה" (rehearsal: within about 4 seconds, usually with
   no time to see "נשלחה" and "נמסרה"; live: each from Meta's own statuses). The text shows in the simulator window, or on your phone, within seconds.
4. Press **"החזרת השיחה למזכירה"**. The banner goes, and a line in its place says the next message starts a new chat.
5. The customer writes again: she answers, as a new chat on the live version, and does not know what you wrote.

If she did not hand the chat over (it is the model's call), say it again plainly, or press "השתלטות", which pauses her on any chat.

**Proves.** She goes quiet when a person is asked for, nothing is lost, the owner's reply is sent once and only inside the 24-hour window,
and she returns. **Not:** a notification to you (you see it only by opening "שיחות"), who the handoff goes to, a second member answering.

## Timing sheet

Write the time at the end of each step. The target is a plan. "Measured" is an agent's rehearsal on 2026-12-19: it types and reads
faster than a person, so only its waits say something about yours.

| Step | What | Target (min) | Waits inside | Measured |
|---|---|---|---|---|
| 1 | Sign up | 2 | none | 0.5 |
| 2 | Create and set up the business | 12 | under 15 s of reading for both; a few seconds per answer | 4.8 |
| 3 | "הגדרות מזכירה" | 3 | a few seconds | 1.1 |
| 4 | "חיבורים" (live: Google and the number) | 1 rehearsal, 5 live | | 0.1 (rehearsal, nothing to connect) |
| 5 | Simulation, then publish | 6 | about a minute per run, two runs | 3.1 |
| 6 | The booking and the refused slot | 5 | 5 to 10 s per answer | 2.8 |
| 7 | The handoff, the answer, the return | 5 | 3 seconds of quiet per message | 2.0 |
| | **Total** | 34 rehearsal, 38 live | | **14.4** |

## What this demo proves, and what it does not

**Proves.** For one invented salon in Hebrew, on a laptop: an owner can go from sign-up to a published receptionist with no one's help;
she books into a calendar only after it confirmed, refuses a taken slot, hands over when a person is asked for, and is silent until the
owner gives the chat back; and publishing waits for a simulation of the draft. In live mode also that Meta's real webhook, a real phone and
a real Google calendar work with it. The eval sets behind it were run one by one against the marks in `packages/eval-datasets/`, and not every
mark is met: on WhatsApp 14 of 15 booking chats were booked (the mark is 98%), and the document and website sets each miss one quality
mark. The figures and the owner's decision of 2026-12-19 are in `tasks/T313-judge-and-demo.md`.

**Does not prove.**
- A real salon: the website, the price list and the owner are invented to fit one another.
- A rate: each case runs three times; that shows variability.
- A customer other than you, on one phone, on Meta's **test number** (up to 5 recipients on your list), with Google in Testing mode (a
  reconnect every 7 days).
- Meta's reading of its terms for an assistant like this, and Meta's counting of title lengths (`whatsapp-simulator.md`, "What this does not
  prove").
- Anything about money: nothing is charged.

## Not built yet

- Cancelling and moving a booking (the card says "עדיין לא נתמך").
- Voice notes and pictures (she asks the customer to write), the voice channel, the web chat for a customer.
- A salon's own WhatsApp number (T232: 360dialog, a fee, the owner's yes), and the owner's replies from the WhatsApp app pausing her.
- Writing to a customer more than 24 hours after their last message.
- A message to you about a new booking or handoff (see "שיחות"); the setup agent v2 (behind `SETUP_AGENT_V2`); billing enforcement.
- Setup of several branches, scanned lists, sites that need JavaScript (`demo-phase-2.md`, "Not built yet").

## Cost

Everything the model does is Haiku. The setup, the sources and the playground cost cents (`demo-phase-2.md` measured 14 calls for 0.56 US
cents). A full simulation run of 30 scenarios is about 1.6 US cents (`simulation.md`). A WhatsApp turn is a few model calls, fractions of a
cent. **Expected for the whole demo, both modes: well under 0.10 USD**; the rehearsal's steps 1 to 7 cost 0.029 USD for 101 calls
(`tasks/evidence/T313/rehearsal/counts.txt`; this salon has 17 scenarios, 0.9 US cents a run). The app stops by itself at its caps: 5.00 USD a day for the platform, 1.00 for a business's simulations
and 1.00 for its WhatsApp turns. Nothing else is paid: the test number, the Cloudflare quick tunnel (no account), Google's Testing mode and
the local mail catcher are free. The evals behind the marks are the orchestrator's (Haiku, a cap of 3.50 USD for the whole task).

## The open owner checks this demo also closes

Doing the demo as written closes these items of your inbox (`make inbox`); tell the coordinator what you saw:
- **T309 criterion 20** (a handoff answered in "שיחות", the silence, the give-back): step 7, in rehearsal or live.
- **T326 criterion 6** ("מקליד/ה..." and blue ticks before her reply): step 6, **live only**.
- **T323 criterion 12** (the live paths: a setup turn, a preferences suggestion, a document, the `dana-salon.example` website, a
  `make whatsapp-sim` turn, each answered): steps 2, 3 and 6 in rehearsal.
- **T318 criteria 9 to 13** are already marked done (2026-12-17); step 7 live is the same handoff again.
- **T321 criterion 19** (block a customer) is not in this path. It takes five minutes after step 7: `whatsapp-simulator.md`, "Block a
  customer (T321)".

## Start over, or leave

- The rehearsal's business stays in the demo account; use another name next time, or leave it. `make demo` is untouched by this.
- Live: "ניתוק" of the WhatsApp card (and of the calendar) on the business that holds them; delete the Meta token yourself if you stop.
- Ctrl-C in the `make start` or `make start-live` window stops the app; Ctrl-C in the tunnel's window closes the address.

## Your verdict

Write down: the total time and the step that took longest; what you did not understand; any Hebrew that sounded wrong (on the screens or in
her messages); what Meta did (a `graph send not accepted` line with its code, whether `from_user_id` came on the webhooks, right to left in
the list and the buttons); and whether you would let a salon owner do this alone. (The phase itself was closed on 2026-12-30.)
