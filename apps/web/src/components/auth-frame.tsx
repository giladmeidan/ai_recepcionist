import { BrandLogo, Card } from "@aibos/ui";

// The frame of the signed-out pages (sign-in, sign-up, password), after the owner's sign-in mockup
// (tasks/evidence/T216/reference-sign-in.webp): the logo at the top start, then, from `lg`, two
// columns: an editorial one (a large headline, an optional second line in cobalt, a line under it and
// a short cobalt rule) and the page's panel (the kit's raised `Card variant="panel"`, at most 480 px).
// An architectural drawing (curved white facades and glass, in token colours, no image) stands at the
// far end edge, behind the panel and never under the text.
//
// Below `lg` it is one column: the logo, then the panel. The editorial text is not shown there: on a
// phone the form is the task and the panel has its own title (the page's `h1`), so a 44 px headline
// above it would push the form under the fold for words that are brand, not instruction. The drawing
// is also left out below `lg`.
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

// Curved facades of a white building with glass between its floor plates, drawn with the theme's
// tints (no hex, no gradient, no image). It is anchored to the end edge (`end-0`) and, in RTL, flipped
// so its curves still sweep in from the outer edge. Decorative: `aria-hidden`, and the pointer passes
// through it. Below `lg` it is not drawn.
function ArchitecturalVisual() {
  return (
    <div
      aria-hidden="true"
      className="pointer-events-none absolute inset-y-0 end-0 -z-10 w-[42%] max-w-180 max-lg:hidden"
    >
      <svg
        viewBox="0 0 600 900"
        preserveAspectRatio="xMaxYMid slice"
        className="size-full rtl:-scale-x-100"
      >
        {/* The far mass, in the faint grey. */}
        <path
          d="M600 0H330C270 250 190 560 40 900H600Z"
          className="fill-secondary stroke-border"
          strokeWidth="1"
        />
        {/* The white facade. */}
        <path
          d="M600 40H440C390 290 320 600 190 900H600Z"
          className="fill-card stroke-border"
          strokeWidth="1"
        />
        {/* The glass band, in the soft cobalt, with its mullions. */}
        <path
          d="M600 150C540 370 470 650 380 900H600Z"
          className="fill-accent stroke-accent-border"
          strokeWidth="1"
        />
        <g className="fill-none stroke-accent-border" strokeWidth="1">
          <path d="M600 260C560 420 510 640 450 900" />
          <path d="M600 380C575 520 545 700 510 900" />
          <path d="M600 520C590 640 575 780 560 900" />
        </g>
        {/* Floor plates: white slabs crossing the glass, following its curve. */}
        <g className="fill-none stroke-card" strokeWidth="7" strokeLinecap="round">
          <path d="M562 300C575 296 588 292 600 290" />
          <path d="M522 430C548 420 574 412 600 406" />
          <path d="M478 560C518 546 560 534 600 526" />
          <path d="M432 690C486 672 544 656 600 646" />
          <path d="M398 800C462 778 532 760 600 748" />
        </g>
        {/* A thin outer edge, the facade's line against the sky. */}
        <path d="M600 0H330C270 250 190 560 40 900" className="fill-none stroke-accent-border" />
      </svg>
    </div>
  );
}
