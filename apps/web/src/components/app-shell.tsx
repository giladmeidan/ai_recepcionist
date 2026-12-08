import { BrandLogo, cn } from "@aibos/ui";

// The frame of every page except a business's dashboard: a header (the logo, `BrandLogo`, at the
// start, something at the end) and a centred column. The header follows the design's onboarding
// header. The dashboard has the design's sidebar instead (`app-sidebar.tsx`). Used by `HeaderFrame`
// and by the two files that render outside the root layout (global-not-found, global-error). It has
// no hooks and no text of its own.
//
// `wrapHeaderEnd` (T075 D6) lets the header's row wrap, so a wide end group (the account link, sign-out
// and the language switch) goes whole to a second row on a phone. Without it the row is the one T073
// drew: the signed-out pages, `global-not-found` and `global-error` never wrap.
//
// T216: the header is white (`bg-card`) with a hairline under it, on the page's cool grey ground; its
// row has the column's width, so the logo lines up with the page's start edge.
export function AppShell({
  productName,
  headerEnd,
  wrapHeaderEnd = false,
  children,
}: {
  productName: React.ReactNode;
  headerEnd?: React.ReactNode;
  wrapHeaderEnd?: boolean;
  children: React.ReactNode;
}) {
  return (
    <>
      <header className="border-b bg-card">
        <div
          className={cn(
            "mx-auto flex min-h-16 w-full max-w-3xl items-center justify-between gap-x-4 gap-y-2 px-4 py-2.5 sm:px-6",
            wrapHeaderEnd && "flex-wrap",
          )}
        >
          <BrandLogo name={productName} />
          {headerEnd}
        </div>
      </header>
      <div className="mx-auto w-full max-w-3xl flex-1 px-4 py-10 sm:px-6">{children}</div>
    </>
  );
}
