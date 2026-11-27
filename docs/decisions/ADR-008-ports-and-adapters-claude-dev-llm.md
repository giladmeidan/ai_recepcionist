# ADR-008: Ports and adapters for every external provider; Claude as the development LLM

## Status

Accepted, 27 November 2026

## Context

The product depends on providers that will change: LLM, speech, telephony, storage, calendar.
Hebrew quality in particular is unproven for every candidate, and v1.0 already says to choose
providers by evaluation, not by language-support tables. The owner chose Claude (Anthropic API) as
the development LLM and wants LLM usage to be the only paid service before M3 (review owner
decisions, fixes 3 and 10).

## Decision

- Business logic depends on port interfaces, never on provider SDKs. Now: `LLMPort`, `StoragePort`,
  `JobQueuePort`, `CalendarPort`. At M3: `STTPort`, `TTSPort`, `TelephonyPort`.
- Each port has a first real adapter and a fake used in tests (see the ports table in
  `docs/architecture/overview.md`). Adapters live in the module that owns the integration, and
  only adapter code imports provider SDKs.
- `LLMPort` supports schema-constrained outputs, tool-call requests and optional caching hints.
  The first adapter calls Claude through the Anthropic API.
- Every LLM call is recorded in `llm_calls`: provider, model, model version, prompt version,
  input and output tokens, cost, latency, outcome and the business and conversation it belongs to.
- Before M3, the same Hebrew eval set is run against at least two LLM candidates through
  `LLMPort`. The production model is chosen from that result (ADR-013 describes the eval method).
  Candidates beyond Claude are to be confirmed in Phase 0/M3.
- Provider capabilities are declared by the adapter; code does not assume that every provider
  supports every operation.

## Consequences

Good:

- Swapping or adding a provider touches one adapter and its tests.
- Tests run without network access or cost, using fakes.
- Cost, latency and model versions are comparable across providers from day one.

Bad:

- Ports can leak: a feature one provider has and another lacks (caching, tool-call formats) forces
  either optional capabilities or a lowest-common-denominator interface.
- Each port is extra code and a fake to maintain.
- Developing against Claude may bias prompts toward its behaviour; the second-candidate eval is
  the check.

## Alternatives considered

- **Call provider SDKs directly.** Faster at first; switching later touches the whole codebase.
- **A generic gateway library over all LLMs.** Another dependency whose behaviour we do not control.
- **Keep OpenAI as in v1.0.** Superseded by the owner's choice of Claude for development.

## Revisit when

The pre-M3 eval picks a different production LLM, or a port needs more than two adapter-specific
exceptions to its contract.
