# ADR-029: A light navy-and-cobalt design language replaces "dark only"

## Status

Accepted, 8 December 2026 (owner decisions 1 to 5 of the redesign plan, `docs/plan/redesign-plan.md`; built in T216).
Replaces the owner's decision "dark only" of 29 November 2026 (T063, `docs/design/README.md`, "V1 soft charcoal").

## Context

The owner asked on 2026-12-08 for a product-wide redesign after their sign-in mockup
(`tasks/evidence/T216/reference-sign-in.webp`): a light, premium, architectural and editorial enterprise look in white,
cool neutrals, navy and cobalt, with no green. The dark charcoal-and-emerald look of T063 was fixed by guards
(`tokens.test.ts` pinned `color-scheme: dark`; `design-rules.test.ts` allowed weights 400 and 500 only) and by the IBM
Plex fonts. Every screen reads colour through token classes (`bg-card`, `text-muted-foreground`), so the look can change
centrally; but the change is wide (every screen, the logo, the favicon) and expensive to reverse once T217 to T220 have
restyled the screens on it.

## Decision

1. **Light theme only.** `packages/ui/src/styles/globals.css` defines one light palette, `color-scheme: light`, still
   the only file with hex values (the static `apps/web/src/app/icon.svg` aside). No dark theme and no
   `prefers-color-scheme` switch; a dark theme would be its own board row.
2. **Roles of colour.** White and cool neutrals dominate. Navy (`primary`) carries hierarchy and the primary action;
   cobalt (`brand`, `ring`) is for links, focus, the active state and the brand. No gradients and no colourful
   backgrounds as default styling.
3. **Success without green.** Success is the cobalt soft fill with a check icon. Warning (amber) and danger (red) are
   text on their soft fill, never a solid fill with white text. `design-rules.test.ts` refuses `green` and `emerald`.
4. **Type.** Inter for Latin and Heebo for Hebrew (Heebo also covers Latin), IBM Plex Mono for technical details, all
   through `next/font/google`. Weights 400, 500 and 600; 700 only for the editorial display heading, through the
   `text-display` token, never by a `font-bold` class.
5. **Logo.** Two slanted rounded facets, navy and cobalt: `BrandMark` (symbol) and `BrandLogo` (symbol and the product
   name from the locale files) in `packages/ui`, with a light and a dark-surface tone, and as the favicon. The product
   name does not change. The mark is never mirrored in right-to-left pages.
6. **Source of truth.** `docs/design-system.md` describes the look as built; the Claude Design canvas
   (`docs/design/README.md`) keeps deciding layout, hierarchy and patterns, not colours, fonts or weights.

## Consequences

Good:

- One coherent identity across every screen, closer to what an enterprise buyer expects.
- Screens re-colour without edits because the shadcn token names are kept; the kit carries the rest.

Bad:

- The canvas no longer matches the product's look; every screen's look is re-done by T217 to T220, and links written
  as `text-primary` are navy instead of cobalt until their screen task.
- A control's edge meets 3:1 against white, which is heavier than the mockup's hairline inputs.
- Heebo and Inter are two font families to load instead of two Plex cuts of one family; the build still needs
  network for `next/font/google` (`docs/process/gotchas.md`).
- Success and info share the cobalt pair, so a success is told apart by its icon and words, not its colour.

## Alternatives considered

- **Keep dark and add a light theme beside it.** Two palettes to test, contrast-check and keep in step, for no user
  who asked for dark.
- **Green success.** The conventional cue, refused by the owner's "no green anywhere".
- **IBM Plex kept.** Consistent with the old look, but not the mockup's geometric Latin; Heebo is the Hebrew face the
  references already listed as the alternative.

## Revisit when

The owner asks for a dark mode, a customer-facing surface (WhatsApp web chat, a booking page) needs its own brand, or
a measured accessibility finding (for example the cobalt success read as info) makes a separate success colour
necessary.
