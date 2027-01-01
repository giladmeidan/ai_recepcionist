---
id: T377-1
kind: decision
asked: 2027-01-01T07:54Z
stops: T377
go_after:
status: answered
answered: 2027-01-01T07:56Z
answer: "Yes, both" (Gilad, chosen on the card in this task's thread, 2027-01-01 07:56 UTC)
---
Loosen two more rules that made tasks wait last night? Both: tasks may prepare database changes side by side, on different tables; and after one failed test on
the Mac, only its test group is repeated, not everything. Database changes still go in and merge one at a time, and GitHub still runs every test on the exact
version that merges.

**Recommendation:** Yes, both.
