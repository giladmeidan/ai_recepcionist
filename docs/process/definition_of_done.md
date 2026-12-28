# Definition of done

A task is done when every line below is true. The orchestrator checks them before merging; on the
full track the verifier goes through them first. Which track a task is on:
[workflow.md, "Two tracks"](workflow.md#two-tracks).

## Every task

- [ ] Every acceptance criterion in the brief is met. Fast track: each one has a test CI runs, or was
      looked at once by the orchestrator. Full track: the verifier saw each one working, with the output
      in the task file ([testing](testing.md) "Evidence format").
- [ ] CI is green on the latest push: the run is the evidence that the whole gate passes (a `SKIP` stage
      is not a pass).
- [ ] New behaviour has tests; a bug fix has a test that failed before the fix.
- [ ] The review the track asks for ran its one round. No open blocker or major finding. Minors were
      fixed on the spot, put in `tasks/BEFORE_PILOT.md`, or dropped; none became a board row.
- [ ] Nothing outside the brief's scope was changed. Deviations are explained in the build log.
- [ ] No secrets, real customer data, or commented-out code added.
- [ ] No limit hard-coded: every limit, threshold, window or cap is a bounded setting with its default in
      `core/settings.py` and `.env.example`, passed into the code that uses it (owner, 2026-12-16).
- [ ] Docs that the change made untrue are updated in the same pull request.
- [ ] The pull request carries its bookkeeping: the status block (`done`, number, date, spend) and the Outcome section. What only
      the owner can try, and new Hebrew, are in the inbox.

## Also, when the task is tagged…

**`schema`**
- [ ] Migration is in `supabase/migrations`, applies on a fresh database and on the current one.
- [ ] Every new tenant table has `business_id`, RLS enabled, policies, and an isolation test.
- [ ] The snapshot schema in `packages/domain-schemas` is updated if the Brain shape changed.

**`security`**
- [ ] `security-reviewer` has reviewed it and its findings are closed.
- [ ] Authorization is checked server-side and tested for the "wrong user" and "wrong business" cases.
- [ ] Untrusted input (web pages, files, customer messages) is handled as data and has an abuse test.

**`ai`**
- [ ] Prompt and schema changes are versioned in code, not edited in place without a version bump.
- [ ] `make eval` was run; results are in the task file and compared with the baseline.
- [ ] No drop in any safety tag. Other drops have a written reason the owner accepted.
- [ ] Every model call goes through `LLMPort` and is logged in `llm_calls`.

**`ui`**
- [ ] Someone other than the builder looked at it: the orchestrator on the fast track, `ux-reviewer` on
      the full track.
- [ ] Matches its screen in `docs/design/` (or the task file says no design exists for it).
- [ ] Works in Hebrew RTL and English, phone and desktop widths; a new screen has a few screenshots for the owner.
- [ ] No hard-coded user-facing strings; both locale files updated.
- [ ] Empty, loading and error states exist.
- [ ] Keyboard reachable; form fields have labels.
- [ ] `make e2e` passes, for a task that touches `apps/web` or an API route the journey uses (T013).

**`spike`**
- [ ] The question in the brief is answered, with the evidence.
- [ ] The decision is written into an ADR.
- [ ] Throwaway code is not merged unless the brief said to keep it.

## A phase is done when

- [ ] Every exit criterion in the [dev plan](../plan/mvp_dev_plan.md) for that phase is demonstrated by `make demo`.
- [ ] `ux-reviewer` looked at all the phase's screens together, and blockers and majors are fixed.
- [ ] The owner ran the demo and accepted it.
- [ ] The phase retro is written and its doc and skill changes are made.
- [ ] `HANDOFF.md` and the task files describe the next phase's first tasks.
