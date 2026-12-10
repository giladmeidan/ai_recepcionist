import { useTranslations } from "next-intl";
import { cn } from "@aibos/ui";

// The table of facts of one section (the design's Knowledge table: fact, value, source), on its card with a hairline
// between rows. Where the card is narrower than the table (a phone, a tablet beside the sidebar) the table scrolls
// sideways inside its own box, never the page:
//  - fixed column widths (`table-fixed`, set by the `<colgroup>`, with or without the heading row), so a value wraps inside its own cell and is never cut
//    by the box's edge; on a phone the name and the value fill the box and the source's start shows at its end edge,
//    so it reads as a box that scrolls;
//  - the fact's name stays at the start while the rest scrolls under it (`STICKY`, on the card's white);
//  - the box can take the focus, so a keyboard can scroll it too, and is named by the card's heading (`labelledBy`);
//  - it is `relative`, so what is drawn out of the flow inside it (the screen-reader words of a quote) is clipped by it
//    too and cannot widen the page.
// A section of one entry (the contact, the preferences) is one row named by the card's heading, so its heading row is
// for screen readers only (`head={false}`).
// Shared by the section on the page and the search (`fact-search.tsx`).
export const CELL = "px-4 py-3 text-start align-top sm:px-5";
export const STICKY = "sticky start-0 z-sticky";

const COLUMNS = ["name", "value", "source"] as const;
const WIDTH: Record<(typeof COLUMNS)[number], string> = {
  name: "w-28 sm:w-[28%]",
  value: "w-auto",
  source: "w-56 sm:w-[30%]",
};

// The scroll box on its own (T307): a region named by a heading that a keyboard can scroll, for a table with other
// columns than the facts'. The table inside sets its own width (`min-w-*`).
export function ScrollBox({
  labelledBy,
  children,
  className,
}: {
  labelledBy: string;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <div
      role="region"
      aria-labelledby={labelledBy}
      tabIndex={0}
      className={cn(
        "relative overflow-x-auto overscroll-x-contain rounded-b-xl border-t [scrollbar-width:thin]",
        className,
      )}
    >
      {children}
    </div>
  );
}

export function FactsTable({
  labelledBy,
  head = true,
  children,
}: {
  labelledBy: string;
  // Whether the columns are named above the rows.
  head?: boolean;
  children: React.ReactNode;
}) {
  const t = useTranslations("Details.columns");
  return (
    <ScrollBox labelledBy={labelledBy}>
      <table className="w-full min-w-128 table-fixed border-collapse text-sm">
        <colgroup>
          {COLUMNS.map((column) => (
            <col key={column} className={WIDTH[column]} />
          ))}
        </colgroup>
        {/* A one-entry section shows no column heads, but a screen reader still names its cells. */}
        <thead className={head ? undefined : "sr-only"}>
          <tr className="bg-background text-small text-muted-foreground">
            {COLUMNS.map((column) => (
              <th
                key={column}
                scope="col"
                className={cn(
                  "px-4 py-2 text-start font-medium sm:px-5",
                  column === "name" && cn(STICKY, "bg-background"),
                )}
              >
                {t(column)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </ScrollBox>
  );
}
