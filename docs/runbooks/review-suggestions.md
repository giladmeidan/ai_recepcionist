# Try the review of suggested facts

For the owner. T201 lets you approve, edit or reject facts that were suggested for the Brain.
Nothing suggests facts from a real website yet (T206), so this command adds a sample. It is
the only way to see the review before then.

## Run it

1. `make up`, then `make demo-salon` (once) so the salon "מספרת דנה" exists.
2. `make demo-proposals`

It adds 12 suggestions, as if read from a website (`salon-dana.example`) and a price list
(`מחירון דנה.pdf`). It prints how many were added, how many were already waiting, how many the
Brain already says, and the address of the screen: `http://127.0.0.1:3000/businesses/<id>/details`
(start the app with `make start` and sign in with the details it prints). It never edits the
Brain and never publishes. The texts are in `packages/domain-schemas/demo-suggestions.he.json`;
they are a draft for you to read.

## What to look for

Nine of the twelve may be approved together. Three you decide alone, because the screen must show
you before and after:

| Case | Suggestion | In bulk |
|---|---|---|
| a new service, three of them | קיצוץ קצוות, חפיפה וסירוק, תספורת פעוטות | yes |
| a field that was not known, filled | description of עיצוב גבות | yes |
| a new policy topic, two of them | בדיקת רגישות, החלפת מוצרי טיפוח | yes |
| a new staff member | תמר | yes |
| a new question | איפה אפשר לחנות ליד המספרה? | yes |
| a dated day | ערב יום כיפור, 2027-10-10, until 14:00 | yes |
| a price that replaces a known one | טיפול הזנה לשיער, ₪150 becomes ₪170 | no, alone |
| two sources that disagree | טיפול קראטין: the site says ₪550, the price list says from ₪600 | no, alone |

Each one has a place (a page address, or "עמוד 2"), a quote, the day it was read or the
document's date, and "sure" or "check" (some have none). The sample leaves alone the price that
`make demo-versions` raises, refunds, pets, gift vouchers, hair extensions and what the
receptionist's checks name, so the demo guide and `make eval` stay as they are.

## Get them back

Run `make demo-proposals` again. A suggestion that is still waiting is not added twice. One the
Brain already says (you approved it) is skipped. One you rejected comes back.

The screen with the controls is built in the next steps of T201; until then the suggestions wait
in the database, and this guide gets its screenshots then.
