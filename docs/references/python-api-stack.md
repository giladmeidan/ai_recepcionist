# Python API stack: FastAPI + Pydantic v2 + SQLAlchemy 2 async + psycopg 3 + uv

Last verified: 2026-11-28 (the openapi-typescript lines, by running it in T012; the FastAPI OpenAPI lines, by reading the 0.165.0 source in T017; the time-zone lines, by reading the CPython 3.12.14 source and measuring in T050)

## Use this when
Scaffolding or changing the Python backend (API, DB layer, SSE, TS client generation, lint/type-check tooling).

## Verified facts
- FastAPI latest 0.165.0 (2026-11-18); Requires-Python >=3.11; classifiers list 3.11-3.15, so 3.12 is supported. [PyPI fastapi](https://pypi.org/project/fastapi/)
- FastAPI 0.162.6 dropped Python 3.10 (its only listed breaking change). [GitHub 0.162.6](https://github.com/fastapi/fastapi/releases/tag/0.162.6)
- FastAPI 0.160.0: query/header/cookie/form parameter models now apply their `extra` setting to sibling fields in the same location (extra="forbid" can reject other params). [GitHub 0.160.0](https://github.com/fastapi/fastapi/releases/tag/0.160.0)
- Pydantic latest 2.14.4 (2026-11-19); 2.14.0 dropped Python 3.9. PyPI text did not show the Requires-Python field. [PyPI pydantic](https://pypi.org/project/pydantic/)
- SQLAlchemy current stable series is 2.1 (2.1.9, 2026-11-16); 2.0 is the "Maintenance" series. [SQLAlchemy 2.1 docs](https://docs.sqlalchemy.org/en/21/)
- SQLAlchemy 2.1 requires Python 3.11+ (3.10 dropped). `greenlet` no longer installs by default; it comes with the `[asyncio]` extra, so asyncio users must install it explicitly. [2.1 migration notes](https://docs.sqlalchemy.org/en/21/changelog/migration_21.html)
- In 2.1 the default PostgreSQL driver is psycopg 3 (`postgresql://` maps to psycopg); `postgresql+psycopg://` is the explicit, preferred form; `sqlalchemy[postgresql]` extra installs psycopg. [2.1 migration notes](https://docs.sqlalchemy.org/en/21/changelog/migration_21.html)
- psycopg latest 3.3.9 (2026-11-12), Requires-Python >=3.10. [PyPI psycopg](https://pypi.org/project/psycopg/)
- Async with psycopg 3: same URL `postgresql+psycopg://user:pw@host/db`; `create_async_engine(...)` selects the async implementation; `postgresql+psycopg_async://` forces async. [SQLAlchemy PostgreSQL dialect](https://docs.sqlalchemy.org/en/20/dialects/postgresql.html)
- psycopg's own pool can replace SQLAlchemy's: `AsyncConnectionPool(open=False)`, `await pool.open()`, then `create_async_engine(..., poolclass=NullPool, async_creator=pool.getconn)`; sync variant needs psycopg_pool >= 3.3. [SQLAlchemy PostgreSQL dialect](https://docs.sqlalchemy.org/en/20/dialects/postgresql.html)
- Windows: psycopg async is NOT compatible with the default ProactorEventLoop; use SelectorEventLoop. [psycopg async docs](https://www.psycopg.org/psycopg3/docs/advanced/async.html)
- SQLAlchemy asyncio: use `async_sessionmaker` with `expire_on_commit=False`; one AsyncSession per task (not shareable across `asyncio.gather`); avoid implicit lazy loads (use `selectinload`, `lazy="raise"`, `AsyncAttrs`); `await engine.dispose()` on shutdown. [SQLAlchemy asyncio](https://docs.sqlalchemy.org/en/20/orm/extensions/asyncio.html)
- uv latest 0.13.10 (2026-11-24). [PyPI uv](https://pypi.org/project/uv/)
- uv workspaces: members share one lockfile; `[tool.uv.workspace] members = ["packages/*"]`; one `requires-python` (intersection) for the whole workspace; not suited to members with conflicting deps; uv cannot stop a member importing another member's undeclared deps. [uv workspaces](https://docs.astral.sh/uv/concepts/projects/workspaces/)
- FastAPI has BUILT-IN SSE since 0.135.0: `from fastapi.sse import EventSourceResponse, ServerSentEvent`; use `response_class=EventSourceResponse` and `yield` items (JSON in `data:`). Works with POST. `ServerSentEvent` fields: data/raw_data/event/id/retry/comment. [FastAPI SSE tutorial](https://fastapi.tiangolo.com/tutorial/server-sent-events/)
- Built-in SSE auto-sends a ping comment every 15 s, sets `Cache-Control: no-cache` and `X-Accel-Buffering: no`; `Last-Event-ID` readable as a Header param. [FastAPI SSE tutorial](https://fastapi.tiangolo.com/tutorial/server-sent-events/)
- FastAPI docs do not specify disconnect behavior; the reference page shows polling `await request.is_disconnected()` in the generator loop. The reference page states no auto keepalive (contradicts the tutorial; tutorial is the newer-looking source, test it). [FastAPI SSE reference](https://fastapi.tiangolo.com/reference/sse/)
- sse-starlette latest 3.7.1 (2026-11-22); documents `request.is_disconnected()`, `send_timeout`, `cleanup_timeout` (default 30 s), catch `asyncio.CancelledError` then re-raise. [PyPI sse-starlette](https://pypi.org/project/sse-starlette/)
- FastAPI bigger-apps layout: `app/main.py`, `app/dependencies.py`, `app/routers/*.py` with `APIRouter(prefix=, tags=, dependencies=)` and `include_router`; entrypoint set via `[tool.fastapi] entrypoint = "app.main:app"`; run `uv run fastapi dev`. [FastAPI bigger apps](https://fastapi.tiangolo.com/tutorial/bigger-applications/)
- FastAPI emits OpenAPI 3.1; `app.openapi()` returns the schema dict (offline export = `json.dump(app.openapi(), f)`; this snippet is the doc author's note, not an official doc step). FastAPI docs recommend Hey API (`@hey-api/openapi-ts`) for clients. [FastAPI generate clients](https://fastapi.tiangolo.com/advanced/generate-clients/)
- openapi-typescript npm latest 7.13.0 (peer: typescript ^5.x); openapi-fetch npm latest 0.17.0. Docs: 7.x, OpenAPI 3.0/3.1, Node 20+ recommended, set `moduleResolution` Bundler/NodeNext, enable `noUncheckedIndexedAccess`. [npm registry openapi-typescript](https://registry.npmjs.org/openapi-typescript/latest), [npm registry openapi-fetch](https://registry.npmjs.org/openapi-fetch/latest), [openapi-ts intro](https://openapi-ts.dev/introduction)
- openapi-typescript 7.13.0, run in T012 as `openapi-typescript <in.json> -o <out.ts>` with default options (installed by `pnpm add -D --save-exact`; no install scripts). Its output is deterministic: two runs, and two output folders, give identical bytes. The only header is a fixed two-line comment ("This file was auto-generated by openapi-typescript. Do not make direct changes to the file."), with no version, path or timestamp. It writes `interface paths`, `components`, `operations`, with 4-space indentation. Write the output to a `.ts` file, not `.d.ts`: the repo's `skipLibCheck: true` makes `tsc` skip `.d.ts` files, so a `.d.ts` would never be type-checked. [T012 task file](../../tasks/T012-contract-pipeline.md)
- openapi-fetch usage: `createClient<paths>({ baseUrl })`, returns `{data, error, response}`; its docs do not mention streaming/SSE. [openapi-fetch docs](https://openapi-ts.dev/openapi-fetch/)
- ruff latest 0.17.6 (2026-11-19). mypy latest 2.4.1 (2026-10-28). pyright latest 1.1.414 (2026-09-10). ty latest 0.0.112 (2026-11-26), classifier Beta, 0.0.x versioning. [PyPI ruff](https://pypi.org/project/ruff/), [PyPI mypy](https://pypi.org/project/mypy/), [PyPI pyright](https://pypi.org/project/pyright/), [PyPI ty](https://pypi.org/project/ty/)
- Pydantic mypy plugin: `[tool.mypy] plugins = ["pydantic.mypy"]` plus `[tool.pydantic-mypy]` (init_forbid_extra, init_typed, warn_required_dynamic_aliases). [Pydantic mypy docs](https://pydantic.dev/docs/validation/latest/integrations/dev-tools/mypy/)
- Time zones (Python 3.12 `zoneinfo`): the module "does not directly provide time zone data, and instead pulls time zone information from the system time zone database or the first-party PyPI package tzdata, if available". `ZoneInfo(key)` "first searches the directories specified in `TZPATH` for a file matching `key`, and on failure looks for a match in the tzdata package". `available_timezones()` is documented as "all the valid keys for IANA time zones available anywhere on the time zone path" and does not say whether tzdata's names are included. [zoneinfo, Python 3.12](https://docs.python.org/3.12/library/zoneinfo.html)
- In the CPython 3.12.14 source (`zoneinfo._tzpath.available_timezones`, read with `inspect.getsource` in T050), `available_timezones()` is a UNION: tzdata's `zones` resource first (skipped on `ImportError`/`FileNotFoundError`), then an `os.walk` of every `TZPATH` directory, adding every file that starts with `TZif` (except `right/`, `posix/` and `posixrules`). Any zone file on the machine widens the set; with no tzdata and no system files it is empty. Measured on a Mac with tzdata 2026.6: both sources give the same 598 names, by coincidence. [CPython 3.12 zoneinfo source](https://github.com/python/cpython/blob/3.12/Lib/zoneinfo/_tzpath.py)
- tzdata: "The `tzdata.zones` file is a newline-delimited file listing all the IANA keys"; the IANA version is `tzdata.IANA_VERSION` (2026.6 is `2026f`). tzdata 2026.6 was uploaded 2026-10-28. [tzdata docs](https://tzdata.python.org/en/latest/)

## Recommended approach for this project
- Pin Python 3.12 via uv (`requires-python = ">=3.12"`), managed with `uv sync`/`uv run`; commit `uv.lock`.
- SQLAlchemy: choose 2.1.x (current stable) with `sqlalchemy[asyncio,postgresql]` and `psycopg[binary]` (or `psycopg[pool]`); URL `postgresql+psycopg://...`; `create_async_engine` + `async_sessionmaker(expire_on_commit=False)`; one session per request via a FastAPI dependency.
- Layout: single deployable with one `src/` package, per-module folders (`modules/<name>/{router,service,repository,schemas,models}.py`); each module exposes one `APIRouter`; `main.py` only calls `include_router`. Modules talk via service interfaces, not each other's repositories. Use a uv workspace only if you need separately versioned packages (single lockfile, single requires-python); otherwise one package is simpler.
- SSE: use built-in `fastapi.sse.EventSourceResponse` (no sse-starlette dependency); yield `ServerSentEvent` with `id`; take `Request` and check `is_disconnected()` (or wrap in try/finally for cleanup); set `event` names and a final `done` event.
- TS client: write `scripts/export_openapi.py` calling `app.openapi()` (no server), then `openapi-typescript openapi.json -o src/schema.ts` (`.ts`, not `.d.ts`; see the openapi-typescript line above) and `openapi-fetch` for calls; set `generate_unique_id_function` for clean operationIds (done: `core/openapi.py`, T017); commit the schema and generate again in the gate to detect drift (done: `packages/api-contracts/scripts/contracts.py`, `make contract-check`).
- Type SSE payloads by hand on the client (shared TS type matching the Pydantic model); streaming endpoints are not usefully typed by openapi-fetch.
- Lint/type: ruff (lint + format) and mypy with the pydantic plugin in strict mode (pyproject snippet below); pyright is an alternative (not verified for Pydantic behavior). Treat `ty` as beta, optional, non-blocking in CI.
  ```toml
  [tool.ruff]
  line-length = 88
  target-version = "py312"
  [tool.ruff.lint]
  extend-select = ["E", "F", "B", "I", "UP"]
  [tool.mypy]
  strict = true
  plugins = ["pydantic.mypy"]
  [tool.pydantic-mypy]
  init_forbid_extra = true
  init_typed = true
  warn_required_dynamic_aliases = true
  ```
  (ruff keys per [ruff config docs](https://docs.astral.sh/ruff/configuration/); rule set chosen by us, not an official default.)
- Time zone names: validate against tzdata's own list, read with `importlib.resources.files("tzdata").joinpath("zones")`, never `zoneinfo.available_timezones()` (it also scans the machine's `TZPATH`). Declare `tzdata` in `apps/api/pyproject.toml` (no upper bound; `uv.lock` pins the exact version, so IANA rule updates arrive by a relock). `ZoneInfo(name)` still searches `TZPATH` before tzdata, so the names are the same everywhere but the rules may not be; code that converts times (scheduling) needs a tzdata-backed loader (follow-up, not built in T050).

## Gotchas
- Windows dev: psycopg async fails on ProactorEventLoop; set a Selector loop (e.g. run uvicorn with `--loop` options or `asyncio.set_event_loop_policy(WindowsSelectorEventLoopPolicy())`). Not an issue on Linux/macOS/Docker.
- SQLAlchemy 2.1 asyncio needs greenlet explicitly: install the `[asyncio]` extra or imports/queries fail.
- Any lazy-loaded relationship in async code raises; use `selectinload` or `lazy="raise"`.
- FastAPI >= 0.160 extra-field behavior on parameter models changed; FastAPI >= 0.162.6 needs Python 3.11+.
- Proxies: SSE through nginx/Cloudflare may buffer; built-in sets `X-Accel-Buffering: no`, verify behind your real proxy.
- Default operationIds are ugly (`createItemItemsPost`). Done in T017: `generate_unique_id_function` returns the handler's name (`core/openapi.py`), and `contracts.py` fails on a duplicate, because FastAPI only warns.
- FastAPI 0.165.0 (`openapi/utils.py`, read in T017) adds the default `422` `HTTPValidationError` only to a route with parameters or a body and none of `"422"`, `"4XX"` or `"default"` in its responses. `FastAPI(responses=...)` reaches included routers, but the merge is per status key and shallow: a route's own `"default"` replaces the app's entirely.
- Docs hosts moved: `docs.pydantic.dev/latest/...` now 301-redirects to `pydantic.dev/docs/validation/latest/...`.

## Cost
- No pricing pages exist for these libraries; all are distributed free via PyPI/npm. Licenses were not individually verified (see Not verified).

## Not verified
- psycopg async/SQLAlchemy 2.0 PyPI page (sqlalchemy PyPI fetch failed); SQLAlchemy 2.1.9 version came from the docs site, not PyPI.
- Pydantic's exact Requires-Python (PyPI text did not show it; inferred >=3.10 from release notes).
- Whether built-in FastAPI SSE cancels the generator on client disconnect, and whether tutorial's 15 s ping is accurate (reference page said no auto keepalive). Test locally.
- npm pages returned 403; npm versions came from registry.npmjs.org JSON.
- Detailed FastAPI release notes for 0.162.0, 0.164/0.165 features (not readable).
- ty's Pydantic support level and stable-release timeline (docs pages did not state).
- Whether openapi-fetch/openapi-typescript can express SSE responses (no doc evidence either way).
- Exact license of each package; exact Windows event-loop fix with uvicorn/FastAPI CLI.
- SQLAlchemy 2.1 breaking changes beyond those listed.

## Links
- https://fastapi.tiangolo.com/tutorial/server-sent-events/
- https://fastapi.tiangolo.com/reference/sse/
- https://fastapi.tiangolo.com/tutorial/bigger-applications/
- https://fastapi.tiangolo.com/advanced/generate-clients/
- https://docs.sqlalchemy.org/en/21/changelog/migration_21.html
- https://docs.sqlalchemy.org/en/20/orm/extensions/asyncio.html
- https://docs.sqlalchemy.org/en/20/dialects/postgresql.html
- https://www.psycopg.org/psycopg3/docs/advanced/async.html
- https://pydantic.dev/docs/validation/latest/integrations/dev-tools/mypy/
- https://docs.astral.sh/uv/concepts/projects/workspaces/
- https://docs.astral.sh/ruff/configuration/
- https://docs.astral.sh/ty/
- https://openapi-ts.dev/introduction
- https://openapi-ts.dev/openapi-fetch/
- https://pypi.org/project/sse-starlette/
