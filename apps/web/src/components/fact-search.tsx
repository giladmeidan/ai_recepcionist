"use client";

import { Fragment, useState, useSyncExternalStore } from "react";
import { useTranslations } from "next-intl";
import { Card, Input } from "@aibos/ui";
import { FactsTable } from "./facts-table";

// The search of the facts, across every section. It needs a script, so it is not drawn without one: the section menu
// is the way there. With text in it, the rows that have it take the place of the section that is shown (`children`).
// The rows are drawn on the server (`brain-facts.tsx`); `text` is what each is found by, in lower case.
export type SearchSection = {
  section: string;
  title: string;
  rows: { key: string; text: string; row: React.ReactNode }[];
};

const never = () => () => {};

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
  const words = query.trim().toLowerCase();
  const found = sections
    .map((one) => ({ ...one, rows: one.rows.filter((row) => row.text.includes(words)) }))
    .filter((one) => one.rows.length > 0);
  return (
    <div className="flex min-w-0 flex-col gap-3">
      {scripted && (
        <Input
          type="search"
          aria-label={t("label")}
          placeholder={t("placeholder")}
          value={query}
          onChange={(event) => setQuery(event.target.value)}
        />
      )}
      {scripted && (
        <p role="status" className="text-sm text-muted-foreground not-empty:py-1">
          {words !== "" && found.length === 0 ? t("none", { query: query.trim() }) : ""}
        </p>
      )}
      {words === ""
        ? children
        : found.map((one) => (
            <Card key={one.section} className="p-0">
              <h3 className="px-5 pt-3 text-base font-medium">{one.title}</h3>
              <FactsTable>
                {one.rows.map((row) => (
                  <Fragment key={row.key}>{row.row}</Fragment>
                ))}
              </FactsTable>
            </Card>
          ))}
    </div>
  );
}
