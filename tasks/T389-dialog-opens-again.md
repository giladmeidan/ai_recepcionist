---
id: T389
title: A dialog opened again right after it was closed stays open
group: phase-3
track: fast
tags: ui
depends:
touches: `packages/ui` dialog
status: review
lane: project thread
branch: task/T389-dialog-opens-again
pr:
done:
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

### Out of scope
Any other behaviour or look of the dialogs.

### Acceptance criteria
1. Closed and opened again before the event comes: it stays open. The test fails on the old code.
2. Escape still closes and tells the owner, the focus still returns to the opener, and a busy dialog still does not close: the existing browser tests pass unchanged.

### Files likely touched
`packages/ui/src/components/dialog.tsx`, `tests/e2e/diary-settings.spec.ts`

### Tests
In the browser only: neither node nor jsdom has `showModal`.

---

## Build log

Built by the orchestrator: one line of code. `diary-settings.spec.ts` in Chromium on a throwaway database: on the old code
`1 failed` (`"closed": true, "open": false`), with the fix `1 passed`.
That this caused the CI failure is inferred: its log shows only that the question was gone when it was to be answered.

---

## Review — one round
