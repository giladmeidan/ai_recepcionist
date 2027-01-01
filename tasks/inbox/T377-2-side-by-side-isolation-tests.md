---
id: T377-2
kind: decision
asked: 2027-01-01T08:06Z
stops: T377
go_after:
status: answered
answered: 2027-01-01T08:06Z
answer: "Yes, for their own tables only" (Gilad, chosen on the card in this task's thread, 2027-01-01 08:06 UTC)
---
May tasks running side by side both edit the customer-data separation tests? Each edits only lines about the tables it changes, never shared code, and the later one
checks that none of the other's lines were lost. The other way: two tasks that both need to edit these tests wait for each other.

**Recommendation:** Yes, for their own tables only.
