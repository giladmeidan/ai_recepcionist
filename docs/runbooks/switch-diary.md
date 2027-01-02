# Try the switch to our diary and back, with a real Google Calendar (T354)

Every automatic test runs on a fake Google. This is the one try on the real one, before T354 merges (criteria 1 and 5, the
[M] halves). The owner's part is about 15 minutes; a session on the Mac prepares and cleans up.

## What keeps the real calendar safe

- **Only the business "סטודיו ניסיון", and a separate Google test account** (not your own, and not the one the other salons on the Mac are
  connected with). Why: the page lists every busy event of the next 180 days in that account's main calendar, so another account would
  show other salons' customers and your personal events, and the try writes and deletes events there. Add the account as a test user first
  (`connect-google-calendar.md`, step 2). The other salons' connections are not touched.
- **To our diary changes nothing in Google**: it only reads.
- **Back to Google** adds one event per appointment, and moves or deletes only events that our own app made for an appointment of this business,
  and only if nobody edited them in Google since, or the owner chose so on the page. An event the owner wrote is never touched. Nobody is invited, so Google sends no mail.
- Everything in the try has a name starting with "ניסיון", so what is left can be found by searching for that word in Google Calendar.
- Stop at any point: "להישאר ביומן שלנו" removes the copies made in that attempt. Nothing here is a real customer.

## Before: the session on the Mac

1. Read the migration `20270101200000_diary_switch.sql`, with the two erasure functions it replaces (`private.retention_diary_links`, `private.erase_customer`),
   then apply it: `pnpm exec supabase --agent no migration up --include-all`. It adds the column `diary_settings.paused_at`, the column
   `diary_time_off.event_id` and the table `diary_copies`; it changes and deletes no row. `main` runs on with it in place, except that `main` does not know the pause.
2. Put the handed-over commit in a checkout of its own and start it with `APP_ENV=local make start` (without `APP_ENV=local` our diary is refused). It needs
   `GOOGLE_OAUTH_CLIENT_ID` and `GOOGLE_OAUTH_CLIENT_SECRET` in its `.env`. They are only in the owner's main checkout, so this step follows the owner's answer: either
   the session copies those two lines, never printing them, and deletes them after the try; or the owner starts the commit from the main checkout (stop the app, `git fetch`,
   `git switch --detach <commit>`, `make setup`, `APP_ENV=local make start`; afterwards `git switch main`).
   The chat in step 3 of the try also needs the Claude key (`ANTHROPIC_API_KEY`) there, and spends real money: three short bookings on Haiku, estimated at about two cents in all.
   It is a secret of its own: copy it only after the owner's separate yes, never print it, and delete it after the try. Without it, do every step that needs no chat.
3. "סטודיו ניסיון" starts on **our diary**, with no Google and perhaps one appointment ahead. Leave it so. On "צוות": at least two active people, both with hours and a treatment that
   has a length. On "הגדרות המזכירה" booking is on, and it is published.

## The try: the owner

1. Open `http://127.0.0.1:3000` (not `localhost`), sign in, "סטודיו ניסיון", "חיבורים". Press "חיבור ל-Google", choose the **test account**, tick both permissions.
2. Still on our diary, open the switch page from "חיבורים" ("חזרה ל-Google Calendar"). **See** what is ahead here (one appointment, or none). Press "העתקה וחזרה ל-Google" ("חזרה ל-Google" if nothing is ahead).
   **See** "חזרתם ל-Google Calendar", and in Google the appointment once, at its hour.
3. In "שיחת ניסיון" book three appointments for three different hours next week, each in a new chat, named "ניסיון אחת", "ניסיון שתיים" and "ניסיון שלוש", phone 050-000-0000
   (Haiku, about two cents; the session on the Mac can do this for you).
4. In Google Calendar, next week, write two events of your own: "ניסיון ספק" (one hour) and "ניסיון שיעור" (one hour, weekly, ending after 3 times).
5. "חיבורים", "מעבר ליומן שלנו". **See** the three appointments and two lines of your own, with the times of Google. Choose a person for each appointment; leave your events on "חסום לכולם".
   The appointment of step 2 is already here and is only counted.
6. Before you press: in Google, move "ניסיון אחת" one hour later. Now press "מעבר ליומן שלנו". **See** "משהו השתנה, ולכן עוד לא עברנו." and the new time marked. Press again.
   **See** "עברתם ליומן שלנו".
7. Open "יומן". **See** the appointments at the right hours with the right people, and your own events as blocked time. In Google nothing changed.
   Then move "ניסיון אחת" to another hour, cancel "ניסיון שתיים", and add "ניסיון ארבע" yourself, phone 050-000-0000.
8. "חיבורים", the way back. **See** what will be copied, moved and removed ("ניסיון שתיים" by name). Press "העתקה וחזרה ל-Google". **See** "חזרתם ל-Google Calendar".
9. In Google: "ניסיון אחת" at its new hour and once only, "ניסיון שתיים" gone, "ניסיון שלוש" unchanged, "ניסיון ארבע" added with the phone and the person, and your two own events untouched. No mail arrived.

## After: the session on the Mac

These need the connection, not the owner. They prove what only the real Google can (QA's list in the task file).

1. To our diary again: the list must be empty or short. Appointments nobody touched must **not** be listed as changed (Google gives one version for an event whether it is read alone or in the list).
2. In "יומן" add appointments until 12 are ahead, two of them at one hour for two people. Start the way back and close the page after the first "5 מתוך"; open it again and press "להישאר ביומן שלנו".
   **See** that the copies are gone from Google and that none is called "edited". A copy that is called edited though nobody touched it is a defect: stop and say so.
3. The way back in full: 12 events in Google, once each. Move one of them in Google, go to our diary again, and see it listed at Google's time.
4. An all-day change: make one copied event all-day in Google, start the way back, choose "כמו ביומן שלנו": it must become an hour again.
5. **Clean up, in this order:** in our diary cancel every "ניסיון" appointment, then go back to Google: the page names them under "יוסרו מ-Google" and removes them. Delete "ניסיון ספק" and
   "ניסיון שיעור" in Google by hand. Go to our diary again. **Only then** delete the copy of the appointment that was there before the try from Google, and disconnect Google. (Deleted before that last switch, our
   diary would take it as deleted by the owner and cancel the appointment.) Search Google Calendar for "ניסיון": nothing may be left. "סטודיו ניסיון" is on our diary with its old appointment,
   as it began; the "ניסיון" appointments stay there as cancelled. Stop the app and delete the copied lines (the two Google ones, and the Claude key).

Write what was seen, step by step, in the task file's Verification; screenshots go to `tasks/evidence/T354/` with the account's address masked.

## When it stops

| You see | Do |
|---|---|
| "צריך לפחות אדם פעיל אחד בצוות" | Hours or a treatment with a length are missing on "צוות". |
| "מחובר, אבל לא הצלחנו לקרוא אותו" | "בדיקת חיבור" on "חיבורים"; after seven days Google's test mode asks for "חיבור מחדש". |
| The copy stopped | "לנסות שוב" makes no second event. "להישאר ביומן שלנו" ends it. |
| The strip says the copy started and has not finished | Nothing is booked until someone opens the switch page and finishes or stays. |
