---
id: T378-4
kind: decision
asked: 2027-01-01T08:24Z
stops: T378
go_after:
status: open
answered:
answer:
---
May step 1 of the second version be built: browser straight to private storage, the worker reads in a limited process, a change to the table knowledge_sources, and a storage key for the worker (on the Mac the local stack's existing key, which opens all local files)?

**Recommendation:** Yes. In production the worker gets a key that only reads and deletes in this one bucket. AWS, its account and its cost are a later yes.
