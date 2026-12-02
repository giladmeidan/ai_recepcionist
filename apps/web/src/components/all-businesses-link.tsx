import { useTranslations } from "next-intl";
import { Link } from "../i18n/navigation";

// The way back to the businesses list on a page that has no sidebar: the create page, `/account`
// (T075, both states), and the dashboard's error state (which names no business, so it has no
// sidebar either). The text is the
// sidebar's own `Sidebar.allBusinesses`. It is the app's inline text link (`AuthLink`'s colours and
// underline; the global focus ring hugs the word; the 44 px tap target is an invisible `::after`),
// on a line of its own above the page's `h1`. No icon.
export function AllBusinessesLink() {
  const t = useTranslations("Sidebar");
  return (
    <p className="mb-4 text-small">
      <Link
        href="/businesses"
        className="relative rounded-sm font-medium text-primary underline underline-offset-4 after:absolute after:-inset-x-1 after:-inset-y-3.5 after:content-[''] hover:text-primary-hover"
      >
        {t("allBusinesses")}
      </Link>
    </p>
  );
}
