# Try the waiting list

For the owner. T394: a customer who found no time waits on a list. When a time opens, the screens say whom it fits, you
phone, and you book from the row. Nobody is sent anything, no time is held, and the receptionist does not offer the list
yet: you add people yourself. Local only for now.

## Run it

1. `make up`. The first time after T394 is merged: `pnpm exec supabase --agent no migration up`.
2. `make demo-salon` (once), then `make demo-gift`, which switches "מספרת דנה" to our own diary. The list is not there
   with Google Calendar. (Or switch a salon of yours on "חיבורים".)
3. `make start`, open `http://127.0.0.1:3000` and sign in with the details step 2 printed.
4. "הגדרת התורים", the card "כשאין זמן מתאים": turn on "רשימת המתנה".

## What to try

- **Add:** "יומן", the button "רשימת המתנה", "הוספה ידנית". "כל זמן שמתפנה" takes any time in the next month; "ימים
  מסוימים" takes the days you choose ("השבוע", "השבוע הבא", "החודש הקרוב", or dates), up to a month ahead. Hours and
  weekdays are optional. The same number for the same treatment again: the new request replaces the old one, and it says so.
- **Somebody cancels:** cancel an appointment on a day that was full for that person. With nothing else done, the button
  in "יומן" says how many fit, "סקירה" has a line in "מה מחכה לכם", and the list shows the time in the row. If the diary
  has free times already, a new request fits at once.
- **Phone:** press the button with the handset. "התקשרתי" means that this time was offered: it does not count for that customer any more
  (another time does), and "ביטול הסימון" takes it back.
- **Book:** "לקבוע" opens the usual form, filled in. Saving books and ends the request. For somebody who already has an
  appointment for the treatment the button is "להעביר", and the old appointment moves; "תור חדש" books another one.
- **Remove:** "הסרה", after a question. It cannot be undone.

## Good to know

- A request ends when it is booked, moved, removed, or after its last day; then it is deleted, name and number too.
- A booking or a move made elsewhere for the same number and treatment, also by the receptionist, ends the request when
  the time is one that the customer waited for. Somebody who waits for any time and has an appointment waits for a sooner
  one: moving it later keeps the request. What the receptionist books ends it only when she writes from that number.
- Turning the list off hides it and keeps the requests until their last day. Turn it on again and they are back.
