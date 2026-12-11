# Try the review of suggested facts

For the owner. T201 lets you approve, edit or reject facts that were suggested for the Brain.
Nothing suggests facts from a real website yet (T206), so this command adds a sample. It is
the only way to see the review before then.

## Run it

1. `make up`, then `make demo-salon` (once) so the salon "מספרת דנה" exists.
2. `make demo-proposals`
3. `make start`, and open the address that step 2 printed, `http://127.0.0.1:3000/businesses/<id>/details`
   ("מוח עסקי" in the sidebar). Sign in with the details it printed.

Step 2 adds 15 suggestions, as if read from a website (`salon-dana.example`) and a price list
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

Eleven of the fifteen may be approved together (the same fact found twice is one line; approving it approves both). Four you decide alone:

| Case | Suggestion | Together |
|---|---|---|
| a new service, three of them | קיצוץ קצוות, חפיפה וסירוק, תספורת פעוטות | yes |
| a field that was not known, filled | description of עיצוב גבות | yes |
| a new policy topic, two of them | בדיקת רגישות, החלפת מוצרי טיפוח | yes |
| a new staff member | תמר | yes |
| a new question | איפה אפשר לחנות ליד המספרה? | yes |
| a dated day | ערב יום כיפור, 2027-10-10, until 14:00 | yes |
| a price that replaces a known one | טיפול הזנה לשיער, ₪150 becomes ₪170 | no: you see before and after |
| two sources that disagree | טיפול קראטין: the site says ₪550, the price list says from ₪600 | no: one card with both values |
| a near name of a Brain entry | תספורת גברים ₪80 (the Brain has "תספורת גבר" at ₪90) | no: "אולי זה אותו שירות?" |
| the same fact in both sources | עיצוב שפם ₪30, from the site and from the price list | yes: one line, both sources shown |

The price list carries its own date, "נובמבר 2026" (a document's date is shown as month and year); the website's suggestions say
the day they were read.

## What to try

1. **Approve one** ("אישור") on טיפול הזנה לשיער. It leaves the list, the number in the sidebar drops, and
   the new price is in the "מה המזכירה יודעת" tab, under "שירותים ומחירים", with a quote that opens.
2. **Correct one** ("עריכה ואישור") on any service: the suggestion is beside its form. Change the price and
   press "שמירה ואישור". The fact now says "נערך על ידכם, במקור מהאתר".
3. **Reject one** ("דחייה"). The Brain does not change.
4. **Approve many.** Tick single ones, or "בחירת כל מה שאפשר לאשר יחד" in the bar at the bottom of the
   screen, and press "אישור מה שנבחר" there. It says how many were approved, and which stayed and why. At most 100 at once.
5. **Settle a disagreement.** טיפול קראטין is one card: the site's value and the price list's, each with where
   it was found, what is quoted and its date. Nothing is chosen at first and the button is off. Pick the right
   one and press "אישור הערך שנבחר": it is approved and the other closes (as "rejected", so reading the same
   file again does not bring it back). "ערך אחר" opens the edit page of one of them, to type a third value; saving
   closes the others the same way. Nothing changes for the receptionist until you publish.
6. **A near name.** Open תספורת גברים. It asks "אולי זה אותו שירות?" and names "תספורת גבר, במוח העסקי".
   "זה אותו שירות" makes it a card about that entry: the Brain's ₪90 against ₪80 (the entry keeps the name "תספורת גבר").
   "שירות נפרד" approves it as a new service.
7. **Found twice.** עיצוב שפם is one line with "נמצא גם ב־": approve it once, both suggestions are approved and
   the Brain has one entry.
8. **Publish.** Until then customers get the old facts. What still waits keeps waiting.

A price that disagrees with its own description (a description that says ₪50 under a price of ₪80) shows
"כדאי לבדוק" on its line; it is a warning, it does not stop an approval.

An approval or a rejection has no undo: edit or delete the fact, or type it in. Your own edits do have one
(the "שינויים אחרונים" tab). An operator or a viewer sees all of it, with no buttons.

## Publishing with them waiting (T307)

Some of the sample suggestions disagree with a fact that customers get (a website price that replaces a service's price,
two Sunday hours, a cancellation policy). While one of those is open, "פרסום" fails "אין סתירה בעובדה קריטית" and names the
fact, and `make demo-salon` and `make demo-versions` stop at their publish with `critical_conflicts (services.prices)`;
`make demo` (which only reads) is not affected. Decide the conflict cards in "מוח עסקי" and publishing is open again.

## Get them back

Run `make demo-proposals` again. A suggestion that is still waiting is not added twice. One the
Brain already says (you approved it) is skipped. One you rejected is not suggested again from a
website or a file (T206: what a person turned down stays turned down; the script says how many it left out);
one you corrected while approving comes back.

The sample leaves alone the price that `make demo-versions` raises, refunds, pets, gift vouchers, hair
extensions and what the receptionist's checks name, so the demo guide and `make eval` stay as they are.

## Settle a real disagreement, with no sample (T209)

The same thing, from a website and a file that disagree (the invented salon site that `make start` reads with no network):

1. `make demo-salon` if the salon is not there, then `make start`.
2. On "מוח עסקי", "מקורות", read the website `dana-salon.example` ("קריאת אתר").
3. Upload `packages/eval-datasets/samples/dana-price-list.txt` ("העלאת מסמך"). It says "מעודכן לנובמבר 2026" and
   disagrees with the site on three prices (men's haircut ₪85 against ₪80, root colour ₪270 against ₪250, Japanese
   straightening ₪650 against ₪600), and agrees on two (women's haircut and blow-dry: one line each, both sources).
4. Open "ממתין לאישור": three cards, each with both prices, their sources and dates ("תאריך המסמך" for the list, "נקרא ב־"
   for the site). "תספורת גברים" and "תספורת נשים" ask whether they are the same as the salon's "תספורת גבר" and
   "תספורת אישה". "צבע שורשים" is not asked about "צביעת שורשים": the code does not see that pair (T212 decides).
   A fourth card is "פן": both sources say a fixed ₪90 and 30 minutes, and the Brain says "from ₪90" and 40 minutes (one
   value with two sources, against the Brain's). Settle each as in step 5 above.

The same cases run without the app: `make eval EVAL_ARGS="--set conflicts"` (`packages/eval-datasets/README.md`).
