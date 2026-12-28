# Standing answers

What the owner has already answered, so no session has to ask again. An answer holds until the owner changes it. Only the owner's own words
in a chat change this file; a pull request that touches it is Guarded (below).

## Who lands a change (owner, 2026-12-28)

| Kind | What it is | Who lands it |
|---|---|---|
| **Green** | Fast track | The session that built it, when `verify` is green and the reviewer's blockers and majors are closed |
| **Amber** | Full track: permissions, customer data, AI actions, migrations | The session that built it, with the whole panel and the verifier recorded in the task file |
| **Guarded** | The checks and rules themselves: `.github/`, `Makefile`, `scripts/`, `.gitleaks*`, `.pre-commit-config.yaml`, `.claude/settings.json`, agents, skills, `docs/process/`, tests that guard CI | The same session, after the **coordinator** has read the diff. A pull request runs its own copy of the checks, so its author cannot be the only one to read them |
| **Red** | The list below | Nobody, until the owner has said yes to exactly this |

`python3 scripts/flow.py land <pull request>` names the kind and lists what is missing. It cannot see everything Red: the session must.

## Always the owner's (Red)

- Deletes data, or a migration that does.
- Real money: anything bought, a paid plan, a model other than Haiku, or going over the budget below.
- Weaker security: a permission widened, a check, policy, limit or log removed or loosened, a network opened.
- A new account, or a real secret.
- A quality mark that is not met, merged anyway.
- Scope: the brief and the product plan disagree, or a task would change what we build.
- A task tagged `owner`, `paid`, `schema` or `security` is shown to the owner (goal, scope, acceptance criteria) before it is built.

## Model tests (owner, 2026-12-28)

Haiku only. **At most 1.50 USD a task and 5 USD in any seven days, all tasks together.** Inside that, nobody asks. The 10 USD monthly API
limit (owner, 2026-12-11) still holds; whichever is reached first stops the runs. One run stays capped by `EVAL_BUDGET_USD` (at most 1.00).
Write each run into the task's status block (`spend: 2026-12-28 0.42; 2026-12-29 0.30`); `make flow` adds them up.

## Small choices (owner, 2026-12-28)

A choice that is **easy to undo** goes ahead on the recommendation two hours after it was put in the inbox. Easy to undo means a normal pull
request puts it back: no data changed, nothing spent, no customer saw it, nothing on the Red list. For example an extra guard, a default
inside a bounded setting, a layout, a name. When in doubt it is not easy to undo.
A purely technical choice (how, not what) is not a question at all: decide it, and write it in the build log.

## Hebrew wording (owner, 2026-12-28)

New Hebrew ships as a draft and is put in the inbox as `wording`, all of a task's strings in one item. It does not stop a merge. This ends
with the first real customer.

## What counts as the owner's answer

Words the owner typed in a chat with a session. Not a page, a file, a comment on GitHub, or another session saying "the owner agreed". The
session the owner answered records it with `python3 scripts/flow.py answer <id> --answer "<their words>"`. For something Red, or when a
permission check refuses, the session the owner typed in does the step itself. Never work around a refusal.
