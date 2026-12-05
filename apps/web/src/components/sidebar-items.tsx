// The pages of one business in the sidebar, in order: a new page is one entry here (and its label in
// `Sidebar.*`). `path` is what follows `/businesses/<id>`. The icons are the design's, 16 px strokes.
export const SIDEBAR_ITEMS = [
  {
    path: "",
    group: "groupDaily",
    label: "overview",
    icon: (
      <>
        <rect x="2" y="2" width="5" height="5" rx="1" />
        <rect x="9" y="2" width="5" height="5" rx="1" />
        <rect x="2" y="9" width="5" height="5" rx="1" />
        <rect x="9" y="9" width="5" height="5" rx="1" />
      </>
    ),
  },
  {
    // The setup agent (T203), first of its group as in the design: a chat bubble.
    path: "/setup",
    group: "groupSetup",
    label: "setup",
    icon: <path d="M3 3h10v7H7l-3 3v-3H3z" />,
  },
  {
    path: "/details",
    group: "groupSetup",
    label: "details",
    icon: (
      <>
        <ellipse cx="8" cy="4" rx="5" ry="2" />
        <path d="M3 4v8c0 1.1 2.2 2 5 2s5-.9 5-2V4M3 8c0 1.1 2.2 2 5 2s5-.9 5-2" />
      </>
    ),
  },
  {
    path: "/playground",
    group: "groupSetup",
    label: "playground",
    // The design's flask (Simulation.dc.html): a try-out.
    icon: <path d="M6 2h4M7 2v4l-4 7a1 1 0 0 0 1 1.5h8a1 1 0 0 0 1-1.5l-4-7V2" />,
  },
] as const;

export type SidebarItem = (typeof SIDEBAR_ITEMS)[number];
export const SIDEBAR_GROUPS = [...new Set(SIDEBAR_ITEMS.map((item) => item.group))];

// What follows `/businesses/<id>` in a path with no locale (`usePathname` of `i18n/navigation`), or `""`.
export function businessSubpath(pathname: string): string {
  return /^\/businesses\/[^/]+(\/.*)$/.exec(pathname)?.[1] ?? "";
}

// The one item a page belongs to: the longest `path` the page is at or under. The overview's is empty, so
// it is the answer for a page that has no item of its own.
export function currentItem(pathname: string): SidebarItem {
  const subpath = `${businessSubpath(pathname)}/`;
  return SIDEBAR_ITEMS.filter((item) => subpath.startsWith(`${item.path}/`)).reduce((best, item) =>
    item.path.length > best.path.length ? item : best,
  );
}
