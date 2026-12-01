# LLM HTTP record/replay and eval harness options (Python, Anthropic SDK)

Last verified: 2026-12-01 (T104 probe against anthropic 2.15.0 and httpx2 2.17.0)

## Use this when
Choosing how to test Anthropic API calls in CI deterministically and free, and how to run paid evals on a Hebrew dataset on demand.

## Verified facts
- Anthropic Python SDK is 2.14.0 (released 2026-11-24), requires Python >=3.10. [PyPI anthropic](https://pypi.org/project/anthropic/)
- The SDK's only HTTP-client dependency is `httpx2>=2.0.0,<3` (Pydantic-maintained fork of httpx); plain `httpx` is no longer installed with it. [pyproject.toml](https://raw.githubusercontent.com/anthropics/anthropic-sdk-python/main/pyproject.toml)
- A custom `http_client` must be an `httpx2` client (use `DefaultHttpxClient` / `DefaultAsyncHttpxClient`); passing a client from the separate `httpx` package raises `TypeError`. `base_url=` or `ANTHROPIC_BASE_URL` overrides the endpoint. [Anthropic Python SDK docs](https://platform.claude.com/docs/en/api/sdks/python)
- Per the SDK docs, tools that patch `httpx` (respx, pytest-httpx, OTel httpx instrumentor) do not see SDK requests unless `httpx2.alias_httpx()` is called once at startup before anything imports `httpx`. [Anthropic Python SDK docs](https://platform.claude.com/docs/en/api/sdks/python)
- The SDK's own test suite does exactly that: a pytest plugin (`-p tests._alias_httpx`) calls `httpx2.alias_httpx()` so respx works; it also uses `http-snapshot` for record/replay and a placeholder api_key. [tests/_alias_httpx.py](https://raw.githubusercontent.com/anthropics/anthropic-sdk-python/main/tests/_alias_httpx.py), [tests/conftest.py](https://raw.githubusercontent.com/anthropics/anthropic-sdk-python/main/tests/conftest.py)
- `alias_httpx()` raises `RuntimeError` if called too late, is for applications (not libraries), and must be called again in each spawned subprocess. `httpx` and `httpx2` objects are not interchangeable. [httpx2 migration guide](https://pydantic.dev/docs/httpx2/get-started/migration/)
- httpx2 requires Python >=3.11 and has built-in SSE (`client.sse()`); TLS uses the OS trust store instead of certifi. [httpx2 migration guide](https://pydantic.dev/docs/httpx2/get-started/migration/)
- `httpx2.MockTransport` passed as `http_client` is the documented dependency-free mocking path (OpenAI's equivalent guide; same fork). [openai-python httpx2.md](https://raw.githubusercontent.com/openai/openai-python/main/httpx2.md)
- vcrpy 9.4.2 is current; requires Python >=3.11. Its source patches both `httpx` and `httpx2` transports (`HTTPTransport`, `AsyncHTTPTransport`, `MockTransport`, etc.); `skip_patchers=["httpx"]` / `["httpx2"]` disables either. [vcrpy PyPI](https://pypi.org/pypi/vcrpy/json), [vcr/patch.py](https://raw.githubusercontent.com/kevin1024/vcrpy/master/vcr/patch.py), [vcrpy changelog](https://vcrpy.readthedocs.io/en/latest/changelog.html)
- httpx2's own docs list VCR.py under "Libraries with HTTPX2 support". [httpx2 third-party packages](https://pydantic.dev/docs/httpx2/community/third_party_packages/)
- pytest-recording 0.15.0 (2026-11-15, MIT, Python >=3.10) depends only on `vcrpy>=4.0.2`, so the vcrpy version is not enforced; pin it yourself. [PyPI pytest-recording](https://pypi.org/pypi/pytest-recording/json)
- pytest-recording defaults to record mode `none` (network blocked, no cassette = failure); `--record-mode=once|rewrite` opts in; `@pytest.mark.vcr`, `vcr_config` fixture (`filter_headers`, etc.), `--block-network`, and `allowed_hosts` exist. Its docs do not mention httpx. [pytest-recording README](https://github.com/kiwicom/pytest-recording)
- vcrpy default `match_on` is method, scheme, host, port, path, query (body NOT matched by default; add `"body"` to distinguish different prompts). [vcrpy configuration docs](https://vcrpy.readthedocs.io/en/latest/configuration.html)
- respx 0.23.1 (2026-04-08) requires `httpx>=0.25.0`, not httpx2; it provides the `respx_mock` fixture and a `respx` marker with `base_url`. [PyPI respx](https://pypi.org/pypi/respx/json), [respx docs](https://lundberg.github.io/respx/)
- httpx2-specific mock plugins exist: `httpx2-pytest` (pytest-httpx fork) and `pytest-httpx2` (respx-based). [httpx2 third-party packages](https://pydantic.dev/docs/httpx2/community/third_party_packages/)
- http-snapshot 0.1.9 (2026-02-24): JSON snapshots via inline-snapshot, drops `authorization`/`cookie` request headers by default; lists httpx and requests, no httpx2 mention. [PyPI http-snapshot](https://pypi.org/project/http-snapshot/)
- Response `usage` has `input_tokens`, `output_tokens`, and (with caching) `cache_read_input_tokens`, `cache_creation_input_tokens`. [Pricing page](https://platform.claude.com/docs/en/about-claude/pricing), [SDK docs](https://platform.claude.com/docs/en/api/sdks/python)
- Prices per MTok (input/output): Haiku 5.5 $0.10/$0.50 (prompts <=100k; $0.50/$2.50 above), Sonnet 5.5 $2/$10, Opus 5.5 $4/$20, Haiku 4.5 $1/$5; cache hit 0.1x (0.05x on Sonnet/Opus 5.5); Batch API -50%. [Pricing page](https://platform.claude.com/docs/en/about-claude/pricing)
- Claude 4.7+ models use a tokenizer producing about 30% more tokens for the same text; count with the token-counting endpoint per model. [Pricing page](https://platform.claude.com/docs/en/about-claude/pricing)
- Inspect AI (UK AISI, MIT, 0.3.292, Python >=3.11): Anthropic provider via `anthropic/<model>`, needs `ANTHROPIC_API_KEY`; reads CSV/JSON/JSONL datasets; Sample has `input`, `target`, `metadata`, `id`. It does not pass `temperature`/`top_p`/`top_k` to Anthropic. [Inspect providers](https://inspect.aisi.org.uk/providers.html), [Inspect datasets](https://inspect.aisi.org.uk/datasets.html), [PyPI inspect-ai](https://pypi.org/pypi/inspect-ai/json)
- pydantic-evals 2.76.0 on PyPI (MIT, Python >=3.11); `Dataset`/`Case`, custom `Evaluator.evaluate(ctx)`, `dataset.evaluate_sync(task)`, report printing; independent of pydantic-ai. [Pydantic Evals docs](https://pydantic.dev/docs/ai/evals/evals/), [PyPI pydantic-evals](https://pypi.org/pypi/pydantic-evals/json)
- Promptfoo: repo banner says it is now part of OpenAI; Promptfoo says it will remain open source and keep supporting many providers (Anthropic not named in the blog; the README lists Anthropic). README says MIT; installable via npm, Homebrew, pip, or npx. [Promptfoo blog](https://promptfoo.dev/blog/promptfoo-joining-openai), [GitHub](https://github.com/promptfoo/promptfoo)
- DeepEval 4.3.6: Apache-2.0, Python >=3.10, pytest-style (`deepeval test run`); metrics are LLM-as-judge (quickstart assumes OpenAI key); has an Anthropic client wrapper. [GitHub](https://github.com/confident-ai/deepeval), [PyPI deepeval](https://pypi.org/pypi/deepeval/json)
- `unicodedata.normalize("NFC", s)` is the stdlib normalizer; canonically equivalent strings can compare unequal unless both sides are normalized. [Python docs](https://docs.python.org/3/library/unicodedata.html)

- **T104 probe, 2026-12-01 (installed anthropic 2.15.0, httpx2 2.17.0):** record/replay done at the SDK's HTTP layer, with no new dependency and no patching: `AsyncAnthropic(http_client=DefaultAsyncHttpxClient(transport=T))`, where `T` is a replay transport (JSON cassette, match on method, path and canonical JSON body) or a record transport wrapping the real one. It replayed a non-streamed response, a `tool_use` response, an error status (429) and a streamed (SSE) response through `client.messages.stream`, and a request with no recording raised before any socket opened. vcrpy, pytest-recording and respx were not needed. See `apps/api/src/aibos_api/modules/llm/recording.py`.
- The SDK 2.15 sends the key as `Authorization: Bearer <key>`, not `x-api-key`; a cassette scan must look for both. Our record transport stores no request header at all.
- Hebrew is stored literally in JSON cassettes (`ensure_ascii=False`, NFC).
- Logging: `httpx2` logs `HTTP Request: POST <url> "<status>"` at INFO, and `anthropic._base_client` logs the whole request body (`json_data`: system text, messages, tool descriptions) at DEBUG. Starlette's `TestClient` uses `httpx2` when it is installed, so adding `anthropic` also routes the test client's request lines through the `httpx2` logger.

## Recommended approach for this project
- Pin `vcrpy>=9.4.2`, `pytest-recording>=0.15`; do NOT rely on plain respx unless you add a pytest plugin that calls `httpx2.alias_httpx()` first (copy the SDK's `tests/_alias_httpx.py` pattern, `-p` in pytest config). Prefer not using respx at all.
- Default unit tests: a small `LLMClient` Protocol (`complete(messages, tools) -> LLMResponse`) with a `FakeLLM` returning scripted tool_use/text responses. Tests of tool dispatch, DB state, and Hebrew handling use FakeLLM: zero network, zero cassettes, no httpx dependency.
- Thin integration tests of the real adapter use `Anthropic(base_url=..., http_client=DefaultHttpxClient(transport=httpx2.MockTransport(handler)))` or VCR cassettes (`@pytest.mark.vcr`, record mode `none` in CI, `--block-network`). Keep to a handful of cassettes (plain, tool_use, error/429, one stream).
- Cassette config: `vcr_config` with `filter_headers=["x-api-key","authorization"]`, `match_on=["method","scheme","host","path","query","body"]`, api_key set to a dummy value in tests. Re-record manually with `--record-mode=rewrite` and review diffs.
- Evals: plain pytest + JSONL, in `evals/`, marked `@pytest.mark.eval`, excluded by default (`addopts = -m "not eval"`), run on demand/nightly. Avoid Node and extra frameworks; add Inspect AI later only if you need built-in logs/viewer and multi-model sweeps.
- Layout: `tests/unit/` (FakeLLM + cassettes under `tests/unit/cassettes/`), `evals/datasets/he_receptionist_v1.jsonl`, `evals/runner.py` (reads dataset, runs agent against a temp DB, asserts tool calls + final DB rows, writes `evals/results/<date>_<model>.json`), `evals/test_evals.py` (parametrized over cases and `--model` option).
- Compare two models: run the same dataset per model id, store per-case pass/fail plus usage, diff the two JSON files (pass rate, mean cost, flaky cases). Use `n>=3` repeats for non-deterministic cases.
- Cost cap: compute `cost = (input - cache_read - cache_creation)*in + cache_creation*in*1.25 + cache_read*in*0.1 + output*out` from `usage` using a price table in code; accumulate in a `BudgetGuard` that raises/aborts when `EVAL_MAX_USD` is exceeded; set low `max_tokens`; optionally `count_tokens` pre-flight on the dataset.
- Dataset hygiene: store UTF-8 without BOM, `ensure_ascii=False`, normalize every string to NFC on load and on model output before comparing; a unit test asserts `is_normalized("NFC")` for every dataset field; version file name + a `dataset_version` field recorded in results.

## Gotchas
- Mixing `httpx` and `httpx2`: mocking libs that patch only `httpx` silently miss SDK calls and the test then hits the (blocked) network or real API; assert `respx` routes were called.
- Mocked responses must be `httpx2.Response`, not `httpx.Response`.
- `alias_httpx()` must run before any `import httpx`; in subprocesses (xdist workers, uvicorn reload) call it again. [httpx2 migration guide](https://pydantic.dev/docs/httpx2/get-started/migration/)
- Default match ignores body: two different prompts to the same endpoint replay the same cassette entry unless `body` is in `match_on`.
- Dates, request IDs, and timestamps in prompts break body matching; keep prompts deterministic in tests.
- SDK retries (default 2) can mask failed replays or consume cassette entries; set `max_retries=0` in tests.
- Anthropic API version bump with SDK 2.0.0 (API `2026-10-21`); old cassettes may not reflect new response shapes. [SDK docs](https://platform.claude.com/docs/en/api/sdks/python)
- Hebrew text in YAML cassettes may be stored as escaped sequences, hurting diff review (see Not verified).
- Some current Anthropic models reject sampling params, so "temperature=0" determinism cannot be assumed for evals; use repeats. [Inspect providers](https://inspect.aisi.org.uk/providers.html)

## Cost
- Unit tests and cassette replay: $0. Evals: tokens only. Example: 200 cases x 3k input + 500 output tokens on Sonnet 5.5 = 0.6M in x $2 + 0.1M out x $10 = about $2.20 per run per model (before caching); Haiku 5.5 about $0.11. Batch API halves cost but is async. [Pricing page](https://platform.claude.com/docs/en/about-claude/pricing)
- All listed Python tools are free/open source (vcrpy, pytest-recording, respx MIT; Inspect MIT; pydantic-evals MIT; DeepEval Apache-2.0); LLM-judge metrics add their own token cost.

## Not verified
- Whether pytest-recording 0.15.0 plus vcrpy 9.4.2 actually records/replays SDK streaming (SSE) calls end to end; not tried, T104 chose the transport approach above.
- Which vcrpy release first added `httpx2` patching (the changelog says 8.2.0 "httpx 2.x"; source confirms current support).
- Promptfoo exact license of the main repo post-acquisition (README says MIT; the 2026-03-09 OpenAI acquisition date and closing status come from a search summary only, not an opened page), and its minimum Node version.
- Inspect AI: tool-call scoring, final-state scoring, multi-model compare and cost-limit flags (docs pages fetched did not cover them); latest release dates for Inspect, pydantic-evals, DeepEval.
- The pydantic-evals version string: PyPI JSON reported 2.76.0 for that package name; its relation to pydantic-ai versions was not checked.
- DeepEval telemetry behavior; respx maintenance activity (latest release 2026-04-08 only); whether a respx release supports httpx2.
- http-snapshot support for httpx2 (not stated; the SDK uses it, which suggests yes).

## Links
- [Anthropic Python SDK docs](https://platform.claude.com/docs/en/api/sdks/python)
- [Anthropic pricing](https://platform.claude.com/docs/en/about-claude/pricing)
- [anthropic-sdk-python pyproject](https://raw.githubusercontent.com/anthropics/anthropic-sdk-python/main/pyproject.toml)
- [httpx2 migration](https://pydantic.dev/docs/httpx2/get-started/migration/)
- [vcrpy changelog](https://vcrpy.readthedocs.io/en/latest/changelog.html)
- [pytest-recording](https://github.com/kiwicom/pytest-recording)
- [respx](https://lundberg.github.io/respx/)
- [Inspect AI](https://inspect.aisi.org.uk/providers.html)
- [Pydantic Evals](https://pydantic.dev/docs/ai/evals/evals/)
- [Promptfoo](https://github.com/promptfoo/promptfoo)
- [DeepEval](https://github.com/confident-ai/deepeval)
