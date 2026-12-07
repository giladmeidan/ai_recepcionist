import { BrandLogo, Card } from "@aibos/ui";

// The frame of the signed-out pages (sign-in, sign-up, password), after the owner's sign-in mockup
// (tasks/evidence/T216/reference-sign-in.webp): the logo at the top start, then, from `lg`, two
// columns: an editorial one (a large headline, an optional second line in cobalt, a line under it and
// a short cobalt rule) and the page's panel (the kit's raised `Card variant="panel"`, at most 480 px).
// An architectural drawing (a curved white facade and glass, in token colours, no image) stands at the
// far end edge, beside the panel and never under the text.
//
// Below `lg` it is one column: the logo, then the panel. The editorial text is not shown there: on a
// phone the form is the task and the panel has its own title (the page's `h1`), so a 44 px headline
// above it would push the form under the fold for words that are brand, not instruction. The drawing
// is left out below `xl`.
//
// In Hebrew the composition mirrors (the editorial column at the start, the right; the drawing at the
// end, the left, flipped with it); the logo never mirrors. The headline is a paragraph, not a heading:
// the page in the panel has the page's one `h1`. No text of its own: every word comes in as a prop.
// T217 puts the auth pages in it; `headerEnd` is where the language switch goes.
export function AuthFrame({
  productName,
  headline,
  headlineAccent,
  description,
  headerEnd,
  children,
}: {
  productName: React.ReactNode;
  headline: React.ReactNode;
  // The headline's second line, in cobalt ("Powered by AI." in the mockup).
  headlineAccent?: React.ReactNode;
  description?: React.ReactNode;
  headerEnd?: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <div className="relative isolate flex flex-1 flex-col overflow-x-clip bg-background">
      <ArchitecturalVisual />
      <header className="mx-auto flex w-full max-w-6xl items-center justify-between gap-4 px-4 py-5 sm:px-6 lg:px-12 lg:py-8">
        <BrandLogo name={productName} size={28} />
        {headerEnd}
      </header>
      <div className="mx-auto grid w-full max-w-6xl flex-1 items-start gap-12 px-4 pb-12 sm:px-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,30rem)] lg:items-center lg:gap-16 lg:px-12 lg:pb-20">
        <div className="max-lg:hidden">
          <p className="text-display text-foreground">
            {headline}
            {headlineAccent != null && <span className="block text-brand">{headlineAccent}</span>}
          </p>
          {description != null && (
            <p className="mt-6 max-w-md text-lg leading-relaxed text-muted-foreground">
              {description}
            </p>
          )}
          <div aria-hidden="true" className="mt-8 h-0.5 w-12 rounded-full bg-brand" />
        </div>
        <Card variant="panel" className="mx-auto w-full max-w-120 lg:mx-0">
          {children}
        </Card>
      </div>
    </div>
  );
}

// A curved tower of white floor plates and glass, drawn with the theme's tints (no hex, no gradient,
// no image), after the mockup: behind it a taller grey tower, in front the white facade sweeping from
// the top edge down toward the panel, its glass in the soft cobalt crossed by curved white slabs. It
// stands beside the panel: its box runs from the end edge to 9rem past the content column's edge (the
// panel overlaps its first 6rem, where only the facade's sweep is), at least 13rem. The drawing is
// anchored at its panel side (`xMinYMid slice`), so the window's edge, not the box, cuts the far side,
// and every shape starts at the top edge: no corner shows under the header. In RTL it is flipped, so
// its curves still sweep in from the outer edge. Decorative: `aria-hidden`, and the pointer passes
// through it. Below `xl` the panel would cover most of it, so it is not drawn.
function ArchitecturalVisual() {
  return (
    <div
      aria-hidden="true"
      className="pointer-events-none absolute inset-y-0 end-0 -z-10 w-[max(13rem,calc((100%_-_72rem)/2_+_9rem))] max-xl:hidden"
    >
      <svg
        viewBox="0 0 300 900"
        preserveAspectRatio="xMinYMid slice"
        className="size-full rtl:-scale-x-100"
      >
        {/* The taller tower behind, in the faint grey. */}
        <path
          d="M300 0H144C140 170 137 340 136 500H300Z"
          className="fill-secondary stroke-border"
          strokeWidth="1"
        />
        {/* The white facade, from the top edge. */}
        <path
          d="M300 0H220C196 250 136 540 30 900H300Z"
          className="fill-card stroke-border"
          strokeWidth="1"
        />
        {/* The glass, in the soft cobalt, with its mullions along the curve. */}
        <path
          d="M300 40C270 290 218 575 110 900H300Z"
          className="fill-accent stroke-accent-border"
          strokeWidth="1"
        />
        <g className="fill-none stroke-accent-border" strokeWidth="1">
          <path d="M300 170C284 390 246 636 178 900" />
          <path d="M300 310C292 490 272 696 242 900" />
        </g>
        {/* Floor plates: white slabs from the facade across the glass, curving up to the far side. */}
        <g className="fill-none stroke-card" strokeWidth="8" strokeLinecap="round">
          <path d="M281 197Q290 189 300 186" />
          <path d="M261 318Q280 304 300 298" />
          <path d="M236 443Q268 421 300 412" />
          <path d="M205 573Q252 543 300 532" />
          <path d="M168 708Q234 668 300 652" />
          <path d="M134 820Q217 772 300 752" />
        </g>
      </svg>
    </div>
  );
}
