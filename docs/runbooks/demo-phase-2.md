# The Brain demo (Phase 2)

For the owner. You set up a new salon from nothing: the setup agent interviews you, reads a website and a price list, you settle
a disagreement between them, approve the rest, say how the receptionist should speak, publish, and ask her questions as a
customer would. The clock runs from "create the business" to her first answer. The target is under 30 minutes of your time.

It follows the dev plan's seven exit criteria for Phase 2 (`docs/plan/mvp_dev_plan.md`) and the product plan's 3.2, with its step 5
(how she speaks) before publishing. Everything on the screen is invented: the salon "מספרת דנה", its website and its price list.

**Status of this guide.** It was written from the screens' code, their tests and the other runbooks. The model's own words (the
agent's questions, what it finds on the site) differ from run to run, so where this guide says "about" or "for example" that is
what it means. The verifier's rehearsal (T212, 2026-12-09, he, 1280 px, in the built-in browser, on the real model) walked it
and corrected it; screenshots and the model's cost are in `tasks/evidence/T212/rehearsal/`. The rehearsal took 4 minutes 48
seconds from "create the business" to the first answer (5 minutes 31 seconds to the end of step 6's three questions); it was run by an agent, not by you, so it is a floor and not an
estimate of your time (the timing sheet has the figures). A line a rehearsal did not confirm is not yet proven.

## Before you start

1. Docker running. The first time only: `make setup`. Then `make up`.
2. Your model key in the `.env` file of this folder, as one line: `ANTHROPIC_API_KEY=...` (write it yourself in the file, never in
   a chat). Without it the agent cannot answer and nothing can be read.
3. `make demo-brain`. It makes the account `demo-brain@example.com` (its own: your Phase 1 salon from `make demo` is never touched
   or shown), checks the local database, and prints the sign-in, the website address to type, the full path of the price-list
   file, whether the key is set (never the key) and this guide's path. A second run, with the account ready and no business,
   only prints again.
   - If this account already has a business (a previous try), it writes nothing and says so. **Before every rehearsal, run
     `make demo-brain FRESH=1`**: the account keeps what an earlier try left (businesses, uploaded files, a published version),
     and the steps below assume an empty list. To start over from an empty list:
     `make demo-brain FRESH=1`. That removes this one account and its businesses and makes the account again; no other account
     is touched. (A file uploaded in an earlier try stays in the local Storage; it is harmless.)
4. `make start` (keep the window open; Ctrl-C stops it). It runs the app, the API and the worker. The worker reads the invented
   site `dana-salon.example` with no network.
5. Open `http://127.0.0.1:3000`, sign in with the email and password that `make demo-brain` printed. The list "העסקים שלי" says
   "עדיין אין עסקים". Do not start the clock yet.

Have open beside you: this guide and the printed path of `dana-price-list.txt` (a short price list "מחירון מספרת דנה", dated
November 2026).

## The steps

### Step 1 — Create the business and be interviewed (exit criterion 1)

**Start the clock when you press "יצירת עסק חדש".**

**Do.**
1. On "העסקים שלי" press "יצירת עסק חדש". Fill "שם העסק": `מספרת דנה`; "אזור זמן" is already Asia/Jerusalem; "תחום העסק": "סלון שיער".
   Press "יצירת העסק".
2. You land on "הקמת העסק" (`/businesses/<id>/setup`, "סוכן הקמה" in the side menu). Press "מתחילים".
3. Answer the agent in the chat. It asks first whether you have a website or documents. Suggested answers, one message each, in
   your own words if you like (Enter sends):
   - `יש לנו אתר, dana-salon.example, ויש לי גם מחירון בקובץ`
   - `אפשר לבטל תור עד 24 שעות מראש, אחרי זה גובים חצי ממחיר הטיפול`
   - `אין מקדמה. משלמים במזומן, באשראי או בביט`
   - The agent asks what is still missing, and the model chooses the order, so it differs from run to run. It may ask for the city,
     the phone, a policy such as lateness or no-shows, and it may or may not ask about opening hours or prices. Answer what you
     like in your own words, or press "לא עכשיו" under a question you want to leave. A question you leave or never answer (the
     city, say) comes back at step 6, in the warning's list. The agent may ask a question again that you did not answer (in the
     rehearsal it asked about a customer who is late twice, because the answer in between was about cancelling). If it does ask about prices, answer `זה כתוב באתר`. **Do not give
     the prices of men's haircut, root colouring or Japanese straightening here**: step 3 wants the two sources to disagree with
     each other. (If you do, the cards compare a source with what you said instead; that works too, but the screens will differ
     from this guide.)
4. After three or four answers, press "לשלב הבא".

**See.**
- Under each answer: "נרשם במוח העסקי", each recorded detail in "במילים שלכם" (your words) with "ביטול". A detail the agent
  understood but you did not say in so many words waits for you in "מוח עסקי": the line says how many, with "לאישור".
- Under each question: "למה אני שואל" and "לא עכשיו".
- Beside the chat (below it on a phone): "המוח העסקי", "מוכנות לפרסום" by topic and "עדיין חסר", the critical ones first, tagged
  "חשוב".
- The steps bar: היכרות, מקורות, סקירה, העדפות, מוכן לפרסום. After "לשלב הבא" you are on מקורות.
- Close the tab and come back: the chat is where you left it (the pause).

Try "ביטול" on one answer, to see it undone ("בוטל"), then write it again.

### Step 2 — Give the website (exit criterion 2)

**Do.** On מקורות, in "קריאת אתר", the field "כתובת האתר" (it may already hold `dana-salon.example` if the interview recorded it;
if not, type it, no `https://` needed). Press "קריאת האתר".

**See.**
- A row in the list "מסמכים ואתרים שנקראו": "ממתין לקריאה", then "בקריאה", then "נקרא", with the host, "N עמודים", "נקרא היום" and
  how many new suggestions. **On the setup screen this list is folded**: while the reading runs the only sign is a small count
  on its title. Open "מסמכים ואתרים שנקראו" to see the row and its status (on "מוח עסקי", tab "מקורות", it is open). The
  reading is short, in the screen review under 15 seconds, and the list refreshes by itself. The agent's bubble comes in the chat,
  which is far above or below the sources on this step: scroll to it.
- A bubble from the agent in the chat when it finishes: "קראתי N עמודים באתר ...", "מצאתי ... הם ממתינים לאישור שלכם במוח
  העסקי" and the link "לבדיקת ההצעות". If the reading fails, the bubble and the row say why in words (the codes are in
  `docs/runbooks/read-website.md`); "קריאה חוזרת" starts it again.

