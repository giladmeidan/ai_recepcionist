# Try the review of suggested facts

For the owner. T201 lets you approve, edit or reject facts that were suggested for the Brain.
Nothing suggests facts from a real website yet (T206), so this command adds a sample. It is
the only way to see the review before then.

## Run it

1. `make up`, then `make demo-salon` (once) so the salon "מספרת דנה" exists.
2. `make demo-proposals`
3. `make start`, and open the address that step 2 printed, `http://127.0.0.1:3000/businesses/<id>/details`
   ("מוח עסקי" in the sidebar). Sign in with the details it printed.

Step 2 adds 12 suggestions, as if read from a website (`salon-dana.example`) and a price list
(`מחירון דנה.pdf`). It prints how many were added, how many were already waiting and how many the
Brain already says. It never edits the Brain and never publishes. The texts are in
`packages/domain-schemas/demo-suggestions.he.json`; they are a draft for you to read.

## What you see

Beside "מוח עסקי" in the sidebar is the number that waits. The page (T213) has the version and the
publish button in a small bar at the top, three numbers (approved facts, suggestions waiting, open
conflicts) and three tabs: "ממתין לאישור" (the first), "מה המזכירה יודעת" and "שינויים אחרונים". Each tab
is its own address (`?view=facts`, `?view=changes`). On the first, two suggestions that disagree come
first, side by side in a card; then prices, hours and policies, each marked "חשוב במיוחד", then the
rest, as groups that fold (only the first is open). Each suggestion is one line (name, the value before
and after, the source, its status); press it to see where it was found, what is written there, how sure
it is, and its buttons.

Nine of the twelve may be approved together. Three you decide alone:

| Case | Suggestion | Together |
|---|---|---|
| a new service, three of them | קיצוץ קצוות, חפיפה וסירוק, תספורת פעוטות | yes |
| a field that was not known, filled | description of עיצוב גבות | yes |
| a new policy topic, two of them | בדיקת רגישות, החלפת מוצרי טיפוח | yes |
| a new staff member | תמר | yes |
| a new question | איפה אפשר לחנות ליד המספרה? | yes |
| a dated day | ערב יום כיפור, 2027-10-10, until 14:00 | yes |
| a price that replaces a known one | טיפול הזנה לשיער, ₪150 becomes ₪170 | no: you see before and after |
| two sources that disagree | טיפול קראטין: the site says ₪550, the price list says from ₪600 | no: the two are side by side |

## What to try

1. **Approve one** ("אישור") on טיפול הזנה לשיער. It leaves the list, the number in the sidebar drops, and
   the new price is in the "מה המזכירה יודעת" tab, under "שירותים ומחירים", with a quote that opens.
2. **Correct one** ("עריכה ואישור") on any service: the suggestion is beside its form. Change the price and
   press "שמירה ואישור". The fact now says "נערך על ידכם, במקור מהאתר".
3. **Reject one** ("דחייה"). The Brain does not change.
4. **Approve many.** Tick single ones, or "בחירת כל מה שאפשר לאשר יחד" in the bar at the bottom of the
   screen, and press "אישור מה שנבחר" there. It says how many were approved, and which stayed and why. At most 100 at once.
5. **Choose between two.** Approve one טיפול קראטין and reject the other.
6. **Publish.** Until then customers get the old facts. What still waits keeps waiting.

An approval or a rejection has no undo: edit or delete the fact, or type it in. Your own edits do have one
(the "שינויים אחרונים" tab). An operator or a viewer sees all of it, with no buttons.

## Get them back

Run `make demo-proposals` again. A suggestion that is still waiting is not added twice. One the
Brain already says (you approved it) is skipped. One you rejected is not suggested again from a
website or a file (T206: what a person turned down stays turned down; the script says how many it left out);
one you corrected while approving comes back.

The sample leaves alone the price that `make demo-versions` raises, refunds, pets, gift vouchers, hair
extensions and what the receptionist's checks name, so the demo guide and `make eval` stay as they are.
