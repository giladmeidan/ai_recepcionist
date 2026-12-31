# Design system

The look of AI Business OS as it is built (T216, ADR-029). **This file is the source of truth for colour, type,
weight, shape, elevation and motion.** The Claude Design canvas (`docs/design/README.md`) still decides the layout,
hierarchy and patterns of the screens it draws, not their colours, fonts or weights. When this file and the code
disagree, the code is what ships: fix this file in the same pull request.

Where things live:

| What | File |
|---|---|
| Tokens (the only file with hex colours) | `packages/ui/src/styles/globals.css` |
| Token values and every contrast pair, pinned | `packages/ui/src/styles/tokens.test.ts` |
| Components (the kit) | `packages/ui/src/components/`, exported by `packages/ui/src/index.ts` (`@aibos/ui`) |
| Fonts | `apps/web/src/app/fonts.ts` |
| Frames (sidebar, header, sign-in frame, error views) | `apps/web/src/components/` |
| Favicon | `apps/web/src/app/icon.svg` |
| Guards | `apps/web/src/design-rules.test.ts`, `apps/web/src/physical-classes.test.ts`, `apps/web/src/frames.test.ts` |

## 1. Philosophy

Light, editorial, architectural. Hebrew first, right to left.

- **White and cool neutrals dominate.** The page is a cool grey ground (`bg-background`), content sits on white
  panels (`bg-card`) with a 1 px hairline (`border-border`). Colour is the exception, not the surface.
- **Navy is hierarchy and the primary action** (`primary`): the main button, the chosen segment, the current tab's
  text, the current sidebar item's text, the business tile.
- **Cobalt is links, focus, the active state and the brand** (`brand`, `ring`): the focus outline, the current tab's
  underline, the sidebar's current-item bar, link buttons, the logo's second facet.
