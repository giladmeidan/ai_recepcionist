// A row of a card that opens a page (the design's rows with a chevron), in a `<ul>`. A plain anchor, like the
// sidebar's items: the layout runs again.
export function LinkRow({ href, children }: { href: string; children: React.ReactNode }) {
  return (
    <li className="group border-t">
      <a
        href={href}
        className="flex items-center gap-4 px-5 py-3.5 transition-[background-color] group-last:rounded-b-xl hover:bg-secondary"
      >
        <span className="flex min-w-0 flex-1 flex-col gap-x-6 gap-y-1.5 sm:flex-row sm:items-center sm:justify-between">
          {children}
        </span>
        <svg
          aria-hidden="true"
          width="16"
          height="16"
          viewBox="0 0 16 16"
          strokeWidth="1.5"
          strokeLinecap="round"
          strokeLinejoin="round"
          className="shrink-0 fill-none stroke-muted-foreground rtl:-scale-x-100"
        >
          <path d="M6 3l5 5-5 5" />
        </svg>
      </a>
    </li>
  );
}
