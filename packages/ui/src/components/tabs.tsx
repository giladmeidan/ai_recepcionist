// Tabs that are links: each tab is a page (or a view in the query string), so the back button, a shared
// link and a reload all land on the same tab, and it works with no script. `TabsList` is the `<nav>`
// (name it with `aria-label`) holding a `<ul>`; `TabLink` is one `<li>` with an `<a>` (or, with
// `asChild`, the caller's link component), marked `aria-current="page"` when it is the one shown.
//
// Look: a hairline under the row; the current tab in navy with a 2 px cobalt line under it, the others
// in the secondary colour. Every tab is 44 px tall. When the row is wider than the screen (a phone), the
// row scrolls sideways on its own and the page does not (`overflow-x-auto`, `overscroll-x-contain`). With `wrap`, the
// tabs that do not fit go to a second line instead, each whole, so none is ever out of view (four tabs with counts on a
// phone or a tablet).
import * as React from "react";
import { Slot } from "@radix-ui/react-slot";
import { cn } from "../lib/utils";

function TabsList({
  className,
  listClassName,
  wrap = false,
  children,
  ...props
}: Omit<React.ComponentProps<"nav">, "aria-label"> & {
  "aria-label": string;
  // Classes for the `<ul>`.
  listClassName?: string;
  // The row wraps onto more lines instead of scrolling.
  wrap?: boolean;
}) {
  return (
    <nav data-slot="tabs" className={cn("min-w-0 border-b border-border", className)} {...props}>
      <ul
        className={cn(
          "-mb-px flex",
          wrap ? "flex-wrap" : "overflow-x-auto overscroll-x-contain [scrollbar-width:thin]",
          listClassName,
        )}
      >
        {children}
      </ul>
    </nav>
  );
}

function TabLink({
  current = false,
  asChild = false,
  className,
  ...props
}: React.ComponentProps<"a"> & {
  // This tab is the page shown.
  current?: boolean;
  asChild?: boolean;
}) {
  const Comp = asChild ? Slot : "a";
  return (
    <li className="shrink-0">
      <Comp
        data-slot="tab"
        aria-current={current ? "page" : undefined}
        className={cn(
          "flex min-h-11 items-center gap-2 border-b-2 border-transparent px-3.5 text-sm font-medium whitespace-nowrap text-muted-foreground transition-[color,border-color] hover:border-border hover:text-foreground aria-[current=page]:border-brand aria-[current=page]:text-primary",
          className,
        )}
        {...props}
      />
    </li>
  );
}

export { TabLink, TabsList };
