import { useLocale, useTranslations } from "next-intl";
import { buttonVariants, Card } from "@aibos/ui";
import type { BusinessView } from "../api/businesses";
import { ROLE_LABEL_KEY } from "../business/labels";
import { getPathname } from "../i18n/navigation";
import { setupPath } from "../setup/paths";
import { setupOver, type OnboardingState } from "../setup/view";

// What the dashboard shows, for the answer of `GET /v1/businesses/{id}`: only what the API holds
// about a business (the design's KPIs and charts come with later phases). The name is user content,
// rendered as text inside `<bdi>`; the time zone is a Latin name inside a page that may be
// right-to-left, so it has its own left-to-right isolate.
//
// Until the setup is READY the dashboard links to the setup agent (T203, owner decision 5). `setup` is the session's
// state, or null when it could not be read (then no link: the sidebar has it).
export function BusinessDashboard({
  business,
  setup = null,
}: {
  business: BusinessView;
  setup?: OnboardingState | null;
}) {
  const t = useTranslations("Dashboard");
  const locale = useLocale();
  const roles = useTranslations("Businesses");
  const categories = useTranslations("Categories");

  return (
    <main>
      <h1 className="text-2xl font-medium wrap-anywhere">
        {t.rich("title", { name: () => <bdi>{business.name}</bdi> })}
      </h1>
      {setup !== null && !setupOver(setup) && (
        <Card className="mt-6 flex flex-wrap items-center justify-between gap-3">
          <div className="min-w-0">
            <h2 className="text-[15px] font-medium">{t("setupTitle")}</h2>
            <p className="text-small text-muted-foreground">{t("setupText")}</p>
          </div>
          <a
            href={getPathname({ href: setupPath(business.id), locale })}
            className={buttonVariants({ variant: "default" })}
          >
            {t(setup === "created" ? "setupStart" : "setupLink")}
          </a>
        </Card>
      )}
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
