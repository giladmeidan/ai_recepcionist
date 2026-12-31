---
id: T369
title: A small change goes live faster, with the checks the owner chooses for it
group: upgrades
track: full
tags: owner, ai, ui
depends: T363, T368
touches: `apps/api` (snapshots, simulation), `apps/web`, `docs/decisions`, `tests`
status: planned
lane: T369 thread
branch: task/T369-lighter-publishing
pr:
done:
waits: the owner (T369-1), then T368
spend:
---
# T369: a small change goes live after a short test

## Brief — written by the orchestrator, on the recommended option (B); rewritten if the owner chooses another

### Goal
The owner changes one price or one day's hours, runs a short test of what changed and the risky cases, sees what was and was not tested, and publishes.

### In scope
- **The base** is the newest published version with a finished **full** run that met the mark, with no failed safety check, on the current prompt version. Not the live
  version: comparing with the last fully tested one stops small changes from piling up untested.
- **Small** = between base and draft, at most 3 entries differ, and each is an existing service whose only changes are price or length, or the hours of one weekday or one
  date. Added or removed services, any other field or section, and hours while booking is off are not small. An unknown section is not small (fail closed). Pure code.
- **The short run:** the price question of each changed service; for changed hours a booking and a refused time on that day; always, when booking is on, `booking_free`,
  `booking_busy`, `out_of_policy`; a person asked for, when the draft has that rule. The customer's lines and the checks are today's.
- **The gate:** a short run counts only when code, computing again at publish time under the lock, finds the change still small against the same base and the same scenarios.
  **All** its scenarios must pass. When a finished full run exists on this draft, the newest full run decides: a short pass never hides a failed full run.
- "סימולציה" and "פרסום" offer the short test when it is allowed, say why when it is not, and say what it did not test. The full test is always offered.
- Each result links to the detail it is about (service, policy, handoff rule, hours).
- An ADR note on ADR-036 (decisions 3 and 7); `docs/runbooks/simulation.md`.

### Out of scope
- Every other gate, the 90% mark of a full run, the safety checks, the daily cap, rollback, the local tools' skip. Publishing by itself after a pass.
- Prompts, tools, new customer lines, the scenarios of a full run (its cassettes stay valid). The draft in "שיחת ניסיון" (T368).

### Acceptance criteria
1. After a full pass and a publish, one changed price is offered a short run; it passes, and the draft can be published.
2. One failed scenario of a short run, safety or not, blocks the publish and names the scenario.
3. A fourth changed entry since the base is refused a short run by the API, with the reason, also when each earlier change was published after a short run.
4. A changed name, policy, FAQ, handoff rule, permission, preference, added or removed service, or hours with booking off: refused, full run needed.
5. No full pass on the current prompt version: no short run.
6. A short pass does not open the gate after a later edit, after the base stopped being valid, or when a full run on the same draft failed.
7. A run row written directly by an owner, claiming to be short or with another scenario count, does not open the gate.
8. Changed hours: the booking and the refused time are on the changed day; a day now closed is asked for and refused.
9. The screens, he and en, phone and desktop: what was tested, what was not, why a short test is not possible; each result links to its detail.
10. A full run behaves as before: same scenarios, same mark, the recorded cassettes replay unchanged.

### Files likely touched
- `apps/api/src/aibos_api/modules/simulation/{scenarios,service,jobs,router}.py` and a new pure module for "small"; `modules/snapshots/{gates,service}.py`
- `packages/api-contracts` (generated); `apps/web/src/components/{simulation-screen,simulation-parts,publish-gates}.tsx`, `apps/web/messages/{he,en}.json`
- `docs/decisions/ADR-036-*.md`, `docs/runbooks/simulation.md`

### Tests
- Unit: the small rule, one case per section and field of the document, and an unknown section; the short scenarios; the gate.
- Integration: AC 1 to 7 with a scripted model, tenant isolation of any new read. Web unit and one browser flow for AC 9.
- Not planned: a paid run. No prompt, tool or customer line changes. The time of a real short run is therefore **not measured** at merge.

### Review panel
`reviewer`; `security-reviewer` (a gate becomes lighter, and AC 7); `qa-reviewer` (tag `ai`); `ux-reviewer` (screens).

### Risks, invariants and what to read first
- **No migration is planned.** A run must say it is short and name its base. `generator_version` is a checked text (`[a-z0-9._-]`, 64) and can hold it, for example
  `scenarios-v2-short-v12`. If that does not hold up in review, stop: a column is a migration, which needs the owner's Mac.
- `service.py` and `jobs.py` both compare `generator_version` for equality and make the scenarios again: both must read the short form the same way, through one function.
- An older worker must refuse a short run (it does: another generator version), never play it as a full one.
- What the short test misses: an old price left in a FAQ or policy, and the other services, policies, complaints, unknown questions and English.
- Read: ADR-036, ADR-005, `docs/runbooks/simulation.md`, `snapshots/changes.py` (a display diff: do not decide "small" from its texts), T368's merged code.

### Questions for the owner
T369-1 (which option, and the rules of B). Nothing is built before the answer.

### Owner approval
Needed: yes (`owner`; a check becomes lighter, so typed in this task's own thread) · Given on: —
