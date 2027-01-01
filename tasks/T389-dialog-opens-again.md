---
id: T389
title: A dialog opened again right after it was closed stays open
group: phase-3
track: fast
tags: ui
depends:
touches: `packages/ui` dialog
status: done
lane: project thread
branch: task/T389-dialog-opens-again
pr: 251
done: 2027-01-01
waits:
spend:
---
# T389: A dialog opened again right after it was closed stays open

## Brief

### Goal
A dialog that is closed and at once opened again stays open. Found because `diary-settings.spec.ts:47` failed once in CI on #248, which touches no dialog.

### Cause
`element.close()` closes at once, but the browser sends the `close` event a moment later. Opened again in between, `closed()` saw `wanted` true, took
the old event for an Escape, and told the owner of `open` to close.

### In scope
`closed()` ignores a `close` event that comes while the dialog is open; a browser test.

Added when CI was red on this pull request: two timing tests (`test_user_transaction_deadline.py`, `test_storage.py`) keep Python's full memory
collection out of the stretch they measure. Their limits are unchanged.

### Out of scope
Any other behaviour or look of the dialogs.

### Acceptance criteria
1. Closed and opened again before the event comes: it stays open. The test fails on the old code.
2. Escape still closes and tells the owner, the focus still returns to the opener, and a busy dialog still does not close: the existing browser tests pass unchanged.

### Files likely touched
`packages/ui/src/components/dialog.tsx`, `tests/e2e/diary-settings.spec.ts`, `tests/support/collection_pause.py` and the two timing tests

### Tests
In the browser only: neither node nor jsdom has `showModal`.

---

## Build log

Built by the orchestrator: one line of code. `diary-settings.spec.ts` in Chromium on a throwaway database: on the old code
`1 failed` (`"closed": true, "open": false`), with the fix `1 passed`.
That this caused the CI failure is inferred: its log shows only that the question was gone when it was to be answered.
- **The two timing tests:** red on #248 (1.54 s against 1.5) and here (1.61 s, and 0.75 s against 0.5). Measured over all the API tests: late in the run
  the process holds 909,000 objects, and a full collection stops it for 0.55 to 0.63 s here; two of the last ones landed in exactly these two tests.
  With a planted 1.2 s pause at each full collection: `1 failed, 7 passed` before, `8 passed` after. The pause belongs to the test run, not to the product.

---

## Review — one round

### Code — `reviewer`

No findings.

AC 1: met. The old and the new `dialog.tsx` in Chromium with React 19.3.1, outside the repo: closed and reopened 40 times, the old one stayed open 0 times, the new one 40.
AC 2: met for the component in the same harness, old and new alike: Escape tells the owner once and the focus is back on the opener; four Escapes while busy leave it open and
the owner untold; reopened and then busy stays open; closed, opened and closed again ends closed with the focus on the opener. The existing e2e specs are CI's to run; not run here.

Also checked:
- Nested: an inner dialog reopened at once stays open, and each Escape closes one dialog. On the old code the inner one closed.
- The early return: the element is open at a `close` event only when it was opened again since, so the closing that follows sends its own event. No `onClose` or focus return is lost.
- The test: React draws the closing before the `await` goes on, and `closed: true` asserts it. The opener keeps its element (`key="change"`) and opens with no request, so the 200 ms wait for nothing slow. No flakiness found.
- Scope and track: one line and one test, no string, no look, nothing of the full-track list.

Verdict: ready

---

## Outcome

- Pull request: #251, merged after #248 and #250.
- Added to `BEFORE_PILOT.md`: nothing. No doc changed.
