"use client";

import { useEffect, useRef } from "react";

// A row of links that scrolls sideways when it does not fit (the section chips on a phone, T213). The one
// that is current (`aria-current`) is brought into the row when the page opens, so it is never cut off at the edge.
// Only the row scrolls, never the page. Without a script the row starts at its first item.
const MARGIN = 16;

function bringCurrentIntoView(list: HTMLElement | null | undefined) {
  const item = list?.querySelector("[aria-current]");
  if (!list || !item) return;
  const outer = list.getBoundingClientRect();
  const inner = item.getBoundingClientRect();
  const by =
    inner.left - MARGIN < outer.left
      ? inner.left - MARGIN - outer.left
      : inner.right + MARGIN > outer.right
        ? inner.right + MARGIN - outer.right
        : 0;
  if (by !== 0) list.scrollLeft += by;
}

export function ScrollRow({
  className,
  children,
}: {
  className: string;
  children: React.ReactNode;
}) {
  const row = useRef<HTMLUListElement>(null);
  useEffect(() => bringCurrentIntoView(row.current), []);
  return (
    <ul ref={row} className={className}>
      {children}
    </ul>
  );
}
