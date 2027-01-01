"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  useTransition,
} from "react";
import { useRouter } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";
import { Card, cn, Skeleton } from "@aibos/ui";
import { getPathname, usePathname } from "../i18n/navigation";
import { currentItem } from "./sidebar-items";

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

// The page a path (with its locale or without) belongs to in the menu.
const itemOf = (path: string) => currentItem(path.slice(Math.max(path.indexOf("/businesses/"), 0)));

// Where the reading place of an entry of the history is kept: in the entry, and over the load of Back in the session.
const PLACE = "aibosPlace";

export function BusinessNavigation({
  businessId,
  children,
}: {
  businessId: string;
  children: React.ReactNode;
}) {
  const locale = useLocale();
  const router = useRouter();
  const pathname = usePathname();
  const [target, setTarget] = useState<string | null>(null);
  const [moving, start] = useTransition();
  // The address on screen, with its locale. The browser's own is already the next one when Back is pressed.
  const shown = useRef<string | null>(null);

  useEffect(() => {
    shown.current = window.location.pathname;
  }, [pathname]);

  // Back and forward to another page of the menu load it whole: Next would draw it from memory as it was first read,
  // whatever its age, without the messages of a chat or an interview since, and with nobody asked whether it may
  // still be seen. Within one page (a day, a chat, a section) they stay Next's.
  useEffect(() => {
    const place = Number(sessionStorage.getItem(PLACE));
    sessionStorage.removeItem(PLACE);
    if (place > 0) window.scrollTo(0, place);
    const reload = ({ state }: PopStateEvent) => {
      if (shown.current === null || itemOf(shown.current) === itemOf(window.location.pathname))
        return;
      const left: unknown = (state as Record<string, unknown> | null)?.[PLACE];
      if (typeof left === "number") sessionStorage.setItem(PLACE, String(left));
      window.location.reload();
    };
    window.addEventListener("popstate", reload);
    return () => window.removeEventListener("popstate", reload);
  }, []);

  // A move that ended on sign-in, or on the not-found page at the address of a page here, took this frame away. `refresh`
  // empties Next's memory of the pages shown before, so Back asks the server and does not show them again.
  useEffect(() => {
    const root = getPathname({ href: `/businesses/${businessId}`, locale });
    const signIn = getPathname({ href: "/sign-in", locale });
    return () => {
      const at = window.location.pathname;
      if (at === signIn || at.startsWith(root)) router.refresh();
    };
  }, [router, businessId, locale]);

  const value = useMemo<Navigation>(
    () => ({
      pending: moving ? target : null,
      go: (path) => {
        window.history.replaceState({ ...window.history.state, [PLACE]: window.scrollY }, "");
        setTarget(path);
        start(() => router.push(getPathname({ href: path, locale })));
      },
    }),
    [moving, target, router, locale],
  );
  return <NavigationContext.Provider value={value}>{children}</NavigationContext.Provider>;
}

// Whether the page that asks is still the one on screen, for an answer that arrives late: a full load ended such a call,
// and a move does not. Nothing may then change the address.
export function useStillHere(): () => boolean {
  const { pending } = useBusinessNavigation();
  const here = useRef(false);
  useEffect(() => {
    here.current = pending === null;
    return () => {
      here.current = false;
    };
  }, [pending]);
  return useCallback(() => here.current, []);
}

const COLUMN = "mx-auto w-full max-w-300 min-w-0 flex-1 px-4 py-8 sm:px-6 md:px-10";

// The page's column beside the sidebar. While another page is on its way the old one is not seen, but keeps its place,
// so the window does not jump, and the skeletons stick to the window's top. They come after 150 ms, so a page that comes at once does not flash them.
export function PageColumn({ children }: { children: React.ReactNode }) {
  const loading = useBusinessNavigation().pending !== null;
  return (
    <div
      className={cn(
        COLUMN,
        "has-[[data-workspace]]:max-w-none md:has-[[data-workspace]]:px-6",
        loading && "invisible relative transition-[visibility] delay-150 duration-0",
      )}
    >
      {loading && <PageLoading />}
      {children}
    </div>
  );
}

// The shape most pages share, a title with a line and two cards, in skeletons hidden from assistive technology, and a
// status line that says it is loading, like the app's other loading states.
function PageLoading() {
  const t = useTranslations("Loading");
  return (
    <div
      data-slot="page-loading"
      className="visible absolute inset-0 opacity-100 transition-opacity delay-150 duration-0 starting:opacity-0"
    >
      <div className="sticky top-0 px-4 py-8 sm:px-6 md:px-10">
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
    </div>
  );
}
