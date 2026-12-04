# ui

Shared frontend components: shadcn/ui on Tailwind 4, imported by `apps/web` as `@aibos/ui`.

- `src/components/button.tsx`: the shadcn `radix-nova` Button, copied from the shadcn registry by
  hand and adapted: logical padding, restyled to the owner's design (44 px tall at every width,
  variants `default` (emerald), `secondary`, `outline`, `ghost`, `destructive`, `link`, sizes
  `default`, `sm` 32 px and `icon`). It has no focus classes: the global rule draws the ring. `buttonVariants` gives the same look to a link;
  wrap it in `cn(...)` so a class you add wins over the base classes.
- `src/components/input.tsx`, `label.tsx`: the shadcn `radix-nova` Input (44 px at every width, the page-ground
  fill, an invalid field turns its border red, 16 px text on phones so iOS does not zoom) and a plain
  `<label>` (13 px, secondary text; no Radix dependency; tie it to its field with `htmlFor`).
- `src/components/select.tsx`, `textarea.tsx`: the same box on a native `<select>` (it follows a new `defaultValue`,
  which React does not do) and a text area that grows with its text.
- `src/components/checkbox.tsx`: the platform's own checkbox in the accent colour, inside a label of 44 px that
  names it (or give it an `aria-label`); `indeterminate` for "some of them".
- `src/components/card.tsx`: the design's card, a `div` with `data-slot="card"` (12 px radius, 1 px border, `card` fill, 20 px padding). No subcomponents; pass `className` to change the padding (`cn` merges, so `p-8` replaces `p-5`).
- `src/lib/utils.ts`: `cn`, which merges Tailwind classes (`px-2 px-4` gives `px-4`) and knows the
  design's own steps (`text-small`, `rounded-tile`).
- `src/styles/globals.css`: the theme tokens of the owner's dark design: colours (the only file
  where a hex value may be written; `src/styles/tokens.test.ts` pins every value and the contrast
  of every text pair), radii, the 13 px `text-small` step, the font stacks, `color-scheme: dark`
  (dark only, no light theme) and the one global `:focus-visible` rule (2 px emerald outline, 2 px
  offset). A component must not remove that outline (`outline-none`, `outline-hidden`) or draw a
  ring instead; a test in `apps/web` fails on it. The web app imports it
  after `@import "tailwindcss"` and points `@source` at `src`, so these classes get generated.
- `components.json`: `rtl: true`, so `shadcn add <component>` writes logical classes. Run the CLI
  from this folder, then check what it changed outside the package.

No component here may contain user-facing text; text comes from the app's message files. Do not
use physical direction classes or properties (`ml-`, `pr-`, `left-`, `text-left`, `margin-left`...):
a test in `apps/web` scans this package too. The "no hard-coded text" lint rule covers `src/**/*.tsx`
here as well; see the limits listed in `apps/web/README.md`.

```sh
pnpm --filter @aibos/ui test
pnpm --filter @aibos/ui typecheck
```
