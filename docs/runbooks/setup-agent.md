# Try the setup agent

For the owner. T203 adds "סוכן הקמה": a chat in which the setup agent asks about the salon, and each answer is
recorded in the Business Brain beside the chat, with an undo. Publishing then needs the critical details (see "Publishing (T307)" below).

The agent's questions and the reading of your answers come from the real model (Haiku), so this costs a little:
well under a cent per answer (two calls, or one on the v2 path when nothing needs reading; the recording of T203 cost $0.0015 for four answers). It needs the model key in the root `.env` (yours; agents never read it).

## Run it

1. `make up`, then `make start`.
2. Open `http://127.0.0.1:3000/businesses/new`, sign in, and make a new business. It lands on "סוכן הקמה"
   (`http://127.0.0.1:3000/businesses/<id>/setup`). An existing business has "סוכן הקמה" in the sidebar, and its
   overview links there until the setup is ready, then to its publish until a first version is published (only for
   the owner and administrators: an operator or a viewer cannot answer).
3. Press "מתחילים". The setup opens on "מקורות": give the website and files first (below), then the interview asks only what is missing.

## What you see

- **The chapters** at the top (T224): מקורות, פרטי העסק, שעות פתיחה, טיפולים מחירים וצוות, מדיניות, בדיקה, פרסום, as a bar of seven with
  "פרק N מתוך 7" and how long it takes. With a website or files the order is business, policies, hours, services (what a source usually answers comes last).
  "עוד כמה פרטים" (what you put off with "לא עכשיו") comes after the policies, only when something was put off, and is not a numbered chapter.
  Each chapter has its own chat; the ones you finished are a line each ("✓ 5 מתוך 6") with "פתיחה" to read them again.
  When a chapter has nothing left to ask, a card says so and "ממשיכים" goes on; "לפרק הקודם" in the header goes back. Nothing moves on its own.
  When only optional questions are left in a chapter, the card says "עוד N שאלות קצרות (רשות)": "לענות עליהן" keeps asking, "ממשיכים" lets them go
  (they are listed "דילגתם" in פרסום, each with "להשלמה עם סוכן ההקמה").
- **מקורות, first (T223).** The chat opens with a line that says to start from what is already written, and under it one card: the
  address of the website ("קריאת אתר") and the upload of documents (a price list, a policy sheet, hours, in a PDF, Word, TXT or CSV
  file; a photo does not count). They are read in the background. "ממשיכים" is the main button once the list holds a website or a file;
  "אין לי, נמשיך" is for a business with neither. Either one records your answer and opens the interview. There is no message box
  on this step, and the interview never asks again whether you have a website.
- **The interview (the four question chapters).** The agent asks only what the sources did not answer, and what is still missing, one chapter at a time. While the agent works on an answer the chat shows where it is: "קורא את התשובה", "רשמתי N פרטים", "מכין את השאלה הבאה". Answer freely, in Hebrew, a few
  details at a time ("א׳–ה׳ 9–19, ו׳ 9–13", "תספורת נשים 120 ש״ח", "אין מקדמה", "אין לנו אתר").
- **One day, or one extra charge (T364).** "ב-24 בדצמבר סוגרים ב-14:00" and "ב-3 בינואר סגור" are kept as special days: the week does not
  change, a year you did not say is the next time the date comes, and an opening time you did not say is the regular one. "בצבע יש תוספת 50 ש״ח
  לשיער ארוך" goes into that treatment's description, beside its price; something a customer can order by itself stays a treatment. When the date
  or the treatment is not clear ("בערב פסח", "שלישי הבא") the agent asks once, with a fixed question and no "לא עכשיו". The v2 agent does not do this yet.
- **Under each answer**, "נרשם במוח העסקי": what the answer recorded, each with your own words and a "ביטול". This
  list comes from what was written to the Brain, never from the model's words. A detail the agent understood but you
  did not say in so many words waits for you in "מוח עסקי" (a count and a link); a detail that could not be recorded
  is counted, and you can write it again.
- **Under each question**, "למה אני שואל"; and "לא עכשיו" beside "שליחה". "לא עכשיו" puts the question off: it stays missing and is
  asked at the end, in "עוד כמה פרטים" (where "ממשיכים" is under the question instead).
- **Beside the chat** (on a laptop): the current chapter only, with its count and bar and what is still missing in it, each with
  why it is asked: the critical ones first, tagged "חשוב"; and one small line for the whole setup. On a phone the header's "N%" opens the same panel.
  The full "עדיין חסר" list is in פרסום.
