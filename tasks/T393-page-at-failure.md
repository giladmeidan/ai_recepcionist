---
id: T393
title: A browser test that fails only on GitHub says what was on the page
group: phase-3
track: fast
tags:
depends:
touches: .github/workflows/ci.yml, scripts/page_at_failure.py, scripts/stack.sh, docs/process/testing.md
status: done
lane: cloud
branch: task/T393-page-at-failure
pr: 260
done: 2027-01-02
waits:
spend:
---
# T393 — A browser test that fails only on GitHub says what was on the page

## Brief — written by the orchestrator (fast)

### Goal
The declined-card test (`billing.spec.ts:271`) timed out on GitHub on #249 and on #258 and passed when run again. Nobody can say why, because nothing of the
page is left when the machine is gone. After this, the run's log shows the page's text at the moment of the failure.

### In scope
- On a failure, the leg's last step prints the page text that Playwright already writes (`error-context.md`).
- Added at the coordinator's request after #258 was read: `make up STACK=second` refuses in the main checkout, where the owner's app would
  otherwise show the empty second database. Until now only the guide said so.
- What was typed into a box, and the query and fragment of every address, are left out: the repository and its logs are public.

### Out of scope
- Uploading the trace. It holds cookies and emailed links, and T005 and T013 decided that CI uploads nothing; changing that is the owner's choice.
- The declined card's cause.

### Acceptance criteria
1. For a real failure file of this repository, the log would show the page's headings, texts and notices.
2. A typed email, password or number, and a link's token, are not in what is printed.
3. No text of a page can be a command to the runner; no failure, an unreadable file or many failures never turn the step red.
4. In the main checkout `make up STACK=second` stops before anything is changed, `make up STACK=main` works, and a worktree is not affected.
5. CI still uploads nothing, has no secret, and no condition of another step changes.

### Files likely touched
- `.github/workflows/ci.yml`, `scripts/page_at_failure.py`, `apps/api/tests/test_page_at_failure.py`, `apps/api/tests/test_ci_workflow.py`, `docs/process/testing.md`

### Tests
- `test_page_at_failure.py`, run the way the workflow runs the script.

### Risks, invariants and what to read first
- Guarded files: another thread reads the whole diff and merges it.
- Page texts are test data: invented names, `example.com` addresses, a machine that no longer exists.

### Questions for the owner
None.

### Owner approval
Needed? No. Asked for by the coordinator on 2 January 2027; the upload it first had in mind is left out.

---

## Build log — written by the orchestrator

- Two failures were planted on a cloud machine (the card test and the sign-up form) to see what Playwright 1.65.1 writes. The sign-up file held the typed
  email and password; the script leaves both out. The card page is 97 lines, its notice among them.
- The step is its own, not a line of "Diagnostics", because that step must stay the same in `evals.yml`.
- `test_page_at_failure.py` 5 passed, `test_ci_workflow.py` 69 passed; with typed values let through on purpose, the first fails. ruff and mypy are clean.
- The refusal was run for real in a clone (stops, `.env` unchanged) and in this worktree (starts the second stack, and back on main).
- On GitHub the step ran in a cancelled run (53287217900) in all five legs still going, printed nothing and ended green. Not verified: its output for a test
  that really failed there, since none was made to fail on purpose.

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | major | `page_at_failure.py` | The runner also takes `##[command]` anywhere in a line; the prefix stops only `::` | a page with `##[add-mask]abc` | fixed in bbbef45 |
| 2 | major | `page_at_failure.py` | A link whose address has no slash before its query, or a space in it, kept its token | `/url: "?token=x"` | fixed in bbbef45 |
| 3 | minor | `page_at_failure.py` | A box inside a radio's or checkbox's label shows its value in that label. No screen has one | a label holding both | fixed in bbbef45 |

Finding 3 is said in the script's own text, not built. Verdict: changes needed; all three are fixed with tests for 1 and 2.

The refusal in the main checkout (dd149cf) was read separately: no findings. Known limit: `ENV_FILE=<main checkout>/.env` from a worktree gets around it on purpose.

---

## Outcome — written by the orchestrator

- Pull request: #260
- Added to `BEFORE_PILOT.md`: nothing
- Docs, rules or skills changed because of what we learned: `docs/process/testing.md`
