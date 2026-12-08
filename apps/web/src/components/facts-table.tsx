import { useTranslations } from "next-intl";
import { cn } from "@aibos/ui";

// The table of facts of one section (the design's Knowledge table: fact, value, source), on its card with a hairline
// between rows. Where the card is narrower than the table (a phone, a tablet beside the sidebar) the table scrolls
// sideways inside its own box, never the page:
//  - fixed column widths (`table-fixed`, set by the heading row), so a value wraps inside its own cell and is never cut
//    by the box's edge; on a phone the name and the value fill the box and the source's start shows at its end edge,
//    so it reads as a box that scrolls;
//  - the fact's name stays at the start while the rest scrolls under it (`STICKY`, on the card's white);
//  - the box can take the focus, so a keyboard can scroll it too, and is named by the card's heading (`labelledBy`);
//  - it is `relative`, so what is drawn out of the flow inside it (the screen-reader words of a quote) is clipped by it
//    too and cannot widen the page.
// Shared by the section on the page and the search (`fact-search.tsx`).
export const CELL = "px-4 py-3 text-start align-top sm:px-5";
export const STICKY = "sticky start-0 z-sticky";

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
      <table className="w-full min-w-128 table-fixed border-collapse text-sm">
        <thead>
          <tr className="bg-background text-small text-muted-foreground">
            {(["name", "value", "source"] as const).map((column) => (
              <th
                key={column}
                scope="col"
                className={cn(
                  "px-4 py-2 text-start font-medium sm:px-5",
                  column === "name" && cn(STICKY, "w-28 bg-background sm:w-[28%]"),
                  column === "source" && "w-56 sm:w-[30%]",
                )}
              >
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
