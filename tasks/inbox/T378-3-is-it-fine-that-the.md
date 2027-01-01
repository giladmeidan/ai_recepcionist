---
id: T378-3
kind: decision
asked: 2027-01-01T08:19Z
stops: T378
go_after:
status: open
answered:
answer:
---
Is it fine that the memory limit works on Linux (CI and a future server) and not on the owner's Mac, where only the 20 second limit holds?

**Recommendation:** Yes: the Mac runs only local trials, and macOS is understood not to enforce such a limit (not tested).
