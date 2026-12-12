# ADR-009: Snapshot-in-context instead of semantic retrieval (pgvector deferred)

## Status

Accepted, 27 November 2026

T101, 2 December 2026 (ADR-022): the size recorded at publish is `size_chars`, the document's length in characters, refused over 60,000, not a token count: an exact count needs a model provider call, which `snapshots` may not make. T105 compares it with the real input tokens in `llm_calls` and corrects the number.

T105, 3 December 2026, measured on Haiku 5.5 (recorded in `tests/integration/cassettes/receptionist/`): the demo salon's document is 9,819 characters, and the whole prompt around it (our rules, the tools, the document, one short question) is 7,667 tokens. That is at most 0.79 tokens per document character, with the fixed part counted in. So a document at the limit of 60,000 characters is about 47,000 tokens, under the 100,000 tokens where Haiku's price is five times higher ([pricing](https://platform.claude.com/docs/en/about-claude/pricing), read on 2026-12-01; the numbers are in `modules/llm/budget.py`). **The limit stays 60,000 characters.** From the second question on, 7,481 of the tokens were read from the cache.

T231, 12 December 2026 (ADR-035, proposed): Setup Agent v2 may get one read-only tool, `search_sources`, a plain substring search over the owner's own uploaded and read pages (`documents`), run in the owner's session, 3 excerpts of at most 400 characters, built only on the owner's yes. It does not reverse this ADR: it is not retrieval over chunks for the receptionist, it adds no table, embedding or index, and the receptionist still answers from its pinned snapshot. The setup agent has no snapshot yet, which is why it needs to look at sources at all.

## Context

v1.0 planned semantic retrieval over `document_chunks` with pgvector. A small salon's approved
Brain (services, prices, hours, policies, FAQs) is a few thousand tokens. Retrieval over so little
text adds failure modes (a relevant fact is not retrieved), an embedding pipeline, and
Hebrew-embedding quality questions, in exchange for nothing. The review defers it (fix 8).
The pgvector extension is available in Supabase local, so deferring does not close the door.

## Decision

- The receptionist loads the whole pinned snapshot (ADR-005) into the model context on each turn,
  using the provider's prompt caching where `LLMPort` reports it as available.
- Operational facts (prices, hours, durations) are answered from structured snapshot sections.
  Availability and appointment state come from live systems through tools, never from text.
- No `document_chunks` table, embeddings, vector index or pgvector use in M0-M2.
- Raw extracted document text is still stored with its source, for provenance and for re-extraction.
- The compiled snapshot has a size measurement (tokens) recorded at publish time and a hard
  publish-time limit chosen in M1, so an oversized Brain is reported rather than silently truncated.

## Consequences

Good:

- No retrieval pipeline to build, tune or evaluate; answers cannot miss a fact for lack of a retrieved chunk.
- Simpler grounding: everything the model may say is in one inspectable document.
- Cost is predictable per turn and reduced by caching, if available (to be confirmed in Phase 0).

Bad:

- Per-turn latency and cost grow with snapshot size; very large businesses will hit the limit.
- Long, narrative documents (for example full policy PDFs) must be summarised into the Brain,
  which loses detail.
- Putting everything in context does not make the model use it correctly; evals still decide that.

## Alternatives considered

- **pgvector retrieval from the start.** Premature for the data size and adds Hebrew-embedding risk.
- **Keyword search over chunks.** Same pipeline cost, little benefit at this size.
- **Separate vector database.** Another service with no justification.

## Revisit when

A real business's compiled snapshot exceeds an initial threshold of 30,000 tokens (adjustable
after M1 measurement), or evals show answer accuracy falling as snapshot size grows.