- **Leaving is the pause.** Close the tab, come back later or from another browser: the chat and the next question
  are where you left them.
- **In בדיקה** a count of the suggestions that wait in "מוח עסקי", with a link. **In מקורות** the upload of documents and the list of what was
  read (see [upload-documents](upload-documents.md)), and the address of the website to read (see [read-website](read-website.md)).
  **In פרסום** "מה עוד חסר", each item with where to fix it ("להשלמה עם סוכן ההקמה", "מוח עסקי", or "הגדרות המזכירה"), the card that
  links to the receptionist's settings, and the publish button. בדיקה and פרסום ask nothing,
  but the message box is there (T370): write what is missing or what changed, and the agent records it and says so in one line.
- **After the first publish (T370):** the message box is in every chapter but מקורות, and in פרסום the chat comes first. Write
  "מעכשיו בשישי 9-12": it is recorded in "מוח עסקי" with its "ביטול", and customers see it only after the next "פרסום". A lasting
  change that starts later ("מהחודש הבא בשישי 9-12") is not recorded as true now: it waits in "ממתין לאישור" with your words, and
  you approve it when its time comes (the line says so). A closing or opening hour alone ("בחמישי סוגרים עכשיו ב-18:00") changes
  the day "מוח עסקי" already has. A detail the agent did not record (you were not sure, or it could not be read) is listed
  under your message by name, with the reason and a link to where to fill it in; a message from before T370 shows only how many.
- **Publishing (T307):** the button no longer publishes from here. The ready step and "מוח עסקי" link to "פרסום", which lists the
  four conditions with what is missing and where to put it right (city and phone, each weekday open or closed, services with
  prices, the five main policies, when to hand over to a person), and what you said there is none of, apart. Nothing
  can be published past a failing condition; the box "קראתי את השינויים ..." and "פרסום גרסה N" wait for all of them.

## Answer with a tap (T225)

Under many questions there is a panel, so a tap or a short form answers instead of typing: the week's hours (`week`), the services
(`services`: name, price, minutes; at most 6 rows, type the rest), a deposit or cancellation (`choice_detail`: "אין" or "יש" and
one number), ways to pay (`multi`), and yes or no questions (walk-ins, children, pets, vouchers, sensitivity test). City, street,
FAQs, staff and the terms in your own words (late arrival, no-show, refunds, returns) have none. What you pick is sent as one plain
sentence ("מקדמה 50 ₪") and read like anything you type: it appears as your bubble, and "נרשם במוח העסקי" shows what it recorded, with an undo.
"או כתבו חופשי…" goes back to the message box; typing there hides the panel until the box is empty. A wrong number is refused in
words, at the row, and nothing is sent.

