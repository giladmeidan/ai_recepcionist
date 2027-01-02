# Waitlist: the plan

> **Only step 1, parts A and B, is approved** (owner, 2027-01-02 11:01 UTC): the list and the salon's screens, built as
> [T394](../../tasks/T394-waitlist-list.md). Everything the receptionist says or does about a waiting list (part C) and steps 2 and 3
> are not approved and need their own yes. Where T394's brief is more exact than this page, the brief holds.

**Goal.** When no time suits a customer, they can ask to wait, either for any time that opens or for dates they choose, up to a month ahead. When a fitting time is free, the salon sees who wants it, next time the diary is open, and books them. Nobody is promised a place.

**My view.** Worth building, small, and after salons can switch to our diary. Step 1 is a list that the receptionist fills and the diary matches by itself; the salon phones the customer. Messages sent by the receptionist come later, because WhatsApp limits them.

## What happens today
The receptionist may not put anyone on a waiting list. She offers to take details, so the owner gets a name, a number and a note. Customers can now cancel on WhatsApp by themselves, so a time can open without anyone at the salon noticing.

## The fact that shapes the feature
WhatsApp lets a business write freely only within 24 hours of the customer's last message. Somebody who asks on Sunday about Thursday is usually out of reach when a time opens on Wednesday, and somebody who waits for a month almost always is. After that, only a template approved by Meta may be sent. It costs about 0.11 ILS if Meta treats it as marketing, 0.02 if not. The price is small. The setup, the approval and the customer's permission are the real work.

## The steps
| Step | What you get | Who tells the customer |
|---|---|---|
| 1. The list | The receptionist adds customers, the diary shows who fits a free time, the booking form opens filled in | The salon, by phone |
| 2. One press | You press "להציע", she sends the offer, and the customer's "כן" books it | She, only inside 24 hours |
| 3. By itself | A time opens and she offers it without you, also after 24 hours | She, by the salon's rules |

Step 1 is useful without the others. Its first half, where the salon adds people by hand, already works without AI, so you can try it and stop there. Steps 2 and 3 are decided later, from how salons use the list. Because customers can now wait for up to a month, step 2 alone would reach few of them. Step 3 is the one that replaces the phone call.

## Step 1: two ways to wait
| | Any time | A chosen range |
|---|---|---|
| For whom | "I don't mind when" | "This week", "next week", "in the next month", or dates |
| What counts | Every fitting time that opens, until a month from today. For somebody who booked a time meanwhile, whatever opens before it | Every fitting time that opens inside the range |
| How far | A month | Ends at most a month from today |
| How it ends with no opening | Closes after a month, or when the booked time comes | Closes after the last day of the range |

In both, the treatment is required. A certain person, hours ("after 16:00") and days of the week ("only Fridays") are optional. **When several people fit one time,** the request that ends first is at the top, then the longest waiting. So somebody who can only come this week is ahead of somebody who can come all month. It is only the order of the list: you may phone anyone.

**When it closes with no opening, no message is sent**, because the customer is usually outside the 24 hours. So she says the last day when she saves the request, and the customer can ask again.

**Days the diary has not opened yet** count from the day it opens them. "This week" ends on Saturday, and "next week" is Sunday to Saturday. A range that goes past a month is cut there, and she says the last day. "This week" is not offered when no working day is left in it.

## Step 1: the customer
1. **When she offers it.** She looked, nothing suited, and somebody who does the treatment works on at least one of those days. Otherwise she says so and asks for other dates. Once in a chat.
2. **Any time.** She first offers the nearest free time. A customer who takes it can also wait for anything earlier, and keeps the appointment meanwhile. If it does not suit, she offers others, then asks which days or hours do, and saves those. If nothing is free at all, they wait for whatever opens in the next month.
3. **A range.** She asks when, with five choices: any time, this week, next week, the next month, other dates. A customer who already said "this week" is not asked again. If a time inside the range is free, she offers it. If it does not suit, she asks which days or hours do, and saves those.
4. **A last check.** Right before saving, code looks again, over the whole request. If a time in the request is free, she offers it.
5. **What she says.** Code writes the sentence: what was saved, until when, that it is not an appointment and nothing is held, and that the salon may call.
6. **Later.** "אני עוד ברשימה?" gets a true answer, also when the salon has already booked them: the request is closed because an appointment was made, and the salon has the details. "להוריד אותי" removes them. Both work for people the salon added by hand, by their WhatsApp number, and after the switch is turned off, until the last request has ended.
7. **One open request per customer and treatment.** A new one replaces the old one, of either kind, and she says so. So a mother and daughter in one chat cannot both wait for the same treatment. Somebody who only types another person's number never changes that person's request.

