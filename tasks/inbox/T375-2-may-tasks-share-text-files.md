---
id: T375-2
kind: decision
asked: 2027-01-01T07:47Z
stops: T375
go_after:
status: answered
answered: 2027-01-01T07:51Z
answer: "Yes, share those files only" (Gilad, chosen on the coordinator's card in the project chat, 2027-01-01 07:51 UTC; attached to T375's thread)
---
May parallel tasks share small text, generated and documentation files? Tasks that change the same code still wait for each other; the second to
finish takes in the first one's changes and passes all the checks again before it merges.

**Recommendation:** Yes.
