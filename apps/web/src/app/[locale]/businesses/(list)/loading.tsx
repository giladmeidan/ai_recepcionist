import { useTranslations } from "next-intl";
import { Card, Skeleton } from "@aibos/ui";

// Shown while the businesses page asks the API: the shape of the page (its header and three rows of the
// list) in skeletons, which are hidden from assistive technology, and a status line that says it is loading
// (T218). It lives in the `(list)` group on purpose: a loading boundary above `businesses/[id]` would make that
// segment's `notFound()` answer 200 instead of 404 (see `(shell)/loading.tsx`; `route-boundaries.test.ts`
// guards it).
export default function Loading() {
  const t = useTranslations("Loading");

  return (
    <main aria-busy="true">
      <p role="status" className="sr-only">
        {t("label")}
      </p>
      <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-4">
        <div className="flex flex-col gap-2.5">
          <Skeleton className="h-8 w-44" />
          <Skeleton className="h-5 w-72 max-w-full" />
        </div>
        <Skeleton className="h-11 w-36 rounded-lg" />
      </div>
      <Card className="mt-8 p-0">
        {[0, 1, 2].map((row) => (
          <div
            key={row}
            className="flex min-h-16 items-center gap-3 border-t px-4 py-3 first:border-t-0 sm:gap-4 sm:px-5"
          >
            <Skeleton className="size-9 rounded-lg" />
            <div className="flex flex-1 flex-col gap-2">
              <Skeleton className="h-4 w-40 max-w-full" />
              <Skeleton className="h-3 w-24" />
            </div>
            <Skeleton className="h-5.5 w-14" />
          </div>
        ))}
      </Card>
    </main>
  );
}
