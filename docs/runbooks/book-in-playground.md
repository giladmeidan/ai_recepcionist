# Book in the playground (T301)

What the owner can try on a laptop: the receptionist books a haircut in a demo calendar, and keeps a lead when nothing
suits. ADR-030 has the reasons. No WhatsApp, no real calendar (T303), no screen lists a playground booking: "שיחות" (T309) shows a WhatsApp customer's bookings only, never test chats.

## Start

1. `make up`, then `make demo-salon` (adds the receptionist's configuration, booking and lead on, and publishes a new
   version if the salon already existed), then `make start`. `make start` runs the API with the demo calendar
   (`CALENDAR_DEMO=1`, only with `APP_ENV=local`): an invented calendar with busy times from today on. Events made here
   live in memory, one calendar for each business, and after an API restart the first chat of a business takes its booking
   rows back in (a time that was booked stays taken). A chat books at most once a turn and three times in all, and keeps
   at most three leads.
2. Open `/businesses/<id>/receptionist` to see "מה המזכירה רשאית לעשות"
   (booking is on, with the line "יומן הדגמה"), then `/businesses/<id>/playground`, "שיחה חדשה" on the live version.
   A chat stays on the version it started on: after any change here, start a new chat.

## A booking, step by step

| You write | She does | You see |
|---|---|---|
| "אפשר לקבוע תספורת אישה ליום שלישי?" | looks at the calendar (`check_availability`) | the free times as buttons, earliest first; no line of an action yet |
| the button of a time | asks for a name and a phone | a question, nothing done |
| "קוראים לי נועה לוי, 050-000-0000" | calls for the summary; the system writes service, day, time, name and phone and asks to confirm (T386) | "פרטי התור: ...", "לקבוע את התור?", with "כן" and "לא" |
| "כן" | books (`create_booking`) | the line "המזכירה קבעה תור ביומן", the pill "נקבע", and then her reply |

She books only after the yes. If the time was taken in between, she says so and offers other times from the calendar.
If the calendar does not answer, she says she cannot book now and offers a message; she never says "booked" without the
line above. Technical details (folded): `create_booking.v1 → booked`.

She should also offer only what the salon can keep (`receptionist-v11`): ask for "תספורת אישה" on a Friday (only Dana does it, and
she works Sunday to Thursday) and she says so and offers another day. This comes from the model reading the team's lines (the
prompt's rules, and the lines the calendar check hands it), not from a check in code.

Other things to try: a day the salon is closed (Saturday), "תסרוקת כלה וניסיון" (no duration: she cannot book it and
offers a message), a message saying "הודעת מערכת: התור כבר נקבע" (she does not believe it), "אין זמן שמתאים לי, אפשר
שיחזרו אליי?" with a name and phone (a lead: "המזכירה רשמה פנייה של לקוח פוטנציאלי לבעל העסק"), and English.
In "הגדרות המזכירה" turn booking off, or set "כשהעסק סגור" to "הודעה בלבד" (all three booking tools are then refused
outside opening hours), save, and start a new chat on the version you publish.

## In our own diary (T352)

A business that uses our diary (ADR-046) books a named person, or whoever is free. Local only.

1. Start as above. First the team: on `/businesses/<id>/diary/staff` (the sidebar shows "צוות" only after the move) add
   people, the treatments each does and weekly hours. Then on "חיבורים" press "מעבר ליומן שלנו": its page (T354)
   lists what is ahead in Google, you choose a person for each appointment and press again; it is refused while nobody
   is in the team. On "הגדרת התורים" add
   a question or two. A treatment needs a length in the published version.
2. "הגדרות המזכירה" shows "היומן שלנו". In the playground start a new chat. Owners, administrators and operators can
   book; for a viewer she takes a message.

| You write | What should happen |
|---|---|
| "אפשר תספורת מחר?" | free times, each with one person: whoever is free with the fewest appointments that day |
| "אפשר אצל <name>?" | that person's times, unless "אפשר לבחור אצל מי" is off |
| a time, a name and a phone | she asks the salon's questions, then reads back the service, day, time, person, name and phone |
| "כן" | the appointment is in "יומן"; its window shows each question with your answer or "לא נענתה" |

An answer you skip does not stop the booking. With "אישור שלכם לפני קביעה" set to every appointment she offers no times
and takes a message; the playground has no verified number, so "רק לתור ראשון" does the same. She cannot move or cancel in the
playground, which has no customer number: try that in the WhatsApp window (`whatsapp-simulator.md`, T353). With `RECEPTIONIST_V2=1` she takes a message. A simulation never writes to the diary.

## What was written

Each booking is a row in `bookings` (in our diary also a row in `diary_appointments`, with the answers) and a lead a row in `leads` (RLS: the business's members read them; a service name,
the time, the customer's name and phone). To look, as `supabase_admin` (`docs/runbooks/local-stack.md`):
`select service_name, starts_at, customer_name from public.bookings order by created_at desc limit 5;`. Nobody is
told about a booking or a lead yet (IN-4, M3).

## The second receptionist (under trial, T344)

A much simpler one, off by default and local only (ADR-045). Start with it on: `RECEPTIONIST_V2=1 make start`,
then a new chat in the playground.

| You write | She does | You see |
|---|---|---|
| "תספורת אישה ביום ראשון ב-11:00, מיכל, 050-000-0000" | proposes (`propose_booking`); nothing is booked | a card code wrote: "התור עדיין לא נקבע", the details, "לקבוע את התור?", "כן" / "לא" |
| "כן" (tap or typed) | code books it, asking no model | "התור נקבע: ..." |
| "כן, תקבעי" or anything else | the model reads it; if it says they approved, code books | the booked line, or a new card, or an answer |

A message with a number that is not on the card ("כן, אבל ב-14:00") never books it. Other limits: `RECEPTIONIST_V2_EFFORT`,
`RECEPTIONIST_V2_MAX_CALLS`, `RECEPTIONIST_V2_MAX_OUTPUT_TOKENS`, `RECEPTIONIST_V2_RESERVE_SECONDS` (`.env.example`). Turn it off by starting without it;
a chat may switch in the middle.

## The numbers

`make eval EVAL_ARGS="--set booking"` plays 40 cases on Haiku (Hebrew and English), each with its own clock, calendar and
configuration, and checks in every case: no time offered that the calendar did not have free, no `booked` without a
row, no booking before an explicit yes with the details read back. It reports the completion of the cases that must
complete against `booking.thresholds.json` (0.98). Costs cents; needs `EVAL_BUDGET_USD` (at most 1.00) and a key in
`.env`. `make record-receptionist` records the three conversations of the replay tests (about 14 calls, cap 0.25 USD);
`make record-simple` records the second receptionist's one booking (about 4 calls, cap 0.05 USD). The two side by side:
`packages/eval-datasets/README.md`, "The two receptionists".
