# ui

Shared frontend components: shadcn/ui on Tailwind 4, imported by `apps/web` as `@aibos/ui`, in the
owner's light navy-and-cobalt look (T216, ADR-029). Every component is server-safe unless it says
otherwise, has no text of its own (labels come in as props, from the app's message files), uses
logical sides only, keeps the global focus outline, and gives a thumb 44 px where it is interactive.
A test sits beside each one. The rules of the look, every token's value and role, and when to use which
component: [`docs/design-system.md`](../../docs/design-system.md).

## Actions

- `button.tsx`: `Button` and `buttonVariants` (shadcn `radix-nova`, copied by hand and adapted).
  44 px tall at every width, 10 px radius, weight 500. Variants: `default` (also `primary`: solid
  navy, white text, darker navy on hover and press), `secondary` (white, hairline, grey on hover),
  `outline` (no fill, hairline), `ghost` (no fill, no border; the tertiary action), `destructive` (red
  text on no fill, soft red on hover; never white on solid red), `link` (cobalt, underlined on hover).
  Sizes: `default`, `sm` (32 px to see, a 44 px tap area), `icon` (44 px square; its type requires
  `aria-label` or `aria-labelledby`). `loading`: a spinner over the label (it stops under reduced
  motion), `aria-busy`, disabled; the label stays, transparent, so the width and the name stay.
  `buttonVariants` gives the same look to a link; wrap it in `cn(...)` so a class you add wins.

## Fields

- `input.tsx`: `Input`, 44 px, white, the control edge (`border-input`, 3:1) darkening on hover, an
  invalid field (`aria-invalid`) turns its border red, 16 px text on phones so iOS does not zoom.
  `startIcon` / `endIcon`: decorative icons (`aria-hidden`, the pointer passes through) with logical
  padding; `endAction`: a real control at the end (the password field's show button, 44 px). With a
  slot the input sits in a wrapper (`containerClassName`) that takes the input's `dir`, so an email
  field (`dir="ltr"`) has its icon at its own start.
- `select.tsx`: `Select`, a native `<select>` in the same box, the platform arrow replaced by a
  chevron at the logical end. It follows a new `defaultValue` (React does not). `containerClassName`
  styles its wrapper.
- `textarea.tsx`: `Textarea`, the same box, growing with its text from about three lines.
- `field-box.ts`: the box the three share.
- `label.tsx`: `Label`, a plain `<label>` (no Radix): 13 px, the foreground colour, weight 500. Tie
  it to its field with `htmlFor`.
- `field.tsx`: `FieldHint` (13 px, secondary) and `FieldError` (danger colour, weight 500, an icon at
  the start). Both need an `id` for the field's `aria-describedby`. `FieldError` may stay in the page
  empty (no icon, no room) so it is a live region before it is filled; the caller sets its `role`.

## Choices

- `checkbox.tsx`: `Checkbox`, the platform's box in navy (`accent-primary`, the colour of a
  selection in the mockup; cobalt is for links and focus) inside a 44 px label that names it;
  `indeterminate` for "some of them".
- `radio.tsx`: `Radio`, the same for a radio. Group radios by `name` in a `<fieldset>`.
- `switch.tsx`: `Switch`, a native checkbox with `role="switch"`, drawn as a track (grey off, navy on)
  and a white thumb placed by `inset-inline-start`, so it moves toward the end of the line in
  Hebrew and in English alike.
- `segmented-control.tsx`: `SegmentedControl`, two to four exclusive choices as one control (the
  sign-in mockup): a named `radiogroup` of native radios, so it works without script. 44 px segments,
  the chosen one navy with white text and semibold. `defaultValue`, or `value` + `onValueChange`.

## Surfaces and messages

- `card.tsx`: `Card`, white, hairline, 12 px radius, the faintest shadow, 20 px padding;
  `variant="panel"` is the raised sign-in panel (20 px radius, the large shadow, more padding).
  `cn` merges, so `className="p-8"` replaces the padding.
- `badge.tsx`: `Badge` (also `StatusPill`): 22 px, 12 px text, 6 px corners (soft rectangles like
  the controls; pass `rounded-full` for a round count). Tones `neutral`, `brand`, `success` (cobalt,
  no green; `check` adds a check mark that tells it from `brand`), `warning`, `danger`; `icon` slot.
- `alert.tsx`: `Alert`, a box across the content. Tones `info`, `success`, `warning`, `danger`, each
  a soft fill with an icon at the start; `title` and body slots, `actions` at the end (under the
  text on a phone). The caller passes the role: `status` for news after an action, `alert` for an
  error that needs attention now, none for a message that is part of the page when it loads.
- `empty-state.tsx`: `EmptyState`, an icon tile, a title (`h2`, or `titleAs`), a line, an action.
- `skeleton.tsx`: `Skeleton`, a muted shape that pulses when motion is allowed, `aria-hidden`.
- `page-header.tsx`: `PageHeader`, the screen's `h1` (at the `h1` step; `titleProps` for an id or a
  ref), a line under it, the actions at the end; they wrap under the title on a phone.
