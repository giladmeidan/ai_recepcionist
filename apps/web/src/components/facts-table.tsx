import { useTranslations } from "next-intl";

// The table of facts of one section (the design's Knowledge table: fact, value, source). On a phone each row is a
// block of its own, with no heading row. Shared by the section on the page and the search (`fact-search.tsx`).
export const CELL = "px-5 py-2.5 text-start align-top max-sm:block max-sm:py-0.5";

export function FactsTable({ children }: { children: React.ReactNode }) {
  const t = useTranslations("Details.columns");
  return (
    <table className="w-full border-collapse text-sm max-sm:block">
      <thead className="max-sm:hidden">
        <tr className="text-small text-muted-foreground">
          {(["name", "value", "source"] as const).map((column) => (
            <th key={column} scope="col" className="px-5 py-2 text-start font-medium">
              {t(column)}
            </th>
          ))}
        </tr>
      </thead>
      <tbody className="max-sm:block">{children}</tbody>
    </table>
  );
}
