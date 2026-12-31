import { useId } from "react";
import { useFormatter, useLocale, useTranslations } from "next-intl";
import { Badge, type BadgeTone, Card, cn, StrokeIcon } from "@aibos/ui";
import type { Overview } from "../api/overview";
import { changeTone, percentChange, type Metric, type Tone } from "../business/overview";
import { conversationsPath } from "../conversations/params";
import { getPathname } from "../i18n/navigation";
import { LINK } from "./overview-parts";

const METRICS: readonly Metric[] = ["customers", "bookings", "handoffs", "unanswered"];
const BADGE: Record<Tone, BadgeTone> = { good: "brand", warning: "warning", neutral: "neutral" };

// The change from the week before: an arrow and a signed number for the eye, a sentence for a screen reader, so it is
// never told by colour alone. The signed number is left to right, or "+38%" would flip in Hebrew.
function Change({ metric, percent }: { metric: Metric; percent: number }) {
  const t = useTranslations("Dashboard.week");
  const direction = percent > 0 ? "up" : percent < 0 ? "down" : "same";
  return (
    <Badge
      tone={BADGE[changeTone(metric, percent)]}
      data-change={direction}
      icon={
        direction === "same" ? undefined : (
          <StrokeIcon className="size-3">
            <path d={direction === "up" ? "M8 13V3M4 7l4-4 4 4" : "M8 3v10M4 9l4 4 4-4"} />
          </StrokeIcon>
        )
      }
    >
      <bdi dir="ltr" aria-hidden="true">{`${percent > 0 ? "+" : ""}${percent}%`}</bdi>
      <span className="sr-only">{t(direction, { percent: Math.abs(percent) })}</span>
    </Badge>
  );
}

// One bar a day, today's in the full colour. The bars are for the eye; each day says its number in words too.
function Chart({ days }: { days: Overview["week"]["days"] }) {
  const t = useTranslations("Dashboard.week");
  const format = useFormatter();
  const locale = useLocale();
  const headingId = useId();
  const most = Math.max(1, ...days.map((day) => day.customers));
  return (
    <Card className="mt-4">
      <h3 id={headingId} className="mb-4 text-sm font-semibold">
        {t("chart")}
      </h3>
      <ol aria-labelledby={headingId} className="flex items-end gap-2 sm:gap-4">
        {days.map(({ day, customers }, index) => {
          const today = index === days.length - 1;
          // A local day, not an instant: read and written in UTC.
          const date = new Date(`${day}T12:00:00Z`);
          return (
            <li key={day} className="flex min-w-0 flex-1 flex-col items-center gap-1">
              <span className="sr-only">
                {t("chartDay", {
                  day: format.dateTime(date, {
                    weekday: "long",
                    day: "numeric",
                    month: "long",
                    timeZone: "UTC",
                  }),
                  count: customers,
                })}
              </span>
              <span
                aria-hidden="true"
                className="flex h-32 w-full flex-col items-center justify-end"
              >
                <span className="mb-1 text-small tabular-nums">{customers}</span>
                <span
                  data-bar={today ? "today" : "day"}
                  className={cn(
                    "w-full max-w-14 rounded-t-sm",
                    today ? "bg-brand" : "bg-accent-border",
                  )}
                  style={{ height: `${(customers / most) * 6}rem` }}
                />
              </span>
              <span aria-hidden="true" className="text-caption text-muted-foreground">
                {today
                  ? t("chartToday")
                  : format.dateTime(date, {
                      weekday: locale === "he" ? "narrow" : "short",
                      timeZone: "UTC",
                    })}
              </span>
            </li>
          );
        })}
      </ol>
    </Card>
  );
}

// "7 הימים האחרונים" (T366): four numbers, each beside the week before it, and the customers of each day. Nothing is
// drawn as zero before the first WhatsApp chat.
export function OverviewWeek({
  businessId,
  overview,
}: {
  businessId: string;
  // Null: could not be read.
  overview: Overview | null;
}) {
  const t = useTranslations("Dashboard.week");
  const locale = useLocale();
  const headingId = useId();
  return (
    <section aria-labelledby={headingId} className="mt-8">
      <h2 id={headingId} className="mb-4 text-h2">
        {t("title")}
      </h2>
      {overview === null || !overview.has_chats ? (
        <Card className="text-sm text-muted-foreground">
          {t(overview === null ? "unknown" : "noChats")}
        </Card>
      ) : (
        <>
          <ul className="grid grid-cols-2 gap-4 lg:grid-cols-4">
            {METRICS.map((metric) => {
              const count = overview.week[metric];
              const previous = overview.previous?.[metric] ?? null;
              const percent = previous === null ? null : percentChange(count, previous);
              return (
                <li key={metric} data-metric={metric}>
                  <Card className="flex h-full flex-col gap-1.5 p-4 sm:p-5">
                    <h3 className="text-sm font-semibold">{t(`metrics.${metric}.title`)}</h3>
                    <p className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
                      <span data-count className="text-h1 tabular-nums">
                        {count}
                      </span>
                      {percent !== null && <Change metric={metric} percent={percent} />}
                    </p>
                    {previous !== null && (
                      <p className="text-small">
                        {t(`metrics.${metric}.previous`, { count: previous })}
                      </p>
                    )}
                    <p className="text-small text-muted-foreground">
                      {t(`metrics.${metric}.text`)}
                      {metric === "unanswered" && count > 0 && (
                        <>
                          {" "}
                          <a
                            href={getPathname({
                              href: conversationsPath(businessId, { filter: "unanswered" }),
                              locale,
                            })}
                            className={LINK}
                          >
                            {t("seeUnanswered")}
                          </a>
                        </>
                      )}
                    </p>
                  </Card>
                </li>
              );
            })}
          </ul>
          <Chart days={overview.week.days} />
        </>
      )}
    </section>
  );
}
