import { useTranslations } from "next-intl";
import { buttonVariants, Card, cn } from "@aibos/ui";
import type { BusinessView } from "../api/businesses";
import { ROLE_LABEL_KEY } from "../business/labels";
import { getPathname } from "../i18n/navigation";
import type { AppLocale } from "../i18n/locale";
import { AllBusinessesLink } from "./all-businesses-link";

// What the dashboard shows, for the answer of `GET /v1/businesses/{id}`: only what the API holds
// about a business (the design's KPIs and charts come with later phases). The name is user content,
// rendered as text inside `<bdi>`; the time zone is a Latin name inside a page that may be
// right-to-left, so it has its own left-to-right isolate.
export function BusinessDashboard({ business }: { business: BusinessView }) {
  const t = useTranslations("Dashboard");
  const roles = useTranslations("Businesses");
  const categories = useTranslations("Categories");

  return (
    <main>
      <h1 className="text-2xl font-medium wrap-anywhere">
        {t.rich("title", { name: () => <bdi>{business.name}</bdi> })}
      </h1>
      <Card className="mt-6">
        <dl className="grid gap-4">
          <div className="grid gap-1 sm:grid-cols-[9rem_1fr] sm:gap-x-8">
            <dt className="text-muted-foreground">{t("timeZone")}</dt>
            <dd>
              <bdi dir="ltr">{business.time_zone}</bdi>
            </dd>
          </div>
          <div className="grid gap-1 sm:grid-cols-[9rem_1fr] sm:gap-x-8">
            <dt className="text-muted-foreground">{t("category")}</dt>
            <dd>{categories(business.category)}</dd>
          </div>
          <div className="grid gap-1 sm:grid-cols-[9rem_1fr] sm:gap-x-8">
            <dt className="text-muted-foreground">{t("role")}</dt>
            <dd>{roles(ROLE_LABEL_KEY[business.role])}</dd>
          </div>
        </dl>
      </Card>
    </main>
  );
}

// The dashboard could not get its data. Its title is the plain "Overview" (`Dashboard.errorTitle`), because it names no business: the page has not been shown one. The
// link reloads this dashboard (a plain anchor, so every check runs again); `id` is the validated,
// lower-case id, never the raw request path. With no business there is no sidebar, so the state has
// its own link back to the list (T073 D2). Its frame is the header with the account link and sign-out
// (`businesses/[id]/layout.tsx` passes them; T075 D4: the state has no button of its own).
export function BusinessLoadError({ locale, id }: { locale: AppLocale; id: string }) {
  const t = useTranslations("Dashboard");
  const businesses = useTranslations("Businesses");
  return (
    <main>
      <AllBusinessesLink />
      <h1 className="text-2xl font-medium">{t("errorTitle")}</h1>
      <p role="alert" className="mt-2 text-muted-foreground">
        {t("loadError")}
      </p>
      <div className="mt-6">
        <a
          href={getPathname({ href: `/businesses/${id}`, locale })}
          className={cn(buttonVariants({ variant: "secondary" }))}
        >
          {businesses("retry")}
        </a>
      </div>
    </main>
  );
}
