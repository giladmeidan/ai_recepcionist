import { useTranslations } from "next-intl";
import { cn } from "@aibos/ui";
import { Link } from "../i18n/navigation";
import { BACK_LINE, BACK_LINK } from "./back-link";

// The way back to the businesses list on a page that has no sidebar: the create page, `/account`
// (T075, both states), and the dashboard's error state (which names no business, so it has no
// sidebar either). The text is the sidebar's own `Sidebar.allBusinesses`. T218: a link is cobalt (design system 14);
// `back-link.ts` is shared with the Brain's pages, which move with their own screen task, so the colour is set here.
export function AllBusinessesLink() {
  const t = useTranslations("Sidebar");
  return (
    <p className={BACK_LINE}>
      <Link href="/businesses" className={cn(BACK_LINK, "text-brand hover:text-brand-hover")}>
        {t("allBusinesses")}
      </Link>
    </p>
  );
}
