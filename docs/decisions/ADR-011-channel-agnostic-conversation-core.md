# ADR-011: Channel-agnostic conversation core; voice is a channel adapter

## Status

Accepted, 27 November 2026; the M3 voice line superseded by ADR-021 (WhatsApp first, voice at M4; adds the asynchronous channel shape)

## Context

M1 and M2 deliver a text receptionist; voice arrives at M3 and is paid. v1.0 sketched the
LiveKit runtime as the home of call behaviour, which would put conversation logic in a separate
process with its own tests, and would make text simulation (a must-have before voice) a second
implementation of the same behaviour. The review keeps "text simulation before voice".

## Decision

- The receptionist is a conversation core inside `apps/api`, in the `receptionist` module.
  It takes a conversation identifier and an inbound turn (text, plus channel metadata) and
  returns the reply and any resulting events. It owns conversation state, the pinned snapshot
  (ADR-005), the tool loop (ADR-007) and the escalation rules.
- The core knows nothing about audio, telephone numbers, web sockets or chat widgets. Channels
  are adapters that translate to and from the core's turn interface:
  - M1-M2: web text chat and the simulation runner call the core directly.
  - M3: `apps/voice-agent` (LiveKit Agents) handles audio, speech-to-text, text-to-speech,
    turn-taking and barge-in, and calls the core's authenticated API for each turn.
- Channel-specific rendering (for example shorter spoken replies, reading out numbers) is a
  channel setting passed to the core, not a fork of its logic.
- The voice runtime holds no business rules and has no database access.

## Consequences

Good:

- One behaviour to test: scenarios run in text give a good signal for the voice channel.
- Adding a channel (for example WhatsApp, after M3) is an adapter, not a rewrite.
- Simulation, playground and production exercise the same code path.

Bad:

- Voice latency pays for an extra hop to the API per turn; whether this fits the latency budget
  is to be confirmed in M3 and may force streaming or a different split.
- Text-tested behaviour does not cover speech problems (misheard names, interruptions); voice
  needs its own evaluation (ADR-015).
- Voice frameworks expect to own the model call; fitting the core into that shape needs
  verification at M3.

## Alternatives considered

- **Put conversation logic in the voice runtime.** Duplicates logic for text and voice; hard to test.
- **Separate service per channel.** Contradicts ADR-001.
- **Text-only product.** Not the goal; voice is the product's differentiator.

## Revisit when

The M3 latency measurement shows the per-turn API hop breaks the agreed latency budget, or a channel
needs behaviour the turn interface cannot express (for example partial-utterance handling).