What the agent may add: only up to 3 short names of ways to pay that you mentioned ("צ׳קים"), under a check in code (Hebrew letters
only, no number, link or action word such as "פרסם"; one that fails is dropped alone, the question stays). The agent never writes
a policy's wording: that is yours, typed in the field or a fixed label. Try it: `make start`, a new business, press "מתחילים",
answer "אין לי, נמשיך", then answer the questions in the hours and policies chapters with the panels; reload to see it stays. In the
database, `onboarding_messages.panel` holds what was shown and `panel_dropped` the code of what was dropped (never the agent's text).
The panel needs migration `20261210140000_onboarding_panels.sql`; until it is on the local stack, run the e2e and the evals on a
throwaway database (`tests/e2e/support/throwaway_run.py`).

## The receptionist's settings (T211)

In the setup's last step, "פרסום" (before T223: a step "העדפות"), there is a card that links to "הגדרות המזכירה" (`/businesses/<id>/receptionist`, also in the sidebar), where
you set how the receptionist speaks: tone, reply length, greeting, languages (Hebrew, English), topics she does not talk about and when she
passes a customer to a person. Each save can be undone, and reaches customers at the next publish.

- **"הצעה מהתיאור"** (T227, owner and administrators): in the box "תארו את המזכירה שאתם רוצים" write a few sentences ("אני רוצה
  מזכירה נעימה ומקצועית, שעונה בקצרה. אם לקוח מתלונן, שתעביר אותו אלינו."), 2 to 2,000 characters, and press the button. The agent
  reads only that text (one model call, well under a cent), not the interview. Nothing changes yet: the suggestion appears under the
  box, a row for each field.
- **"הצעה מתוך הראיון"**: the secondary button; the agent reads what you wrote in the interview and suggests only the fields that are
  still empty.
- **Reviewing a suggestion:** each row shows the field, where it came from ("מהתיאור שלכם" or "שיחת ההקמה"), what is written now (when
  something is) beside what is proposed, and why. Choose אישור, עריכה (a control of that field opens, started from the suggestion) or
  דחייה for each, then "שמירת ההחלטות". "אישור הכול" approves everything as suggested in one press; it is not offered when a field
  would replace what is written now, nor once you change a choice on the screen (it would override it). A field the agent guessed (no
  words of yours behind it) says "ניחוש של הסוכן" and never "מהתיאור שלכם". Saving with a field still unchosen names it, marks its
  row and moves the focus there; what you typed in an inline edit stays if a save fails. A description can ask to replace a value (it needs your own words about that field): such a row
  says so and has no choice until you make one. The model's own words are never shown, only your quote. What you reject is not
  pushed at you again by a later press, unless you ask for it in new words. Approving a suggestion cannot be undone with "ביטול" (that
  undoes only your own saves); change the field and save, or reject next time.
- **"הצעה רגילה"**: if you said nothing about when to hand over or about topics to avoid, the suggestion holds a fixed text from the code
  ("כשלקוח מבקש לדבר עם אדם, או כשהוא מתלונן" and "ייעוץ רפואי, והמלצות על עסקים אחרים"), not a guess of the model. It is marked so.
  The same text appears when you did speak but the agent could not match its words to yours (code accepts a quote only if it is at least two
  words long and found in one of your messages); then write your own.
- The agent never puts a phone number, link, price or percentage in the greeting or tone, never Latin letters other than your salon's name, and a
  greeting that does not say she is digital (or claims to be a person) is left out. One suggestion runs at a time per business; a second press
  right after answers "busy" and nothing is asked.
- If the agent has nothing to suggest (you have not said enough yet, or every field is filled or already waiting), the screen says so and writes
  nothing. Without a key the agent says it is not available (information: fill the settings in by hand); when the model fails, or the description is
  empty or too long, it says so, keeps what you typed, nothing is saved and you can press again.
- After publishing, try it in "שיחת ניסיון": a new chat opens with your greeting and answers in your tone, length and languages. On WhatsApp the
  greeting opens her first message of each new chat.

The agent's own test: `make eval EVAL_ARGS="--set preferences"` (Haiku, `EVAL_BUDGET_USD` at most 1.00; `packages/eval-datasets/README.md`).

## The v2 agent (T233, off by default)

A second setup agent, behind a flag, that remembers the last turns and answers you. The v1 agent above is what runs unless you turn it on.

- **Turn it on:** `SETUP_AGENT_V2=1 make start` (or put `SETUP_AGENT_V2=1` in the root `.env`, see `.env.example`). **Turn it off:** start without it (`make start`) or remove the line, and restart. The API reads it at start and each turn once, at the moment you send: a turn already running finishes the way it began, and chats and turns stored on either path read on the other.
- **What changes for you:** the agent sees your last 8 exchanges (so "זה מה שאמרתי קודם" and "כן" make sense); you can ask it a question ("מה היא תענה על ביטול?") and it answers from what is written in the Brain, or says it has nothing written; when it says it recorded something, it is only what was recorded in this turn, with your numbers; and it may reply with no question at all (after "תודה"): then the screen shows no question bubble and no end card. A number you hedged ("נראה לי 120") is not recorded and not suggested from memory later; say it again plainly and it is recorded.
- **Chapters on the screen, not in the agent (T237).** With the flag on, the chapters look exactly as above (the header "פרק N מתוך 7" and its bar, a clean chat per chapter, the recaps, the end card with "ממשיכים", "לפרק הקודם", "להשלמה"), but the server no longer holds the agent to them. It still asks about this chapter first; it goes back to an earlier chapter's missing item (or ahead) only when the conversation leads there: you mention it, or it follows up on what you just said (you give Friday's hours in the policies chapter, it may ask about Saturday). Its question then shows as any question does, with its answer panel, and a bare "כן" or "לא" is read against that question. It never asks again about something you passed or put off ("לא עכשיו"; those come back only in "השלמות"), and at most three of its questions at a time are from other chapters. The chapter's own end is a reply, not a silence: when the turn's answer leaves this chapter with nothing to ask, the agent answers you and says what it recorded, asks nothing, and the end card shows under it with "ממשיכים" **and the message box**, so you can keep typing (more hours, a correction, a question): each of those turns is answered the same way and asks nothing while the chapter has nothing left. Moving on stays your tap on "ממשיכים". If that reply is refused (a question in it, a claim code cannot confirm) it is asked once more; if it is refused again, or the model fails, you see today's end card with no text (v1's look). A chapter that never asks (sources, review, ready) is unchanged: no call, the end card. v1 (flag off) is unchanged: a finished chapter has no text and no message box. **Try it:** `SETUP_AGENT_V2=1 make start`, answer the business chapter's last question with a message that also asks something (`מגיעים ברגל, ויש חניה. מה היא תענה ללקוחה שרוצה לבטל?`): the answer appears, with no question under it, the card says "ממשיכים", and the message box stays; write `שעות הפתיחה בשישי 9–13`, it records and answers and the card stays; in the policies chapter say `בשישי אנחנו פתוחים 9–13` with Saturday missing and it asks about Saturday.
- **Declines and "later" (T234):** say `את המייל אני לא רוצה לתת, תדלגו` and the agent stops asking for the email: it is kept on the setup (the same list "ממשיכים" fills for a question you pass) and no Brain entry is written, and it does not say "there is no email". Say `שישי עוד לא החלטנו` and Friday is put off the same way for a critical question: it is not asked in the chat's usual order, but it is not forgotten: it comes back at the end, in "השלמות" (the "later" step), and it stays on the publish warning until you answer it. The agent keeps a decline or a "later" only when your words name the topic and say no or "not now" ("את המייל לא רוצה", "שישי עוד לא החלטנו"); "תודה" or a "no" to something else sets nothing aside, and the question is simply asked again. A question the agent asked and you left unanswered is not asked again in the next two turns, unless you are on that topic in your message; one it has already asked in two replies running is not asked a third time even then. To bring a topic back, use "להשלמה עם סוכן ההקמה" in פרסום, or just answer it in the chat. The agent says it skipped something only when it did; it does not call a put-off day "open".
- **Try it (Hebrew), on a new business after "אין לי, נמשיך":** (to see an offer, read a website first, `make start` reads the invented `dana-salon.example`, or say `תספורת נשים 120, תספורת גברים אותו דבר פחות 50` and answer something else; the agent offers when it has nothing better to ask)
  1. `תספורת נשים נראה לי 120 ש״ח` : nothing recorded for the price (it is hedged); the agent asks what it still needs.
  2. Answer two other questions, then: `התספורת עולה 120 ש״ח, בטוח` : "נרשם במוח העסקי" shows the price with your words.
  3. `מה היא תענה על ביטול?` : an answer from the Brain's policy, or "עוד לא רשום", and no price or promise invented.
  4. `תודה` : a short reply with no question.
  5. `את המייל אני לא רוצה לתת, תדלגו` : the agent answers that it skipped the email and asks something else; two answers later the email has not been asked, and "מוח עסקי" shows no email and no "אין מייל".
  6. When the agent offers a line ending `לאשר?`, send `כן` : "אושר: ..." and the service appears in "מוח עסקי"; send `כן` again with no offer: "לא אישרתי: משהו השתנה...", nothing changes.
