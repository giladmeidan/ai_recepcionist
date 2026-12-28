---
id: T050
title: `tzdata` declared as a dependency
group: phase-0
track:
tags:
depends: T008
touches:
status: done
lane:
branch: task/T050-tzdata
pr: 36
done: 2026-11-29
waits:
spend:
---
# T050 — Time-zone names from the `tzdata` package, declared and deterministic

| | |
|---|---|
| Phase | 0 — Foundation |
| Tags | — |
| Depends on | T008 |
| Branch | `task/T050-tzdata` |
| Status | see `tasks/BOARD.md` |

---

## Brief — written by `planner`

### Goal
The list of time-zone names that `POST /v1/businesses` accepts comes from one place: the `tzdata`
package that `aibos-api` declares and `uv.lock` pins. Today it also depends on whatever zone
files the machine has. With this change the same request gets the same answer on the laptop, in
CI and in a container that has no system zone files. This serves the Phase 0 exit criterion
"`make up`, `make verify` … pass, locally and in CI". Origin: T008 review Q8 and the C4/Q8 fix
line in `tasks/T008-businesses.md`.

### Why declaring the package is not enough (evidence)
The board row asks only for the declaration. That alone does **not** make the set
deterministic. Sources, read 2026-11-28:

- Python 3.12 `zoneinfo` docs, "Data sources": *"The `zoneinfo` module does not directly provide
  time zone data, and instead pulls time zone information from the system time zone database or
  the first-party PyPI package tzdata, if available."* On `ZoneInfo(key)`: *"the constructor first
  searches the directories specified in `TZPATH` for a file matching `key`, and on failure looks
  for a match in the tzdata package."* On `available_timezones()`: *"Get a set containing all the
  valid keys for IANA time zones available anywhere on the time zone path."* The page does not
  say whether tzdata's names are included.
  [docs.python.org/3.12/library/zoneinfo.html](https://docs.python.org/3.12/library/zoneinfo.html)
- The CPython 3.12.14 source of `zoneinfo._tzpath.available_timezones` (read with
  `inspect.getsource` in this worktree's `.venv`) settles it. It is a **union**: first
  `resources.files("tzdata").joinpath("zones")` (ignored on `ImportError`/`FileNotFoundError`),
  then an `os.walk` of every `TZPATH` directory, adding every file whose first 4 bytes are
  `TZif` (except `right/`, `posix/` and `posixrules`). So any zone file a machine has under
  `/usr/share/zoneinfo` (Ubuntu's `tzdata` deb on the CI runner, an older or newer macOS
  database, a vendor's extra file) widens the accepted set. With no tzdata and no system files
  the set is empty and every create is a 422.
- `tzdata` docs: *"The `tzdata.zones` file is a newline-delimited file listing all the IANA
  keys"*, and *"The version of the IANA data is provided as a Python variable as
  `tzdata.IANA_VERSION`."* [tzdata.python.org](https://tzdata.python.org/en/latest/)
  (tzdata.readthedocs.io redirects there).
- Measured on this Mac (`uv run python -c …` in `apps/api`). `zoneinfo.TZPATH` is
  `('/usr/share/zoneinfo', '/usr/lib/zoneinfo', '/usr/share/lib/zoneinfo', '/etc/zoneinfo')`,
  and `PYTHONTZPATH` is unset. `tzdata` is 2026.6, `IANA_VERSION` `2026f`, and its `zones` file
  has 598 names. `available_timezones()` gives 598, the system-only scan gives 598, and the set
  under `reset_tzpath(to=[])` equals the `zones` file. The Mac's `/usr/share/zoneinfo/+VERSION`
  is also `2026f`. So the two sources agree **here, today, by coincidence**. Nothing makes them
  agree on another machine or after the next OS or package update. The longest name is 32
  characters (the database check allows 64). The file ends with a newline and has no blank lines.

**Decision:** `known_time_zones()` reads tzdata's `zones` resource itself
(`importlib.resources.files("tzdata").joinpath("zones").read_text(encoding="utf-8")`, split into
lines, blank lines dropped, `frozenset`, still `@cache`). It no longer calls
`available_timezones()`. That is about 5 lines, inside the file area. I rejected the simpler
option, declaring the package and keeping `available_timezones()`, because it leaves the union
above in place. I also rejected setting `PYTHONTZPATH=""` or calling `reset_tzpath(to=[])` at
startup: that touches `core`/app start-up and the worker, which are outside this task's files,
and it changes global process state. See Open question 1.

### In scope
- Add `tzdata` to `[project].dependencies` in `apps/api/pyproject.toml` as `"tzdata>=2026.6"`,
  with no upper bound (see Open question 3). Add a one-line TOML comment saying why: CalVer IANA
  data, the exact version is pinned by `uv.lock`, and rule updates should arrive by a relock.
- Relock with `uv lock` from the repo root, **without** `--upgrade`. The lock keeps `tzdata`
  2026.6. The only `uv.lock` change is `{ name = "tzdata" }` in `aibos-api`'s `dependencies` and
  its `requires-dist` entry. No version of any package changes.
- `known_time_zones()` in `apps/api/src/aibos_api/modules/identity/businesses.py`: read the
  tzdata `zones` resource as above. Update its docstring: the names come from the declared
  `tzdata` package, not the machine. Drop the `available_timezones` import and add the
  `importlib.resources` import. Nothing else in the file changes. The policy in `_known_zone`
  stays the same: a member of the set that is `UTC` or contains `/`, with `Etc/*` other than
  `Etc/UTC` refused. Its comment may change only to name the new source, in at most one line.
- New unit tests in `apps/api/tests/test_businesses.py` (see Test plan).
- One short "Time zones" entry in `docs/references/python-api-stack.md`. It goes under "Verified
  facts" (the three quoted facts with their links and the union seen in the 3.12 source) and
  under "Recommended approach" (validate names against tzdata's `zones`, never
  `available_timezones()`; `ZoneInfo()` still searches `TZPATH` first). Update the file's "Last
  verified" line, and the matching date in `docs/references/README.md`'s table.

### Out of scope
- Any change to the zone **policy** (what counts as acceptable). Backward-link names that contain
  `/` (`US/Pacific`, `Asia/Tel_Aviv`) stay accepted, as T008 decided.
- Where `ZoneInfo(...)` gets its **rules** at run time (Open question 1). Nothing constructs a
  `ZoneInfo` from a business's zone yet.
- The database side: `supabase/migrations` checks only `char_length(time_zone) between 1 and 64`
  and has no name list. Do not touch `supabase/` (Open question 2).
- `apps/api/src/aibos_api/core/`, `apps/workers`, root `pyproject.toml`, `Makefile`, `scripts/`,
  `.github/`, `supabase/`, `tests/integration/test_businesses.py`, `apps/web`.
- Upgrading `tzdata` or any other package. Adding a uv release-age cooldown
  (`exclude-newer`). See Risks.
- Startup checks that tzdata is importable (it is a declared dependency; see AC 7 for the failure
  mode).

### Acceptance criteria
1. `apps/api/pyproject.toml` lists `tzdata>=2026.6` in `[project].dependencies`, and
   `uv lock --check` exits 0. `git diff main -- uv.lock` shows only the two `tzdata` lines under
   `aibos-api`, with no `version = ` line changed. `uv run --locked python -c "import tzdata;
   print(tzdata.__version__)"` prints `2026.6`.
2. A unit test shows that the installed `aibos-api` distribution declares the dependency: some
   entry of `importlib.metadata.requires("aibos-api")` starts with `tzdata` followed by a version
   operator. Today the list is `['fastapi<0.166,>=0.165', …, 'uvicorn<0.55,>=0.54']` with no
   tzdata, checked on 2026-11-28. A string check is enough; do not add `packaging`. If the line
   is removed from `pyproject.toml` and `uv sync --all-packages` is re-run, the test goes red.
   tzdata would still be installed transitively then, so only this test notices.
3. **Source pinned against the machine (the regression test).** In a test, point the search path
   at a temporary directory with `zoneinfo.reset_tzpath(to=[tmp])`. The directory holds one valid
   zone file at `Mars/Olympus_Mons`, its bytes copied from tzdata's `UTC` resource
   (`importlib.resources.files("tzdata.zoneinfo").joinpath("UTC").read_bytes()`). Clear the cache
   (`known_time_zones.cache_clear()`), then check:
   - control: `"Mars/Olympus_Mons" in zoneinfo.available_timezones()` is `True` (this proves the
     setup is meaningful);
   - `"Mars/Olympus_Mons" not in known_time_zones()`;
   - `CreateBusinessRequest.model_validate(good(time_zone="Mars/Olympus_Mons"))` raises
     `ValidationError`;
   - `"Asia/Jerusalem" in known_time_zones()` still holds.

   The path is restored in a `finally` or fixture (`zoneinfo.reset_tzpath()` with no arguments,
   plus `cache_clear()` before and after), so no other test sees the temporary path. **Show it
   fails:** with the pre-task `known_time_zones()` (`frozenset(available_timezones())`) the test
   is red. Record the failing assertion in the build log.
4. **The set is tzdata's own list.** With `zoneinfo.reset_tzpath(to=[])` (the stdlib's
   tzdata-only mode, per the docs' runtime-configuration note) and the cache cleared,
   `known_time_zones() == frozenset(zoneinfo.available_timezones())`. This holds through an
   independent stdlib code path. Also check `len(known_time_zones()) > 400`, that every name is
   1 to 64 characters (the `businesses_time_zone_check` limit), and that `""` is not a member.
   Restore as in AC 3.
5. The existing tests stay green and unchanged in intent: the five accepted zones (`UTC`,
   `Etc/UTC`, `Europe/London`, `Asia/Jerusalem`, `America/Argentina/Buenos_Aires`), every
   time-zone row of `BAD_BODIES` (`Factory`, `EST`, `GMT`, `Israel`, `Etc/GMT+2`, lower case,
   padded, path, offset, 200 characters, null, number), the
   `the_zone_check_is_a_membership_not_a_lookup` monkeypatch test, and
   `errors_echo_no_input`.
6. `make verify` passes after `make up`. That includes `make imports`, `make typecheck`
   (mypy strict accepts the `importlib.resources` call without `# type: ignore`) and the T008
   integration tests, which are not edited. Paste the stage list. A `SKIP` line is not a pass.
7. Unhappy path, tzdata missing: `businesses.py` imports `from importlib.resources import files`,
   so a test can replace `businesses.files` with `monkeypatch.setattr` (which is local to the
   module, not the stdlib) by a function that raises `ModuleNotFoundError("tzdata")`. With the
   cache cleared, `known_time_zones()` then raises. It does not return an empty set and does not
   fall back to the system database. Clear the cache again afterwards. At the route the expected
   (not tested here) outcome is an error response, never a 201 for an unchecked name. That is
   acceptable for a declared dependency that is missing, so add no special handling.
8. `docs/references/python-api-stack.md` has the time-zone entry with the three source links
   above, and the "Last verified" lines in that file and in `docs/references/README.md` are
   updated.

### Files likely touched
- `apps/api/pyproject.toml`
- `uv.lock`
- `apps/api/src/aibos_api/modules/identity/businesses.py` (only `known_time_zones()`, its imports,
  and at most one comment line in `_known_zone`)
- `apps/api/tests/test_businesses.py`
- `docs/references/python-api-stack.md`
- `docs/references/README.md` (date only)

`uv.lock` is shared by every Python task. Do not run T050 at the same time as another task that
relocks (check T034's files before running them together).

Estimated size: about 70–90 changed lines. That is 2 in `pyproject.toml`, 2 in `uv.lock`, about
8 in `businesses.py`, 45–60 in tests and about 8 in docs.

### Test plan
- **Unit** (`apps/api/tests/test_businesses.py`, hermetic, no stack): AC 2, 3, 4, 7 as new tests
  named `test_businesses_zones_…`. Use a pytest fixture for the `reset_tzpath` and
  `cache_clear` save and restore, so a failing assertion cannot leak the temporary path into
  later tests. Never write under the real `TZPATH`: use `tmp_path`.
- **Integration:** none new. The T008 integration file runs unchanged under `make verify`.
- **Show it fails:** AC 3 against the old function (revert only that function locally, run the
  test, restore, `git diff` clean apart from the task's changes), and AC 2 with the dependency
  line removed and re-synced. Record both outputs in the build log.
- No real Claude API calls. Nothing here calls a model.

### Review panel
- `reviewer`: brief met, scope held to the file area, no change to the policy, lock diff
  minimal.
- `qa-reviewer` is **not required**. The task has no `schema`, `security` or `ai` tag and adds no
  test layer and no `make verify` stage (`docs/process/workflow.md`, "The review panel").
- `security-reviewer` is not required. The diff touches input validation on an authenticated
  route but not auth, RLS, secrets or a public endpoint. The new dependency is already installed
  transitively at the same version, so no new third-party code runs.

### Risks and invariants at stake
- **Run everything locally / `main` stays green** (CLAUDE.md rules 4 and 5): the point of the
  task. The laptop and CI must accept the same names.
- **Hard rule 1 (nothing paid, no new accounts)**: tzdata is a free PyPI package that is already
  installed. Nothing new is fetched beyond the same 2026.6 wheel.
- **Supply-chain cooldown:** the repo configures **no** uv release-age cooldown. There is no
  `exclude-newer` in the root `pyproject.toml`, `apps/api/pyproject.toml` or
  `apps/workers/pyproject.toml`, no `uv.toml` in the repo or in `~/.config/uv/`, and no `UV_*`
  environment variable. `pnpm-workspace.yaml` sets no `minimumReleaseAge` either. The rule in
  `HANDOFF.md` ("pinned back, not excepted") still applies in spirit. tzdata 2026.6 was uploaded
  2026-10-28 (31 days ago) and is the latest on PyPI (checked 2026-11-28; earlier releases
  2026.5 on 2026-10-03 and 2026.4 on 2026-09-12), so no pin-back is needed. If `uv lock` resolves
  anything newer than 2026.6, or changes any other version, stop and report it; do not add an
  exception.
- **Import boundaries (ADR-001):** `identity` gains only a stdlib import (`importlib.resources`).
  It must not `import tzdata` as a module name in a way that trips mypy for missing stubs. Use
  the string form `files("tzdata")`.
- **Global state in tests:** `reset_tzpath` and the `@cache` are process-wide, and pytest runs
  both apps' tests in one process (`testpaths` in the root `pyproject.toml`). A leaked temporary
  path would change other tests' results. Restore it in a fixture.
- **Rules versus names:** after this task the *names* are deterministic but the *rules* are not.
  `ZoneInfo(name)` still prefers system files. This is harmless until scheduling code exists
  (Open question 1).
- **Invariant "an explicit IANA time zone, never server local time"** (`.claude/rules/api.md`):
  unchanged, and made stronger.

### Read first
- `tasks/T008-businesses.md`: review Q8 (QA table), fix pass row "C4, Q8", and the decided fix
  list ("C4 / Q8").
- `apps/api/src/aibos_api/modules/identity/businesses.py` (`known_time_zones`, `_known_zone`).
- `apps/api/tests/test_businesses.py` (the zone cases and the monkeypatch test).
- [zoneinfo, Python 3.12](https://docs.python.org/3.12/library/zoneinfo.html): "Data sources",
  "Configuring the data sources", `available_timezones`, `reset_tzpath`.
- [tzdata docs](https://tzdata.python.org/en/latest/): the `zones` file and `IANA_VERSION`.
- `docs/references/python-api-stack.md` (where the new entry goes).
- `docs/process/testing.md` (unit layer; "show it fails") and `docs/process/definition_of_done.md`.

### Open questions
Work can start now. Each question has a recommendation, and none blocks this task.

1. **Where should `ZoneInfo` get its rules?** `ZoneInfo(key)` searches `TZPATH` before tzdata, so
   once scheduling code converts times (T302, the availability engine), the laptop and CI could
   apply different DST rules for the same name. **Recommendation:** put it in T302's brief. The
   API and the worker build zones only through one helper that loads from tzdata (for example,
   `ZoneInfo.from_file` on the `tzdata.zoneinfo` resource, or `reset_tzpath(to=[])` at process
   start in `core` and `apps/workers`), with a test like AC 3. That needs files outside this
   task's area (`core/`, `apps/workers`), so it is not done here.
2. **Database consistency.** The `businesses_time_zone_check` constraint is length-only
   (1–64). Postgres resolves `at time zone` with its own compiled database (the Supabase image),
   not Python's tzdata, so a name the API accepts could in principle be unknown to Postgres if
   its data is older. **Recommendation:** no `supabase/` change now. When SQL first uses a
   business's zone, that task adds an integration test that every name in `known_time_zones()`
   is in `pg_timezone_names` (or documents the exceptions). The orchestrator could add this to
   T302's or T009's notes.
3. **Upper bound on the pin.** Every other dependency in `apps/api/pyproject.toml` has one. For
   tzdata (CalVer, `2026.N`), `<2027` would block the first 2027 data release, and IANA rule
   changes are exactly what should flow in. `uv.lock` already pins the exact version, so an
   upgrade is always a deliberate relock. **Recommendation:** `tzdata>=2026.6` with no upper
   bound and the comment explaining why. If the orchestrator prefers the house style, use
   `tzdata>=2026.6,<2028` (not `<2027`) and say so in the build log.

### Owner approval
Needed? No. There is no `schema`, `security`, `paid` or `owner` tag, and no scope change: the
board row's own aim (one zone set everywhere) is met, and reading tzdata's list directly is the
smallest way to meet it. · Given on: 2026-11-28 — owner's standing approval, typed in the
orchestrator session; brief approved by the orchestrator.

Decisions sent with the approval:
- **Q1:** out of scope; it needs `core/` and `apps/workers`, which belong to T044 and T034 this
  batch. Not assigned to T302 (no such board row yet). The Outcome draft proposes a new
  follow-up row: "tzdata-backed ZoneInfo loader for scheduling code (rules from tzdata, not
  system TZPATH), with a test like T050 AC 3; before the first scheduling code". The
  orchestrator numbers it.
- **Q2:** no `supabase/` change (no SQL uses a business's zone yet; a migration is out of
  scope). The Outcome draft carries the note: "the first task whose SQL uses a business's zone
  adds an integration test that every `known_time_zones()` name is in `pg_timezone_names`".
- **Q3:** `tzdata>=2026.6`, no upper bound, with the TOML comment (CalVer data, the lock pins it
  exactly, a cap would block rule updates).
- The `docs/references` extension (`python-api-stack.md`, and the date in its `README.md`) is
  approved.
- Tests that call `reset_tzpath` restore it in a fixture or a `finally` (AC 3), so no parallel
  or later test sees the temporary path.

---

## Build log — written by `builder`

### What was built
- `apps/api/pyproject.toml`: `"tzdata>=2026.6"` in `[project].dependencies`, no upper bound, with a one-line TOML comment (CalVer IANA data; `uv.lock` pins the exact version; rule updates arrive by a relock).
- `uv.lock`: `uv lock` without `--upgrade`. The diff is only `{ name = "tzdata" }` under `aibos-api` `dependencies` and its `requires-dist` entry (`specifier = ">=2026.6"`). No `version =` line changed; tzdata stays 2026.6 (`uv run --locked python -c "import tzdata; print(tzdata.__version__)"` prints `2026.6`; `uv lock --check` exits 0).
- `businesses.py`: `known_time_zones()` reads `files("tzdata").joinpath("zones").read_text(encoding="utf-8")`, splits lines, drops blanks, `frozenset`, still `@cache`. Imports: `from importlib.resources import files` added, `available_timezones` import dropped. Docstring says the names come from the declared package and why. `_known_zone` is unchanged (not even its comment).
- `test_businesses.py`: a `tz_state` fixture (cache cleared before; `zoneinfo.reset_tzpath()` and `cache_clear()` in `finally`) and four tests named `test_businesses_zones_...`: declares tzdata (AC 2), a zone file under a temporary TZPATH does not widen the set (AC 3), the set equals the stdlib tzdata-only list with size and length checks (AC 4), a missing tzdata raises and does not fall back (AC 7).
- `docs/references/python-api-stack.md`: three "Verified facts" lines (zoneinfo docs quotes, the union seen in the 3.12.14 source, tzdata docs) and one "Recommended approach" line; "Last verified" updated. `docs/references/README.md`: date 2026-11-28 and the topic in the table row.

### Decisions and deviations from the brief
- Q3 as approved: no upper bound, TOML comment. The comment is one line, over 88 characters; ruff does not check TOML.
- `_known_zone`'s comment left untouched (the brief allowed at most one changed line; rewrapping it would have touched two, and the docstring already names the source).
- The AC 2 test also checks the character after `tzdata` is a version-operator character, per the brief ("followed by a version operator").
- A fresh worktree had no `node_modules`; the first `make verify` failed at lint on `pnpm`'s deps check. I ran `pnpm install --frozen-lockfile` (what `make setup` does); no lockfile changed. The CPython source link in the docs is the 3.12 `_tzpath.py` on GitHub; I read the source locally with `inspect.getsource`, I did not open the GitHub page.
- `docs/references/README.md`: the brief allowed the date only; I also extended the row's topic text with ", time-zone names (tzdata)" (review R3). Harmless, but a deviation.
- Review fixes (one pass): R1 the AC 2 test now requires a non-empty version-operator character after `tzdata` (a bare `tzdata` fails); R2 the `tz_state` fixture saves `zoneinfo.TZPATH` and restores it with `reset_tzpath(to=saved)`.
- Nothing outside the file area was changed. No stack restart, no grants.

### Show it fails
AC 3 against the old function (`frozenset(available_timezones())`), then restored:
```
>       assert "Mars/Olympus_Mons" not in known_time_zones()
E       AssertionError: assert 'Mars/Olympus_Mons' not in frozenset({'Africa/Abidjan', 'Africa/Accra', ...})
FAILED apps/api/tests/test_businesses.py::test_businesses_zones_a_zone_file_on_the_machine_does_not_widen_the_set
1 failed, 86 deselected
```
(The control assertion that `available_timezones()` sees the file passed first, so the setup is meaningful.) Restored: 87 passed.

AC 2 with the dependency line and lock entry removed and `uv sync --all-packages` re-run:
```
>       assert declared, "aibos-api must list tzdata in [project].dependencies"
E       AssertionError: aibos-api must list tzdata in [project].dependencies
FAILED apps/api/tests/test_businesses.py::test_businesses_zones_aibos_api_declares_tzdata
1 failed, 86 deselected
```
Restored and re-synced: 87 passed, `uv lock --check` clean.

### `make verify` output
Re-run after the review fixes (R1-R3); same result as the first run.
```
== doctor ==  (all required tools present)
== lint ==  ruff check: All checks passed! / ruff format: 69 files already formatted / eslint, prettier ok
== typecheck ==  mypy and tsc ok
== imports ==  Contracts: 16 kept, 0 broken.
== test ==  647 passed, 1 warning in 55.67s (pytest); vitest: api-contracts 5, ui 12, web 372 passed
== secrets ==
== integration ==  405 passed, 1 skipped, 1 warning in 56.88s
== tenant isolation ==
SKIP tenant isolation - not implemented yet, delivered by T009
== contract-check ==
== LLM replay ==
SKIP LLM replay - not implemented yet, delivered by T104
== build ==
RESULT: pass
```
The two SKIP stages are not passes (T009, T104). The integration stage's one skip is pre-existing, not from this task.

### Not done / open questions
- Open questions 1 (tzdata-backed `ZoneInfo` loader) and 2 (`pg_timezone_names` check) are carried as follow-ups per the owner's decisions; not built.
- Running `pytest apps/api` by itself (without `-q` filters) was slow in my shell (the health tests wait out timeouts); the full run inside `make verify` finished normally.

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, Security, QA, UI/UX, Evals, …), each with its own table and
verdict. The orchestrator fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| R1 | minor | `apps/api/tests/test_businesses.py:202` | The "followed by a version operator" check (AC 2) passes when the requirement has no operator at all. With a bare `tzdata`, `removeprefix("tzdata")` is `""`, `""[:1]` is `""`, and `"" in "<>=!~"` is `True` (the empty string is a substring of every string). So the second assert proves nothing beyond the first: it catches only a different name that starts with `tzdata`, such as `tzdata-x>=1`. Fix: check `declared[0][len("tzdata"):][:1]` is non-empty, or use `any(r.startswith(op, 6) for op in ("<", ">", "=", "!", "~"))`. | Change the line in `apps/api/pyproject.toml` to `"tzdata"`, run `uv sync --all-packages`, and `metadata.requires("aibos-api")` contains `'tzdata'`. The test stays green. Measured directly: `'tzdata'.removeprefix('tzdata')[:1] in '<>=!~'` gives `True`. | fixed in 1f0dfba |
| R2 | nit | `apps/api/tests/test_businesses.py:191` | The fixture restores with `zoneinfo.reset_tzpath()`, which recomputes the default from `PYTHONTZPATH` or the build-time path. It does not put back the value that was set when the test started. Today they are the same, because nothing else in the repo calls `reset_tzpath` (checked with grep, and `TZPATH` after `reset_tzpath()` equals the value at start). If some later code or fixture sets a non-default path, this fixture would quietly undo it. Saving `zoneinfo.TZPATH` before the test and calling `reset_tzpath(to=saved)` would be exact. This follows the brief's wording, so it is not a defect now. | There is no failure today. It would show up only once another fixture calls `reset_tzpath(to=X)` before these tests: afterwards `zoneinfo.TZPATH` would be the default, not `X`. | fixed in 1f0dfba |
| R3 | nit | `docs/references/README.md:9` | The brief allows this file to change only in its date. The row also gains the topic text ", time-zone names (tzdata)". The change is harmless and accurate, and the build log mentions it under "What was built", but it is not listed as a deviation. | n/a | fixed in 1f0dfba |

Checked and found nothing wrong:
- **System `TZPATH` no longer counts.** `known_time_zones()` reads only `files("tzdata").joinpath("zones")`. I re-ran AC 3 against the old body (`frozenset(available_timezones())`) in a scratch script, with the zone file at `Mars/Olympus_Mons` in a temporary directory set by `reset_tzpath`. The old function contains it (`True`) and the new one does not (`False`). So the AC 3 test does fail against the old function. With the default path, both sources give 598 names here and their symmetric difference is empty.
- **Policy unchanged.** `_known_zone` has no lines in the diff, comment included.
- **Global state is restored.** The `finally` block resets `TZPATH` and clears the cache even when an assert fails. The AC 3 and AC 4 tests call `reset_tzpath` only after the fixture is set up. Nothing builds a `ZoneInfo` for the temporary name, so the `ZoneInfo` class cache does not leak it. `@cache` does not store exceptions, so the AC 7 test cannot leave a poisoned cache, whatever order the fixtures are torn down in. `pytest -q apps/api/tests apps/workers/tests` in one process: 606 passed.
- **AC 2 test is meaningful**, apart from R1. `metadata.requires("aibos-api")` contains `tzdata>=2026.6`. tzdata reaches the venv transitively anyway, through `procrastinate` and `python-dateutil` (and `psycopg` on win32 only), so only this metadata test notices a missing declaration, as the brief says.
- **Lock is minimal.** The `uv.lock` diff is two `+` lines and changes no `version =` line. `uv lock --check` exits 0. `tzdata.__version__` is `2026.6` and `IANA_VERSION` is `2026f`.
- **Static checks.** `mypy` (strict config) passes on `businesses.py` and the test file with no `type: ignore`. `make imports`: 16 contracts kept, 0 broken. `ruff check` and `ruff format --check` pass on `apps/api`. `test_businesses.py`: 87 passed.
- **Scope.** Only the listed files changed. There is no new import of `tzdata` as a module and no edit to `core/`, `apps/workers` or `supabase/`.
- **Docs.** The quotes match the brief's sources, 2026.6 is `2026f`, and the upload date 2026-10-28 matches `uv.lock`. The "names deterministic, rules not" caveat and the follow-up are stated.
- **Not re-run by me:** `make verify` as a whole. My shell has Node 20, so the `packages/api-contracts` pytest cases fail on a pnpm signature-key error. That is an environment problem unrelated to this diff. I also did not use the stack. I relied on the builder's stage list, which the verifier should confirm.

Verdict: ready for verification. There are no blockers or majors. R1 is a small test-strength fix that the builder can make in passing.

---

## Verification — written by `verifier`

Run on branch `task/T050-tzdata`, head 5facc34, Node 24, stack up (`make status` ended `STACK: up`; not restarted). No real model calls.

**AC 1 — PASS.**
```
$ grep -n -B1 tzdata apps/api/pyproject.toml
15-  # CalVer IANA data: no upper bound, so rule updates arrive by a relock; uv.lock pins the exact version.
16:  "tzdata>=2026.6",
$ uv lock --check ; echo $?
Resolved 64 packages in 4ms
0
$ git diff origin/main -- uv.lock
@@ -49,6 +49,7 @@ dependencies = [
+    { name = "tzdata" },
@@ -62,6 +63,7 @@ requires-dist = [
+    { name = "tzdata", specifier = ">=2026.6" },
$ uv run --locked python -c "import tzdata; print(tzdata.__version__, tzdata.IANA_VERSION)"
2026.6 2026f
```
Only the two `tzdata` lines changed; no `version =` line touched.

**AC 2, 4, 5, 7 — PASS.** `uv run --locked pytest apps/api/tests/test_businesses.py -q` gave `87 passed, 1 warning`. The zone-related run (`-v -k zones`), all PASSED:
```
test_businesses_input_known_time_zones_are_accepted[UTC | Etc/UTC | Europe/London | Asia/Jerusalem | America/Argentina/Buenos_Aires]
test_businesses_zones_aibos_api_declares_tzdata
test_businesses_zones_a_zone_file_on_the_machine_does_not_widen_the_set
test_businesses_zones_the_set_is_tzdatas_own_list
test_businesses_zones_a_missing_tzdata_raises_and_never_falls_back
9 passed, 78 deselected
```
The existing BAD_BODIES cases, the membership-monkeypatch test and `errors_echo_no_input` are part of the 87 passed. I did not re-run the AC 2 "remove the dependency line and re-sync" check; the build log has it, and I did not touch the venv.

**AC 3 — PASS, show-it-fails reproduced.** I replaced only the body of `known_time_zones()` with `frozenset(available_timezones())` and ran `-k zones`:
```
E  AssertionError: assert 'Mars/Olympus_Mons' not in frozenset({'Africa/Abidjan', 'Africa/Accra', ...})
E  Failed: DID NOT RAISE ModuleNotFoundError
FAILED ...::test_businesses_zones_a_zone_file_on_the_machine_does_not_widen_the_set
FAILED ...::test_businesses_zones_a_missing_tzdata_raises_and_never_falls_back
2 failed, 7 passed, 78 deselected
```
Restored from a byte copy: `git status --short` and `git diff --stat` were empty, and the file ran `87 passed`.

**AC 6 — PASS.** One full `/usr/bin/make verify` (exit 0):
```
== doctor == / == lint == (All checks passed!) / == typecheck == / == imports == (Contracts: 16 kept, 0 broken.)
== test ==  647 passed, 1 warning (pytest); vitest: api-contracts 5, ui 12, web 372 passed
== secrets ==
== integration ==  405 passed, 1 skipped, 1 warning in 56.40s
== tenant isolation ==
SKIP tenant isolation - not implemented yet, delivered by T009
== contract-check ==
== LLM replay ==
SKIP LLM replay - not implemented yet, delivered by T104
== build ==
RESULT: pass
```
The two SKIP stages are not passes; they belong to T009 and T104. The integration stage's one skip is not from this task. mypy strict passes with no `type: ignore`.

**AC 8 — PASS.** `docs/references/python-api-stack.md` lines 34-36 carry the three facts. Their links are docs.python.org/3.12/library/zoneinfo.html, github.com/python/cpython/blob/3.12/Lib/zoneinfo/_tzpath.py and tzdata.python.org/en/latest/. Line 61 holds the recommended approach. "Last verified" there reads 2026-11-28, and the `docs/references/README.md` row reads 2026-11-28. I did not open the links in a browser; I checked only that they are present.

**Two checks the brief did not list:**
1. With `zoneinfo.reset_tzpath(to=[])`, which models a container with no system zone files, `known_time_zones()` has 598 names and includes `Asia/Jerusalem`.
2. I looked at odd names in the set. `US/Pacific`, `Asia/Tel_Aviv`, `Etc/GMT+2` and `Etc/UTC` are members of the tzdata list. `posixrules`, `right/UTC` and `Mars/Olympus_Mons` are not. The longest name is 32 characters and `""` is not a member. `Etc/GMT+2` is refused by the existing `_known_zone` policy, which `BAD_BODIES` covers. The policy is unchanged.

**Scope:** `git diff --stat origin/main...HEAD` shows only the brief's files plus this task file.

Definition-of-done lines not met:
- "Pull request merged with green CI ... board row moved to done ... Outcome section": not yet. This is the orchestrator's step and no PR exists.
- All other lines that apply are met: criteria shown with evidence, `make verify` passes, new tests with show-it-fails, review round done (R1-R3 fixed in 1f0dfba), scope held, no secrets, docs updated.

---

## Outcome — written by the orchestrator

**Draft by the T050 task session.** The orchestrator owns the merge, the board and the handoff.

- Merged as: pull request #36 (squash), by the orchestrator, 2026-11-29, after bringing in `main` at 86cfca5 (T024, T044, T034, T009).
- Follow-up tasks created (orchestrator): T061 (tzdata-backed `ZoneInfo` loader, with the Q2 `pg_timezone_names` note).
- Result: the names `POST /v1/businesses` accepts come from the declared `tzdata` package (2026.6,
  IANA 2026f, 598 names), not the machine's zone files. Review: 0 blockers, 0 majors, 1 minor and
  2 nits, all fixed in 1f0dfba. Verification: 8 of 8 criteria pass. `make verify`: `RESULT: pass`,
  with two SKIP stages that are not passes (tenant isolation T009, LLM replay T104).
- Proposed board rows (the orchestrator numbers them):
  - "tzdata-backed ZoneInfo loader for scheduling code (rules from tzdata, not system TZPATH),
    with a test like T050 AC 3; before the first scheduling code". Tags: —. Depends on: T050.
    Files: `core/` and `apps/workers` (decided Q1).
  - "Postgres zone consistency: the first task whose SQL uses a business's zone adds an
    integration test that every `known_time_zones()` name is in `pg_timezone_names`". This can
    be a note on that task instead of a row (decided Q2).
- Proposed `tasks/BOARD.md` change: T050 → `done`, linking this file.
- Proposed `HANDOFF.md` line: "T050 merged: business time-zone names are checked against the
  declared `tzdata` package's own `zones` list (`known_time_zones()` in
  `modules/identity/businesses.py`), never `zoneinfo.available_timezones()`. `ZoneInfo()` rules
  still come from system TZPATH first; a tzdata-backed loader is a follow-up before scheduling code."
- Docs, rules or skills changed because of what we learned: `docs/references/python-api-stack.md`
  has a time-zone entry: `available_timezones()` is a union with the system TZPATH, so validate
  against tzdata's `zones`; `ZoneInfo` searches TZPATH first. Its date is updated in
  `docs/references/README.md`.
