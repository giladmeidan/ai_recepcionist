---
id: T383-1
kind: decision
asked: 2027-01-01T17:06Z
stops: T383
go_after:
status: answered
answered: 2027-01-01T19:20Z
answer: Yes, apply it with the merge (Gilad, the card in the project thread, 2027-01-01 19:20 UTC)
---
May the database change of T383 (pull request #249, 20270101170000_shared_limits.sql), which deletes expired rows of its own new counters table, be applied to your database?

**Recommendation:** Yes, with the merge. It deletes only its own used-up counters, and nothing of a customer, a salon or a chat.
