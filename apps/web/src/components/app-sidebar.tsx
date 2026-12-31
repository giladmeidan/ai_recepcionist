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
import { currentItem, SIDEBAR_GROUPS, SIDEBAR_ITEMS } from "./sidebar-items";
import { SignOutButton } from "./sign-out-button";

// The design's sidebar (Overview.dc.html), cut down to what exists: the product, the business, the pages
// of `sidebar-items.tsx` in their groups, the way back to the list, and, where the design has the
// receptionist's status, the account, sign-out and the language switch (T075; no design draws them).
// The whole sidebar is one `<nav>`, the switch included; it has no heading, so the page keeps its one
// `h1`. From `md` it is 232 px wide (border included) on the start side. Below it, it is above the page:
// the mark, the business and a menu button, and the rest opens under them (T102 decision 6; the design
// has no phone screen).
//
// A client component for two reasons: the menu's open state, and the current page, which a layout cannot
// know on the server. The path is also right after a client-side redirect, when the layout is not drawn
// again.
//
// T216 (the light look): white, a hairline on the end side, as tall as the page from `md`, its content
// in a window-tall box that is sticky (it scrolls on its own if it is taller; T221). An item is 40 px
// (44 px on a phone, a thumb's size) with a 16 px icon; the current one is navy on the soft cobalt fill, weight 500, with a 3 px cobalt bar on
// its start edge (a `before:` box, so the markup is the same). The business has a tile with its first
// letter (decorative: the name is beside it). On a phone the bar is the logo and the menu button, the
// business under them, and the menu opens as a white panel over the page, under the bar.
//
// The open phone menu (T216 review, U1): the page under it is dimmed by the `overlay` scrim, and the nav
// is in the overlay layer so its bar (white, and positioned after the scrim) and the panel paint above
// the scrim. It closes on a press on the scrim (everywhere outside the nav), when the focus moves to
// something outside the nav (so Tab cannot reach a control the panel hides), and on Escape wherever the
// focus is, which also gives the focus back to the button. A focus lost to nothing (a press on the
// panel's padding, another window) leaves it open. From `md` the scrim is not drawn and the state shows
// nothing.
const ITEM =
  "relative flex h-11 items-center gap-2.5 rounded-lg px-3 text-sm transition-[color,background-color] md:h-10";
const INACTIVE = "text-muted-foreground hover:bg-secondary hover:text-foreground";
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
            the page is below them. The design has the city; until there is one, the category stands in. */}
          <div className="flex items-center gap-3 md:rounded-xl md:border md:bg-background md:p-2.5">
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
            !open && "max-md:hidden",
          )}
        >
          {SIDEBAR_GROUPS.map((group) => (
            <div key={group} className="flex flex-col gap-0.5">
              <span className="px-3 pb-1.5 text-overline text-muted-foreground uppercase">
                {t(group)}
              </span>
              {/* Plain anchors, so each is a full request and every check runs again: a client-side link
                between pages of one business fetches the page but not the layout, so this sidebar would
                stay as drawn around the page's new answer or its error state. */}
              {SIDEBAR_ITEMS.filter(
                (item) => item.group === group && (diary || !("diary" in item)),
              ).map((item) => (
                <a
                  key={item.path}
                  href={getPathname({ href: `/businesses/${business.id}${item.path}`, locale })}
                  aria-current={item === current ? "page" : undefined}
                  className={cn(ITEM, item === current ? CURRENT : INACTIVE)}
                >
                  <item.Icon
                    className={cn(
                      "shrink-0",
                      item === current ? "stroke-primary" : "stroke-current",
                    )}
                  />
                  <span>{t(item.label)}</span>
                  {item.path === "/details" && waiting > 0 && (
                    <CountBadge count={waiting} label={t("waiting", { count: waiting })} />
                  )}
                  {item.path === "/conversations" && waitingChats > 0 && (
                    <CountBadge
                      count={waitingChats}
                      label={t("waitingChats", { count: waitingChats })}
                    />
                  )}
                </a>
              ))}
            </div>
          ))}
          {/* Outside the groups: leaving this business is not one of its pages. */}
          <Link href="/businesses" className={cn(ITEM, INACTIVE)}>
            <span>{t("allBusinesses")}</span>
          </Link>
          {/* The account, sign-out and the language, under a hairline: one row that wraps on a phone, a
            column at the foot of the sidebar from `md`. */}
          <div className="mt-auto flex flex-wrap items-center gap-x-1 gap-y-1 border-t pt-3 md:flex-col md:items-stretch md:gap-0.5">
            <Link href="/account" className={cn(ITEM, INACTIVE)}>
              <span>{account("title")}</span>
            </Link>
            {/* 12 px of padding like the items; 11 px because the button has a 1 px (transparent)
              border, so its label starts where the items' labels do. `text-start` because a button
              centres its text by default, which would put the shorter label off the start edge;
              `font-normal` because the button is weight 500 and the items around it are 400. */}
            <SignOutButton
              locale={locale}
              className="h-11 w-full justify-start rounded-lg px-[11px] text-start text-sm font-normal md:h-10"
            />
            <LocaleSwitch className="h-11 justify-start px-[11px] font-normal md:h-10 md:w-full" />
          </div>
        </div>
      </div>
    </nav>
  );
}
