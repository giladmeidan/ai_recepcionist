---
id: T365
title: The setup ends at a live receptionist: one checklist with booking, the calendar, WhatsApp, the simulation and publishing
group: upgrades
track: fast
tags: ui
depends: T351, T364
touches: `apps/web`, `tests`
status: done
lane: project thread
branch: task/T365-go-live-checklist
pr: 224
done: 2026-12-31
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
   ("הגדרות המזכירה") saved through the existing write, over the defaults. What was already chosen elsewhere stands.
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
5. Any one read failing leaves the other steps, and its own says it could not check. (With neither read of what is live, "סקירה" is as T366 built it.)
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

On 2397dc4.

| #   | Severity | Where                                        | What is wrong                                                                                                        | How to see it fail                                          | Status |
| --- | -------- | -------------------------------------------- | -------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------- | ------ |
| C1  | major    | `go-live.ts`                                 | The calendar and WhatsApp steps ignore their own publish condition, so a step can be done while it holds the publish | Our diary on, the stored Google Calendar needs reconnecting | fixed in bb911c4 |
| C2  | major    | `overview-load.ts`, `business-dashboard.tsx` | The live-version read alone failing hides the checklist, though the publish view says the same                       | `/snapshots/live` fails for a new business                  | fixed in bb911c4 |
| C3  | minor    | `setup-chapter-parts.tsx`                    | Only the checklist is read again when the tab is seen again; the missing-details card under it stays old             | Fill the details in another tab, come back                  | fixed in bb911c4 |
| C4  | minor    | `go-live.tsx`                                | A saved answer whose reply was lost leaves both buttons, and the opposite answer then looks saved                    | Lose the reply of "yes", press "no"                         | fixed in bb911c4 |
| C5  | minor    | `go-live-actions.ts`                         | A save between the read and the write is overwritten; "never" says too much                                          | Two saves in the same moment                                | fixed in bb911c4 |
| C6  | minor    | `go-live.tsx`                                | With the API down every step is unknown, with no way to check again                                                  | Stop the API, come back to the tab                          | fixed in bb911c4 |
| C7  | minor    | `go-live-actions.ts`                         | Signing in again from "סקירה" ends on the setup                                                                      | Session expired, answer on "סקירה"                          | fixed in bb911c4 |

C5: the words were corrected; closing it needs a conditional write in the API, which is out of scope (the change has an undo).

Verdict: changes needed.

---

## Outcome

- One go-live checklist on "סקירה" until the first publish and in the setup's last chapter. Pull request 224. No API change, migration or model call; spend 0.
- AC 1 to 6: `tests/e2e/go-live.spec.ts`, and the unit tests for the failed reads (AC 5) and the roles.
- The Hebrew is a draft (inbox T365-1). Tried in Chromium at phone size, not on a real phone.
- A Google Calendar that needs reconnecting still holds the publish of a salon that uses our own diary; the checklist now says so (the condition is T369's).
- After the first publish the setup's checklist leaves later changes to "פרסום" (T370).
