# Try the gift for a regular customer

For the owner. T373: you set "after N visits, a small gift", our diary counts, and marks the appointment where it is due.
Local only for now. Customers are not told (T374): you tell them.

## Run it

1. `make up`, then `make demo-salon` (once) so the salon "מספרת דנה" exists.
2. `make demo-gift`
3. `make start`, open `http://127.0.0.1:3000` and sign in with the details step 2 printed.

Step 2 switches the demo salon to our own diary (so its receptionist books there; with a Google account connected it
stops and says so), adds the person "רוני (הדגמה)",
writes seven months of visits of 40 invented customers, and books two for today: at 10:00 one whose gift is due, at
11:00 one in the middle. Run again the same day it writes nothing; on a later day it adds that day's two only.

## What you see

- **"סקירה":** in "התורים היום" the mark "מתנה", and under the list "היום מגיעה מתנה ללקוח אחד."
- **"יומן":** the same mark. Open the 10:00 appointment: "ביקור 5 מתוך 5, מגיעה מתנה" and "המתנה ניתנה". Press it, then
  "ביטול הסימון". The 11:00 one shows "ביקור 3 מתוך 5".
- **"מתנה ללקוח קבוע":** the number and the gift, on or off, and the suggestion from the diary's own history. Change the
  number: before you save, it says how many customers are in the middle. Turning off warns that turning on again starts
  from zero.
- **"הצעה מה-AI":** one call to Claude (Haiku) with counts and the treatments' names, no customer. It returns a number
  and a gift; the card explains the number from your diary, not in the model's words. It needs
  `ANTHROPIC_API_KEY` in `.env` and costs a fraction of a cent; a business is capped at 0.01 USD a day
  (`DIARY_GIFT_DAILY_CAP_USD`). Nothing is saved until you press "שמירה" (or "הפעלה"). It may answer that it did not suggest this time.

## To go back

On "חיבורים" (`/businesses/<id>/integrations`) switch the salon back to Google Calendar. Nothing of the gift shows on
Google, and switching back and forth changes nothing in the count.

## How it counts

By phone number, one visit a day, only appointments that took place (not cancelled, not "no-show"), from the day you
turned it on. After "given" it starts again. A gift not given waits for the next visit.