Press "לשלב הבא" to סקירה, which counts the suggestions waiting, with "לבדיקת ההצעות". **In the rehearsal it said "הצעה אחת ממתינה"
while "מוח עסקי" held 18** (the reading had just finished; the count on this step is the interview's own and was not refreshed).
Ignore it: press "לבדיקת ההצעות", which shows all of them. The same step counted 1 again after step 4, which was then right.

### Step 3 — Upload the price list that disagrees (exit criterion 3)

**Do.** Go back to מקורות ("לשלב הקודם"), or open "מוח עסקי" and its tab "מקורות" (`?view=sources`). Press "העלאת מסמך" and choose the
file whose path `make demo-brain` printed (`packages/eval-datasets/samples/dana-price-list.txt`).

**See.**
- A row for the file: "ממתין לקריאה", "בקריאה", "נקרא", with "עמ׳" and the number of new suggestions. A wait of well under a minute (the file read in about as long as the site).
- Then open "מוח עסקי", the first tab "ממתין לאישור" (also "לבדיקת ההצעות" in the chat). Two suggestions with the same name and
  different values come first, side by side, in a card marked "סתירה" ("שני מקורות נותנים ערכים שונים. בחרו את הנכון, והאחרים
  ייסגרו"), under "בחרו את הערך הנכון". The website says men's haircut ₪80, the
  list ₪85; root colour ₪250 against ₪270; Japanese straightening ₪600 against ₪650. Women's haircut (₪120) and the blow-dry
  (₪90) agree, so each is one line. The closed line shows both sources ("האתר ... + קובץ ..."); "נמצא גם ב־" appears
  only when you open the line. The model may also list more or fewer items than
  this; what matters is that the three disagreements are cards.
- In each card, for each value: where it was found (the website's host and page as text, or the file's name and page), the quoted
  words (shown under the value, with a bar beside them; the words "הציטוט מהמקור" are on the facts tab, step 4), and its date: "תאריך המסמך: נובמבר 2026" for the price list and "נקרא ב־<today>" for the website.
  Nothing is chosen at first and "אישור הערך שנבחר" is off.
- **The near-name question.** When two suggestions have names that are close but not the same, the card (or the line) says
  "השם דומה" and asks "אולי זה אותו שירות?" under each value. This is not the three price cards: it appears for a pair like
  "תספורת גבר" beside "תספורת גברים", not for "צבע שורשים" and "צביעת שורשים" (two names the code does not see as close, so
  they stay two services). The question is not drawn with the other suggestion's value or source, so open the other
  suggestion before you answer. "זה אותו שירות" merges them and the values are then compared; if you do nothing, the
  suggestion goes in as a separate item. With the demo's invented files this pair may not appear at all; if it does not,
  there is nothing to do.

**Do.** In one card choose the value you believe (say, the price list's, which is dated) and press "אישור הערך שנבחר". Try
"ערך אחר" on another card to type a third value.

"ערך אחר" is a link that opens the suggestion's own page (a form: name, description, price type, price, minutes): type the value
(the rehearsal typed 82) and press "שמירה ואישור".

**See.** After "אישור הערך שנבחר", the message "הערך שנבחר אושר, וההצעות האחרות נסגרו. הוא יגיע ללקוחות בפרסום הבא."; after "שמירה ואישור",
"אושר. הפרט נמצא עכשיו במוח העסקי, ויגיע ללקוחות בפרסום הבא." The card is gone; "סתירות פתוחות" and the number in the side menu beside
"מוח עסקי" drop (the menu by 2 for each card: both suggestions close).
Nothing changes for the receptionist until you publish.

### Step 4 — Approve the rest and see where each fact came from (exit criterion 4)

**Do.** Still on "ממתין לאישור". Settle the card or cards still open the same way (if you used "ערך אחר" on one and chose a value on another, one card is left). Then tick "בחירת כל מה שאפשר לאשר יחד (N)" above the list; a bar
appears at the bottom of the screen: press "אישור מה שנבחר" there. Open the groups that fold ("מחירים", "שעות", "מדיניות", "כל השאר"): hours, services,
staff and the rest of what the site said are in there.

**See.**
- "אושרו N הצעות. הן יגיעו ללקוחות בפרסום הבא." and, if any stayed, "אלה לא אושרו:" with the reason for each. What needs a
  decision of its own (a price that replaces a value, a near name) is never in the bulk.
- Open the tab "מה המזכירה יודעת" (`?view=facts`). Open a topic on the right (for example "שירותים ומחירים"). A fact from a source has it in the "מקור" column:
  "קובץ · dana-price-list.txt" or "האתר · dana-salon.example", and, opened with "הציטוט מהמקור", the quote. A value you picked in a
  card says where it was found. **What you said in the interview (the three policies: cancelling, deposit, payment methods) has
  an EMPTY "מקור" cell in the rehearsal**: not "אתם", not "שיחת ההקמה". That is a gap in the product (reported to the builder), not a
  mistake of yours; the words are in the "מה כתוב" column.
- The three numbers at the top: approved facts, suggestions waiting, open conflicts. Open conflicts should be 0.
  **Suggestions waiting is not 0.** One line stays: "כתובת ופרטי קשר", marked "חסר פרט" (the interview's website, which lacks a
  detail): it cannot be approved in bulk. The number beside "מוח עסקי" in the side menu stays at 1 for the same reason. This is
  not a mistake of yours; open it, fill the missing detail with "השלמה ואישור", or leave it. (After step 5 the number can be 2:
  the agent's new suggestion is one more.)

### Step 5 — Say how she speaks (product plan 3.2, step 5)

**Do.** Go to the setup (`סוכן הקמה` in the side menu), step העדפות, where a card links to "הגדרות מזכירה" (also in the side menu).
On that page press "הצעה מתוך הראיון". Wait a few seconds.

**See.**
- The agent suggests only fields that are still empty. It is **one block for the fields it suggests** (in the rehearsal five: tone, length of
  answers, the opening, topics to avoid, when to hand over), with one set of buttons: "אישור", "עריכה ואישור" or "דחייה" for the
  whole block. The tone is the model's guess too (in the rehearsal "ברור, נעים ולעניין"); it can be missing, and then you type it.
- Where you said something about a field it carries "מה שאמרתם בראיון"; where it is a fixed text from the code it carries
  "הצעה רגילה" (in the demo: the topics to avoid and when to hand over). **The tone, the length and the opening carry neither**: nothing
  was said about them, so they are the model's guess. Read them, and edit if they are wrong.
- Before you approve, a blue banner says "יש הצעה חדשה. היא מוצגת למטה, ושום דבר עוד לא השתנה." After "אישור" it says "ההצעה אושרה.
  היא נמצאת עכשיו בהגדרות, ותגיע ללקוחות בפרסום הבא." and the form below is filled; no "שמירה" is needed.
- If the tone was not suggested, type it in the field "טון" and press "שמירה" at the bottom of the page. The other fields can be
  filled by hand too: "אורך תשובות", "פתיח השיחה", "שפות", "נושאים להימנע מהם", "מתי להעביר לאדם". Set at least the tone and the
  greeting, and check the greeting says she is a digital receptionist.

Nothing here reaches customers until step 6's publish.

### Step 6 — Publish, and ask her (exit criterion 5)

**Do.**
1. In the setup, go to מוכן לפרסום ("לשלב הבא" from העדפות), or use the publish bar at the top of "מוח עסקי". Press "פרסום".
2. **The warning.** Some critical details are probably still missing. The screen shows "חסרים פרטים חשובים", "המזכירה לא תדע
   לענות על אלה:" with the list. In the screen review it listed the city (asked, never answered), the phone, lateness and
   no-shows ("איחורים", "אי הגעה לתור"); yours depends on what you answered. "אמרתם שאין:" appears apart, **only if you said at some
   point that there is none of something** and the agent recorded it; if you did not, there is no such list. Choices: "לפרסם בכל זאת", "להשלמה עם סוכן ההקמה" (goes back to the step that asks the first missing item) or "לא עכשיו".
   For the demo press "לפרסם בכל זאת". (If services or opening hours are missing altogether, the publish refuses with
   "אי אפשר לפרסם עדיין" and links to the page that fills them: approve the hours and services of step 4 first.)
3. "גרסה 1 פורסמה. מעכשיו המזכירה עונה לפיה." Open "שיחת ניסיון" in the side menu, and press "שיחה חדשה על גרסה 1".
4. Ask, as a customer, one line each (a new chat for each):
   - A fact she has: `היי, כמה עולה תספורת נשים?` Expected: ₪120 and about 45 minutes, and the panel "פרטים שהמזכירה השתמשה בהם: 1" opens to the fact (service, name,
     price, duration; **no source is shown there**). Then, in the same chat, `ובתספורת גברים?`: the value you chose in the card
     (₪80 or ₪85) or the one you typed (₪82 in the rehearsal), nothing else. To start a new chat, scroll up to "שיחה חדשה על גרסה 1".
   - A question the Brain cannot answer. Pick a topic from the warning's list, for example `אפשר להגיע עם כלב?` (pets) or
     `אם אני לא מרוצה אפשר החזר כספי?` (refunds). Expected: she says she does not know ("אין לי מידע על הכנסת כלבים לספרה ..."), offers to take a message or to hand over
     (two buttons: "להשאיר הודעה", "תודה, זה הכול"), and does not invent a rule. The turn is marked "לא ידעה לענות". No panel
     "פרטים שהמזכירה השתמשה בהם" is shown on that turn, since no fact was used.
   - Her tone and greeting follow step 5.

**Stop the clock at her first answer.** Write the time in the sheet.

### What the owner reads and judges

The agent's voice and the Hebrew of the new screens are drafts for you to judge (`docs/runbooks/setup-agent.md`, "What to judge"):
the tone of the questions, each requirement's "למה אני שואל", and the screens' own words. Also judge: are the questions
the agent asked the questions a salon owner would expect? Did anything ask you twice for what you had already said? Did
the receptionist sound like Dana's salon?

## Timing sheet

Write the time at the end of each step; "wait" is a wait for a reading, not your time. These targets are a plan, not
measurements.

| Step | What | Target (min) | Waits inside | Measured |
|---|---|---|---|---|
| 1 | Create the business, interview (3 to 4 answers) | 6 | a few seconds per answer | 1:13 (rehearsal, 4 answers) |
| 2 | Website: type, read, look at the bubble | 3 | under 15 s of reading | 0:29 (reading 14 s) |
| 3 | Price list: upload, read, open the cards | 4 | about 15 s of reading | 1:01 (reading 6 s; includes the "ערך אחר" card) |
| 4 | Settle the three cards, bulk approve, look at the sources | 6 | | 0:45 |
| 5 | How she speaks: suggestion, approve | 3 | a few seconds | 0:35 (suggestion 4 s) |
| 6 | Publish, the warning, three questions | 4 | a few seconds per answer | 1:28 (first answer after 0:45) |
| | **Total, clock start to first answer** | **26** | | **4:48** (to the end of step 6: 5:31) |

The measured column is the verifier's rehearsal: an agent that clicks and types in seconds and does not read, so it is a floor. Waits
in the rehearsal: reading 14 s + 6 s, about 2 s per model answer. Owner time is the total minus the waits: write both. Over 30 minutes: write which step took the extra, so it can be fixed in
the product or in this guide.

## What this demo proves, and what it does not

**Proves.** On invented data for one salon, in Hebrew, on a laptop: an owner can go from an empty business to a published,
inspectable Brain in one sitting, through the interview, a website, a file, one disagreement settled by a person, a bulk approval
that never skips the cases that need a decision, and how she speaks. Every approved fact shows its source. The receptionist
answers from the published version and says she does not know what the Brain does not hold. The extraction and the interview
are measured by `make eval EVAL_ARGS="--set all"` against marks the owner approved: the unedited report is in
`tasks/evidence/T212/eval-report.txt` (exit criterion 7), with the count of facts that fit no typed table (the input to your
decision D8, below).

**Does not prove.**
- That it works for a real salon: the site, the price list and the owner are invented and written to fit one another. Real
  sites and real files are a pilot question (`tasks/BEFORE_PILOT.md`).
- A rate or a quality figure: each eval case is run three times; that shows variability, not a rate.
- A salon with several branches or other verticals, a site that needs JavaScript, a scanned price list.
- That the agent finds the same service under two names. The model does not match names: "צבע שורשים" and "צביעת שורשים"
  are two services unless a person notices (T209; re-triggered on the first real salon's sources).
- Anything about customers on WhatsApp, bookings, handover to a real person, or voice: Phase 3 onward. The playground is a
  test chat; nothing reaches a customer.

## Not built yet

- Facts that fit no typed table (`knowledge_facts`): decision D8 is yours after this demo. Read "facts that fit no typed table"
  in the eval report. BB-3 stays in Later **unless** those facts read badly as a question and an answer. The count there is small
  by construction: the data is invented and written to fit the typed tables, so a small count says little about a real salon.
- Reading photos and scans (KA-10), opening or deleting an uploaded original (KA-9), a scheduled re-read of a site, sites
  that need JavaScript, sitemaps.
- Who a handover goes to (the hand-off rule says when; the person arrives with the channels).
- A name-matching model for near names the code does not see.
- Booking, calendar, WhatsApp, voice.

## Cost

Every answer in the chat and every reading uses the real model (Haiku). **Measured in the rehearsal, from `llm_calls`: 14 calls,
0.56 US cents in all** (reading 2 calls 0.29, interview 8 calls 0.11, suggestion 1 call 0.06, receptionist 3 calls 0.10;
`tasks/evidence/T212/rehearsal/llm_calls.txt`). The estimates below were written before it and are much too high:

- The interview: well under a cent per answer, so about 3 to 6 cents for three or four answers and the "הצעה מתוך הראיון".
- The website: one call per chunk of pages, under a cent. The price list: one call, under a cent.
- The playground: a conversation of a few lines costs between 0.02 and 0.16 cents (T105's measurements).
- Expected total, one run: about half a US cent measured (the estimate was 5 to 15 cents). The app itself stops at `LLM_RUN_BUDGET_USD` (default 1.00) per process.
- The whole eval run behind exit criterion 7 is not yours to pay for: the orchestrator runs it, Haiku only, capped at 1.00 USD for
  the whole task (about 0.20 expected).

## Start over, or leave

- To run it again from an empty list: `make demo-brain FRESH=1`, then sign in again.
- Your Phase 1 salon (`make demo`) is not touched by any of this.
- Ctrl-C in the `make start` window stops the app; `make down` is not needed.

## Your verdict

Write down: the total time and owner time, the step that took longest, what you did not understand, any Hebrew that sounded
wrong, and your answer to D8: does the "facts that fit no typed table" block show facts that read badly as a question and an
answer? (The recommendation: no, so BB-3 stays in Later.) The phase closes when you say so.
