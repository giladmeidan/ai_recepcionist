import { useTranslations } from "next-intl";
import { Skeleton } from "@aibos/ui";

// This route group exists so that `loading.tsx` does not wrap the not-found page. A loading
// boundary makes `notFound()` answer 200 (the response has already started streaming), so a page
// in this group that calls `notFound()` returns 200 with a noindex tag, not 404.
//
// T221: the shape of the panel's content (the mark, the title, the line, two full-width buttons) in
// skeletons, hidden from assistive technology, like the other loading pages; a status line says it is
// loading.
export default function Loading() {
  const t = useTranslations("Loading");

  return (
    <main>
      <p role="status" className="sr-only">
        {t("label")}
      </p>
      <div className="flex flex-col items-center">
        <Skeleton className="size-11 rounded-lg" />
        <Skeleton className="mt-5 h-8 w-48" />
        <Skeleton className="mt-2 h-4 w-64 max-w-full" />
      </div>
      <div className="mt-8 flex flex-col gap-3">
        <Skeleton className="h-11 w-full rounded-lg" />
        <Skeleton className="h-11 w-full rounded-lg" />
      </div>
    </main>
  );
}
