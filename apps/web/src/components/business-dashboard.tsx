import { useFormatter, useTranslations } from "next-intl";
import { PageHeader } from "@aibos/ui";
import type { BusinessView } from "../api/businesses";
import { canEdit, ROLE_LABEL_KEY } from "../business/labels";
import type { DashboardData } from "../business/overview-load";
import { OverviewSetup } from "./overview-setup";
import { OverviewStatus } from "./overview-status";
import { OverviewToday } from "./overview-today";
import { OverviewWaiting } from "./overview-waiting";
import { OverviewWeek } from "./overview-week";

// "סקירה" (T218, T366): one business's home. In this order: the setup while it is not done, is she working, what waits
// for the person, today's appointments, the last 7 days; the facts of the business are one quiet line at the foot. The
// name is user content, rendered as text inside `<bdi>`; the time zone is a Latin name inside a page that may be
// right-to-left, so it has its own left-to-right isolate.
export function BusinessDashboard({
  business,
  data,
}: {
  business: BusinessView;
  data: DashboardData;
}) {
  const t = useTranslations("Dashboard");
  const roles = useTranslations("Businesses");
  const categories = useTranslations("Categories");
  const format = useFormatter();
  const facts = [
    { term: t("timeZone"), value: <bdi dir="ltr">{business.time_zone}</bdi> },
    { term: t("category"), value: categories(business.category) },
    { term: t("role"), value: roles(ROLE_LABEL_KEY[business.role]) },
  ];

  return (
    <main>
      <PageHeader
        title={t.rich("title", { name: () => <bdi>{business.name}</bdi> })}
        titleProps={{ className: "wrap-anywhere" }}
        description={format.dateTime(data.now, {
          weekday: "long",
          day: "numeric",
          month: "long",
          timeZone: business.time_zone,
        })}
      />

      <div className="mt-6 flex flex-col gap-5">
        <OverviewSetup business={business} setup={data.setup} published={data.published} />
        <OverviewStatus
          businessId={business.id}
          published={data.published}
          whatsapp={data.whatsapp}
          calendar={data.calendar}
        />
        <div className="grid gap-5 lg:grid-cols-[3fr_2fr] lg:items-start">
          <OverviewWaiting businessId={business.id} decides={canEdit(business.role)} data={data} />
          <OverviewToday
            businessId={business.id}
            timeZone={business.time_zone}
            today={data.today}
            own={data.calendar === "own"}
          />
        </div>
      </div>

      {/* Before the first publish there is nothing to count: no zeros. */}
      {data.published !== false && (
        <OverviewWeek businessId={business.id} overview={data.overview} />
      )}

      <dl className="mt-8 flex flex-wrap gap-x-6 gap-y-1 text-small text-muted-foreground">
        {facts.map(({ term, value }) => (
          <div key={term} className="flex gap-1.5">
            <dt>{term}:</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
    </main>
  );
}
