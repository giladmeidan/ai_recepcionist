"use client";

import { createContext, useContext, useMemo, useState, useTransition } from "react";
import { useRouter } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";
import { Card, cn, Skeleton } from "@aibos/ui";
import { getPathname } from "../i18n/navigation";

// Moving between the pages of one business in the browser (T371): the sidebar stays and only the page is fetched. The
// provider holds which page is on its way, for the sidebar (its row is the current one at once) and for the page's column
// (skeletons in the page's place). The state is the browser's own and there is no loading boundary on the server: with a
// `loading.tsx` under `businesses/[id]` a full load of a missing entry would answer 200 (`route-boundaries.test.ts`).
//
// The layout does not run again on such a move. Each page decides 404 and sign-in for itself (`business/load.ts`); an
// answer that is not a page's makes Next load the address whole, and then the layout decides.
type Navigation = {
  // The path on its way, with no locale (as `usePathname` gives it), or null.
  pending: string | null;
  // Goes to a path; null outside a business's frame, where a link does what it always does.
  go: ((path: string) => void) | null;
};

export const NavigationContext = createContext<Navigation>({ pending: null, go: null });

export const useBusinessNavigation = () => useContext(NavigationContext);

export function BusinessNavigation({ children }: { children: React.ReactNode }) {
  const locale = useLocale();
  const router = useRouter();
  const [target, setTarget] = useState<string | null>(null);
  const [moving, start] = useTransition();
  const value = useMemo<Navigation>(
    () => ({
      pending: moving ? target : null,
      go: (path) => {
        setTarget(path);
        start(() => router.push(getPathname({ href: path, locale })));
      },
    }),
    [moving, target, router, locale],
  );
  return <NavigationContext.Provider value={value}>{children}</NavigationContext.Provider>;
}

const COLUMN = "mx-auto w-full max-w-300 min-w-0 flex-1 px-4 py-8 sm:px-6 md:px-10";

// The page's column beside the sidebar. While another page is on its way the old one is hidden, not removed: it is
// replaced when the new one is there.
export function PageColumn({ children }: { children: React.ReactNode }) {
  const loading = useBusinessNavigation().pending !== null;
  return (
    <>
      {loading && <PageLoading />}
      <div
        className={cn(
          COLUMN,
          "has-[[data-workspace]]:max-w-none md:has-[[data-workspace]]:px-6",
          loading && "hidden",
        )}
      >
        {children}
      </div>
    </>
  );
}

// The shape most pages share, a title with a line and two cards, in skeletons hidden from assistive technology, and a
// status line that says it is loading, like the app's other loading states.
export function PageLoading() {
  const t = useTranslations("Loading");
  return (
    <div data-slot="page-loading" className={COLUMN}>
      <p role="status" className="sr-only">
        {t("label")}
      </p>
      <div className="flex flex-col gap-2.5">
        <Skeleton className="h-8 w-44" />
        <Skeleton className="h-5 w-72 max-w-full" />
      </div>
      {[0, 1].map((card) => (
        <Card key={card} className="mt-8 flex flex-col gap-3">
          <Skeleton className="h-5 w-32" />
          <Skeleton className="h-4 w-full" />
          <Skeleton className="h-4 w-2/3" />
        </Card>
      ))}
    </div>
  );
}
