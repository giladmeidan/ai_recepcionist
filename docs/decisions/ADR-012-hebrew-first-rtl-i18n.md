# ADR-012: Hebrew-first: RTL and i18n from the first screen

## Status

Accepted, 27 November 2026

## Context

The first customers are Israeli salons, and the owner interviews and customer conversations are in
Hebrew. Retrofitting right-to-left layout and string externalisation after screens exist is
expensive: every margin, icon, table and form is affected, and hard-coded strings spread quickly
when coding agents generate UI. The review makes this a requirement from the first screen (fix 12).

## Decision

- Web app locales are Hebrew (`he`, right-to-left, default) and English (`en`), using `next-intl`.
  The root layout sets `lang` and `dir` from the active locale.
- No user-facing string is hard-coded in components. All text comes from message files, and a
  lint or test check fails the build on hard-coded literals in UI code.
- Layout uses logical properties (start/end, not left/right) in Tailwind and CSS. shadcn/ui
  components are adapted to be direction-safe when added.
- Dates, numbers and currency are formatted through locale-aware helpers. Business time zone is
  explicit per business (default for Israel: Asia/Jerusalem); server time is never assumed.
- UI language and business content language are separate. Brain content (service names,
  policies) is stored in the language the owner wrote it; it is not auto-translated.
- Mixed-direction text (Hebrew with English names, numbers, phone numbers) is covered by
  component tests and a visual check on each new screen.
- Every new screen is reviewed in both locales before merge.

## Consequences

Good:

- No later RTL rewrite; the first demo already looks right to Israeli users.
- English remains available for the owner, for development and for non-Hebrew documentation.
- Externalised strings make prompts and UI wording easy to review.

Bad:

- Each screen costs a little more: two message files and RTL checks.
- Component libraries and third-party widgets may have imperfect RTL support, needing patches.
- Bidirectional text bugs (punctuation, mixed numbers) are subtle and need visual checks.
- Business content in one language can leave English users with Hebrew data in the UI.

## Alternatives considered

- **Build in English, add Hebrew later.** Cheaper now, expensive layout and text debt later.
- **Hebrew only.** Faster, but the owner and agents also work in English and tests are easier to read.
- **Machine-translate Brain content.** Risks changing prices and policies; rejected for facts.

## Revisit when

A third locale is requested, or a measured share of users need business content translated.
