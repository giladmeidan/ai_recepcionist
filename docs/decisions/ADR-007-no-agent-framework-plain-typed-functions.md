# ADR-007: No agent framework: plain typed functions over `LLMPort` (LangGraph deferred)

## Status

Accepted, 27 November 2026

T231, 12 December 2026 (ADR-035, proposed): the trigger in "Revisit when" was tested against the Setup Agent v2 flow and is **not met**: the v2 turn keeps no state between calls except database rows, so it needs no hand-written checkpoint-and-resume. LangGraph is not adopted; this ADR is confirmed, not superseded.

## Context

v1.0 proposed LangGraph for bounded agent state machines. The flows we actually need are small and
mostly linear: extract structured facts from a message, extract proposals from a page, choose the
next interview question, run a receptionist turn with a few tools. State already lives in Postgres
(ADR-004, ADR-006), and application code owns authority, so a framework's checkpointing would
duplicate our own state. A framework also adds a dependency that coding agents must learn and that
can change under us (review fix 3).

## Decision

- Each AI capability is an ordinary typed Python function: Pydantic input, Pydantic output, calls
  `LLMPort` with a schema-constrained output request.
- The receptionist turn is an explicit, bounded loop in the `receptionist` module: call the model,
  validate any requested tool call, execute it through `tools`, feed the result back, with a hard
  limit on iterations and a defined fallback when the limit or a provider error is hit.
- Control flow, state transitions and permission checks are plain code, not model decisions.
- Prompts live in version-controlled files with a version identifier recorded in `llm_calls`.
- No agent or orchestration framework dependency is added without a new ADR.

## Consequences

Good:

- Easy to read, debug, unit-test and replay (ADR-013); control flow is visible in code.
- No framework lock-in and no extra concepts for agents to misuse.
- State persistence is one mechanism: database rows.

Bad:

- We write our own loop, retry and tool-call plumbing, and may re-implement what a framework offers.
- Pausing a flow mid-way and resuming it needs hand-written state handling.
- Less ecosystem tooling for tracing and visualisation.

## Alternatives considered

- **LangGraph.** Useful for checkpointed branching, but not needed by the M0-M2 flows.
- **Provider agent SDKs.** Would tie orchestration to one provider, against ADR-008.
- **Generic "agent" class hierarchy.** Abstraction without a proven second use.

## Revisit when

A flow needs branching with checkpoints and resumption that plain code makes awkward, for example
when a third flow requires hand-written checkpoint-and-resume logic that duplicates the first two.
