# Try the setup agent

For the owner. T203 adds "סוכן הקמה": a chat in which the setup agent asks about the salon, and each answer is
recorded in the Business Brain beside the chat, with an undo. Publishing then warns about critical details that are
still missing.

The agent's questions and the reading of your answers come from the real model (Haiku), so this costs a little:
well under a cent per answer (two calls; the recording of T203 cost $0.0015 for four answers). It needs the model key in the root `.env` (yours; agents never read it).

## Run it

1. `make up`, then `make start`.
2. Open `http://127.0.0.1:3000/businesses/new`, sign in, and make a new business. It lands on "סוכן הקמה"
   (`http://127.0.0.1:3000/businesses/<id>/setup`). An existing business has "סוכן הקמה" in the sidebar, and its
   overview links there until the setup is ready, then to its publish until a first version is published (only for
   the owner and administrators: an operator or a viewer cannot answer).
3. Press "מתחילים". The setup opens on "מקורות": give the website and files first (below), then the interview asks only what is missing.

## What you see

- **The steps** at the top, in this order: מקורות, היכרות, סקירה, מוכן לפרסום (four since T223; the design has nine).
  "לשלב הבא" and "לשלב הקודם" move one step; nothing moves on its own.
- **מקורות, first (T223).** The chat opens with a line that says to start from what is already written, and under it one card: the
  address of the website ("קריאת אתר") and the upload of documents (a price list, a policy sheet, hours, in a PDF, Word, TXT or CSV
  file; a photo does not count). They are read in the background. "ממשיכים" is the main button once the list holds a website or a file;
  "אין לי, נמשיך" is for a business with neither. Either one records your answer and opens the interview. There is no message box
  on this step, and the interview never asks again whether you have a website.
- **The interview (היכרות).** The agent asks only what the sources did not answer, and what is still missing. Answer freely, in Hebrew, a few
  details at a time ("א׳–ה׳ 9–19, ו׳ 9–13", "תספורת נשים 120 ש״ח", "אין מקדמה", "אין לנו אתר").
- **Under each answer**, "נרשם במוח העסקי": what the answer recorded, each with your own words and a "ביטול". This
  list comes from what was written to the Brain, never from the model's words. A detail the agent understood but you
  did not say in so many words waits for you in "מוח עסקי" (a count and a link); a detail that could not be recorded
  is counted, and you can write it again.
- **Under each question**, "למה אני שואל" and "לא עכשיו". "לא עכשיו" puts the question off: it stays missing and is
  asked at the end.
- **Beside the chat** (below it on a phone): how ready the Brain is to publish, per topic, and "עדיין חסר", each with
  why it is asked: the critical ones first, tagged "חשוב", then the rest; "ועוד N פרטים" opens the whole list.
- **Leaving is the pause.** Close the tab, come back later or from another browser: the chat and the next question
  are where you left them.
- **In סקירה** a count of the suggestions that wait in "מוח עסקי", with a link. **In מקורות** the upload of documents and the list of what was
  read (see [upload-documents](upload-documents.md)), and the address of the website to read (see [read-website](read-website.md)).
  **In מוכן לפרסום** "מה עוד חסר", each item with where to fix it ("להשלמה עם סוכן ההקמה", "מוח עסקי", or "הגדרות מזכירה"), the card that
  links to the receptionist's settings, and the publish button. סקירה and מוכן לפרסום ask nothing:
  the agent says "אין לי עוד שאלות בשלב הזה" and there is no message box.
- **Publishing with critical details missing** (city and phone, each weekday open or closed, services with prices,
  the five main policies, when to hand over to a person): the button first lists what is missing, and apart what you
  said there is none of; then "לפרסם בכל זאת" or "להשלמה עם סוכן ההקמה", which goes back to the step that asks the
  first missing one, with its question open. Tone, greeting and when to hand over to a person are listed apart ("את אלה מגדירים בהגדרות
  מזכירה"), with a link to that screen; the agent never asks them, and with only those missing there is no "להשלמה". Nothing missing: it publishes at once.

## The receptionist's settings (T211)

In the setup's last step, "מוכן לפרסום" (before T223: a step "העדפות"), there is a card that links to "הגדרות מזכירה" (`/businesses/<id>/receptionist`, also in the sidebar), where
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
- After publishing, try it in "שיחת ניסיון": a new chat opens with your greeting and answers in your tone, length and languages.

The agent's own test: `make eval EVAL_ARGS="--set preferences"` (Haiku, `EVAL_BUDGET_USD` at most 1.00; `packages/eval-datasets/README.md`).

## What to judge

Every Hebrew text of this screen is a draft for you: the agent's voice (first person, masculine, you in the plural),
each requirement's name, question and "why we ask" (`Catalog.*` in `apps/web/messages/he.json`), and the screen's own
words (`Setup.*`, `Publish.warning.*`, `Dashboard.setup*`, `Dashboard.publish*`, `Sidebar.setup`, and `Receptionist.*` for the settings screen: the page title, the two hints, "הצעה מתוך הראיון" and the setup card line are drafts). The task file lists the keys.

## Without a key

With no key (or an app started by the tests), sending an answer says the setup agent is not available in this
environment, and keeps what you wrote. `make e2e` runs the same screen with a scripted model.