She adds only customers who may book by themselves. Where the salon approves every booking, or the first visit of a new customer, she takes a message, as today, and the salon can add by hand.

## Step 1: the salon
1. **A button "רשימת המתנה" in "יומן"**, with the number of people. No new line in the menu.
2. **The list** has two parts: those who fit a free time now, with the time, and those still waiting. Each row says which kind it is and its last day.
3. **The call.** You phone. If the customer says yes, you press "לקבוע" while on the line, save the form, which is already filled in, and only then say it is booked. The time is not held during the call. If it was taken meanwhile, the form says so.
4. **No answer, or "not today".** "התקשרתי" marks the row with the hour. That free time no longer counts for this customer, in the diary or on "סקירה", so nobody phones twice about it, today or later. Another free time counts again. It can be undone. "הסרה" is on every row, for "no longer relevant".
5. **A customer who already has an appointment** for the same treatment is marked, and the main button is "להעביר" and not "לקבוע", so nobody gets two appointments by mistake. One more, for example for a daughter, is made with "תור חדש".
6. **Add by hand**, for those who phone, with the same two kinds.
7. **On "סקירה"** one line, only when somebody fits: "2 לקוחות מרשימת ההמתנה מתאימים לזמן פנוי".
8. **A switch** in "הגדרת התורים", off at first, because turning it on means the salon will call people back. It decides only whether the receptionist offers the list. Adding by hand works without it.

**How a request ends.** Any booking or move for the same number and treatment into the requested days and hours ends it, whoever made it. So does any appointment you save from the row. Another booking outside the request does not, so a customer can take Friday and still wait for anything earlier. It also ends when the customer leaves, the salon removes it, or its last day passes, at most a month after it was made. Then the name and number are erased from the list, at the latest a day later.

**How matching works.** Nothing is stored about a match. When the list opens, code compares the requests with the free times in the diary. So a cancellation, a move, a removed day off and longer hours all count, with no extra work. The list also shows times inside the salon's shortest notice, which customers cannot book alone, since a call is exactly what fills them. So when she finds nothing, she says there is no time that can be booked in the chat, and until which day she looked, not that the salon is full.

## Limits you should know
- **Nobody is alerted.** You see it when you open the app. T381 is building alerts for faults, sent to us and not to salons. An alert to the salon's owner would be the first addition after step 1.
- **A booking the salon makes is not known to the receptionist.** That is true today of every appointment typed in the diary. A customer booked from the list who asks her "when is my appointment?" is sent to the salon for the details.
- **Only in our own diary.** With Google Calendar she keeps taking details, as today. The app cannot add or move a Google appointment from the salon's side.
- **No real salon can use it yet.** Our diary opens to salons only after T354 (the switch) and T355 (the price), and neither is approved. It can be tried on the demo salon before that.

## Is it worth it
No one has measured salons, as far as I found. In American health systems with automatic lists, a typical one filled 25% of the openings and the ten best about 39%. With phone calls, expect less. My guess: a salon with about seven cancellations a week might fill one of them. At 150 ILS that is at most about 650 ILS a month, and less where the customer would have taken another day. It helps a salon with one sought-after person, or with full evenings and Fridays. A salon that is rarely full will have an empty list.

**Price.** I suggest no separate price: include it in the diary add-on. Two Israeli booking systems include a waiting list in every plan, at 129 and 149 ILS a month.

## Left out on purpose
A place in line, holding a time, deposits, priority for valuable customers, repeating requests ("every Thursday"), group classes, people waiting in the shop, and a public page.

## For a lawyer, before step 2
Is a message about a free time, which the customer asked for, an advertisement under section 30A? I would keep the request and its time as proof either way.
