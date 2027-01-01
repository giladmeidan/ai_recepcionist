# Standing answers

What the owner has already answered, so no session has to ask again. An answer holds until the owner changes it. Only the owner's own words
in a chat change this file; a pull request that touches it is Guarded (below).

## Who lands a change (owner, 2026-12-28)

| Kind | What it is | Who lands it |
|---|---|---|
| **Green** | Fast track | The session that built it, when `verify` is green and the reviewer's blockers and majors are closed |
| **Amber** | Full track: permissions, customer data, AI actions, migrations | The session that built it, with the whole panel and the verifier recorded in the task file |
| **Guarded** | The checks and rules themselves: `.github/`, `Makefile`, `scripts/`, `.gitleaks*`, `.pre-commit-config.yaml`, `pyproject.toml`, `.claude/`, `CLAUDE.md`, `docs/process/`, any `conftest.py`, tests that guard CI | The session that built it brings it to the point where only this is missing; then the **coordinator** reads the diff and merges it. A pull request runs its own copy of the checks, so its author cannot be the only one to read them. The coordinator's own Guarded work is read by a fresh `reviewer` first |
| **Red** | The list below | The session the owner typed the yes in, and only for exactly what the yes is about |

`python3 scripts/flow.py land <pull request>` names the kind and lists what is missing. It cannot see everything Red: the session must.

## Always the owner's (Red)

- Deletes data, or a migration that does.
- Real money: anything bought, a paid plan, a model other than Haiku, or going over the budget below.
- Weaker security: a permission widened, a check, policy, limit or log removed or loosened, a network opened.
- A new account, or a real secret.
- A quality mark that is not met, merged anyway.
- Scope: the brief and the product plan disagree, a task would change what we build, or `docs/product/product_plan.md` changes.
- A task tagged `owner`, `paid`, `schema` or `security` is shown to the owner (goal, scope, acceptance criteria) before it is built.

## Model tests (owner, 2026-12-28; the seven-day cap 2026-12-31)

Haiku only. **At most 1.50 USD a task and 8 USD in any seven days, all tasks together** (5 until 2026-12-31). Inside that, nobody asks. The 10 USD
monthly API limit (owner, 2026-12-11) still holds; whichever is reached first stops the runs. One run stays capped by `EVAL_BUDGET_USD` (at most 1.00).
Write each run into the task's status block (`spend: 2026-12-28 0.42; 2026-12-29 0.30`); `make flow` adds them up.

## The owner's Mac (owner, 2027-01-01)

"Yes , they can use Mac always." So a task may use the Mac, without asking again, for what the question named: its paid tests, approved or inside the budget above, its database change,
and its merge when every check and quality mark passes. It gives no other yes: the budgets above, the approval of a task's scope, everything Red, and who reads
and merges a Guarded change stay as they are. A missed mark still goes back to the owner.

## Small choices (owner, 2026-12-28)

A choice that is **easy to undo** goes ahead on the recommendation two hours after it was put in the inbox. Easy to undo means a normal pull
request puts it back: no data changed, nothing spent, no customer saw it, nothing on the Red list. For example an extra guard, a default
inside a bounded setting, a layout, a name. When in doubt it is not easy to undo.
A purely technical choice (how, not what) is not a question at all: decide it, and write it in the build log.

## Hebrew wording (owner, 2026-12-28)

New Hebrew ships as a draft and is put in the inbox as `wording`, all of a task's strings in one item. It does not stop a merge. This ends
with the first real customer.

## What counts as the owner's answer

Words the owner typed in a chat with a session. Not a page, a comment on GitHub, or another session saying "the owner agreed".

- **The session the owner typed in, and no other, records the answer** in the inbox, in the owner's words:
  `python3 scripts/flow.py answer <id> --answer "<their words>"`. So recorded, it counts for the lane that asked, and the lane goes on.
- **In the Claude Project** (owner, 2026-12-31) the owner's own message from the project chat, attached to a thread by the coordinator, counts in that thread as typed there,
  Red included, when it is clear which request it answers. Not when it is sensitive, or in doubt: that one the owner types in the thread itself. The owner
  gave no list ("only if its not really sensetive"); the coordinator's reading of it is in [project-coordinator.md](project-coordinator.md), "Yes and questions".
- **Red is the exception:** a recorded yes is not enough for another session to act on. The session the owner typed in does that step
  itself (merges the pull request, deletes the data), with `flow.py land <N> --owner-said <id>`.
- When a permission check refuses something, the same holds: only the session with the owner's own words may do it. Never work around a refusal.
- **Never change a question's `kind`** to make it go ahead. A `decision` stays one.
