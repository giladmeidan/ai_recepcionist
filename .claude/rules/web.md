---
paths:
  - "apps/web/**"
  - "packages/ui/**"
---
# Web rules

- Screens follow the owner's design: read `docs/design/README.md` and the screen's file in
  `docs/design/screens/` before building one, and match its layout, hierarchy, components and
  patterns. The look (colours, type, weights, radius, shadows) comes from `docs/design-system.md`
  (ADR-029) through the shared tokens and kit in `packages/ui`, never from the canvas's inline
  styles, and never a hex value in a component. The design decides the layout, not the scope:
  build only what the brief asks.
- Hebrew is the default locale and it is right-to-left. Build and check every screen in RTL first.
- No hard-coded user-facing text. Every string is in both locale files (`he`, `en`) via next-intl.
- Use logical CSS (`ms-`, `me-`, `ps-`, `pe-`, `start`, `end`), never `left`/`right`/`ml-`/`mr-`.
  Mirror directional icons. Keep numbers, phone numbers, times and Latin names readable inside
  Hebrew text (isolate direction where needed).
- Use shadcn/ui components from `packages/ui` before writing new ones.
- API calls use the generated types in `packages/api-contracts`. Never hand-write a response type.
- The web app holds no provider secrets and makes no authorization decisions; the API does.
- Every screen has empty, loading and error states. Forms have labels and are keyboard-usable.
- Owner-facing copy is plain and short. Draft Hebrew copy, mark it for the owner to approve;
  do not ship machine-sounding Hebrew silently.
- Dates and times display in the business's time zone, formatted for the locale.
