---
id: T394-5
kind: decision
asked: 2027-01-02T15:20Z
stops: the merge
go_after:
status: answered
answered: 2027-01-02T15:22Z
answer: Yes, merge #261 with this file (Gilad, the card in the project thread, 2027-01-02 15:21 UTC).
---
Approve merging #261 (the waitlist) with 20270102120000_diary_waitlist.sql and its line in the product plan (docs/product/product_plan.md, v1.11, T394-3)? Applying it deletes nothing. Later it deletes waitlist requests that ended, with no undo (T394-1), and a customer's requests when that customer is erased on request.

**Recommendation:** Yes: these deletions and the plan line were approved before (T394-1, T394-3); the merge check needs a yes that names this file, and the Mac runs all tests first.
