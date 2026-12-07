import { cn } from "@aibos/ui";
import { BrandMark } from "./auth-icons";

// The product mark and name: a 24 px emerald mark and the name at 16 px weight 500, from the design's
// onboarding header and its sidebar. Shared by the header below and by `AppSidebar`. No hooks, no
// text of its own: the caller passes the name.
export function ProductMark({
  productName,
  large = false,
}: {
  productName: React.ReactNode;
  large?: boolean;
}) {
  return (
    <div className="flex items-center gap-2.5">
      <span
        aria-hidden="true"
        className={
          large ? "size-7 shrink-0 rounded-lg bg-primary" : "size-6 shrink-0 rounded-md bg-primary"
        }
      />
      {/* The product name is Latin in both catalogues. Drop lang="en" if it gets a Hebrew name. */}
      <span lang="en" className={large ? "text-lg font-medium" : "text-base font-medium"}>
        {productName}
      </span>
    </div>
  );
}

// The product's name with its brand mark (the three discs of the sign-in card), for the app look's
// header. No text of its own: the caller passes the name.
function BrandName({ productName }: { productName: React.ReactNode }) {
  return (
    <div className="flex items-center gap-2.5">
      <BrandMark className="size-8" />
      {/* The product name is Latin in both catalogues. */}
      <span lang="en" className="text-lg font-medium tracking-tight">
        {productName}
      </span>
    </div>
  );
}

// The frame of every page except a business's dashboard: a header (the product mark and name at the
// start, something at the end) and a centred column. The header follows the design's onboarding
// header. The dashboard has the design's sidebar instead (`app-sidebar.tsx`). Used by `HeaderFrame`
// and by the two files that render outside the root layout (global-not-found, global-error). It has
// no hooks and no text of its own.
//
// `wrapHeaderEnd` (T075 D6) lets the header's row wrap, so a wide end group (the account link, sign-out
// and the language switch) goes whole to a second row on a phone. Without it the row is the one T073
// drew, byte for byte: the signed-out pages, `global-not-found` and `global-error` never wrap.
//
// `look="auth"` is the sign-in and recovery pages' frame (the owner's sign-in design, 2026-12): the
// header spans the window, the page has an ambient light (two soft emerald arcs, at the top start and
// the bottom end, and a glow), and the card sits in the middle of what is left.
//
// `look="app"` is the signed-in pages' frame in the same style (the owner's businesses design,
// 2026-12): the same full-width header, brand mark and ambient light, with a wider column at the top
// of what is left instead of a centred card. Its header row wraps like `wrapHeaderEnd`.
export function AppShell({
  productName,
  headerEnd,
  wrapHeaderEnd = false,
  look = "default",
  children,
}: {
  productName: React.ReactNode;
  headerEnd?: React.ReactNode;
  wrapHeaderEnd?: boolean;
  look?: "default" | "auth" | "app";
  children: React.ReactNode;
}) {
  if (look === "auth" || look === "app") {
    const app = look === "app";
    return (
      <div className="relative isolate flex min-h-dvh flex-1 flex-col overflow-hidden">
        <AmbientLight />
        <header className="border-b border-border/70 bg-background/40 backdrop-blur-sm">
          <div
            className={cn(
              "flex w-full items-center justify-between gap-4 px-4 py-3 sm:px-10 lg:px-14",
              app ? "flex-wrap gap-y-2" : "short:py-2",
            )}
          >
            {app ? (
              <BrandName productName={productName} />
            ) : (
              <ProductMark productName={productName} large />
            )}
            {headerEnd}
          </div>
        </header>
        {app ? (
          <div className="mx-auto w-full max-w-5xl flex-1 px-4 pt-8 pb-16 sm:px-8 sm:pt-12 lg:pt-16">
            {children}
          </div>
        ) : (
          <div className="flex flex-1 items-center justify-center px-4 py-6 short:py-3 sm:px-6 [&>main]:w-full">
            {children}
          </div>
        )}
      </div>
    );
  }
  return (
    <>
      <header className="border-b">
        <div
          className={cn(
            "mx-auto flex w-full max-w-3xl items-center justify-between gap-4 px-4 py-3 sm:px-6",
            wrapHeaderEnd && "flex-wrap",
          )}
        >
          <ProductMark productName={productName} />
          {headerEnd}
        </div>
      </header>
      <div className="mx-auto w-full max-w-3xl flex-1 px-4 py-10 sm:px-6">{children}</div>
    </>
  );
}

// The auth frame's background: decoration only, behind everything, never in the way of a click. It is
// drawn in `globals.css` (`.auth-ambient`): light that falls off softly instead of flat tints, two
// large rims of light reaching in from the top end and bottom start corners (the top left and bottom
// right in Hebrew, as the design draws them; mirrored in English) that fade along their length, a
// glow at the other bottom corner, a vignette and a fine grain so the gradients do not band.
function AmbientLight() {
  return (
    <div aria-hidden="true" className="auth-ambient pointer-events-none absolute inset-0 -z-10">
      <div className="auth-ambient-glow auth-ambient-glow-top" />
      <div className="auth-ambient-glow auth-ambient-glow-bottom" />
      <div className="auth-ambient-glow auth-ambient-glow-corner" />
      <div className="auth-ambient-arc auth-ambient-arc-top" />
      <div className="auth-ambient-arc auth-ambient-arc-top-inner" />
      <div className="auth-ambient-arc auth-ambient-arc-bottom" />
      <div className="auth-ambient-arc auth-ambient-arc-bottom-inner" />
      <div className="auth-ambient-grain" />
    </div>
  );
}
