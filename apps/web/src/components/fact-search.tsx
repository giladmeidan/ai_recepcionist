"use client";

import { Fragment, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { useTranslations } from "next-intl";
import { Card, Input } from "@aibos/ui";
import { FactsTable } from "./facts-table";

// The search of the facts, across every section. It needs a script, so it is not drawn without one: the section menu
// is the way there. With text in it, the rows that have it take the place of the section that is shown (`children`),
// and how many were found is said politely. The rows are drawn on the server (`brain-facts.tsx`). A row is found by
// the words it shows (a closed day's "סגור", a language's name), read once from a hidden copy of every row, and by
// `text`, its stored values in lower case.
export type SearchSection = {
  section: string;
  title: string;
  rows: { key: string; text: string; row: React.ReactNode }[];
};

const never = () => () => {};

// A magnifier at the start of the field; decorative.
const SEARCH_ICON = (
  <svg
    viewBox="0 0 16 16"
    fill="none"
    stroke="currentColor"
    strokeWidth="1.5"
    strokeLinecap="round"
    className="size-4"
  >
    <circle cx="7" cy="7" r="4.25" />
    <path d="M10.25 10.25L13 13" />
  </svg>
);

export function FactSearch({
  sections,
  children,
}: {
  sections: SearchSection[];
  children: React.ReactNode;
}) {
  const t = useTranslations("Details.search");
  const [query, setQuery] = useState("");
  const scripted = useSyncExternalStore(
    never,
    () => true,
    () => false,
  );
  const index = useRef<HTMLTableElement>(null);
  const [shown, setShown] = useState<ReadonlyMap<string, string> | null>(null);
  useEffect(() => {
    if (!scripted || shown !== null || !index.current) return;
    const bodies = index.current.querySelectorAll<HTMLElement>("tbody[data-fact]");
    setShown(
      new Map([...bodies].map((body) => [body.dataset.fact!, body.textContent!.toLowerCase()])),
    );
  }, [scripted, shown]);
  const keyOf = (section: string, row: string) => `${section}:${row}`;
  const words = query.trim().toLowerCase();
  const found = sections
    .map((one) => ({
      ...one,
      rows: one.rows.filter(
        (row) =>
          row.text.includes(words) || shown?.get(keyOf(one.section, row.key))?.includes(words),
      ),
    }))
    .filter((one) => one.rows.length > 0);
  const count = found.reduce((sum, one) => sum + one.rows.length, 0);
  return (
    <div className="flex min-w-0 flex-col gap-3">
      {scripted && (
        <Input
          type="search"
          aria-label={t("label")}
          placeholder={t("placeholder")}
          startIcon={SEARCH_ICON}
          value={query}
          onChange={(event) => setQuery(event.target.value)}
        />
      )}
      {scripted && (
        <p role="status" className="text-sm text-muted-foreground not-empty:py-1">
          {words === ""
            ? ""
            : count === 0
              ? t("none", { query: query.trim() })
              : t("found", { count })}
        </p>
      )}
      {scripted && shown === null && (
        <table ref={index} hidden>
          {sections.flatMap((one) =>
            one.rows.map((row) => (
              <tbody key={keyOf(one.section, row.key)} data-fact={keyOf(one.section, row.key)}>
                {row.row}
              </tbody>
            )),
          )}
        </table>
      )}
      {words === ""
        ? children
        : found.map((one) => (
            <Card key={one.section} className="p-0">
              <h3 id={`found-${one.section}`} className="px-5 py-3 text-h3">
                {one.title}
              </h3>
              <FactsTable labelledBy={`found-${one.section}`}>
                {one.rows.map((row) => (
                  <Fragment key={row.key}>{row.row}</Fragment>
                ))}
              </FactsTable>
            </Card>
          ))}
    </div>
  );
}
