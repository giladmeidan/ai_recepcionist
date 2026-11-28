// The frame every page sits in: a header (product name at the start, something at the end) and a
// centred column. Used by the layout and by the two files that render outside it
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
          <span lang="en" className="text-base font-semibold">
            {productName}
          </span>
          {headerEnd}
        </div>
      </header>
      <div className="mx-auto w-full max-w-3xl flex-1 px-4 py-10 sm:px-6">{children}</div>
    </>
  );
}
