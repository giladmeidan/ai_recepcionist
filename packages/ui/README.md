# ui

Shared frontend components: shadcn/ui on Tailwind 4, imported by `apps/web` as `@aibos/ui`.

- `src/components/button.tsx`: the shadcn `radix-nova` Button, copied from the shadcn registry by
  hand and adapted: logical padding, 44 px tall on phones (compact from the `sm` breakpoint), and a
  full-strength focus ring (about 6:1 on white). `buttonVariants` gives the same look to a link;
  wrap it in `cn(...)` so a class you add wins over the base classes.
- `src/components/input.tsx`, `label.tsx`: the shadcn `radix-nova` Input (same 44 px phone height and
  full-strength focus ring as the Button, 16 px text on phones so iOS does not zoom) and a plain
  `<label>` (no Radix dependency; tie it to its field with `htmlFor`).
- `src/lib/utils.ts`: `cn`, which merges Tailwind classes (`px-2 px-4` gives `px-4`).
- `src/styles/globals.css`: the theme tokens (neutral colours, radius). The web app imports it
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
