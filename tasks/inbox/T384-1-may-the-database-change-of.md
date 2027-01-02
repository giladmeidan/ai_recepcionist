---
id: T384-1
kind: decision
asked: 2027-01-01T22:03Z
stops: T384
go_after:
status: answered
answered: 2027-01-01T22:04Z
answer: Yes, apply it with the merge (Gilad, the card in the project thread, 2027-01-01 22:04 UTC)
---
Apply T384's database change (#254, 20270101190000_retention.sql) to your database?

**Recommendation:** Yes, with the merge. Applying it deletes nothing. It adds the functions that could delete old data; they refuse while the switch is off, and turning it on needs a separate yes.
