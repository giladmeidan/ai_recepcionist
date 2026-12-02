import { useTranslations } from "next-intl";
import { cn } from "@aibos/ui";
import type { BusinessView } from "../api/businesses";
import { Link } from "../i18n/navigation";
import { ProductMark } from "./app-shell";
import { LocaleSwitch } from "./locale-switch";

// The design's sidebar (Overview.dc.html), cut down to what exists: the product, the business, one
// group with "Overview" and the way back to the list, and the language switch where the design has
// the receptionist's status. The rest of the design's items come with the screens they open.
// The whole sidebar is one `<nav>`, the switch included; it has no heading, so the page keeps its one
// `h1`. From `md` it is 232 px wide (border included) on the start side; below it, it stacks above
// the page at full width (no drawer, no menu button: two links do not need client state).
const ITEM = "flex h-10 items-center gap-2.5 rounded-lg px-3 text-sm";

export function AppSidebar({
  business,
}: {
  business: Pick<BusinessView, "id" | "name" | "category">;
}) {
  const t = useTranslations("Sidebar");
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
            page (T102) must compute `aria-current` from the path. */}
        <Link
          href={`/businesses/${business.id}`}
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
        </Link>
        <Link
          href="/businesses"
          className={cn(ITEM, "text-muted-foreground hover:text-foreground")}
        >
          <span>{t("allBusinesses")}</span>
        </Link>
      </div>
      <div className="mt-auto">
        <LocaleSwitch />
      </div>
    </nav>
  );
}

// The page of a business: the sidebar and the page's column side by side from `md`, stacked below it.
// The column is fluid (`min-w-0`, so a wide child shrinks it instead of the page scrolling sideways);
// below `md` it keeps the header frame's side padding.
export function SidebarFrame({
  business,
  children,
}: {
  business: Pick<BusinessView, "id" | "name" | "category">;
  children: React.ReactNode;
}) {
  return (
    <div className="flex flex-1 flex-col md:flex-row">
      <AppSidebar business={business} />
      <div className="min-w-0 flex-1 px-4 py-10 sm:px-6 md:px-8 md:pt-7 md:pb-10">{children}</div>
    </div>
  );
}
