// The frame every page sits in: a header (the product mark and name at the start, something at the
// end) and a centred column. The header follows the design's onboarding header (24 px emerald mark,
// the name at 16 px weight 500); the design's sidebar is not here, because its links go to screens
// that do not exist yet. Used by the layout and by the two files that render outside it
// (global-not-found, global-error). It has no hooks and no text of its own.
export function AppShell({
  productName,
  headerEnd,
  children,
}: {
  productName: React.ReactNode;
  headerEnd?: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <>
      <header className="border-b">
        <div className="mx-auto flex w-full max-w-3xl items-center justify-between gap-4 px-4 py-3 sm:px-6">
          {/* The product name is Latin in both catalogues. Drop lang="en" if it gets a Hebrew name. */}
          <div className="flex items-center gap-2.5">
            <span aria-hidden="true" className="size-6 shrink-0 rounded-md bg-primary" />
            <span lang="en" className="text-base font-medium">
              {productName}
            </span>
          </div>
          {headerEnd}
        </div>
      </header>
      <div className="mx-auto w-full max-w-3xl flex-1 px-4 py-10 sm:px-6">{children}</div>
    </>
  );
}
