"use client";

import { useId, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Button, cn } from "@aibos/ui";
import type { BusinessView } from "../api/businesses";
import { getPathname, Link, usePathname } from "../i18n/navigation";
import { ProductMark } from "./app-shell";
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
const ITEM = "flex h-10 items-center gap-2.5 rounded-lg px-3 text-sm";
const INACTIVE = "text-muted-foreground hover:text-foreground";

export function AppSidebar({
  business,
  city,
  waiting = 0,
}: {
  business: Pick<BusinessView, "id" | "name" | "category">;
  // Null when the business has no address yet, or it could not be read.
  city: string | null;
  // How many suggestions wait for a decision. 0 is also "not known" and "not for this person": no badge.
  waiting?: number;
}) {
  const locale = useLocale();
  const t = useTranslations("Sidebar");
  const account = useTranslations("Account");
  const header = useTranslations("Header");
  const categories = useTranslations("Categories");
  const current = currentItem(usePathname());
  const [open, setOpen] = useState(false);
  const menuId = useId();

  return (
    <nav
      aria-label={t("navLabel")}
      className="flex w-full flex-col gap-3 border-b px-3.5 py-3 md:w-58 md:shrink-0 md:gap-5 md:border-e md:border-b-0 md:py-5"
    >
      <div className="flex items-center justify-between gap-2 ps-2">
        <ProductMark productName={header("productName")} />
        <Button
          variant="secondary"
          className="px-3.5 md:hidden"
          aria-expanded={open}
          aria-controls={menuId}
          onClick={() => setOpen(!open)}
        >
          {t("menu")}
        </Button>
      </div>
      {/* The name and the city are user content: text inside `<bdi>`, in a block that keeps the page's
          direction (so a Latin name in the Hebrew page starts at the start edge). They wrap beside the
          page (a 120-character name has no space to break at) and are one line each on a phone, where
          the page is below them. The design has the city; until there is one, the category stands in. */}
      <div className="rounded-tile border px-3 py-2.5">
        <div className="text-sm font-medium max-md:truncate md:wrap-anywhere">
          <bdi>{business.name}</bdi>
        </div>
        <div className="text-xs text-muted-foreground max-md:truncate md:wrap-anywhere">
          {city === null ? categories(business.category) : <bdi>{city}</bdi>}
        </div>
      </div>
      <div id={menuId} className={cn("flex flex-col gap-5 md:flex-1", !open && "max-md:hidden")}>
        {SIDEBAR_GROUPS.map((group) => (
          <div key={group} className="flex flex-col gap-0.5">
            <span className="px-3 pb-1.5 text-xs text-muted-foreground">{t(group)}</span>
            {/* Plain anchors, so each is a full request and every check runs again: a client-side link
                between pages of one business fetches the page but not the layout, so this sidebar would
                stay as drawn around the page's new answer or its error state. */}
            {SIDEBAR_ITEMS.filter((item) => item.group === group).map((item) => (
              <a
                key={item.path}
                href={getPathname({ href: `/businesses/${business.id}${item.path}`, locale })}
                aria-current={item === current ? "page" : undefined}
                className={cn(
                  ITEM,
                  item === current ? "bg-accent-faint font-medium text-foreground" : INACTIVE,
                )}
              >
                <svg
                  aria-hidden="true"
                  width="16"
                  height="16"
                  viewBox="0 0 16 16"
                  strokeWidth="1.5"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  className={cn(
                    "shrink-0 fill-none",
                    item === current ? "stroke-primary" : "stroke-current",
                  )}
                >
                  {item.icon}
                </svg>
                <span>{t(item.label)}</span>
                {item.path === "/details" && waiting > 0 && (
                  <span className="ms-auto inline-flex h-5 min-w-5 items-center justify-center rounded-full bg-warning-soft px-1.5 font-mono text-xs font-normal text-warning">
                    <span aria-hidden="true" dir="ltr">
                      {waiting > 99 ? "99+" : waiting}
                    </span>
                    <span className="sr-only">{t("waiting", { count: waiting })}</span>
                  </span>
                )}
              </a>
            ))}
          </div>
        ))}
        {/* Outside the groups: leaving this business is not one of its pages. */}
        <Link href="/businesses" className={cn(ITEM, INACTIVE)}>
          <span>{t("allBusinesses")}</span>
        </Link>
        <div className="mt-auto flex flex-wrap items-center gap-x-2 gap-y-1 md:flex-col md:items-stretch md:gap-0.5">
          <Link href="/account" className={cn(ITEM, INACTIVE)}>
            <span>{account("title")}</span>
          </Link>
          {/* 40 px and 12 px of padding like the items; 11 px because the button has a 1 px (transparent)
              border, so its label starts where the items' labels do. `text-start` because a button
              centres its text by default, which would put the shorter label off the start edge;
              `font-normal` because the button is weight 500 and the items around it are 400. */}
          <SignOutButton
            locale={locale}
            className="h-10 w-full justify-start rounded-lg px-[11px] text-start text-sm font-normal"
          />
          <div className="md:pt-2.5">
            <LocaleSwitch />
          </div>
        </div>
      </div>
    </nav>
  );
}
