---
id: T369-1
kind: decision
asked: 2026-12-31T22:10Z
stops: the build of T369
go_after:
status: answered
answered: 2026-12-31T22:10Z
answer: B
---
How strict is the check for a small change? A: the full test, started with one button. B: a short test of what changed and the risky cases, all must pass, at most 3 small changes since the last full pass. C: no test, only a confirmation. B includes merging without a paid run, so its real time is not measured.

**Recommendation:** B: fast, and booking, prices and handing over are still tested.
