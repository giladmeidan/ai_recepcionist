// The classes of the link back, on a line of its own above a page's `h1` (no icon): `BACK_LINE` on the `<p>`,
// `BACK_LINK` on the link. The link is the app's inline text link (`AuthLink`'s cobalt and underline: design system
// 14; T221 moved the colour here from its two users) in a box of 44 px, the size a thumb needs on a phone; the
// line's negative margin takes that height from the space above, so the title stays where it was. A string and not a component: one link is next-intl's `Link` and the
// other a plain anchor.
export const BACK_LINE = "-mt-3 mb-1 text-small";
export const BACK_LINK =
  "-mx-1 inline-flex h-11 items-center rounded-sm px-1 font-medium text-brand underline underline-offset-4 hover:text-brand-hover";
