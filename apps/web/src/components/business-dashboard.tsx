import { useTranslations } from "next-intl";
import { Card } from "@aibos/ui";
import type { BusinessView } from "../api/businesses";
import { ROLE_LABEL_KEY } from "../business/labels";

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
