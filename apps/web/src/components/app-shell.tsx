// The product mark and name: a 24 px emerald mark and the name at 16 px weight 500, from the design's
// onboarding header and its sidebar. Shared by the header below and by `AppSidebar`. No hooks, no
// text of its own: the caller passes the name.
export function ProductMark({ productName }: { productName: React.ReactNode }) {
  return (
    <div className="flex items-center gap-2.5">
      <span aria-hidden="true" className="size-6 shrink-0 rounded-md bg-primary" />
      {/* The product name is Latin in both catalogues. Drop lang="en" if it gets a Hebrew name. */}
      <span lang="en" className="text-base font-medium">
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
          <ProductMark productName={productName} />
          {headerEnd}
        </div>
      </header>
      <div className="mx-auto w-full max-w-3xl flex-1 px-4 py-10 sm:px-6">{children}</div>
    </>
  );
}
