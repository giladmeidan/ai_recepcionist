import { ChatIcon, FlaskIcon, StrokeIcon } from "@aibos/ui";
import { CalendarIcon } from "./calendar-icon";
import { TeamIcon } from "./team-icon";

// The pages of one business in the sidebar, in order: a new page is one entry here (and its label in
// `Sidebar.*`). `path` is what follows `/businesses/<id>`. The icons are the design's, 16 px strokes in the kit's
// frame; the chat bubble and the flask are the kit's own, because the create-business page draws them too (T221).
export const SIDEBAR_ITEMS = [
  { path: "", group: "groupDaily", label: "overview", Icon: GridIcon },
  // Our own diary, the day (T349), shown only when the business books in it (`diary`).
  { path: "/diary", group: "groupDaily", label: "diary", Icon: CalendarIcon, diary: true },
  // The customers who wrote on WhatsApp and what the receptionist did (T309, the design's Calls): a bubble with lines.
  { path: "/conversations", group: "groupDaily", label: "conversations", Icon: ConversationsIcon },
  // The setup agent (T203), first of its group as in the design: a chat bubble.
  { path: "/setup", group: "groupSetup", label: "setup", Icon: ChatIcon },
  { path: "/details", group: "groupSetup", label: "details", Icon: DatabaseIcon },
  // Who works (T348), shown only when the business books in our own diary (`diary`).
  { path: "/diary/staff", group: "groupSetup", label: "staff", Icon: TeamIcon, diary: true },
  // The booking rules and their templates (T350), with our own diary like "צוות".
  {
    path: "/diary/settings",
    group: "groupSetup",
    label: "diarySettings",
    Icon: ClockIcon,
    diary: true,
  },
  // How she speaks (T211): the design's three sliders (Config.dc.html).
  { path: "/receptionist", group: "groupSetup", label: "receptionist", Icon: SlidersIcon },
  // The connections (T303), after the receptionist's settings as in the design: a plug.
  { path: "/integrations", group: "groupSetup", label: "integrations", Icon: PlugIcon },
  // The design's flask (Simulation.dc.html): a try-out.
  { path: "/playground", group: "groupSetup", label: "playground", Icon: FlaskIcon },
  // The scenarios run on the draft before publishing (T306): a checklist. (The design draws the flask here; the
  // playground has it, so this page has its own mark.)
  { path: "/simulation", group: "groupSetup", label: "simulation", Icon: ChecklistIcon },
  // Publishing (T307), last of its group as in the design: what changes, the conditions, the history.
  { path: "/publish", group: "groupSetup", label: "publish", Icon: PublishIcon },
  // The subscription and the details of the tax invoice (T452): a card.
  { path: "/billing", group: "groupSetup", label: "billing", Icon: BillingIcon },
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

// The Business Brain: a database.
function DatabaseIcon({ className }: { className?: string }) {
  return (
    <StrokeIcon className={className}>
      <ellipse cx="8" cy="4" rx="5" ry="2" />
      <path d="M3 4v8c0 1.1 2.2 2 5 2s5-.9 5-2V4M3 8c0 1.1 2.2 2 5 2s5-.9 5-2" />
    </StrokeIcon>
  );
}

// The receptionist's settings: three lines, each with a knob.
function SlidersIcon({ className }: { className?: string }) {
  return (
    <StrokeIcon className={className}>
      <path d="M3 4h10M3 8h10M3 12h10" />
      <circle cx="6" cy="4" r="1.5" />
      <circle cx="10" cy="8" r="1.5" />
      <circle cx="5" cy="12" r="1.5" />
    </StrokeIcon>
  );
}

// The connections: a plug, the design's (Integrations.dc.html).
function PlugIcon({ className }: { className?: string }) {
  return (
    <StrokeIcon className={className}>
      <path d="M6 2v3M10 2v3M4 5h8v3a4 4 0 0 1-8 0zM8 12v2" />
    </StrokeIcon>
  );
}

// The simulation: three lines, each with a check mark.
function ChecklistIcon({ className }: { className?: string }) {
  return (
    <StrokeIcon className={className}>
      <path d="M2.5 4l1.2 1.2L5.8 3M2.5 8.5l1.2 1.2L5.8 7.5M2.5 13l1.2 1.2L5.8 12M8.5 4.2h5M8.5 8.7h5M8.5 13h5" />
    </StrokeIcon>
  );
}

// Publishing: an arrow up out of a tray.
function PublishIcon({ className }: { className?: string }) {
  return (
    <StrokeIcon className={className}>
      <path d="M8 10V2M5 5l3-3 3 3M2.5 10v3.5h11V10" />
    </StrokeIcon>
  );
}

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

// The booking rules: a clock.
function ClockIcon({ className }: { className?: string }) {
  return (
    <StrokeIcon className={className}>
      <circle cx="8" cy="8" r="5.5" />
      <path d="M8 5v3l2 1.5" />
    </StrokeIcon>
  );
}

// Billing: a card with a stripe.
function BillingIcon({ className }: { className?: string }) {
  return (
    <StrokeIcon className={className}>
      <rect x="2" y="3.5" width="12" height="9" rx="1.5" />
      <path d="M2 6.5h12M4.5 10h3" />
    </StrokeIcon>
  );
}
