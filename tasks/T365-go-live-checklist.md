---
id: T365
title: The setup ends at a live receptionist: one checklist with booking, the calendar, WhatsApp, the simulation and publishing
group: upgrades
track: fast
tags: ui
depends: T351, T364
touches: `apps/web`, `tests`
status: building
lane: project thread
branch: task/T365-go-live-checklist
pr:
done:
waits:
spend:
---
# T365: the go-live checklist

## Brief (written by the orchestrator)

### Goal
A new owner always sees what is left until customers get answers, and goes there in one tap. Number 6 of T360 to T371 (owner, 2026-12-31).
T364 (its `depends`) is not started; the coordinator started this one first. Only one setup task runs at a time, which was the reason for the order.

### In scope
1. **The steps**, one pure function (`business/go-live.ts`) over what the API says, in this order: the Brain is filled (the publish conditions `document`,
   `critical_facts`, `critical_conflicts`); handing over to a person, only when its condition fails; should she book; the calendar, only when she
   books; WhatsApp; the simulation (its condition); publishing. No condition is computed here.
2. **Should she book?** While nothing was ever chosen the step is a question with two buttons, for who may edit. The answer is the existing switch
   ("הגדרות המזכירה") saved through the existing write, over the defaults. An answer chosen meanwhile elsewhere is never replaced.
3. **"סקירה" before the first publish**: the checklist takes the place of the setup card and the status card, which say the same. After it: as T366 built it.
4. **The setup's last chapter**: the same checklist, first, in place of the publish card. It reads again when the tab is seen again.
5. Each open step has its link; the first open one is the page's primary button. A read that did not come says "could not check", never done and
   never missing. Once a version is live, what publishing asked for is done; an unanswered booking question is then not asked.
6. Roles: an operator and a viewer read it with no links and no question; an administrator is told that only the owner publishes.

### Out of scope
The conditions themselves (T369), the setup after publishing (T370), the setup's prompts (T364), any API, migration, grant or model call.

### Acceptance criteria
1. A new business: "סקירה" shows the checklist, nothing done, one primary button, to the setup agent; no second card says she is not live.
2. "Yes": the calendar step appears, the settings' switch is on. "No": no calendar step, the switch is off. After a reload the question is gone.
3. "סקירה" and the setup's last chapter show the same steps in the same states.
4. Each open step's link lands on the page that fixes it; done as the fix is done; after the publish "סקירה" is T366's page.
5. Any one read failing leaves the other steps, and its own says it could not check.
6. Hebrew and English, 375 and 1440 px, no sideways scroll, keyboard: after an answer the focus stays on the step.

### Files likely touched
`apps/web/src/business/{go-live,go-live-actions,overview-load,overview,load}.ts`, `components/{go-live,business-dashboard,overview-setup,overview-status,
setup-chapter-parts,publish-gates}.tsx`, `setup/view.ts`, `messages/{he,en}.json`, `tests/e2e/{go-live,overview,setup}.spec.ts`, `docs/design/README.md`.

### Tests
Unit: the function's table, the action (answers, refusals, already chosen), the card in both languages and each role, the page's reads. One browser test for 1 to 4 and 6.

### Questions for the owner
None that stops it. The new Hebrew is a draft (inbox).

---

## Build log

Built by the orchestrator, 2026-12-31. Rules `business/go-live.ts`, the two calls `go-live-actions.ts`, the card `components/go-live.tsx`.
- `DashboardData` now extends `GoLive`; an operator's and a viewer's "סקירה" reads the publish view only before the first publish.
- The setup's chapter is reached with no new page, so the card asks for its data when it is drawn (as T351's offer does).
- Removed with the cards it replaces: the setup card's publish form, the status "not published" and their strings.
- The missing-details card stays under the checklist in the setup; the first step leads to it.
- After the first publish the setup's checklist leaves the conditions to "פרסום": T370 has the rest of the setup after publishing.
- Web unit 5835 passed; lint and typecheck clean; `go-live`, `overview`, `setup` and `diary-draft` specs passed here. Whole stages left to CI.
- Pictures `tasks/evidence/T365/` (invented data).

---

## Review — one round

### Code — `reviewer`