- `icons.tsx`: the stroke icons two or more screens draw (T221): `ChevronForwardIcon` (mirrors in
  RTL), `ChevronDownIcon`, `GlobeIcon`, `EnvelopeIcon`, `LockIcon`, `EyeIcon`, `EyeOffIcon`,
  `ChatIcon`, `FlaskIcon`, `InfoIcon`, `CheckIcon`, and `StrokeIcon`, the same frame for an icon one screen draws
  itself. 16 px unless a class says otherwise (`CheckIcon` takes its slot's size), decorative.

## Navigation and overlays

- `tabs.tsx`: `TabsList` (a `<nav>` that needs `aria-label`, holding a `<ul>`) and `TabLink` (an
  `<a>`, or the caller's link with `asChild`; `current` sets `aria-current="page"`). The current tab
  is navy with a cobalt line under it. The row scrolls sideways on a phone; the page does not.
- `dialog.tsx` (`"use client"`): `Dialog`, the platform's `<dialog>` opened with `showModal()`
  (focus kept inside, the page inert, Escape closes it and calls `onClose`, the focus goes back to the
  opener); controlled by `open`. White, 12 px radius, the medium shadow, the `--overlay` scrim. Title
  (`h2`, its name), description, body, actions at the end; `data-autofocus` marks where the focus
  starts. `ConfirmDialog`: cancel and confirm, the confirm `primary` or `destructive` (then the focus
  starts on cancel), `loading` while the action runs: the dialog is then `busy` (Escape does not
  close it; the focus stays on the dialog). Opening, Escape and the focus return need a browser: the first screen that uses it proves them in its e2e spec.
- `brand.tsx`: `BrandMark` (two slanted facets, navy and cobalt, joined by a light cobalt step into one
  mark, never mirrored; `tone="dark"` for a navy surface) and `BrandLogo` (the mark and the product name
  passed in, `lang="en"`, the lockup `dir="ltr"` so the mark is left of the name in Hebrew too).

Documented only, not built (no screen needs them yet): toast, drawer, tooltip, pagination, date and
time inputs.

## Theme and helpers

- `src/lib/utils.ts`: `cn`, which merges Tailwind classes (`px-2 px-4` gives `px-4`) and knows the
  design's own steps (`text-small`, `rounded-panel`, `duration-fast`, `z-modal` ...).
- `src/styles/globals.css`: the theme tokens of the light design: colours (the only file where a hex
  value may be written; `src/styles/tokens.test.ts` pins every value and the contrast of every text
  pair), the type scale, radii, shadows, motion, layers, the font stacks, `color-scheme: light`, and
  the one global `:focus-visible` rule (2 px cobalt outline, 2 px offset). A component must not
  remove that outline (`outline-none`, `outline-hidden`) or draw a ring instead; a test in `apps/web`
  fails on it. The web app imports it after `@import "tailwindcss"` and points `@source` at `src`, so
  these classes get generated.
- `components.json`: `rtl: true`, so `shadcn add <component>` writes logical classes. Run the CLI
  from this folder, then check what it changed outside the package.

Do not use physical direction classes or properties (`ml-`, `pr-`, `left-`, `text-left`,
`margin-left`...): a test in `apps/web` scans this package too. The "no hard-coded text" lint rule
covers `src/**/*.tsx` here as well; see the limits listed in `apps/web/README.md`.

```sh
pnpm --filter @aibos/ui test
pnpm --filter @aibos/ui typecheck
```