- **Hours: one end of a day, and "like another day" (T236).** With Thursday recorded as 09:00 to 19:00:
  - "בחמישי סוגרים ב-17:00" is recorded at once: only the closing time moves, the break and the note stay, and the row has its undo.
  - "שישי בדיוק כמו חמישי" records nothing by itself. Friday waits as a suggestion with Thursday's hours ("מחושב ממה שאמרתם") and the agent may offer it; "כן" approves exactly it. A closed or split day is copied too, but waits in "מוח עסקי" and is never offered in the chat.
  - "שבת כמו חמישי" when Saturday was never recorded is suggested all the same: the day that changes needs no row, only the day that is copied.
  - Nothing is written, and the screen says one fact was not recorded, when the day to copy is not recorded, when something said about that day in the same message was not recorded (a doubt, a time code could not read in your words), when a day is "like" itself or "not like" another ("שישי לא כמו חמישי"), when a closed day is given only a time, or when the result would close before it opens or leave the break outside. A sentence that sounds unsure writes nothing.
  - While another value for Thursday waits (from a website, a file or the interview), "שישי כמו חמישי" writes nothing for Friday, and code says so in its own words: "עוד לא רשמתי את השעות של יום שישי, כי יש ערך אחר ליום חמישי שמחכה לאישור. קודם נסגור אותו, ואחר כך כתבו לי שוב על יום שישי." (the owner approved it, 2026-12-28). When a "כן" may approve Thursday's value, its line follows and nothing else: "כן" approves it, "לא" leaves it. When it may not (a closed or split day, two different values, or it was just offered), the usual reply follows the sentence, with no offer. Then say the Friday sentence again: it is not continued for you.
  - A waiting value that differs only in what you just said ("חמישי 9 עד 17, ושישי כמו חמישי" while the website says Thursday closes at 20:00) does not block: Friday is suggested with what you said. The website's value still waits.
  - Read in a "like" sentence: the days by name ("שני כמו ראשון"), "Friday like Thursday", and a letter with a geresh or after "יום" ("ו׳ כמו ה׳", "יום ו כמו יום ה"). Not read: "כמו אתמול", a day named only in an earlier message, the days inside a range ("ראשון עד רביעי כמו חמישי" reads Sunday and Wednesday only), removing a break, dated days, and "like" for a service or a price.
