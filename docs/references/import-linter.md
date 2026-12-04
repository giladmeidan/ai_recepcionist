# import-linter (the API import-boundary check)

Last verified: 2026-11-29 (task T023: the installed 2.17 source and runs with two root
packages; task T016: the 2.17 docs at tag `v2.17` of `github.com/import-linter/import-linter`,
PyPI metadata, and runs of the installed 2.17)

## Use this when
Changing `[tool.importlinter]` in the root `pyproject.toml`, adding a module to `apps/api`, or
reading a `make imports` failure.

## Version and provenance
- Pinned `import-linter>=2.17,<2.18` (dev group); 2.17 uploaded to PyPI 2026-11-18. It pulls in
  `grimp` 3.20 (compiled graph builder), `rich`, `markdown-it-py`, `mdurl`; `click` was already
  locked.
- The repository moved from `seddonym/import-linter` to the `import-linter` organisation (same
  GitHub repository id; the old name redirects). Same maintainer (David Seddon). 2.17 is
  published by Trusted Publishing from `import-linter/import-linter`, workflow `release.yml`,
  environment `pypi`.
- `private_modules` first ships in 2.17. 2.17 deprecates `--config`: pass config files as
  positional arguments (`lint-imports pyproject.toml`).

## Contract types used here
- `forbidden`: `source_modules` must not import `forbidden_modules`. Indirect imports are
  forbidden too unless `allow_indirect_imports = true` (used on the per-module contracts so legal
  chains like tools -> snapshots -> brain pass). `as_packages` defaults to true: descendants count.
  `as_packages = false` applies to **both** sides: a forbidden `aibos_api.modules.brain` then
  means the package's `__init__` only, so `init-files` forbids `aibos_api.modules.**` (every
  module and all of its files) instead of listing the 12 names.
- Indirect imports allowed means a chain through code no contract covers passes. Here that is
  closed by `init-files` (the two `__init__` files) and by the test allowing no other top-level
  code in `aibos_api` and no plain files in `modules/`.
- `private_modules`: a module whose last name part starts with `_` (not a dunder such as
  `__init__`) may be imported only by its parent package or the parent's descendants; a private
  module's own descendants are covered too. Without `packages_with_private_modules` it applies to
  the whole root package. Listed packages must not themselves be private.
- Each contract has an `id`; `--contract <id>` runs one. Duplicate ids are an error.
- With no config argument, it reads `setup.cfg`, `.importlinter` or `pyproject.toml` from the
  working directory; `make imports` names `pyproject.toml` so a stray file cannot replace it.

- `protected` (T201, read in the installed 2.17 `contracts/protected.py`): only `allowed_importers` may
  **directly** import `protected_modules`; every other module of every root package is refused, siblings in
  the same package included. Both sides count as packages unless `as_packages = false`. It can name one file.

## Two root packages (T023)
Read in the installed 2.17 source (`site-packages/importlinter`):
- `application/use_cases.py:436-441`: `root_package` is turned into `root_packages =
  [root_package]` and then dropped, so `root_packages` is the real setting and the two are
  equivalent for one package. Here it is `root_packages = ["aibos_api", "aibos_workers"]`.
- `contracts/forbidden.py:234-263`: a forbidden module outside every root package counts as
  *external*, which is an error unless `include_external_packages = true`. So `api-not-workers`
  needs `aibos_workers` in `root_packages`; with `root_package = "aibos_api"` alone, `make
  imports` stops with "The top level configuration must have include_external_packages=True when
  there are external forbidden modules."
- `contracts/private_modules.py:32-35, 98-100`: without `packages_with_private_modules`, "the
  private modules in all of the root packages are checked", and the checker walks every module in
  the graph. So the worker's imports of `aibos_api.**._*` are checked too.
- `Analyzed N files` counts the Python files of every root package.

## Behaviour confirmed on 2.17
- Summary line: `Contracts: N kept, M broken.` Exit 0 when all are kept, 1 when any is broken.
- A contract that names a module that does not exist, as `source_modules` or as
  `forbidden_modules`, prints `Module '<name>' does not exist.` and exits 1, with no summary.
- `from aibos_api.modules import brain` is recorded as an import of `aibos_api.modules.brain`.
  Relative imports, imports inside functions and imports under `if TYPE_CHECKING:` all count.
- The installed (editable) package is what gets analysed. A copy elsewhere is analysed only
  when it is first on `PYTHONPATH`; without that the copy's imports are silently ignored.
- The ASCII logo prints unless `--no-logo` is passed. Output is wrapped by `rich` at the terminal
  width (80 columns when not a terminal); set `COLUMNS` to keep long contract names on one line.
- Without `--no-cache` it writes `.import_linter_cache/` in the working directory (not
  git-ignored); `make imports` always passes `--no-cache`.

## Known limitations
- Package-level contracts cannot tell a module's read interface from its apply-change one. For `brain`
  the write functions are a file of their own that `brain-writes` protects (T201); the other "(read)" and
  "(status)" qualifiers of overview §3 are reviewed by hand.
- "Only `app.py` imports `router.py`" is a convention (a `protected` contract could check it).
- The tests are not analysed: only the two root packages, `aibos_api` and `aibos_workers`, are.
  (`include_external_packages` only adds third-party packages to the graph.)
- Dynamic imports (`importlib.import_module("aibos_api.modules.brain")`, `__import__`) are not
  seen.
