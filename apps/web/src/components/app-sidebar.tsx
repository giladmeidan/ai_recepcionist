"use client";

import { useEffect, useId, useRef, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Badge, BrandLogo, Button, cn } from "@aibos/ui";
import type { BusinessView } from "../api/businesses";
import { BADGE_REFRESH_MS } from "../conversations/constants";
import { pollWaiting } from "../conversations/poller";
import { holdTitlePrefix, titlePrefix } from "../conversations/tab-title";
import { getPathname, Link, usePathname } from "../i18n/navigation";
import { LocaleSwitch } from "./locale-switch";
import { currentItem, SIDEBAR_GROUPS, SIDEBAR_ITEMS, SignOutIcon } from "./sidebar-items";
import { SignOutButton } from "./sign-out-button";
import { TeamIcon } from "./team-icon";

// The sidebar as drawn for T366 (T371's look): the product; the business in a box with the way back to the list in
// it; the daily pages of `sidebar-items.tsx` with icons; the two groups, each a list named by its heading; and at the
// foot, under a hairline, the account, the language and sign-out. The whole sidebar is one `<nav>`, the foot included;
// the groups' names are not headings, so the page keeps its one `h1`. From `md` it is 232 px wide (border included)
// on the start side. Below it, it is above the page: the mark and a menu button, then the business with the way to the
// list at the end of its line, and the pages open under them: the groups in two columns, the foot in one row. The DOM
// order is the order seen, so Tab follows it.
//
// A client component for two reasons: the menu's open state, and the current page, which a layout cannot
// know on the server. The path is also right after a client-side redirect, when the layout is not drawn
// again.
//
// T216 (the light look): white, a hairline on the end side, as tall as the page from `md`, its content
// in a window-tall box that is sticky (it scrolls on its own if it is taller; T221). A row is 44 px on a phone (a
// thumb's size); from `md` a daily page's is 38 px and a grouped one's 32 px. The current one is navy on the soft
// cobalt fill, weight 500, with a 3 px cobalt bar on its start edge (a `before:` box, so the markup is the same). The
// business has a tile with its first letter (decorative: the name is beside it). On a phone the menu opens as a white
// panel over the page, under the bar.
//
// The open phone menu (T216 review, U1): the page under it is dimmed by the `overlay` scrim, and the nav
// is in the overlay layer so its bar (white, and positioned after the scrim) and the panel paint above
// the scrim. It closes on a press on the scrim (everywhere outside the nav), when the focus moves to
// something outside the nav (so Tab cannot reach a control the panel hides), and on Escape wherever the
// focus is, which also gives the focus back to the button. A focus lost to nothing (a press on the
// panel's padding, another window) leaves it open. From `md` the scrim is not drawn and the state shows
// nothing.
// `min-h`, not `h`: a long name wraps in a phone's two columns.
const ITEM =
  "relative flex min-h-11 items-center gap-2.5 rounded-lg px-3 text-sm transition-[color,background-color]";
const INACTIVE = "text-foreground hover:bg-secondary";
// The foot: quieter than the pages, and smaller on a phone, where the three share one row.
const FOOT =
  "relative flex min-h-11 items-center gap-2.5 rounded-lg px-3 text-small font-normal text-muted-foreground transition-[color,background-color] hover:bg-secondary hover:text-foreground md:min-h-9 md:text-sm";
// The two buttons of the foot are the kit's, which have their own height and a 1 px (transparent) border, so 11 px of
// padding lines their icons up with the link's.
const FOOT_BUTTON = "h-auto justify-start px-[11px]";
const CURRENT =
  "bg-accent font-medium text-primary before:absolute before:inset-y-2 before:start-0 before:w-0.75 before:rounded-e-full before:bg-brand";

// The first letter of the name, for the tile. `Array.from` so a letter outside the BMP stays whole.
function initial(name: string): string {
  return (Array.from(name.trim())[0] ?? "").toUpperCase();
}

function CountBadge({ count, label }: { count: number; label: string }) {
  return (
    <Badge
      tone="warning"
      className="ms-auto min-w-5.5 justify-center rounded-full px-1.5 tabular-nums"
    >
      <span aria-hidden="true" dir="ltr">
        {count > 99 ? "99+" : count}
      </span>
      <span className="sr-only">{label}</span>
    </Badge>
  );
}

// How many customers wait for a person (T360): the layout's number first, then the route's every 30 seconds, hidden tab
// or not; a call that fails keeps the last one. The tab's title carries it too, for as long as the sidebar is drawn.
function useWaitingChats(url: string, chats: { waiting: number | null } | undefined): number {
  const [held, setHeld] = useState({ chats, waiting: chats?.waiting ?? null });
  // Each draw of the layout brings a new object, so its number replaces a polled one even when it is the same as before.
  if (held.chats !== chats) setHeld({ chats, waiting: chats?.waiting ?? held.waiting });
  const watching = chats !== undefined;
  useEffect(() => {
    if (!watching) return;
    return pollWaiting({
      url,
      intervalMs: BADGE_REFRESH_MS,
      whileHidden: true,
      onWaiting: (waiting) => setHeld((last) => ({ ...last, waiting })),
    }).stop;
  }, [watching, url]);
  const count = watching ? (held.waiting ?? 0) : 0;
  useEffect(() => {
    if (count > 0) return holdTitlePrefix(titlePrefix(count));
  }, [count]);
  return count;
}

