# Claude API (Anthropic Messages API) reference

Last verified: 2026-12-01 (T104: installed SDK 2.15.0)

## Use this when
Choosing Claude models, structured output, tool use, caching, streaming, limits or cost for the extraction and conversation workloads.

## Verified facts
- Current lineup (API ID = alias, all 1M context, 128K max output): `claude-fable-5-2` ($8/$40, moderate latency), `claude-opus-5-5` ($4/$20, moderate), `claude-sonnet-5-5` ($2/$10, "fast"), `claude-haiku-5-5` (from $0.10/$0.50, "fastest"; built for classification/extraction/routing). [Models overview](https://platform.claude.com/docs/en/about-claude/models/overview)
- Docs say start with Opus 5.5 for most workloads; Fable 5.2 only for the hardest reasoning/agentic work. Thinking is adaptive on all four; default effort: Fable 5.2 `high`, Opus 5.5 `medium`, Sonnet 5.5 `high`, Haiku 5.5 `medium`. [Models overview](https://platform.claude.com/docs/en/about-claude/models/overview)
- Older IDs still active: `claude-opus-5`, `claude-opus-4-8/4-7/4-6`, `claude-sonnet-5`, `claude-sonnet-4-6`, `claude-haiku-4-5-20251001` (200K ctx; retirement not sooner than 2026-10-15, i.e. already inside the window). [Deprecations](https://platform.claude.com/docs/en/about-claude/model-deprecations)
- Deprecated: `claude-opus-4-5-20251101` (retires 2027-01-22 -> opus-5-5), `claude-sonnet-4-5-20250929` (retires 2026-11-30 -> sonnet-5-5). Retirement floors: haiku-5-5 not before 2027-10-07, sonnet-5-5 2027-09-28, opus-5-5 2027-09-22. [Deprecations](https://platform.claude.com/docs/en/about-claude/model-deprecations)
- Effort (read 2026-12-31): `output_config.effort` = `low`, `medium`, `high`, `xhigh` or `max`, no beta header; Haiku 5.5 takes all five, default `medium`. It governs all output tokens, thinking and tool calls too; at `low` a long agent prompt is more likely to stop early or skip a check. A new top-level value on a later request can invalidate the cached prefix. Our adapter sends it only when `LLMRequest.effort` is set (T344: the second receptionist, `RECEPTIONIST_V2_EFFORT`, default `high`). [Effort](https://platform.claude.com/docs/en/build-with-claude/effort)
- Structured outputs are stable/GA (no beta header): `output_config.format = {type:"json_schema", schema:{...}}`. Supported: Fable 5.x, Opus 5.5/5/4.8/4.7/4.6/4.5, Sonnet 5.5/5/4.6/4.5, Haiku 5.5/4.5. `output_format` is deprecated. [Structured outputs](https://platform.claude.com/docs/en/build-with-claude/structured-outputs)
- Python helper: `client.messages.parse(..., output_format=PydanticModel)` -> `response.parsed_output`; SDK converts the model to a schema and validates. A `dict` field is sent with empty `properties` (model can only return `{}`), so use nested models. [Structured outputs](https://platform.claude.com/docs/en/build-with-claude/structured-outputs)
- Schema limits: `additionalProperties:false` required on objects; no recursive schemas, `oneOf`, `minimum/maximum`, `minLength/maxLength`, `minItems`>1; max 20 strict tools, 24 optional params, 16 union-typed params per request; "too complex" -> 400. Incompatible with citations and prefill. Required props are emitted before optional ones. [Structured outputs](https://platform.claude.com/docs/en/build-with-claude/structured-outputs)
- Output can still violate schema on `stop_reason` `refusal` or `max_tokens`; enum casing is not guaranteed (compare case-insensitively). First use of a schema adds grammar-compile latency; compiled grammars cached 24h; changing `output_config.format` invalidates the prompt cache for the thread. [Structured outputs](https://platform.claude.com/docs/en/build-with-claude/structured-outputs)
- Tool definition = `name` (`^[a-zA-Z0-9_-]{1,128}$`), `description`, `input_schema`, optional `input_examples`, `strict`, `cache_control`. `tool_choice`: `auto` (default), `any`, `tool`, `none`; `disable_parallel_tool_use` goes inside `auto`. [Define tools](https://platform.claude.com/docs/en/agents-and-tools/tool-use/define-tools)
- Forced tool use (`any`/`tool`) returns 400 on Fable 5.2/5.1, Mythos 5.2/5.1, Opus 5.5 and Sonnet 5.5; docs say use `auto` + `strict: true`, or structured outputs. Haiku 5.5 accepts it (forced call skips thinking). Changing `tool_choice` invalidates cached messages. [Define tools](https://platform.claude.com/docs/en/agents-and-tools/tool-use/define-tools)
- Parallel tool calls are on by default; return one `tool_result` per `tool_use`, all in the next single user message, tool_results before any text; unrun calls get `is_error: true`. [Parallel tool use](https://platform.claude.com/docs/en/agents-and-tools/tool-use/parallel-tool-use)
- Tool-use overhead: 286 hidden system-prompt tokens on Opus 5.5 / Sonnet 5.5 / Haiku 5.5 (auto/none). [Pricing](https://platform.claude.com/docs/en/about-claude/pricing)
- Prompt caching: top-level `cache_control:{type:"ephemeral"}` (automatic) or per-block breakpoints, max 4 per request (automatic uses one). Order tools -> system -> messages. Look back at most 20 blocks for a prior write. [Prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching)
- Minimum cacheable prefix: 512 tokens for Fable 5.x, Opus 5.5/5, Sonnet 5.5, Haiku 5.5; 1,024 for Opus 4.8/Sonnet 5/Sonnet 4.6; 4,096 for Opus 4.6/Haiku 4.5. Shorter prompts silently don't cache. [Prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching)
- TTL 5 min default (refreshed free on each hit); 1h via `{"type":"ephemeral","ttl":"1h"}`; 1h entries must precede 5m entries. A cache entry exists only after the first response starts streaming (send first request, then parallel ones). [Prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching)
- Invalidation: any tool-definition change invalidates tools+system+messages; system change invalidates system+messages; `tool_choice` change or adding/removing images invalidates messages; byte-exact match required. Usage fields: `cache_creation_input_tokens`, `cache_read_input_tokens`, `input_tokens` (after last breakpoint), `cache_creation.ephemeral_5m/1h_input_tokens`. [Prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching)
- Streaming: `stream:true` SSE flow = `message_start`, per-block `content_block_start`/`content_block_delta`/`content_block_stop`, `message_delta` (cumulative usage), `message_stop`, plus `ping` and `error` events. Tool args arrive as `input_json_delta` (buffered per key unless `eager_input_streaming`). [Streaming](https://platform.claude.com/docs/en/build-with-claude/streaming)
- Verified on anthropic 2.15.0 (T105): `messages.stream()` yields `text` events (delta in `.text`) and the final message has NO `_request_id` (use `stream.request_id`, the `request-id` header); an `error` event raises `APIStatusError` with `status_code` 200 and the type in `body['error']['type']`; stream failures after the answer began are `httpx2` errors, not `APIConnectionError`.
- Python streaming helper: `async with client.messages.stream(...) as s: async for t in s.text_stream`, then `await s.get_final_message()`. A mid-stream error event raises `APIStatusError` (check `e.type == "overloaded_error"`) and the SDK does not retry it. [Python SDK](https://platform.claude.com/docs/en/cli-sdks-libraries/sdks/python), [Handle errors](https://platform.claude.com/docs/en/api/handle-errors)
- Token counting: `client.messages.count_tokens(model=, system=, tools=, messages=)` -> `input_tokens`; free, an estimate, own RPM limit (Start 5,000 / Build 10,000 / Scale 20,000), ignores caching, rejects server tools and url/file sources. [Token counting](https://platform.claude.com/docs/en/build-with-claude/token-counting)
- Python SDK on PyPI: `anthropic` 2.14.0 (2026-11-24), Python >= 3.10. SDK 2.0.0 is the first to use API version `2026-10-21`. `AsyncAnthropic` is the async client; optional `anthropic[aiohttp]` + `DefaultAioHttpClient`. [PyPI](https://pypi.org/project/anthropic/), [Python SDK](https://platform.claude.com/docs/en/cli-sdks-libraries/sdks/python)
- `temperature`, `top_p`, `top_k` are removed in API version `2026-10-21` (400 if sent). [Deprecations](https://platform.claude.com/docs/en/about-claude/model-deprecations)
- SDK retries 2x by default (`max_retries`): connection errors, 408, 409, 429, 5xx; honors `x-should-retry` and `retry-after`, else short exponential backoff. Default timeout 10 min; non-streaming requests expected >10 min raise `ValueError`. [Python SDK](https://platform.claude.com/docs/en/cli-sdks-libraries/sdks/python)
- Rate limits: tiers Start/Build/Scale/Custom, per-model RPM/ITPM/OTPM, token-bucket; new orgs may begin in a lower "Evaluation" tier. Start tier Haiku 5.5 / Sonnet 5.5 / Opus 5.5: 4,000 RPM, 2M ITPM, 400K OTPM. Cache reads do NOT count toward ITPM. View in Console `platform.claude.com/usage/limits`. [Rate limits](https://platform.claude.com/docs/en/api/rate-limits)
- 429 types: normal rate limit (has `retry-after`), ramp-limit (`error.details.error_code = ramp_limit_exceeded`; scale traffic up gradually), monthly spend cap (`enforced_spend_limit_reached`, NO `retry-after`, retries fail until 00:00 UTC next month). Monthly caps: Start $500, Build $1,000, Scale $200,000. Responses carry `anthropic-ratelimit-*` headers. [Rate limits](https://platform.claude.com/docs/en/api/rate-limits)
- Errors: 529 `overloaded_error`, 504 `timeout_error`, 413 `request_too_large`; every response has a `request-id` header (SDK: `message._request_id`). [API errors](https://platform.claude.com/docs/en/api/errors)
- Multilingual: Global-MMLU table (percent of English score, adaptive thinking at max effort) lists Spanish, French, German, Arabic, Hindi, Korean, Japanese etc. Hebrew is NOT listed. Haiku 5.5 trails the others (e.g. Arabic 96.6% vs Opus 5.5 99.3%). Docs advise: state the response language explicitly in the system prompt, use native script, and test your own languages. [Multilingual support](https://platform.claude.com/docs/en/build-with-claude/multilingual-support)
- Free tier: pricing FAQ says only "New users receive free credits to test the API" (amount unstated); no ongoing free tier is documented. [Pricing](https://platform.claude.com/docs/en/about-claude/pricing)

- Installed SDK 2.15.0: the key is sent as `Authorization: Bearer <key>` (not `x-api-key`). With an explicit `api_key=` the client does not read the credential environment variables; `base_url=` beats `ANTHROPIC_BASE_URL`; `ANTHROPIC_CUSTOM_HEADERS` is still read. `anthropic.transform_schema(schema)` is public and adds `additionalProperties: false` for structured output and strict tools; it moves unsupported keywords (`maxLength`, `maxItems`) into the description and drops `type` from an `enum`, so our adapter puts `"type": "string"` back and code, not the schema, enforces lengths (T105). `APIStatusError` carries `.status_code`, `.request_id` and `.error_code` (`error.details.error_code`). The `anthropic._base_client` logger prints the whole request body at DEBUG. [SDK source, T104]
- Haiku 5.5 thinks by default (adaptive, default effort `medium`) and thinking tokens count against `max_tokens`: give structured-output and tool calls a generous `max_tokens`, or a `max_tokens` stop reason will cut them off.

- Thinking in a tool loop (Haiku 5.5, T105): pass every `thinking` and `redacted_thinking` block of the last assistant message back, complete, unmodified and in order, beside its `tool_use`; a modified block is a 400. Filtering on `type == "thinking"` alone drops `redacted_thinking` and breaks the loop. Outside a tool loop earlier turns' blocks may be omitted, but not one between two you keep. Haiku 5.5 is a preserved-thinking model: changing `system`, `tools` or an earlier message under blocks you send back fails the prefix check (a 400 is possible), so inside a turn only append. The full thinking is encrypted in `signature`; with the default `display` the `thinking` text is empty. `output_config.format` and strict tools may be combined: the reply is either `tool_use` or the JSON in a text block. [Thinking](https://platform.claude.com/docs/en/build-with-claude/thinking), [Structured outputs](https://platform.claude.com/docs/en/build-with-claude/structured-outputs)

## Recommended approach for this project
- Extraction (offline): `claude-opus-5-5` (docs' default pick) or `claude-sonnet-5-5` at half the price; use `messages.parse()` with a Pydantic model, explicit `max_tokens`, handle `stop_reason` in {`refusal`,`max_tokens`}. Run bulk re-extractions through the Batch API (50% off; not documented here beyond the pricing table).
- Conversation (live): run evals on `claude-haiku-5-5` (the project's test default, `docs/process/testing.md`) using real Hebrew transcripts; docs rank Haiku fastest but its multilingual ratios are lowest and Hebrew is unbenchmarked, so decide by a Hebrew eval, not by price. A comparison run on `claude-sonnet-5-5` needs the owner's approval for that run.
- Testing default: all real API calls for testing use `claude-haiku-5-5`; Sonnet/Opus/Fable only with the owner's explicit yes per run (cost).
- Put the business snapshot first in `system` as one block with an explicit `cache_control` breakpoint (it is far above the 512-token minimum); keep tools + system byte-stable (sort keys, no timestamps) and put volatile data (date, customer message) after the breakpoint. Verify `cache_read_input_tokens > 0` in logs.
- Use 5m TTL for active chat; consider `ttl:"1h"` only if reads are sparse (write costs 2x vs 1.25x; breaks even after 2 reads vs 1).
- Tools: define `check_availability` / `create_booking` with detailed descriptions, `strict: true`, `tool_choice: auto` (forced choice 400s on Opus/Sonnet 5.5); return all parallel tool_results in one user message.
- Voice path (M3): use `AsyncAnthropic` + `client.messages.stream` and forward `text_stream` chunks; measure TTFT per model/effort and check whether adaptive thinking can be limited (see Not verified); do not use `eager_input_streaming` unless you validate partial JSON.
- Do not send `temperature`/`top_p`/`top_k`; state "reply in Hebrew" in the system prompt; call `count_tokens` with the target model ID to size Hebrew prompts.
- Log `request-id`, `usage`, and the `anthropic-ratelimit-*` headers; set a Console spend limit below the tier cap.

## Gotchas
- Hebrew is not in the official language table; quality and token count for Hebrew are unproven. Newer tokenizer (4.7+) yields ~30% more tokens than older models for the same text; recount.
- Haiku 5.5 is billed at $0.50/$2.50 (5x) once a request's prompt exceeds 100K tokens, cache reads included in that count.
- Any edit to tool definitions or the system block invalidates the cache; changing `output_config.format` or `tool_choice` also invalidates message-level cache.
- Structured-output grammar compiles on first use of a schema (extra latency); avoid optional/union-heavy schemas (limits 24 / 16).
- Mid-stream failures arrive as an `error` SSE event under HTTP 200 and are not auto-retried; spend-cap 429s are not retryable.
- A `dict[str, X]` Pydantic field yields an empty-object schema; model it as a list of `{key, value}`.
- Model IDs are dateless pinned snapshots from 4.6 onward; do not append dates.

## Cost
Per MTok (input / 5m cache write 1.25x / 1h cache write 2x / cache read / output):
- Fable 5.2: $8 / $10 / $16 / $0.20 (0.025x) / $40
- Opus 5.5: $4 / $5 / $8 / $0.20 (0.05x) / $20
- Sonnet 5.5: $2 / $2.50 / $4 / $0.10 (0.05x) / $10
- Haiku 5.5 (prompt <=100K): $0.10 / $0.125 / $0.20 / $0.01 (0.1x) / $0.50; (>100K): $0.50 / $0.625 / $1 / $0.05 / $2.50
- Batch API: 50% off input and output (e.g. Sonnet 5.5 $1/$5). Fast mode (Opus 5.5) $8/$40; `inference_geo:"us"` is 1.1x.
- Token counting is free. Web search $10 per 1,000 searches (not needed here).
Source: [Pricing](https://platform.claude.com/docs/en/about-claude/pricing)

## Not verified
- Minimum credit purchase / prepaid top-up amount: not found on any fetched page (get-started, get-api-key, pricing, rate limits). Check Console billing directly. Free-credit amount for new users is also unstated.
- Whether/how thinking can be disabled or kept minimal on `claude-haiku-5-5` and `claude-sonnet-5-5` for lowest TTFT (Sonnet 5.5 `disabled` -> 400 and `between_tools` alternative appear only in the bundled claude-api skill, not a page I fetched). Query the Models API `capabilities.thinking.types` instead.
- Measured TTFT/latency numbers per model (docs give only relative labels).
- Hebrew quality or Hebrew token inflation for any model.
- Batch API mechanics (only its pricing and rate-limit rows were read); `eager_input_streaming` details; strict-tool-use page; Usage tier credit-deposit thresholds (not shown on the rate-limits page).

## Links
- https://platform.claude.com/docs/en/about-claude/models/overview
- https://platform.claude.com/docs/en/about-claude/pricing
- https://platform.claude.com/docs/en/about-claude/model-deprecations
- https://platform.claude.com/docs/en/build-with-claude/structured-outputs
- https://platform.claude.com/docs/en/build-with-claude/prompt-caching
- https://platform.claude.com/docs/en/agents-and-tools/tool-use/define-tools
- https://platform.claude.com/docs/en/agents-and-tools/tool-use/parallel-tool-use
- https://platform.claude.com/docs/en/build-with-claude/streaming
- https://platform.claude.com/docs/en/build-with-claude/token-counting
- https://platform.claude.com/docs/en/api/rate-limits
- https://platform.claude.com/docs/en/api/errors
- https://platform.claude.com/docs/en/api/handle-errors
- https://platform.claude.com/docs/en/cli-sdks-libraries/sdks/python
- https://platform.claude.com/docs/en/build-with-claude/multilingual-support
- https://pypi.org/project/anthropic/