- **When a reply is refused.** A reply that claims a recording with no row, a claim that names another entry than the ones recorded this turn ("הגדרתי את החלקה" when only the cut was recorded), a number that is not in the Brain, your message or a row, a link nobody gave, or two questions is never shown. The turn still ends: you see the catalog's hint for the next question (the same line v1 shows when it falls back), and what was recorded stays listed with its undo.
- **Confirming a suggestion with "כן" (T235, rule C).** When a suggestion waits (from the interview, a website or a file) and the agent has nothing better to ask, it may offer ONE in a line that code writes, not the model: code's own short lead-in (template data: "יש פרט אחד שמחכה לאישור שלכם:"; whatever the model wrote beside an offer is never shown or stored), then for example `תספורת גברים: מחיר 70 ₪ (מחושב ממה שאמרתם). לאשר?`. A bare "כן" approves exactly that suggestion, if nothing changed since; "אושר: תספורת גברים, מחיר 70 ₪." comes first in the next reply, the Brain row keeps the source of the suggestion (the website, the file), the stage line says "אישרתי את ההצעה", and the audit has `onboarding.confirmed` next to `proposal.approved`. There is no undo pill: an approved suggestion is edited or deleted like any fact in "מוח עסקי". What it will not do:
  - A "כן" with nothing offered, or with an offer that is not the newest reply (another tab, an old page, a second offer), approves nothing and the reply says so ("לא אישרתי: משהו השתנה...").
  - "כן, אבל 80" or any edit is not a yes: it is read as a normal message, and the waiting suggestion stays waiting. A "לא" declines the offer for now ("בסדר, לא אישרתי..."), the suggestion stays in "מוח עסקי".
  - The same line is not offered again for three turns, and at most twice in that window; a suggestion whose value changed after the line was written is not approved by the old "כן".
  - The model writes no word of an offer: its text on an offer turn is dropped (S1: a sentence such as "to decline, write yes" could invert what "כן" approves), so a digit or a question in it never reaches you; a reply that names a suggestion the code did not list, or that offers and asks something else, is refused like any reply.
  - A "כן" to a hint after a failed reply, or to a question of the agent's that happens to end with "לאשר?", is an ordinary answer to that question: the offer must be the newest reply, of the turn right before, with no question of its own.
