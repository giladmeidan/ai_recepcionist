# Redesign plan: one design language for the whole product

Owner request, 2026-12-08: replace the dark charcoal-and-emerald look ("V1 soft charcoal") with a light, premium
enterprise identity in navy and cobalt, after the owner's sign-in mockup (`tasks/evidence/T216/reference-sign-in.webp`),
and apply it to every screen. A visual redesign only: no API, auth, routing, validation, state or business rule changes.
Tasks T216 to T221 on the board, section "Upgrades and additions".

## Owner decisions (2026-12-08)

1. **Light theme, navy and cobalt.** Replaces the decision "dark only" of 2026-11-29. White and cool neutrals dominate,
   navy carries hierarchy and the primary action, cobalt is for links, focus, the active state and the brand. No green
   anywhere, success included (decision 5). No gradients by default, no colourful backgrounds.
2. **The canvas keeps layout, not look.** The Claude Design canvas (`docs/design/README.md`) still decides layout,
   hierarchy and patterns of the screens it draws; its colours, fonts and weights are replaced by
   `docs/design-system.md`, which describes what is built and becomes the source of truth for look.
3. **Type:** Inter (Latin) and Heebo (Hebrew), IBM Plex Mono for technical details, all through `next/font/google`
   as today. Weights 400, 500, 600; 700 only for the editorial display heading.
4. **Logo:** the two slanted facets of the mockup (navy and cobalt), as a symbol and as symbol plus the product name
   from the locale files, on light and dark surfaces, and as the favicon. The product name does not change.
5. **Success without green** (orchestrator's call, the owner may reverse it): success is the cobalt soft fill with a
   check icon. Warning amber and danger red stay, restrained (text on a soft fill, never a solid fill with white text).
6. **New wording is marked for the owner** like every other string (`.claude/rules/web.md`): the editorial headline
   ("Your Business. Powered by AI." and its Hebrew draft) and any new label.

## Audit (2026-12-08, `main` at ee34eae)

- **Web:** Next.js 16 App Router, Tailwind v4, next-intl (`he` default, `en`), 16 routes under `apps/web/src/app/[locale]`:
  home, sign-in, sign-up, forgot-password, reset-password, auth callback, account, businesses list, create business,
  business dashboard, setup agent, playground, Brain (`details`, its section, entry, new entry and suggestion pages).
- **Styling:** one token file, `packages/ui/src/styles/globals.css` (the only file with hex values), mapped into Tailwind
  by `@theme inline`. Screens use token classes (`bg-card`, `text-muted-foreground`), so the colour swap is central.
- **Guards that pin the old look** and change in T216: `packages/ui/src/styles/tokens.test.ts` (every value and contrast
  pair), `apps/web/src/design-rules.test.ts` (no hex, weights 400/500 only, focus ring kept), `apps/web/src/app/fonts.test.ts`.
  `physical-classes.test.ts` (logical classes only, RTL) stays as it is.
- **Shared kit** (`packages/ui`): Button, Card, Checkbox, Input, Label, Select, Textarea. Everything else (status pills,
  tabs, banners, empty states, dialogs, segmented control, chat bubbles) is drawn per screen in `apps/web/src/components`,
  with repeated class strings: the main source of drift.
- **Frames:** `AppSidebar` (232 px, business pages; a closed menu on a phone) and `HeaderFrame` (every other page),
  `ProductMark` in `app-shell.tsx` (an emerald square today). RTL by logical classes; `dir` from the locale.
- **No visual snapshot tests.** Playwright (`tests/e2e`) checks roles and text, so a layout change breaks only the specs
  whose roles or text change.

## Order and parallel work

```
T216 foundation ──► T217 sign-in and recovery   ┐
   (merge first)    T218 businesses and account │ in parallel, disjoint files,
                    T219 setup, sources, chat   │ each its own session and worktree
                    T220 the Brain              ┘ ──► T221 QA pass over every screen
```

T216 merges before any screen task starts, so every screen task builds on the tokens, the kit and the frames, and adds
no token or kit component of its own: a missing one is asked of the orchestrator, who adds it to `packages/ui` in one
small pull request that all tasks then bring in. Each screen task owns the files listed in its row; a file outside its
list is asked first. `apps/web/messages/{he,en}.json` is shared: each task adds keys only in its own namespaces, and the
orchestrator resolves the JSON on merge. No task writes a migration or touches `apps/api`.

Every task is on the **fast** track (screens only), with `ux-reviewer` beside `reviewer` because the look is the task.
A task whose diff touches the logic of sign-in, sessions, actions or data loading stops and becomes full track
(workflow, "Two tracks"); the screen tasks change markup and classes, not handlers or server actions.

## The tasks

**T216 — Foundation.** Tokens (colour, type scale, spacing, radius, border, shadow and elevation, motion with
`prefers-reduced-motion`, z-index, breakpoints) in `globals.css`; fonts; the logo and favicon; the kit in `packages/ui`,
refactored and completed with the components today's screens draw by hand (Badge or status pill, Alert or banner,
Tabs and segmented control, Dialog, EmptyState, Skeleton, PageHeader, Radio, Switch, and Button's variants primary,
secondary, ghost, destructive, icon, loading), each with hover, active, disabled and focus states; the frames
(`AppSidebar`, `HeaderFrame`, `ProductMark`, `LocaleSwitch`, the auth split frame) in the new look; the guards updated
to the new rules; `docs/design-system.md`; `docs/design/README.md` and ADR-029 for decisions 1 to 4. Components that no
screen uses yet (toast, drawer, tooltip, pagination, date inputs) are described in the design-system doc and built by
the task that first needs one (workflow, "Nothing before its first user"). Screens keep working: they pick up the new
tokens without other edits.

**T217 — Sign-in, sign-up, recovery.** The mockup's composition: brand at the top start, an editorial headline and a
line of copy on the start side, the authentication panel on the end side, an architectural visual drawn in SVG or CSS
(no photo, nothing paid); one column on a phone. Sign-in (password, emailed code, Google), sign-up, forgot and reset
password, the home page, the 404 and error pages.

**T218 — Businesses and account.** The businesses list as a structured list (identity, category, role, entry), the
create-business onboarding form, the business dashboard ("סקירה") with real data only, and "החשבון שלי".

**T219 — Setup, sources and chat.** "סוכן הקמה" (stepper, chat, the Brain readiness panel), the sources (upload,
website, list) on both screens they appear on, and "שיחת ניסיון": one chat look shared by both.

**T220 — The Brain.** "מוח עסקי": the version bar and publish, counters, tabs, waiting suggestions and conflicts, the
facts table and search, recent changes and undo, the section, entry and suggestion pages and their forms.

**T221 — QA pass.** `ux-reviewer` over every route in Hebrew and English, at 390, 768 and 1440 px: consistency, states
(loading, empty, error, validation), keyboard and focus, contrast, reduced motion; a search for any colour, class or
component left from the old look; the fixes; `docs/design-system.md` checked against the code.

## Done when (owner's definition)

Every screen follows `docs/design-system.md`; no dark or green interface is left; the kit and tokens are used, not
copied; Hebrew RTL and English LTR both work; phone and desktop are polished; the e2e journeys still pass; the doc
describes what is built.
