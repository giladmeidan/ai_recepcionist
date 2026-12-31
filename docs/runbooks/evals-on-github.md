# The real-model evals on GitHub

`make eval`, started by hand on GitHub: Haiku only, no laptop needed (T339, `.github/workflows/evals.yml`).

**It tests what is on `main`.** A branch's change to a prompt or a tool still needs `make eval` where a key is, before its merge (skill `run-evals`).

## The key (the owner, once)
1. Anthropic Console: a workspace of its own for this key, with a monthly spend limit (Settings, Workspaces, the workspace; then Spending, Spend limits, "Workspace limits").
2. Make the key with its **Scope set to that one workspace**. A key scoped to the whole organization is refused without a workspace header, which our code does not send
   ([API keys](https://platform.claude.com/docs/en/manage-claude/api-keys)).
3. Run "Check the lock" below. Then GitHub: Settings, Environments, `evals`, "Environment secrets", add `ANTHROPIC_API_KEY`.

**Only there.** A key pasted under the repository's secrets works just as well and every branch could read it: delete it, and replace the key in the Console.

## Start one
In the commands, `gh` fills `{owner}/{repo}` in from the repository's folder; keep the quotes.
Read `make flow` first: the count below sees runs on GitHub only, not what was spent on a laptop. Site: Actions, Evals, "Run workflow", branch `main`. Or:
```bash
gh api -X POST 'repos/{owner}/{repo}/actions/workflows/evals.yml/dispatches' -f ref=main \
  -f "inputs[set]=receptionist" -f "inputs[case]=known-fixed-price" -f "inputs[budget]=0.25"
```
`set` takes the names of `--set`; `agent` is v1 or v2 (v2 with `interview` or `conversation` only); `case` is one case id, empty for the whole set, never with `all`; `budget` is 0.25, 0.50 or 1.00.

## Read it and book it
One notice, "Real-model evals", on the run's page: passed, failed or cancelled, the set, the case, the commit and the cost. Or:
```bash
R='repos/{owner}/{repo}'
gh api "$R/actions/workflows/evals.yml/runs?per_page=3" --jq '.workflow_runs[]|[.id,.status,.conclusion,.display_title]|@tsv'
gh api "$R/actions/runs/<run>/jobs" --jq '.jobs[]|[.id,.name,.conclusion]|@tsv'
gh api "$R/check-runs/<job>/annotations" --jq '.[]|select(.title=="Real-model evals").message'
```
Book the cost in the task's `spend`; "cost unknown" means book the whole budget, and so does a failed run whose cost looks too low (a set that broke off may count too little in its file).
The findings are in the log of the paid step, which is public. Whole transcripts are not kept.

## The money rule
At most 1.00 USD a run, and 8.00 USD of budgets in seven days. It books budgets, not real cost: `python3 scripts/evals_guard.py count` shows what is booked.

- "Re-run" counts again. A run the eval command itself refuses (no key, say) still books its budget: the paid step had started.
- One run at a time: a third start while one waits cancels the waiting one.
- The count reads the runs that are on GitHub: a deleted run is gone from it. The last limit on money is the one in the Console.
- A re-run uses the old commit, and so its old guard, for 30 days. After a fix to the guard, delete the earlier runs once their cost is booked
  (that also takes them out of the count). A new key does not stop a re-run: it reads the secret as it is then.
- A stranger's pull request can add runs that look booked, and so block evals for a week (it cannot spend): delete such runs.

## Check the lock
The environment's rule is what keeps a branch from the key, not the workflow file. Agents use the owner's GitHub login and could change it, so look before pasting a key:
```bash
R='repos/{owner}/{repo}'
gh api "$R/environments/evals" --jq '[.can_admins_bypass, .deployment_branch_policy]'
gh api "$R/environments/evals/deployment-branch-policies" --jq '.branch_policies[]|[.name,.type]|@tsv'
gh api "$R/environments/evals/secrets" --jq '[.secrets[].name]'
gh api "$R/actions/secrets" --jq .total_count
gh api "$R/branches/main/protection" --jq .enforce_admins.enabled
```
In that order: `false` and `custom_branch_policies` true; one policy, `main`, `branch`; `ANTHROPIC_API_KEY` once it is pasted; `0` (nothing at repository level); `true`.
Never push a tag named `main`: git would take it before the branch.

## Cancel, replace or remove the key
- A run: "Cancel run" on its page, or `gh api -X POST 'repos/{owner}/{repo}/actions/runs/<run>/cancel'`. Book its whole budget.
- A new key: make it in the Console, paste it over the secret, delete the old one in the Console.
- To end all of this: delete the key in the Console, then the secret.
