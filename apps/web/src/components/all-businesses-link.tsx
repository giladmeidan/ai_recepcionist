import { useTranslations } from "next-intl";
import { Link } from "../i18n/navigation";
import { BACK_LINE, BACK_LINK } from "./back-link";

// The way back to the businesses list on a page that has no sidebar: the create page, `/account`
// (T075, both states), and the dashboard's error state (which names no business, so it has no
// sidebar either). The text is the sidebar's own `Sidebar.allBusinesses`. A link is cobalt (design system 14).
export function AllBusinessesLink() {
  const t = useTranslations("Sidebar");
  return (
    <p className={BACK_LINE}>
      <Link href="/businesses" className={BACK_LINK}>
        {t("allBusinesses")}
      </Link>
    </p>
  );
}
