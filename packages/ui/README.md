# ui

Shared frontend components: shadcn/ui on Tailwind 4, imported by `apps/web` as `@aibos/ui`.

- `src/components/button.tsx`: the shadcn `radix-nova` Button, copied from the shadcn registry by
  hand and made direction-safe (logical padding). `buttonVariants` gives the same look to a link.
- `src/lib/utils.ts`: `cn`, which merges Tailwind classes (`px-2 px-4` gives `px-4`).
- `src/styles/globals.css`: the theme tokens (neutral colours, radius). The web app imports it
  after `@import "tailwindcss"` and points `@source` at `src`, so these classes get generated.
- `components.json`: `rtl: true`, so `shadcn add <component>` writes logical classes. Run the CLI
  from this folder, then check what it changed outside the package.

No component here may contain user-facing text; text comes from the app's message files. Do not
use physical direction classes (`ml-`, `pr-`, `left-`, `text-left`...): a test in `apps/web` scans
this package too.

```sh
pnpm --filter @aibos/ui test
pnpm --filter @aibos/ui typecheck
```