export function AppSidebar({
  business,
  city,
  waiting = 0,
  chats,
  diary = false,
}: {
  business: Pick<BusinessView, "id" | "name" | "category">;
  // Null when the business has no address yet, or it could not be read.
  city: string | null;
  // How many suggestions wait for a decision. 0 is also "not known" and "not for this person": no badge.
  waiting?: number;
  // The customers who wait for a person (T360). Absent: not for this person, so no badge and nothing is asked. A null
  // number is "not known".
  chats?: { waiting: number | null };
  // The business books in our own diary (T348): its pages are shown. False is also "could not be read".
  diary?: boolean;
}) {
  const locale = useLocale();
  const t = useTranslations("Sidebar");
  const account = useTranslations("Account");
  const header = useTranslations("Header");
  const categories = useTranslations("Categories");
  const current = currentItem(usePathname());
  const [open, setOpen] = useState(false);
  const menuId = useId();
  const button = useRef<HTMLButtonElement>(null);
  const waitingChats = useWaitingChats(
    getPathname({ href: `/businesses/${business.id}/conversations/waiting`, locale }),
    chats,
  );

  // While open, Escape anywhere closes it and puts the focus back on the button, so it is not left on a
  // link that is now hidden (or on the page under the scrim).
  useEffect(() => {
    if (!open) return;
    function closeOnEscape(event: KeyboardEvent) {
      if (event.key !== "Escape") return;
      setOpen(false);
      button.current?.focus();
    }
    document.addEventListener("keydown", closeOnEscape);
    return () => document.removeEventListener("keydown", closeOnEscape);
  }, [open]);

  // The focus went to something outside the nav: the menu would otherwise stay open over it.
  function closeOnFocusOut(event: React.FocusEvent<HTMLElement>) {
    const next = event.relatedTarget;
    if (open && next instanceof Node && !event.currentTarget.contains(next)) setOpen(false);
  }

  // One page's row. Plain anchors, so each is a full request and every check runs again: a client-side link between
  // pages of one business fetches the page but not the layout, so this sidebar would stay as drawn around the page's
  // new answer or its error state.
  const row = (item: (typeof SIDEBAR_ITEMS)[number]) => (
    <li key={item.path} className="flex">
      <a
        href={getPathname({ href: `/businesses/${business.id}${item.path}`, locale })}
        aria-current={item === current ? "page" : undefined}
        className={cn(
          ITEM,
          "w-full",
          "Icon" in item ? "md:min-h-9.5" : "md:min-h-8",
          item === current ? CURRENT : INACTIVE,
        )}
      >
        {"Icon" in item && (
          <item.Icon
            className={cn("shrink-0", item === current ? "stroke-primary" : "stroke-current")}
          />
        )}
        <span>{t(item.label)}</span>
        {item.path === "/details" && waiting > 0 && (
          <CountBadge count={waiting} label={t("waiting", { count: waiting })} />
        )}
        {item.path === "/conversations" && waitingChats > 0 && (
          <CountBadge count={waitingChats} label={t("waitingChats", { count: waitingChats })} />
        )}
      </a>
    </li>
  );
  const shown = SIDEBAR_ITEMS.filter((item) => diary || !("diary" in item));

  return (
    <nav
      aria-label={t("navLabel")}
      onBlur={closeOnFocusOut}
      className="relative flex w-full flex-col border-b bg-card max-md:z-overlay md:w-58 md:shrink-0 md:border-e md:border-b-0"
    >
      <div
        aria-hidden="true"
        data-slot="scrim"
        onClick={() => setOpen(false)}
        className={cn("fixed inset-0 bg-overlay md:hidden", !open && "hidden")}
      />
      {/* T221: the nav stretches to the page's height in the layout's row, so its white and its hairline
          run to the foot of a long page; what is in it stays in view in this window-tall box. On a phone
          the box is static, so the menu below still hangs from the nav. */}
      <div
        data-slot="sidebar-content"
        className="flex flex-col md:sticky md:top-0 md:h-dvh md:overflow-y-auto"
      >
        <div className="relative flex flex-col gap-2 bg-card px-4 py-2.5 md:gap-5 md:px-3.5 md:pt-5 md:pb-0">
          <div className="flex items-center justify-between gap-2 md:ps-2">
            <BrandLogo name={header("productName")} />
            <Button
              ref={button}
              variant="ghost"
              className="gap-2 px-3 text-foreground md:hidden"
              aria-expanded={open}
              aria-controls={menuId}
              onClick={() => setOpen(!open)}
            >
              <svg
                aria-hidden="true"
                viewBox="0 0 16 16"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.5"
                strokeLinecap="round"
                className="size-4"
              >
                <path d={open ? "M4 4l8 8M12 4l-8 8" : "M2.5 4.5h11M2.5 8h11M2.5 11.5h11"} />
              </svg>
              {t("menu")}
              {/* The menu holds the badge, and a phone shows no tab title: closed, the button says it (T360). */}
              {!open && waitingChats > 0 && (
                <CountBadge
                  count={waitingChats}
                  label={t("waitingChats", { count: waitingChats })}
                />
              )}
            </Button>
          </div>
          {/* The name and the city are user content: text inside `<bdi>`, in a block that keeps the page's
            direction (so a Latin name in the Hebrew page starts at the start edge). They wrap beside the
            page (a 120-character name has no space to break at) and are one line each on a phone, where
            the page is below them. The design has the city; until there is one, the category stands in.
            The way back to the list is with the business it leaves: at the end of its line on a phone,
            under a hairline in its box from `md`. */}
          <div className="flex items-center gap-2 md:flex-col md:items-stretch md:gap-1.5 md:rounded-xl md:border md:bg-background md:px-2.5 md:pt-2.5 md:pb-1">
            <div className="flex min-w-0 items-center gap-3 max-md:flex-1">
              <span
                aria-hidden="true"
                className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-primary text-sm font-semibold text-primary-foreground"
              >
                {initial(business.name)}
              </span>
              <div className="min-w-0 flex-1">
                <div className="text-sm font-medium text-foreground max-md:truncate md:wrap-anywhere">
                  <bdi>{business.name}</bdi>
                </div>
                <div className="text-caption text-muted-foreground max-md:truncate md:wrap-anywhere">
                  {city === null ? categories(business.category) : <bdi>{city}</bdi>}
                </div>
              </div>
            </div>
            <Link
              href="/businesses"
              className="flex min-h-11 shrink-0 items-center rounded-lg px-3 text-small text-muted-foreground hover:text-foreground md:min-h-8 md:rounded-none md:border-t md:px-0.5"
            >
              {t("allBusinesses")}
            </Link>
          </div>
        </div>
        <div
          id={menuId}
          className={cn(
            "flex flex-col gap-5 px-3 py-4 md:flex-1 md:px-3.5 md:py-5",
            "max-md:absolute max-md:inset-x-0 max-md:top-full max-md:z-dropdown max-md:border-y max-md:bg-card max-md:shadow-md",
            // T309 review E1: with ten pages the panel is taller than a phone. It scrolls on its own and
            // leaves a strip of the scrim below it (the bar is at most 150 px, so 12rem is enough), so a press
            // outside it can always close the menu and every item stays reachable.
            "max-md:max-h-[calc(100dvh-12rem)] max-md:overflow-y-auto max-md:overscroll-contain",
            // T366 review U3: the foot sticks to the panel's lower edge (so the panel has no padding under it), where
            // a short phone would else cut it off with no sign; the pages scroll under its hairline, and one that
            // takes the focus is scrolled clear of it.
            "max-md:scroll-pb-16 max-md:pb-0",
            !open && "max-md:hidden",
          )}
        >
          <ul className="flex flex-col gap-px">
            {shown.filter((item) => item.group === "daily").map(row)}
          </ul>
          {SIDEBAR_GROUPS.map(({ group, heading }) => (
            <div key={group} className="flex flex-col gap-1">
              <span
                id={`${menuId}-${group}`}
                className="px-3 text-caption font-medium text-muted-foreground"
              >
                {t(heading)}
              </span>
              <ul
                aria-labelledby={`${menuId}-${group}`}
                className="grid grid-cols-2 gap-x-2 md:flex md:flex-col md:gap-px"
              >
                {shown.filter((item) => item.group === group).map(row)}
              </ul>
            </div>
          ))}
          {/* The account, the language and sign-out, under a hairline: one row on a phone, without icons; from `md`
            a line and an icon each, at the foot of the sidebar. */}
          <div className="mt-auto flex items-center justify-between gap-1 border-t pt-2 max-md:sticky max-md:bottom-0 max-md:bg-card max-md:pb-2 md:flex-col md:items-stretch md:gap-0.5 md:pt-3.5">
            <Link href="/account" className={FOOT}>
              <TeamIcon className="shrink-0 max-md:hidden" />
              <span>{account("title")}</span>
            </Link>
            <LocaleSwitch className={cn(FOOT, FOOT_BUTTON, "[&_svg]:max-md:hidden")} />
            <SignOutButton
              locale={locale}
              className={cn(FOOT, FOOT_BUTTON, "text-start md:w-full")}
              icon={<SignOutIcon className="shrink-0 max-md:hidden" />}
            />
          </div>
        </div>
      </div>
    </nav>
  );
}
