import { BrandLogo, cn } from "@aibos/ui";

// The frame of every page except a business's dashboard: a header (the logo, `BrandLogo`, at the
// start, something at the end) and a centred column. The header follows the design's onboarding
// header. The dashboard has the design's sidebar instead (`app-sidebar.tsx`). Used by `HeaderFrame`
// and by the two files that render outside the root layout (global-not-found, global-error). It has
// no hooks and no text of its own.
//
// `wrapHeaderEnd` (T075 D6) lets the header's row wrap, so a wide end group (the account link, sign-out
// and the language switch) goes whole to a second row on a phone. Without it the row is the one T073
// drew, byte for byte: the signed-out pages, `global-not-found` and `global-error` never wrap.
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
      <header className="border-b">
        <div
          className={cn(
            "mx-auto flex w-full max-w-3xl items-center justify-between gap-4 px-4 py-3 sm:px-6",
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
