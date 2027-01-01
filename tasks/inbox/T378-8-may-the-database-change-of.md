---
id: T378-8
kind: decision
asked: 2027-01-01T14:34Z
stops: T378
go_after:
status: answered
answered: 2027-01-01T14:51Z
answer: Yes, remove it (Gilad, the card in T378's thread, 2027-01-01 14:51 UTC)
---
May the database change of T378 (pull request #242, 20270101120000_direct_uploads.sql) remove the old rule documents_objects_insert for good? It let the app write files straight into the old local file store; uploads now go to the new storage, checked by our server.

**Recommendation:** Yes. Nothing uses the old rule any more, and it is part of step 1 as approved; no file or row is deleted.
