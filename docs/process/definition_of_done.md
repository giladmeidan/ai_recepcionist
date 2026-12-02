# Definition of done

A task is done when every line below is true. The verifier checks them; the orchestrator
confirms before merging.

## Every task

- [ ] Every acceptance criterion in the brief is shown working, with evidence in the task file.
  Evidence is unedited command output, trimmed only by whole lines or `grep` ([testing](testing.md) "Evidence format").
- [ ] `make verify` passes on the branch, output pasted.
- [ ] New behaviour has tests; a bug fix has a test that failed before the fix.
- [ ] The review panel the task needed ran its one round. No open blocker or major finding from
      any panel agent; minor findings are fixed or turned into board rows.
- [ ] Nothing outside the brief's scope was changed. Deviations are explained in the build log.
- [ ] No secrets, real customer data, or commented-out code added.
- [ ] Docs that the change made untrue are updated in the same pull request.
- [ ] Pull request merged with green CI (`gh pr checks <N>`, run URL in the task file; a `SKIP`
      stage is not a pass); board row moved to `done`; task file has its Outcome section.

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
- [ ] `ux-reviewer` has reviewed it and its findings are closed.
- [ ] Matches its screen in `docs/design/` (or the task file says no design exists for it).
- [ ] Works in Hebrew RTL and English, phone and desktop widths; screenshots in the task file.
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
- [ ] The owner ran the demo and accepted it.
- [ ] The phase retro is written and its doc and skill changes are made.
- [ ] `HANDOFF.md` and the board describe the next phase's first tasks.
