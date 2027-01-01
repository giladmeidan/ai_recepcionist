"use client";

import { useEffect, useRef, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import type { InboxFilter, InboxPage } from "../api/conversations";
import { conversationsPath } from "../conversations/params";
import { customerSearch, type Search, type Searcher } from "../conversations/search";
import { getPathname } from "../i18n/navigation";

// The search of "שיחות" on the screen (T367): the asking is `conversations/search.ts`; here are the words it says, and the
// hook that ties it to the box, the tab chosen and the screen's own redraw.

// `page` is what the screen drew: a new one (T360's redraw) asks for what is shown again.
export function useCustomerSearch(
  businessId: string,
  typed: string,
  filter: InboxFilter,
  page: InboxPage,
) {
  const locale = useLocale();
  const url = getPathname({ href: `/businesses/${businessId}/conversations/search`, locale });
  const [search, setSearch] = useState<Search>({ status: "off" });
  const searcher = useRef<Searcher | null>(null);
  useEffect(() => {
    const asking = customerSearch({ url, onChange: setSearch });
    searcher.current = asking;
    return asking.stop;
  }, [url]);
  useEffect(() => searcher.current?.type(typed, filter), [url, typed, filter]);
  useEffect(() => void searcher.current?.again(), [page]);
  return { search, more: () => void searcher.current?.more() };
}

export type Found = Pick<Extract<Search, { rows: unknown }>, "status" | "rows" | "next" | "more">;
// What was typed has no answer under this tab yet.
export const NOT_ANSWERED: Found = { status: "searching", rows: [], next: null, more: "idle" };

// The one line a screen reader hears about the search: how many were found, or why none are shown. It is always in the
// page, empty when nothing is typed (a live region must be there before it is filled).
export function SearchStatus({
  businessId,
  found,
  filter,
  blocked,
  lastFourOnly,
}: {
  businessId: string;
  // Null: nothing is typed.
  found: Found | null;
  filter: InboxFilter;
  // How many customers are blocked: they are searched under their own tab only.
  blocked: number;
  // A long number was typed by someone who may search the last four digits only.
  lastFourOnly: boolean;
}) {
  const t = useTranslations("Conversations");
  const locale = useLocale();
  const words = () => {
    if (found === null) return null;
    switch (found.status) {
      case "searching":
        return <p>{t("list.searching")}</p>;
      case "failed":
        return <p>{t("list.searchFailed")}</p>;
      case "signedOut":
        return (
          <p>
            {t("signedOut")}{" "}
            {/* A plain anchor: the full load runs every check again, and they send the person to sign in. */}
            <a
              href={getPathname({ href: conversationsPath(businessId, { filter }), locale })}
              className="font-medium underline"
            >
              {t("signInAgain")}
            </a>
          </p>
        );
    }
    const digitsHint = lastFourOnly && <p>{t("list.searchLastFour")}</p>;
    if (found.rows.length > 0) {
      const count = { count: found.rows.length };
      return (
        <>
          <p>
            {found.next === null ? t("list.searchFound", count) : t("list.searchFoundMore", count)}
          </p>
          {digitsHint}
          {found.more === "failed" && <p className="text-warning">{t("list.searchMoreFailed")}</p>}
        </>
      );
    }
    return filter === "all" ? (
      <>
        <p>{t("list.searchEmpty")}</p>
        {digitsHint}
        {blocked > 0 && <p>{t("list.searchBlockedHint")}</p>}
      </>
    ) : (
      <>
        <p>{t("list.searchEmptyIn", { tab: t(`list.${filter}`) })}</p>
        {digitsHint}
      </>
    );
  };
  return (
    <div
      role="status"
      data-search-status={found?.status}
      className="flex flex-col gap-1 px-3 text-small text-muted-foreground [&:not(:empty)]:py-2"
    >
      {words()}
    </div>
  );
}