- **No green anywhere**, success included: success is the cobalt pair with a check mark (ADR-029 decision 3).
- **No gradients, no colourful backgrounds** as default styling. Elevation is a hairline and a soft, cool shadow.
  The one exception is the subscription banner at the top of "חיוב ומנוי" (T459, the owner's approval 2026-12-17):
  tokens only, `from-primary via-brand-hover to-brand`, navy at the start of the line (`rtl:bg-linear-to-l
  ltr:bg-linear-to-r`), white text, `rounded-2xl`, `shadow-md`. It is the page's one anchor; no other surface takes a
  gradient or a coloured background without the owner's word.
- **Restraint in status colour.** Warning (amber) and danger (red) are text on their own soft fill, never white text
  on a solid amber or red fill.
- **Quiet type.** Weights 400, 500 and 600; 700 only for the editorial display heading.

## 2. Colour

Every colour is a CSS variable in `:root` mapped to a Tailwind colour in `@theme inline`, so `--card` is `bg-card`,
`text-card`, `border-card`, `fill-card` and so on. The shadcn names are kept, so a screen written against them
re-coloured without edits. Light only: `color-scheme: light`, no `.dark` class, no `prefers-color-scheme`.

### Palette

| Token | Value | Role |
|---|---|---|
| `background` | `#F7F8FA` | The page ground |
| `foreground` | `#101828` | Body text and headings |
| `card`, `popover` | `#FFFFFF` | Panels, cards, fields, the header, the sidebar, a dialog |
| `card-foreground`, `popover-foreground` | `#101828` | Text on them |
| `secondary` | `#F0F2F5` | A soft fill: hover of quiet buttons and nav items, the segmented control's track |
| `secondary-foreground` | `#101828` | Text on it |
| `muted` | `#E8EBF0` | A stronger soft fill: pressed state, the neutral badge, a skeleton |
| `muted-foreground` | `#5B6577` | Secondary text: descriptions, hints, labels of quiet items, placeholders |
| `subtle-foreground` | `#98A2B3` | Disabled text only (below 4.5:1 on purpose; never for readable text) |
| `primary` | `#14284B` | Navy: the primary action, hierarchy, a selection |
| `primary-hover` | `#1E3A6B` | Hover of the primary action |
| `primary-active` | `#0B1A33` | Press of the primary action |
| `primary-foreground` | `#FFFFFF` | Text on navy |
| `brand` | `#245BDB` | Cobalt: links, the active marker, the brand |
| `brand-hover` | `#1D4BB8` | Hover of a cobalt link |
| `brand-light` | `#4679E8` | The logo's step, and its facet on a navy surface. Decorative only, never text |
| `brand-foreground` | `#FFFFFF` | Text on cobalt |
| `accent` | `#EAF0FD` | The soft cobalt fill: the current sidebar item, the current account link, the brand badge, an empty state's icon tile |
| `accent-foreground` | `#1D4BB8` | Text on it |
| `accent-border` | `#BFD0F7` | The cobalt tint: the info and success alert edge, text selection, the sign-in drawing's glass |
| `accent-faint` | `#F4F7FE` | The faintest cobalt: the info alert's fill |
| `success`, `info` | `#1D4BB8` | Cobalt (no green). Success always also has a check mark |
| `success-soft`, `info-soft` | `#EAF0FD` | Their soft fill |
| `warning` | `#B54708` | Amber text and icons |
| `warning-soft` | `#FFFAEB` | Its soft fill |
| `destructive` | `#B42318` | Danger red text and icons; the danger button's text |
| `destructive-soft` | `#FEF3F2` | Its soft fill |
| `border` | `#E4E7EC` | Every hairline (`*` gets `border-border` in the base layer) |
| `input` | `#878FA0` | A control's edge: the box of a field, the switch's off track (3:1, WCAG 1.4.11) |
| `ring` | `#245BDB` | The focus outline (the brand cobalt) |
| `overlay` | `rgba(16, 24, 40, 0.45)` | The scrim behind a dialog (`backdrop:bg-overlay`) |

### Contrast, measured

`tokens.test.ts` computes the WCAG 2.x ratio of every pair below from the pinned values and fails under 4.5:1 for
text (and an icon that carries meaning) or 3:1 for a control's edge and the ring. The values printed by its last
test (`pnpm --filter @aibos/ui exec vitest run src/styles/tokens.test.ts -t prints --silent=false`):

| Text on fill | Ratio |
|---|---|
| foreground on background / card / secondary / muted | 16.70 / 17.75 / 15.82 / 14.85 |
| foreground on accent / accent-faint / accent-border | 15.53 / 16.55 / 11.48 |
| foreground on success-soft (= info-soft) / warning-soft / destructive-soft (an Alert's body) | 15.53 / 17.01 / 16.32 |
| muted-foreground on background / card / secondary / muted / accent-faint | 5.53 / 5.88 / 5.24 / 4.92 / 5.48 |
| primary on background / card / accent / accent-faint | 13.77 / 14.64 / 12.81 / 13.65 |
| primary-hover on background / card | 10.55 / 11.21 |
| primary-foreground on primary / primary-hover / primary-active | 14.64 / 11.21 / 17.36 |
| brand on background / card / accent / accent-faint | 5.50 / 5.84 / 5.11 / 5.45 |
| brand-hover on background / card | 7.18 / 7.63 |
| brand-foreground on brand / brand-hover | 5.84 / 7.63 |
| accent-foreground on accent / accent-faint / card | 6.68 / 7.12 / 7.63 |
| success (= info) on its soft fill / card / background / accent | 6.68 / 7.63 / 7.18 / 6.68 |
| warning on warning-soft / card / background | 5.20 / 5.43 / 5.11 |
| destructive on destructive-soft / card / background | 6.05 / 6.57 / 6.19 |

| Edge on fill (3:1) | Ratio |
|---|---|
| ring on background / card | 5.50 / 5.84 |
| input on background / card | 3.06 / 3.25 |

`subtle-foreground` on a card is 2.58:1, and the test checks it stays below 4.5:1 so nobody mistakes it for a text
colour.

## 3. Type

**Fonts** (`apps/web/src/app/fonts.ts`, all through `next/font/google`, served from our own host):

- **Inter** for Latin, subset `latin`, weights 400, 500, 600, 700. No fallback face (`fallback: []`,
  `adjustFontFallback: false`): Inter's faces have no Hebrew in their `unicode-range`, so a Hebrew letter passes over
  Inter to Heebo (`docs/references/web-i18n-rtl.md` explains the Turbopack trap).
- **Heebo** for Hebrew (it also covers Latin), subsets `hebrew` and `latin`, weights 400, 500, 600, 700.
- **IBM Plex Mono** for technical details (ids, tool calls), weights 400 and 500: `font-mono`.
- `--font-sans: var(--font-inter), var(--font-heebo), ui-sans-serif, system-ui, sans-serif`. The body has `font-sans`.

**Weights.** 400 (`font-normal`), 500 (`font-medium`: buttons, labels, the current nav item, badges), 600
(`font-semibold`: headings through the scale, alert titles, the chosen segment, overlines, the logo's name). 700 only
through `text-display`; `font-bold` and heavier (and anything below 400) fail `design-rules.test.ts`.

**Scale** (each `text-*` class sets size, line height, weight and letter spacing together):

| Class | Size | Line height | Weight | Tracking | Use |
|---|---|---|---|---|---|
| `text-display` | 44 px (2.75rem) | 1.15 | 700 | -0.02em | The editorial headline of the sign-in frame. The only 700 |
| `text-h1` | 28 px (1.75rem) | 1.25 | 600 | -0.01em | A page title (`PageHeader`, and every screen's `h1`) |
| `text-h2` | 20 px (1.25rem) | 1.35 | 600 | -0.005em | A section or dialog title |
| `text-h3` | 16 px (1rem) | 1.5 | 600 | 0 | A card or empty-state title |
| `text-body` | 16 px | 1.6 | 400 | 0 | Body text where it must be explicit |
| `text-small` | 13 px (0.8125rem) | 1.5 | 400 | 0 | Labels, hints, field errors, a small button |
| `text-caption` | 12 px (0.75rem) | 1.5 | 400 | 0 | Badges, the sidebar's city line, meta |
| `text-overline` | 12 px | 1.4 | 600 | 0.06em (0 in Hebrew) | Group names in the sidebar (with `uppercase`, which Hebrew ignores; the tracking is reset by `:lang(he)`) |

Tailwind's own `text-sm` (14 px) is the size of controls, nav items, tabs and alert text; `text-base` (16 px) of a
field on a phone (so iOS does not zoom on focus; `sm:text-sm` from 640 px).

**Hebrew line height.** The body has `leading-[1.6]`: multi-line Hebrew reads best near 1.6. The scale's body step
has the same.

**Mixed direction.** Numbers, phone numbers, times, URLs and Latin names inside Hebrew go in `<bdi>` or get
`dir="ltr"` on the value (section 9).

## 4. Spacing

Tailwind's 4 px scale (`p-1` = 4 px, `p-4` = 16 px), nothing custom. The steps the frames and the kit use:

| Where | Classes | px |
|---|---|---|
| Header row | `min-h-16 px-4 py-2.5 sm:px-6` | 64 tall, 16 then 24 at the sides |
| Header pages' column | `max-w-3xl px-4 py-10 sm:px-6` | 768 wide, 40 above and below |
| A business's column (beside the sidebar) | `max-w-300 px-4 py-8 sm:px-6 md:px-10` | 1200 wide, 16 / 24 / 40 at the sides |
| Sidebar | `px-4` on a phone, `md:px-3.5 md:pt-5`, groups `gap-5`, items `gap-px` | 14 at the sides, 20 between groups |
| Card | `p-5` | 20 |
| Panel card (sign-in) | `p-6 sm:p-10` | 24, then 40 |
| Alert | `p-4`, `gap-3` | 16 |
| Dialog | `p-6`, actions `mt-6` | 24 |
| Button | `px-4.5` (default), `px-3` (`sm`) | 18, 12 |
| Field | `px-3`, `ps-10` / `pe-10` with an icon | 12, 40 |
| Sign-in frame | `gap-10`, `lg:gap-12 lg:px-8`, `xl:gap-16 xl:px-12` | 40 / 48 / 64 between columns; 32, then 48 at the sides |

Between cards in a list: `gap-4` to `gap-5` (16 to 20 px); between page sections about 32 px (`mt-8`).

## 5. Radius

| Class | Value | Use |
|---|---|---|
| `rounded-sm` | 4 px | Progress bars, small chips |
| `rounded-md` | 6 px | Badges, skeletons |
| `rounded-lg` | 10 px | Controls: buttons, fields, segments, nav items, the business tile |
| `rounded-tile` | 10 px | Icon tiles (the empty state) |
| `rounded-xl` | 12 px | Cards, alerts, dialogs, the sidebar's business block |
| `rounded-2xl` | 16 px | A large card |
| `rounded-panel` | 20 px | The raised sign-in panel (`Card variant="panel"`) |
| `rounded-full` | | The switch, a round count badge |

The old `--radius` arithmetic is gone (pinned by `tokens.test.ts`); `rounded-[min(...)]` clamps are refused by
`design-rules.test.ts`.

## 6. Elevation

Cool-tinted shadows (the foreground navy-black, never pure black), always subtle:

| Class | Value | Use |
|---|---|---|
| `shadow-xs` | `0 1px 2px rgba(16, 24, 40, 0.05)` | A card, the primary and secondary buttons, the switch's thumb |
| `shadow-sm` | `0 1px 3px rgba(16, 24, 40, 0.08), 0 1px 2px rgba(16, 24, 40, 0.04)` | Defined; not used by the kit yet |
| `shadow-md` | `0 4px 12px -2px rgba(16, 24, 40, 0.08), 0 2px 4px -2px rgba(16, 24, 40, 0.04)` | A dialog, the sidebar's phone menu |
| `shadow-lg` | `0 16px 40px -8px rgba(20, 40, 75, 0.14), 0 4px 12px -4px rgba(16, 24, 40, 0.06)` | The sign-in panel, a sticky bar over content (the Brain's bulk bar) |

Most surfaces need only the hairline. A shadow says "this is above something".

## 7. Motion

| Token | Class | Value |
|---|---|---|
| `--duration-fast` | `duration-fast` | 120 ms |
| `--duration-base` | `duration-base` | 180 ms |
| `--duration-slow` | `duration-slow` | 280 ms |
| `--ease-standard` | `ease-standard` | `cubic-bezier(0.2, 0, 0, 1)`: state changes |
| `--ease-enter` | `ease-enter` | `cubic-bezier(0, 0, 0.2, 1)`: something appearing |
| `--ease-exit` | `ease-exit` | `cubic-bezier(0.4, 0, 1, 1)`: something leaving |

- A transition lists its properties: `transition-[color,background-color,border-color]`, never `transition`,
  `transition-colors` or `transition-all`, which also animate `outline-color` and make the focus ring fade in from
  the text colour (`design-rules.test.ts` refuses them). Buttons, fields and tabs use Tailwind's default duration;
  the switch uses `duration-base ease-standard`.
- Spinners and skeletons animate only under `motion-safe:`.
- **Reduced motion:** under `prefers-reduced-motion: reduce` the base layer sets every animation and transition to
  0.01 ms (near zero, so `transitionend` still fires) with `!important`, so no class can turn motion back on.

## 8. Layers

| Token | Class | Value | Use |
|---|---|---|---|
| `--z-sticky` | `z-sticky` | 10 | A sticky bar over the content (the Brain's bulk bar), a sticky table column |
| `--z-dropdown` | `z-dropdown` | 20 | The sidebar's phone menu |
| `--z-overlay` | `z-overlay` | 30 | A scrim of its own: the sidebar on a phone, with its menu's scrim |
| `--z-modal` | `z-modal` | 40 | A dialog (it is in the top layer anyway; the class names it) |
| `--z-toast` | `z-toast` | 50 | A toast (not built) |

Use these names, never a number.

## 9. Breakpoints and responsive rules

Tailwind's defaults, no custom ones: `sm` 640, `md` 768, `lg` 1024, `xl` 1280, `2xl` 1536 px. Design and check at
**390 px** (a phone) and **1440 px** (a laptop).

- **`md` (768):** the sidebar switches from a bar above the page with a menu to a 232 px column on the start side.
- **`lg` (1024):** the sign-in frame becomes two columns (the editorial text appears).
- **`xl` (1280):** the sign-in frame's drawing appears beside the panel.
- **`sm` (640):** fields drop from 16 px to 14 px text; the panel card's padding grows; the header's sides grow.
- No horizontal scroll at any width (`document.documentElement.scrollWidth <= innerWidth`). A wide table scrolls
  inside its own box; a tab row scrolls on its own or wraps (`TabsList`, `wrap`).
- Every tap target is at least 44 px on a phone (buttons, fields, segments, choices and nav items are 44 px; the
  `sm` button has an invisible 44 px tap layer).
- Groups of actions wrap (`flex-wrap`) instead of shrinking; a `PageHeader`'s actions go under the title.

## 10. Right to left

- **`dir` comes from the locale**, on `<html>` (`[locale]/layout.tsx`): `rtl` for Hebrew (the default), `ltr` for
  English. Never set direction by hand on a page.
- **Logical classes only:** `ms-`, `me-`, `ps-`, `pe-`, `start-`, `end-`, `inset-inline-*`, `border-s`, `border-e`,
  `rounded-s`, `text-start`, `text-end`. Physical ones (`ml-`, `pr-`, `left-`, `text-left`, `margin-left`, `float-left`
  and their CSS forms) fail `physical-classes.test.ts`, which scans `apps/web/src` and `packages/ui/src`.
- **User content in `<bdi>`:** a business name, a city, a file name. A block of it keeps the page's direction.
- **LTR fields keep `dir="ltr"`:** email, password, a website address, a phone number; `Input` puts its icon at the
  start of the field's own direction (the envelope on the left of an email field in Hebrew). A field with an
  `endAction` (the password's eye) keeps its slots in the page's direction instead: the eye is at the end of the line
  in both languages (the left in Hebrew, as in the owner's mockup) and the lock at its start (T221).
- **Icons:** an icon that points along the line mirrors in RTL with `rtl:-scale-x-100` (a "next" chevron, as in
  `link-row.tsx`). An icon that does not point does not mirror: a chevron pointing down (the `Select`), a check, a
  globe, the menu icon. **The logo never mirrors** (no transform, no `rtl:` class in `brand.tsx`).
- **The switch's thumb** moves by `inset-inline-start`, so it travels toward the end of the line in both directions
  with no `rtl:` variant.

## 11. The logo

`packages/ui/src/components/brand.tsx`, server-safe:

- `BrandMark`: two slanted, rounded parallelograms, navy at the upper left (`fill-primary`) and cobalt at the lower
  right (`fill-brand`), offset, joined where they overlap in height by a light cobalt step (`fill-brand-light`) along
  the same slant, so they read as one Z-like mark; the two outer corners are rounder. Props: `size` (px, default
  24), `tone`, `className`. Decorative (`aria-hidden`).
- `BrandLogo`: the mark and the product name, passed in by the caller from the locale files (`Header.productName`),
  in a `lang="en"` span, 16 px semibold, `gap-2.5`. The lockup is `dir="ltr"`: the mark is left of the name on a
  Hebrew page too (the mockup); the lockup itself still sits at the start. Props: `name`, `size`, `tone`, `className`.
- `tone="light"` (default) for a light surface; `tone="dark"` for a navy one: white (`fill-primary-foreground`), the
  light cobalt (`fill-brand-light`) and a cobalt step (`fill-brand`).
- Never mirrored, never recoloured by hand, never in a gradient.
- **Favicon** `apps/web/src/app/icon.svg` (Next's file convention): the same three shapes. A static image, so it is
  the one file besides the token file with hex values (`#14284b`, `#245bdb`, the step `#4679e8`; on a dark browser
  tab the dark tone's white, `#4679e8` and `#245bdb`).
  `global-error.tsx` links it itself, because Next does not add it to the client error page.

```tsx
import { BrandLogo } from "@aibos/ui";
<BrandLogo name={t("productName")} size={28} />
```

## 12. Components

Every kit component: no text of its own (labels come in as props from `messages/{he,en}.json`), logical sides only,
the global focus outline kept, 44 px where it is interactive, server-safe unless marked `"use client"`, a test beside
it. Import from `@aibos/ui`. **Focus** for all of them is the one global rule: a 2 px solid `ring` outline, 2 px
offset, on `:focus-visible` (it shows in forced-colours mode). Nothing may remove it (`outline-none`,
`outline-hidden`, `outline-0`) or replace it with a `ring-*` box shadow; the one exception is the heading
`error-view.tsx` focuses by script.

### Button (`button.tsx`)

| Variant | Look | Hover / press |
|---|---|---|
| `default`, `primary` (the same) | Solid navy, white text, `shadow-xs` | `primary-hover` / `primary-active` |
| `secondary` | White, hairline, foreground text, `shadow-xs` | `secondary` / `muted` |
| `outline` | No fill, hairline | `secondary` / `muted` |
| `ghost` | No fill, no border, secondary text: the tertiary action | `secondary` fill, foreground text |
| `destructive` | Red text, red hairline at 30 %, no fill | `destructive-soft` fill |
| `link` | Cobalt text, no box | `brand-hover`, underlined |

- **Sizes:** `default` 44 px (`h-11`), `sm` 32 px to see with a 44 px tap layer (`after:`), `icon` 44 px square (its
  type requires `aria-label` or `aria-labelledby`). 10 px radius, 14 px weight 500 text, 16 px icons.
- **States:** press moves down 1 px (`active:translate-y-px`); disabled at 50 % opacity, no pointer; `loading` shows a
  spinner over the label (kept transparent, so the width and the accessible name stay), sets `aria-busy` and
  disables the button, at full colour.
- `buttonVariants({ variant, size })` gives a link the same look; wrap it in `cn(...)` so an added class wins.
- **One primary per view.** The other actions are secondary, outline or ghost.

```tsx
<Button loading={saving}>{t("save")}</Button>
<Button variant="secondary" onClick={back}>{t("back")}</Button>
<Button size="icon" variant="ghost" aria-label={t("close")}><CloseIcon /></Button>
<a href={href} className={cn(buttonVariants({ variant: "secondary" }))}>{t("retry")}</a>
```

### Fields: Input, Select, Textarea, Label, FieldHint, FieldError

- **The box** (`field-box.ts`): white, `border-input` (3:1), 10 px radius, 16 px text on a phone and 14 px from
  `sm`. Hover darkens the edge to `muted-foreground`; disabled 50 %; invalid (`aria-invalid`) turns the edge red and
  keeps it red under the pointer. No ring of its own: focus is the global outline.
- **`Input`**: 44 px. `startIcon` / `endIcon` are decorative (`aria-hidden`, the pointer passes through); `endAction`
  is a real control at the end (a 44 px button, such as "show password"). With a slot the input is wrapped in a
  `relative` box (`containerClassName`) that takes the input's `dir`; with an `endAction` the box keeps the page's
  direction (an action is read with the page) and the input is padded the same on both sides (`px-11`).
- **`Select`**: a native `<select>` in the same box, 44 px, with a chevron at the logical end (`end-3`), no
  mirroring. A new `defaultValue` remounts it.
- **`Textarea`**: the same box, from 88 px (`min-h-22`), growing with its text (`field-sizing-content`).
- **`Label`**: 13 px, foreground, weight 500; tie it with `htmlFor`.
- **`FieldHint`** (13 px, secondary) and **`FieldError`** (13 px, danger, weight 500, an icon at the start so it is
  not told by colour alone). Both need an `id` for the field's `aria-describedby`. An empty `FieldError` takes no room
  and can wait in the page as a live region; the caller sets its `role`.

```tsx
<Label htmlFor="email">{t("email")}</Label>
<Input id="email" type="email" dir="ltr" aria-invalid={!!error} aria-describedby="email-error" />
<FieldError id="email-error" role="alert">{error}</FieldError>
```

### Choices: Checkbox, Radio, Switch, SegmentedControl

- **`Checkbox`**, **`Radio`**: the platform's own 18 px control, chosen in navy (`accent-primary`), inside a 44 px
  label that names it (`choice-label.ts`); disabled 50 %. `Checkbox` has `indeterminate`. Radios share a `name` in a
  `<fieldset>` with a `<legend>`.
- **`Switch`**: a native checkbox with `role="switch"`, drawn as a 40 x 24 track (`bg-input` off, navy on, darker on
  hover) and a white thumb that moves by `inset-inline-start` (`duration-base ease-standard`). Transparent borders, so
  it still reads in forced-colours mode.
- **`SegmentedControl`** (two to four exclusive choices, like "password / code by email"): a named `radiogroup` of
  native radios, so it works without script. A `secondary` track with a hairline, 44 px segments; the chosen one navy
  with white text **and** semibold (not colour alone). Each radio covers its segment, so the focus outline rings the
  segment. `defaultValue`, or `value` + `onValueChange`. Name it with `aria-label` or `aria-labelledby`.

```tsx
<SegmentedControl name="method" aria-label={t("method")} defaultValue="password"
  options={[{ value: "password", label: t("password") }, { value: "code", label: t("code") }]} />
```

### Card (`card.tsx`)

- `default`: white, hairline, 12 px radius, `shadow-xs`, 20 px padding.
- `variant="panel"`: the raised sign-in panel: 20 px radius (`rounded-panel`), `shadow-lg`, 24 px then 40 px padding.
- `cn` merges, so `className="p-8"` replaces the padding.

### Badge / StatusPill (`badge.tsx`)

- 22 px tall, 12 px weight 500 text, 6 px corners (soft rectangles, like the controls; `rounded-full` for a round
  count). Text in its tone's colour on its soft fill.
- Tones: `neutral` (`muted`), `brand` (`accent`), `success` (cobalt; pass `check` for the check mark that tells it
  from `brand`), `warning`, `danger`. `icon` slot for any other decorative icon.
- `StatusPill` is the same component by the screens' name.

```tsx
<Badge tone="success" check>{t("approved")}</Badge>
<StatusPill tone="warning">{t("needsChecking")}</StatusPill>
```

### Alert (`alert.tsx`)

- A box across the content: 12 px radius, a hairline of its tone, 16 px padding, an icon at the start, a `title`
  (weight 600, in the tone's colour; `info`'s title is foreground) and a body in the foreground colour; `actions` at
  the end, under the text on a phone.
- Tones: `info` (`accent-faint` fill, cobalt icon), `success` (`accent` fill, cobalt check), `warning`, `danger`.
  `icon` replaces the tone's icon; `null` draws none.
- **The role is the caller's:** `role="status"` for news after an action, `role="alert"` for an error that needs
  attention now, none for a message that is part of the page when it loads (a draft banner). A live region must be
  in the page before it is filled.

```tsx
<Alert tone="danger" actions={<a href={href} className={cn(buttonVariants({ variant: "secondary" }))}>{t("retry")}</a>}>
  <p role="alert">{t("loadError")}</p>
</Alert>
```

### Tabs (`tabs.tsx`)

- `TabsList`: a `<nav>` (requires `aria-label`) with a `<ul>` and a hairline under it; on a phone the row scrolls
  sideways on its own (`overflow-x-auto overscroll-x-contain`). With `wrap` the row wraps instead: a tab that does not
  fit goes to the next line whole, its label never broken, and nothing scrolls. Use `wrap` where the tabs carry counts
  and would not fit a phone or a tablet beside the sidebar (the Brain's four tabs). `listClassName` styles the `<ul>`.
- `TabLink`: 44 px, 14 px weight 500, secondary text; hover shows a hairline under it; `current` sets
  `aria-current="page"`, navy text and a 2 px cobalt line under it. An `<a>`, or the caller's link with `asChild`.
- Tabs are links (a page or a `?view=`), so back, reload and a shared link land on the same tab.

### Dialog and ConfirmDialog (`dialog.tsx`, `"use client"`)

- The platform's `<dialog>` with `showModal()`: focus kept inside, the page inert, Escape closes it and calls
  `onClose`, the focus goes back to the opener. Controlled by `open`.
- White, 12 px radius, `shadow-md`, 24 px padding, at most 448 px wide (`max-w-md`) and 16 px from a phone's edges;
  the `overlay` scrim behind. Title `h2` at `text-h2` (the dialog's name), an optional description, a body, actions
  at the end. `data-autofocus` marks where the focus starts.
- `ConfirmDialog`: cancel (secondary) and confirm (`primary` or `destructive`; for a destructive one the focus
  starts on cancel), `loading` while the action runs. While loading the dialog is `busy`: Escape does not close it
  (its `cancel` is prevented; if the browser closes it anyway it opens again), and the focus the disabled buttons
  lose stays on the dialog itself.
- Not yet proven in a browser: the first screen that uses it proves opening, Escape, a busy Escape and the focus
  return in its e2e.

### EmptyState (`empty-state.tsx`)

An icon in a 48 px soft cobalt tile (`rounded-tile bg-accent text-brand`), a title at `text-h3` (`h2` by default,
`titleAs` for `h3` or `p`), a line in secondary text, and the action, centred.

### Skeleton (`skeleton.tsx`)

A `muted` shape with 6 px corners that pulses only under `motion-safe:`; `aria-hidden`. The loading region says it is
loading itself (`aria-busy` or a status line). Give it the size of what it stands for.

### Icons (`icons.tsx`)

- One style: a 16 px grid, a 1.5 px round stroke in the text colour (`currentColor`), decorative (`aria-hidden`; the
  text beside an icon says what it means). 16 px (`size-4`) unless a class says otherwise.
- **Shared** (every stroke icon that two or more screens draw, T221): `ChevronForwardIcon` (a submit's chevron, a row
  that opens a page; the only one that mirrors in RTL), `ChevronDownIcon` (a select, a fold), `GlobeIcon` (the
  language switch), `EnvelopeIcon`, `LockIcon`, `EyeIcon`, `EyeOffIcon` (the sign-in fields), `ChatIcon` (the setup
  agent), `FlaskIcon` (the playground), `InfoIcon` (the "sent" cue) and `CheckIcon` (which takes its slot's size, as in a `Badge`).
- An icon one screen draws itself (the sidebar's tiles and database, the code step's key) uses `StrokeIcon`, the
  same frame, in that screen's file. When a second screen needs it, it moves to the kit.

### PageHeader (`page-header.tsx`)

The screen's `h1` at `text-h1`, a line under it in secondary text (`max-w-prose`), the actions at the end; on a phone
the actions wrap under the title. `titleProps` reach the heading (an id, a ref, `tabIndex={-1}`). The primary action is
the last of the actions.

```tsx
<PageHeader title={t("title")} description={t("lead")} actions={<Button>{t("publish")}</Button>} />
```

## 13. The frames

Every page has exactly one frame (`frames.test.ts`).

### Sidebar (`app-sidebar.tsx`, `sidebar-items.tsx`; every page of one business)

- **From `md`:** a white column of 232 px (`md:w-58`) on the start side, a hairline on its end side, as tall as the
  page (it stretches in the layout's row); its content is a window-tall box that is sticky (`md:sticky md:top-0
  md:h-dvh`, scrolling on its own if taller), so the white and the hairline reach the foot of a long page (T221). Top: `BrandLogo`; the business
  in a block on the page ground with a hairline (`md:rounded-xl md:border md:bg-background`): a 36 px navy tile with
  its first letter (decorative) and the name and city (or category) in `<bdi>`, and under a hairline the link "כל
  העסקים" (13 px, muted).
- **Pages:** the daily ones first, with a 16 px stroke icon and no heading, 38 px rows; then two groups, each a list
  named by a quiet label (12 px, weight 500, muted; not a heading element), no icons, 32 px rows, the text starting where
  the label does. Rows are 1 px apart, 20 px between groups. At the foot, pushed down and under a hairline: the account
  (person), the language (globe) and sign-out (door with an arrow, mirrored right-to-left), 36 px, muted.
- **Items:** 10 px radius, 14 px text; 44 px tall on a phone. Inactive: foreground text, `secondary` fill on hover.
  **Current** (`aria-current="page"`): navy text, weight 500, on the `accent` fill, with a 3 px cobalt bar on its start
  edge. A waiting count is a round warning `Badge` at the item's end, with a screen-reader sentence.
- **On a phone** (below `md`): a white bar above the page: the logo and a ghost "תפריט" button (`aria-expanded`,
  `aria-controls`), the business under them with "כל העסקים" at the end of its line. The menu opens as a white panel under
  the bar, over the page (`z-dropdown`, `shadow-md`), in the same order: the daily pages one a line, the two groups in two
  columns, the foot one row with no icons. The page under it is dimmed by the `overlay`
  scrim (the nav is in `z-overlay` on a phone; its bar and the panel paint above the scrim). A press on the scrim
  closes it, so does the focus moving outside the nav (Tab past the last item), and Escape wherever the focus is,
  which also gives the focus back to the button.
- **Moving to another page** (T371, `business-navigation.tsx`): only the page is fetched. At once the pressed item is the current
  one and `PageLoading` (a title, a line and two cards in skeletons, with "טוען…" for a screen reader) stands, after 150 ms, in the page's
  place; on a phone the menu closes. Pressing the page one is on loads it whole, and so do Back and forward to another page. After a move the sidebar asks `menu/route.ts`
  for its badges and the diary's entries. No `loading.tsx` goes under `businesses/[id]`: a 404 there would answer 200.

### Header (`header-frame.tsx`, `app-shell.tsx`; every other page)

- A white bar (`bg-card`) with a hairline under it, its row as wide as the column (`max-w-3xl`), at least 64 px:
  `BrandLogo` at the start, the end group at the end. Below it the centred column on the page ground.
- Signed out: the language switch alone. Signed in (`account="link"` or `"current"`): "החשבון שלי", "התנתקות" and the
  switch, all ghost buttons; on `/account` the link is current: navy on the `accent` fill. At 390 px the group wraps,
  whole, to a second row.
- **Language switch** (`locale-switch.tsx`): a ghost button with a decorative globe and the other language's name in
  that language (`lang`, `hrefLang`).

### Sign-in frame (`auth-frame.tsx`; T217: sign-in, sign-up, forgot, reset and the signed-out home)

- **Self-contained:** `<AuthFrame>{panel content}</AuthFrame>`. The frame draws the logo, the language switch, the
  editorial text (`AuthEditorial`) and the panel (`Card variant="panel"`, at most 480 px); a page gives only what is
  inside the panel: `AuthHeading` (a 40 px `BrandMark`, the page's `h1`, a muted line), the form, then a foot
  sentence (no hairline, as in the mockup). Fields carry a leading stroke icon; the password field's show/hide is an icon button
  inside the field; the sign-in way is a `SegmentedControl`; every submit is full width with a chevron at its end.
- **From `lg`:** the logo (28 px) and the switch on one row; two columns: the editorial one (a `text-display`
  headline as a `<p>`, its second line in cobalt, a muted lead, a 48 x 2 px cobalt rule) and the panel. The editorial
  column is at least about 27rem wide, so the Hebrew headline stays on two lines.
- **Fits the first screen:** from `lg` the tallest panel (sign-in) fits a 1440 x 780 window with no scroll: an 84 px
  header, the panel's `lg:py-6` and tight inner spacing, 24 px under the row. Check this when adding anything to a panel.
- **Ground (the one exception to "no gradients", the owner's mockup):** a wash from `background` to a soft blue
  (`accent` mixed with `secondary`) at the end edge, with a white haze behind the panel; theme colours only, mirrored in RTL.
- **From `xl`:** the row widens to `max-w-360` in three columns (28rem, the 30rem panel, `1fr`). An architectural
  drawing (a curved glass building seen from below: white slabs and blue glass ribbons with mullions, a white wing and
  a darker glass tower at the top; soft gradients of theme colours mixed with `color-mix`, no image, no hex) stands at the end edge: from the window's edge
  to 6rem behind the panel's end edge, so the panel overlaps it by 6rem. A soft white arc with a hairline rises from
  the bottom start corner. Both are SVG, decorative, mirrored in RTL. (The drawing's width uses a `--frame`
  variable: a nested `min()` inside the arbitrary `calc()` crashes lightningcss.)
- **Below `lg`:** one column, the logo and switch, the panel, then the editorial text condensed under it (centred,
  `text-h1`, no rule, no drawing): the form comes first.

### Error views

- `error-view.tsx` (the `[locale]` error page and `global-error.tsx`): `role="alert"`, the heading focused by script,
  the retry as the primary button, the way home as a secondary link (a full page load).
- `business-load-error.tsx`: the page's title, then a `danger` Alert with the retry (secondary) at its end; the live
  region is the paragraph inside.
- `submit-button.tsx`: a server action's submit button; `aria-busy` and the pending label while it runs, at full
  colour; the button keeps the width of the longer label.

## 14. Usage rules

- **Card or open layout.** A card groups one thing that is read or acted on as a whole (a source, a setting, a
  summary). A list of many like items is a list or a table on one card, with hairlines between rows, not a card per
  row. A page's lead text, headings and a single form sit on the page ground, not in a card. Do not nest cards.
- **Table or list.** A table when items are compared across the same columns (facts with value, source and status);
  a list when each item is read on its own. A wide table scrolls inside its card on a phone.
- **One primary action per view.** The main thing to do is the navy button; the rest are secondary, outline, ghost
  or links. A destructive action is the red-text button and asks first (`ConfirmDialog tone="destructive"`).
- **Status by Badge, with words and, where colours repeat, an icon.** Success and info share cobalt, so a success
  badge has `check`; never tell a state by colour alone.
- **Alert roles** as in section 12: `status` after an action, `alert` for what needs attention now, none for a
  message that is part of the page.
- **Links** in running text are cobalt (`text-brand`, `buttonVariants({ variant: "link" })`), the link back above a
  page's title included (`back-link.ts`). Navy text (`text-primary`) is a selection, not a link: the current sidebar
  item, the current account link, the current step.
- **Every screen** has its empty, loading and error states (`EmptyState`, `Skeleton`, `Alert`).

## 15. Documented, not built

No screen needs these yet. The first task that needs one builds it in `packages/ui` with a test, in this look, and
adds it here:

- **Toast:** a white card with a hairline and `shadow-md`, an icon in its tone, at the bottom end of the window on
  `z-toast`, `role="status"`, gone after a few seconds but never the only place a result is told.
- **Drawer:** a white panel from the end edge (`end-0`) on `z-modal` with the `overlay` scrim, on `<dialog>` like
  `Dialog`; full width on a phone.
- **Tooltip:** a navy (`bg-primary text-primary-foreground`) caption, 12 px, 6 px corners, on hover and focus, never
  the only label of a control.
- **Pagination:** ghost 44 px buttons with the numbers, the current one `aria-current="page"` on the `accent` fill;
  previous and next chevrons mirror in RTL.
- **Date and time inputs:** the native inputs in the field box, `dir="ltr"` on the value, the business's time zone.

## 16. Adding a token or a component

1. **A token** goes in `packages/ui/src/styles/globals.css` only: the value in `:root`, its Tailwind name in
   `@theme inline`. Add it to `tokens.test.ts` (its value, and every text or edge pair it is drawn in). A new class
   step (type, radius, duration, ease, z) also goes into `cn`'s config in `packages/ui/src/lib/utils.ts`, or
   tailwind-merge will drop it. Then add it to this file.
2. **A component** goes in `packages/ui/src/components/` with a test beside it (variants, states, logical classes,
   44 px, no focus removal), exported from `src/index.ts`, described in `packages/ui/README.md` and here. A screen
   task does not add one: it asks the orchestrator (redesign plan).
3. **The guards** fail the build on a broken rule:
   - `packages/ui/src/styles/tokens.test.ts`: every value, the mapping, the scale, radii, shadows, motion, layers,
     light only, no gradient, the focus and reduced-motion rules, every contrast pair.
   - `apps/web/src/design-rules.test.ts` (scans `apps/web/src` and `packages/ui/src`, not tests or comments): no hex
     outside the token file; weights 400-600 only; no `emerald` or `green`; no removed or faked focus ring; no
     transition of the outline colour; no arbitrary radius clamp.
   - `apps/web/src/physical-classes.test.ts`: no physical direction class or property.
   - `apps/web/src/frames.test.ts`: every page has exactly one frame.
