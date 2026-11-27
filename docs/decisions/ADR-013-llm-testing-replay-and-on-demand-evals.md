# ADR-013: LLM testing: replayed recordings in CI, real-model evals on demand

## Status

Accepted, 27 November 2026

## Context

LLM calls are slow, cost money and are not deterministic. CI must be fast, free and reliable, yet
the product's quality depends on real model behaviour in Hebrew. v1.0 requires an eval dataset
before prompt tuning and assertions on tool calls and final state rather than transcript
similarity (sections 4.9, 11.2). The review adds that the LLM itself is chosen by evaluation (fix 10).

## Decision

Two separate test modes, both going through `LLMPort`:

1. **Replay (CI, default).** A recording adapter stores each real call's request key (model,
   prompt version, messages, schema, parameters) and response. A replay adapter returns the stored
   response for a matching key and fails the test with a clear "recording missing" error otherwise.
   Recordings are version-controlled test fixtures. CI never calls a real LLM and needs no API key.
2. **Real-model evals (on demand).** A command (and manually triggered workflow) runs the eval
   set against real models. It records results with provider, model, version, tokens and cost
   (ADR-008), compares against a stored baseline, and can refresh recordings. It is run by the
   owner or an agent when prompts, schemas, models or snapshots change, and before M3.

Eval cases live in `packages/eval-datasets`, versioned, and assert on tool calls, final state,
abstentions and escalations, and groundedness against the snapshot. Hebrew cases, including names,
prices and code-switching, are mandatory. Generated simulation scenarios (review fix 13) reuse
the same harness.

Deterministic code (validators, permission checks, tools) is tested conventionally, without any LLM.

## Consequences

Good:

- CI is fast, free and deterministic; most regressions in plumbing are caught without spending money.
- Real behaviour is still measured, with cost visible per run.
- The same harness serves prompt tuning, model comparison and generated scenarios.

Bad:

- Any prompt or schema change invalidates recordings, so changes need a re-record step and
  generate large fixture diffs that are hard to review.
- Replay proves the code handles a recorded answer, not that the model still produces it; stale
  recordings can give false confidence.
- On-demand evals can be forgotten; a missed run lets a regression through.
- Fixtures may contain business text and must not contain real customer data.

## Alternatives considered

- **Real LLM calls in CI.** Slow, costly and flaky.
- **Hand-written mocks only.** Do not reflect real output shape or Hebrew behaviour.
- **LLM-as-judge for all grading.** Useful later; assertions on tools and state come first.

## Revisit when

Recording churn costs more than it saves (for example most PRs need a re-record), or the owner
accepts a small paid nightly eval run in CI.
