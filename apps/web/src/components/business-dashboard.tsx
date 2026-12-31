import { useFormatter, useTranslations } from "next-intl";
import { cn, PageHeader } from "@aibos/ui";
import type { BusinessView } from "../api/businesses";
import type { GoLive } from "../business/go-live";
import { canEdit, canPublish, ROLE_LABEL_KEY } from "../business/labels";
import { nothingWaiting } from "../business/overview";
import type { DashboardData } from "../business/overview-load";
import { DEFAULT_TIME_ZONE } from "../business/rules";
import { OverviewGoLive } from "./go-live";
import { OverviewSetup } from "./overview-setup";
import { OverviewStatus } from "./overview-status";
import { OverviewToday } from "./overview-today";
import { OverviewWaiting } from "./overview-waiting";
import { OverviewWeek } from "./overview-week";

// "סקירה" (T218, T366): one business's home. In this order: the setup while it is not done, is she working, what waits
// for the person, today's appointments, the last 7 days; the facts of the business are one quiet line at the foot. The
// name is user content, rendered as text inside `<bdi>`; a time zone other than Israel's is a Latin name inside a page
// that may be right-to-left, so it has its own left-to-right isolate.
//
// Before the first publish there is little to say, and one next step: the go-live checklist (T365), which says that she is
// not answering yet and what is left, and only what really waits (or could not be read); today only for appointments in
// our own diary. Once a version was published, whether she
// works comes first and an unfinished setup below it.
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
  const create = useTranslations("CreateBusiness");
  const format = useFormatter();
  const decides = canEdit(business.role);
  const fresh = data.published === false;
  // Null is "not read": neither claimed.
  const wasPublished = data.published !== null && data.published !== false;
  const showWaiting = !fresh || !nothingWaiting(data, decides);
  const own = data.calendar === "own";
  const showToday = !fresh || (own && (data.today === null || data.today.total > 0));
  const facts = [
    {
      term: t("timeZone"),
      value:
        business.time_zone === DEFAULT_TIME_ZONE ? (
          create("timeZoneIsrael")
        ) : (
          <bdi dir="ltr">{business.time_zone}</bdi>
        ),
    },
    { term: t("category"), value: categories(business.category) },
    { term: t("role"), value: roles(ROLE_LABEL_KEY[business.role]) },
  ];

  const setup = (
    <OverviewSetup key="setup" business={business} setup={data.setup} published={wasPublished} />
  );
  const status = (
    <OverviewStatus
      key="status"
      businessId={business.id}
      published={data.published || null}
      whatsapp={data.whatsapp}
      calendar={data.calendar}
    />
  );

  // Only what the checklist draws from goes to the browser.
  const goLive: GoLive = {
    published: data.published,
    setup: data.setup,
    gates: data.gates,
    whatsapp: data.whatsapp,
    calendar: data.calendar,
    booking: data.booking,
  };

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
        {fresh ? (
          <OverviewGoLive
            businessId={business.id}
            data={goLive}
            writes={decides}
            publishes={canPublish(business.role)}
          />
        ) : wasPublished ? (
          [status, setup]
        ) : (
          [setup, status]
        )}
        {(showWaiting || showToday) && (
          <div
            className={cn(
              "grid gap-5 lg:items-start",
              showWaiting && showToday && "lg:grid-cols-[3fr_2fr]",
            )}
          >
            {showWaiting && (
              <OverviewWaiting businessId={business.id} decides={decides} data={data} />
            )}
            {showToday && (
              <OverviewToday
                businessId={business.id}
                timeZone={business.time_zone}
                today={data.today}
                calendar={data.calendar}
              />
            )}
          </div>
        )}
      </div>

      {/* Before the first publish there is nothing to count: no zeros. */}
      {!fresh && <OverviewWeek businessId={business.id} overview={data.overview} />}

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