- **Cost:** a turn is one extract call and one reply call (no loop); a bare "כן" or "לא" when nothing was asked makes no extract call, and a chapter that never asks (sources, review, ready) makes no reply call (T237: a chapter that asks and has just finished DOES make one, to answer you; a bare "כן" to an offer at its end gets code's sentence and no call). The same `SETUP_DAILY_CAP_USD` holds, v1 and v2 calls counted together, checked once at the start of each turn. The worst-case overshoot is the cap plus one turn: about 0.030 USD (empty Brain) to 0.042 USD (Brain of 50 KB) at Haiku's prices (T236's `interview-extract-v9` adds about 0.0002 to the extract: the test holds it at 0.01801). The figures before T236 are the reservations of the design's section 9.4: extract 0.0178 (0.0240) plus the reply 0.01157 (0.0178; T235's offer rule and notes made the reply 0.0004 dearer than T234's 0.011253), 0.0293 and 0.0418. T237's `interview-reply-v7` (two rules, the part marks and the chapter-end note) makes the reply 0.011707 (the test holds it at 0.01171; the two calls 0.02949, still "about 0.029"; the 50 KB Brain's about 0.042 as before; the extract is unchanged), measured by `request_reservation_usd` on a full window and full blocks (`test_interview_v2_prompts.py`); a chapter-end turn makes the same two calls (its candidates are "(none)", a shorter prompt). T235 adds one retry: a reply a guard refuses is asked once more (with a note that the first was refused, never its text) when 30 seconds of the turn's deadline are left and the day's spend is still under the cap; a retried turn therefore makes three calls and costs up to one more reply, 0.0409 (0.0596) in all. The retry is gated by the same `spent_since` check the first reply passed through, so the bound stays: a retry starts only below the cap and ends above it by its own reservation, at most 0.0116 (0.0178), never more than the turn's 0.0293 (0.0418) above the cap. Calls the SDK retries after a dropped connection write no row and are not counted (T080 in `tasks/BEFORE_PILOT.md`).
- **Check it:** `make eval EVAL_ARGS="--set interview --agent v2"` (Haiku, `EVAL_BUDGET_USD` at most 1.00; `packages/eval-datasets/README.md`).

## The daily spend cap (T230)

Each business's setup interview may spend `SETUP_DAILY_CAP_USD` (default 0.50 USD) in any rolling spend window (`LLM_SPEND_WINDOW_SECONDS`, 24 hours by default; T323): the model calls of the
interview itself (`interview_extract` and `interview_ask` rows of `llm_calls`; documents, websites, the preferences suggestion, the
playground and WhatsApp are not counted). At the start of a turn the API adds them up; at or over the cap the turn makes no model
call and ends the usual way, failed, and the chat shows "הגענו למכסת השימוש היומית של סוכן ההקמה. ההודעה שלכם נשמרה, ואפשר לשלוח
אותה שוב מאוחר יותר." under your kept message. Failed and cut turns count too, and sending the same message again changes nothing.

- **Change it:** set `SETUP_DAILY_CAP_USD` in the API's `.env` (0 to 100; 0 refuses every turn, which is how to see the screen) and
  restart `make start`. The window is rolling: spend older than the window stops counting by itself.
- **The bound:** the check is made once per turn, and turns of a business run one at a time, so a business can pass the cap by at most
  one turn's two calls at their worst case: about 0.026 USD (empty Brain) to 0.04 USD (Brain of 50 KB) at today's token limits and Haiku's prices (a larger model's price row makes it larger; with `SETUP_AGENT_V2` on, a turn is still one extract and one reply call and the figures are 0.030 and 0.042, see "The v2 agent" below). The
  real turn costs about 0.0003 USD, so the cap holds about 1,500 turns.
- It is separate from `WHATSAPP_DAILY_CAP_USD`, the other paths' caps (`PLAYGROUND_`, `SOURCES_`, `PREFERENCES_DAILY_CAP_USD`), the platform cap `LLM_PLATFORM_DAILY_CAP_USD` that stops every path when the whole platform has spent too much (T323, ADR-039), and the account's own limit.

## The diary draft's reading (T351)

When a draft of our diary is made, one Haiku call reads the team's specialties and notes and the cancellation policy;
code keeps only what the owner's own words say, and every item read is marked "to check". Its own cap a business is
`DIARY_DRAFT_DAILY_CAP_USD` (default 0.10, a rolling window); with no key, a failure or the cap reached, the draft still
opens and the rest is filled in by hand. The reading's test, with invented notes:
`make eval EVAL_BUDGET_USD=0.15 EVAL_ARGS="--set diary-notes"`, two runs at most, 0.30 USD in all
(`packages/eval-datasets/README.md`).

## What to judge

Every Hebrew text of this screen is a draft for you: the agent's voice (first person, masculine, you in the plural),
each requirement's name, question and "why we ask" (`Catalog.*` in `apps/web/messages/he.json`), and the screen's own
words (`Setup.*` (`Setup.failure.budget` is the cap's line), `Publish.*`, `Dashboard.setup*`, `Dashboard.publish*`, `Sidebar.setup`, and `Receptionist.*` for the settings screen: the page title, the two hints, "הצעה מתוך הראיון" and the setup card line are drafts). The task file lists the keys.

## Without a key

With no key (or an app started by the tests), sending an answer says the setup agent is not available in this
environment, and keeps what you wrote. `make e2e` runs the same screen with a scripted model.
