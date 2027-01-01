---
id: T377-2
kind: decision
asked: 2027-01-01T08:07Z
stops: T377
go_after:
status: open
answered:
answer:
---
May tasks running side by side both edit the customer-data separation tests? Each edits only lines about the tables it changes, never shared code, and the later one
checks that none of the other's lines were lost. The other way: two tasks that both need to edit these tests wait for each other.

**Recommendation:** Yes, for their own tables only.
