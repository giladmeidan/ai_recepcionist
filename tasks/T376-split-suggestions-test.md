---
id: T376
title: The slow browser test of the suggestions is two tests, each with room to spare
group: process
track: fast
tags:
depends:
touches: tests/e2e/suggestions.spec.ts, docs/runbooks/cloud-sessions.md
status: done
lane: project thread
branch: task/T376-split-suggestions-test
pr: 237
done: 2027-01-01
waits:
spend:
---
# T376: The slow browser test, in two

## Brief (written by the orchestrator)

### Goal
No more reruns for this test. On the night of 31 December it ran out of its 30 seconds on GitHub twice (#231, #228), and each time the browser leg ran again, about 10 minutes.

### In scope
`tests/e2e/suggestions.spec.ts` becomes two journeys in the same file. The second starts where the first ends, and gets there through the API.

### Out of scope
The time limit, retries, every other spec, and the product.

### Acceptance criteria
1. Every assertion of the old test is in one of the two, unchanged.
2. The time limit stays 30 seconds; nothing is skipped or retried.
3. Each test takes at most two thirds of the old one's time on the same machine.
4. The second test starts from the same state: three suggestions wait, a version is live, the same facts are approved.

### Tests
The spec itself, three times over with one worker.

---

## Build log (written by the orchestrator, who made this change itself)

- The first journey is the old test up to the publish and the approved fact's source. The second is the rest: text from a page, widths, the phone, and changes meanwhile.
- `decideAndPublish` approves four suggestions and rejects one through the API and publishes with `publishDraft`. One difference: "קיצוץ קצוות" keeps its suggested
  price (70), where the first journey edits it to 75. Nothing in the second journey looks at it.
- Compared the `expect(` lines of both versions: none is gone, one is new (three suggestions wait at the start of the second).
- On this cloud machine: before, 12.9 s; after, 7.4 to 8.1 s and 7.5 to 7.7 s (`--repeat-each 3 --workers 1`: 6 passed). Type check and lint clean.

---

## Review (one round)

### Code (`reviewer`)

| # | Severity | Where | What is wrong | Status |
|---|---|---|---|---|
| R1 | nit | cloud-sessions.md | The old time shown beside the new one was from another day, so the gain looked bigger than it is | fixed in 95fab894 |

Verdict: ready. No `expect` is gone or changed, none passes trivially in the second test, and a wrong setup fails loudly.

---

## Outcome (written by the orchestrator)

- Pull request: #237. Model spend: none. No screen, database or product change.
- Added to `BEFORE_PILOT.md`: nothing.
