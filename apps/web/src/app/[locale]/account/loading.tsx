import { useTranslations } from "next-intl";
import { Card, Skeleton } from "@aibos/ui";

// Shown while the account page checks the session and asks the API: the shape of the page (the way back, the
// header and the details card) in skeletons, which are hidden from assistive technology, and a status line that
// says it is loading (T218).
export default function Loading() {
  const t = useTranslations("Loading");

  return (
    <main aria-busy="true">
      <p role="status" className="sr-only">
        {t("label")}
      </p>
      <Skeleton className="mb-4 h-4 w-20" />
      <div className="flex flex-col gap-2.5">
        <Skeleton className="h-8 w-40" />
        <Skeleton className="h-5 w-64 max-w-full" />
      </div>
      <Card className="mt-8 p-0">
        <div className="border-b px-5 py-4">
          <Skeleton className="h-5 w-32" />
        </div>
        <div>
          {[0, 1].map((row) => (
            <div
              key={row}
              className="grid gap-2 border-t px-5 py-4 first:border-t-0 sm:grid-cols-[10rem_1fr] sm:gap-x-6"
            >
              <Skeleton className="h-4 w-20" />
              <Skeleton className="h-4 w-56 max-w-full" />
            </div>
          ))}
        </div>
      </Card>
    </main>
  );
}
