# ADR-015: Voice provider selection gate at M3; free-tier sanity check earlier

## Status

Accepted, 27 November 2026; the gate's timing superseded by ADR-021 (voice is M4; the optional early check is dropped)

## Context

Hebrew support in a provider's language table is not proof of acceptable quality on Israeli phone
calls. v1.0 made a paid, phone-based benchmark a mandatory first phase, which blocked all product
work behind vendor procurement. The review splits it (fix 6) and specifies the telephony path
(fix 11): the business keeps its number and sets conditional forwarding (no answer, busy) to a
platform-provisioned Israeli number; human handoff dials the owner's mobile, and if unanswered the
receptionist takes a message.

## Decision

1. **Early sanity check (optional, about one day).** At the end of the M1 walking skeleton, wire
   a browser-microphone prototype through a voice runtime using free tiers only, with no phone
   number, to check that Hebrew speech in and out is plausible. It decides nothing about
   vendors and its code is disposable.
2. **Selection gate at the start of M3.** No STT, TTS or telephony vendor is adopted until a
   benchmark passes. The corpus is consented Hebrew utterances covering names, dates, addresses,
   prices, numbers, mixed Hebrew and English, noisy audio and interruptions. At least two STT and
   two TTS candidates run on the same recordings through `STTPort` and `TTSPort`. Candidates are
   named at M3 (v1.0 suggested Deepgram, Azure Speech and Google Cloud TTS; their Hebrew support
   is to be confirmed at M3).
3. **Measures.** Word error rate, accuracy of names and numbers, end-to-end latency, barge-in
   behaviour, naturalness (human review), and cost per completed call.
4. **Telephony procurement and a test call through the real Israeli route** (provisioning,
   forwarding, caller ID, transfer, recording behaviour) happen in M3 as part of the same gate.
5. The pre-M3 LLM comparison (ADR-008) uses the same Hebrew eval set and is reported together.

## Consequences

Good:

- Product work (M1-M2) is not blocked by voice vendors, and no paid service is used before M3.
- Vendor choice rests on measured Israeli Hebrew, and ports keep the choice reversible.
- The early check lowers the risk of discovering at M3 that Hebrew voice is unusable.

Bad:

- Free tiers may not represent paid quality or telephone audio, so the early check can mislead
  in either direction.
- The M3 schedule depends on provider access and number provisioning that cannot be verified now.
- Building a consented recording corpus is real work with privacy implications.

## Alternatives considered

- **Mandatory paid benchmark first (v1.0).** Delays all product progress.
- **Pick vendors by documentation.** Contradicts the Hebrew-quality lesson above.
- **Skip the early check.** Saves a day, leaves the biggest product risk unprobed until M3.

## Revisit when

The early check shows Hebrew speech is not viable on free tiers (then plan the benchmark sooner),
or at M3 start, when candidates and pricing are re-checked.
