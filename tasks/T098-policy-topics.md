---
id: T098
title: Four more policy topics, and the owner's schema-retro decisions
group: phase-0
track: fast
tags: ui
depends: T097
touches:
status: done
lane:
branch: task/T098-policy-topics
pr: 93
done: 2026-12-04
waits:
spend:
---
# T098 — Four more policy topics

| | |
|---|---|
| Phase | Between 1 and 2 (the schema retro, P4) |
| Track | `fast`: four codes in a closed list. No migration, policy, route, prompt text or tool changes |
| Tags | `ui` |
| Depends on | T097 |
| Branch | `task/T098-policy-topics` |
| Status | see `tasks/BOARD.md` |

## Brief — written by the orchestrator

### Goal
The owner can write a policy for a sensitivity test, gift vouchers, product returns and pets, and the receptionist answers from it. Phase 2's interview, extraction and conflict checks then use one list. The same pull request records the owner's decisions on the schema retro.

### In scope
The topic lists (`brain/models.py`, `snapshots/document.py`), the generated contract and snapshot schema, the labels on the policies form and in the facts panel, in Hebrew and English.

### Out of scope
Any migration, `schema_version` 2, the demo salon's data (the new topics stay unknown there, so the recordings and the eval baseline stay valid), and P1, P2, P7 and P8, which Phase 2 builds.

### Acceptance criteria
1. The policies form shows twelve topics, and a policy saved under a new one is stored, published and shown. [test, looked at once]
2. Stored version 1 snapshots still read, and `snapshot-v1.frozen.json` is unchanged. [test]
3. The recordings replay unchanged, so the prompt for the demo salon is the same. [test]
4. The retro has a decision in every row. [read]

### Risk
Code from before this change cannot read a snapshot that uses a new topic. It matters only on a rollback of the code, and nothing is deployed.

### Owner approval
Given on 2026-12-04, typed in the orchestrator session ("Yes, approve all"). The Hebrew labels are drafts.

---

## Build log — written by the orchestrator (a closed list and its labels, no builder)

Four codes in both lists, the contract and the snapshot schema regenerated, labels in both languages. Run: API tests 1,344 passed and 1 skipped; recordings, Brain, demo salon and eval tests 247 passed and 1 skipped; web tests 2,496 passed; e2e 37 passed, with a "pets" policy saved and reloaded; lint, types and contract check clean. The policies form was opened in Hebrew at 1280 and 375: twelve fields, no sideways scroll, the save works.

---

## Review — one round

### Code — `reviewer`

0 blockers, 0 majors, 5 minors, all fixed in the second commit: the facts panel's list is tied to the contract like the form's; the e2e step for a new topic is committed; "החזרים כספיים" in both places; the P7 decision says the link stays on the proposal; two docs that still spoke of undecided topics. Verdict: ready.

---

## Outcome — written by the orchestrator

- Pull request: #93.
- Added to `BEFORE_PILOT.md`: nothing.
- Docs changed: the schema retro (decisions), the demo guide, `docs/README.md`.
