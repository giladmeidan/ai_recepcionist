import { useLocale, useTranslations } from "next-intl";
import { cn } from "@aibos/ui";
import type { BusinessView } from "../api/businesses";
import { getPathname, Link } from "../i18n/navigation";
import { ProductMark } from "./app-shell";
import { LocaleSwitch } from "./locale-switch";
import { SignOutButton } from "./sign-out-button";

// The design's sidebar (Overview.dc.html), cut down to what exists: the product, the business, one
// group with "Overview" and the way back to the list, and the language switch where the design has
// the receptionist's status. The rest of the design's items come with the screens they open.
// T075 adds, above the switch, the way to the account and sign-out (no design draws them): the account
// link is an inactive item like "all businesses", sign-out is the quiet button lined up with the items.
// On a phone the three share one row that wraps, so the stacked sidebar grows by a row at most; from
// `md` they stack at the bottom, as the switch was alone.
// The whole sidebar is one `<nav>`, the switch included; it has no heading, so the page keeps its one
// `h1`. From `md` it is 232 px wide (border included) on the start side; below it, it stacks above
// the page at full width (no drawer, no menu button: two links do not need client state).
const ITEM = "flex h-10 items-center gap-2.5 rounded-lg px-3 text-sm";

export function AppSidebar({
  business,
}: {
  business: Pick<BusinessView, "id" | "name" | "category">;
}) {
  const locale = useLocale();
  const t = useTranslations("Sidebar");
  const account = useTranslations("Account");
  const header = useTranslations("Header");
  const categories = useTranslations("Categories");

  return (
    <nav
      aria-label={t("navLabel")}
      className="flex w-full flex-col gap-5 border-b px-3.5 py-5 md:w-58 md:shrink-0 md:border-e md:border-b-0"
    >
      <div className="px-2">
        <ProductMark productName={header("productName")} />
      </div>
      {/* The name is user content: text inside `<bdi>`, in a block that keeps the page's direction (so
          a Latin name in the Hebrew page starts at the start edge) and wraps (a 120-character name
          has no space to break at). The design shows the city under it; T074 adds that. */}
      <div className="rounded-tile border px-3 py-2.5">
        <div className="text-sm font-medium wrap-anywhere">
          <bdi>{business.name}</bdi>
        </div>
        <div className="text-xs text-muted-foreground">{categories(business.category)}</div>
      </div>
      <div className="flex flex-col gap-0.5">
        <span className="px-3 pb-1.5 text-xs text-muted-foreground">{t("groupDaily")}</span>
        {/* The only page under a business today, so it is always the current one. The first second
            page (T102) must compute `aria-current` from the path.
            A plain anchor, so it is a full request and every check runs again: a client-side link to
            the page it is on fetches the page but not the layout, so this sidebar would stay as drawn,
            with the old name, around the page's new answer or its error state. */}
        <a
          href={getPathname({ href: `/businesses/${business.id}`, locale })}
          aria-current="page"
          className={cn(ITEM, "bg-accent-faint font-medium text-foreground")}
        >
          <svg
            aria-hidden="true"
            width="16"
            height="16"
            viewBox="0 0 16 16"
            strokeWidth="1.5"
            strokeLinecap="round"
            strokeLinejoin="round"
            className="shrink-0 fill-none stroke-primary"
          >
            <rect x="2" y="2" width="5" height="5" rx="1" />
            <rect x="9" y="2" width="5" height="5" rx="1" />
            <rect x="2" y="9" width="5" height="5" rx="1" />
            <rect x="9" y="9" width="5" height="5" rx="1" />
          </svg>
          <span>{t("overview")}</span>
        </a>
      </div>
      {/* Outside the group: leaving this business is not one of its daily operations. */}
      <Link href="/businesses" className={cn(ITEM, "text-muted-foreground hover:text-foreground")}>
        <span>{t("allBusinesses")}</span>
      </Link>
      <div className="mt-auto flex flex-wrap items-center gap-x-2 gap-y-1 md:flex-col md:items-stretch md:gap-0.5">
        <Link href="/account" className={cn(ITEM, "text-muted-foreground hover:text-foreground")}>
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
    </nav>
  );
}
