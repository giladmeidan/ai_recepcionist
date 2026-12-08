import { useTranslations } from "next-intl";

// The table of facts of one section (the design's Knowledge table: fact, value, source), on its card with a hairline
// between rows. On a phone the table keeps its columns and scrolls sideways inside its own box, never the page; the
// box can take the focus, so a keyboard can scroll it too, and is named by the card's heading (`labelledBy`). It is
// `relative`, so what is drawn out of the flow inside it (the screen-reader words of a quote) is clipped by it too and
// cannot widen the page. Shared by the section on the page and the search (`fact-search.tsx`).
export const CELL = "px-5 py-3 text-start align-top";

export function FactsTable({
  labelledBy,
  children,
}: {
  labelledBy: string;
  children: React.ReactNode;
}) {
  const t = useTranslations("Details.columns");
  return (
    <div
      role="region"
      aria-labelledby={labelledBy}
      tabIndex={0}
      className="relative overflow-x-auto overscroll-x-contain rounded-b-xl border-t [scrollbar-width:thin]"
    >
      <table className="w-full min-w-lg border-collapse text-sm">
        <thead>
          <tr className="bg-background text-small text-muted-foreground">
            {(["name", "value", "source"] as const).map((column) => (
              <th key={column} scope="col" className="px-5 py-2 text-start font-medium">
                {t(column)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}
