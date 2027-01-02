import { cn, StrokeIcon } from "@aibos/ui";
import { CalendarIcon } from "./calendar-icon";

// The pages of one business in the sidebar, in the drawn order (T366, T371's look): a new page is one entry here (and
// its label in `Sidebar.*`). `path` is what follows `/businesses/<id>`. The daily pages come first, with icons (16 px
// strokes in the kit's frame) and no heading; the rest are two groups with a heading each and no icons. `diary`: shown
// only when the business books in our own diary.
export const SIDEBAR_ITEMS = [
  { path: "", group: "daily", label: "overview", Icon: GridIcon },
  // The customers who wrote on WhatsApp and what the receptionist did (T309): a bubble with lines.
  { path: "/conversations", group: "daily", label: "conversations", Icon: ConversationsIcon },
  // Our own diary, the day (T349).
  { path: "/diary", group: "daily", label: "diary", Icon: CalendarIcon, diary: true },

  // How she speaks (T211), the try-out, the scenarios before publishing (T306) and publishing (T307).
  { path: "/receptionist", group: "receptionist", label: "receptionist" },
  { path: "/playground", group: "receptionist", label: "playground" },
  { path: "/simulation", group: "receptionist", label: "simulation" },
  { path: "/publish", group: "receptionist", label: "publish" },

  { path: "/setup", group: "business", label: "setup" },
  { path: "/details", group: "business", label: "details" },
  // Who works (T348).
  { path: "/diary/staff", group: "business", label: "staff", diary: true },
  // The booking rules and their templates (T350).
  { path: "/diary/settings", group: "business", label: "diarySettings", diary: true },
  // A small gift for a regular customer (T373): with our diary, on or off.
  { path: "/diary/gift", group: "business", label: "diaryGift", diary: true },
  { path: "/integrations", group: "business", label: "integrations" },
  // The subscription and the details of the tax invoice (T452).
  { path: "/billing", group: "business", label: "billing" },
] as const;

// The two groups under the daily pages, each with the key of its heading.
export const SIDEBAR_GROUPS = [
  { group: "receptionist", heading: "groupReceptionist" },
  { group: "business", heading: "groupBusiness" },
] as const;

// The overview: four tiles.
function GridIcon({ className }: { className?: string }) {
  return (
    <StrokeIcon className={className}>
      <rect x="2" y="2" width="5" height="5" rx="1" />
      <rect x="9" y="2" width="5" height="5" rx="1" />
      <rect x="2" y="9" width="5" height="5" rx="1" />
      <rect x="9" y="9" width="5" height="5" rx="1" />
    </StrokeIcon>
  );
}

// The conversations: a speech bubble with two lines of text.
function ConversationsIcon({ className }: { className?: string }) {
  return (
    <StrokeIcon className={className}>
      <path d="M2.5 3.5h11v7h-6l-3 2.5v-2.5h-2zM5 6h6M5 8h3.5" />
    </StrokeIcon>
  );
}

export type SidebarItem = (typeof SIDEBAR_ITEMS)[number];

// What follows `/businesses/<id>` in a path with no locale (`usePathname` of `i18n/navigation`), or `""`.
export function businessSubpath(pathname: string): string {
  return /^\/businesses\/[^/]+(\/.*)$/.exec(pathname)?.[1] ?? "";
}

// The one item a page belongs to: the longest `path` the page is at or under. The overview's is empty, so
// it is the answer for a page that has no item of its own.
// The switch of diaries (T354) belongs to "חיבורים", which leads to it: our diary's own entry is there only while it is used.
export function currentItem(pathname: string): SidebarItem {
  const path = businessSubpath(pathname);
  const subpath = `${path === "/diary/switch" ? "/integrations" : path}/`;
  return SIDEBAR_ITEMS.filter((item) => subpath.startsWith(`${item.path}/`)).reduce((best, item) =>
    item.path.length > best.path.length ? item : best,
  );
}

// Sign-out, at the foot: a door with an arrow out of it, which follows the direction of the page.
export function SignOutIcon({ className }: { className?: string }) {
  return (
    <StrokeIcon className={cn("rtl:-scale-x-100", className)}>
      <path d="M9.5 2.5h-6v11h6M7 8h7M11.5 5.5L14 8l-2.5 2.5" />
    </StrokeIcon>
  );
}
