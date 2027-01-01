import { useId } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Badge, Card } from "@aibos/ui";
import { clockOf } from "../business/diary-time";
import type { CalendarState, TodayList } from "../business/overview";
import { diaryPath, integrationsPath } from "../business/sections";
import { getPathname } from "../i18n/navigation";
import { Times } from "./diary-text";
import { LINK } from "./overview-parts";

const GOOGLE_CALENDAR = "https://calendar.google.com/calendar/";

// The first of the day are listed, so the week's numbers are not screens away; how many more there are is said.
const SHOWN = 6;

// "התורים היום" (T366): the diary's booked appointments with our diary; with Google only what she booked, said so, with
// the way to Google, or, with no calendar connected, that she cannot book and the way to the connections; the local demo
// calendar has neither. A customer's name is text in `<bdi>`.
export function OverviewToday({
  businessId,
  timeZone,
  today,
  calendar,
}: {
  businessId: string;
  timeZone: string;
  // Null: could not be read.
  today: TodayList | null;
  // Null: could not be read, so neither Google's link nor "cannot book" is claimed.
  calendar: CalendarState | null;
}) {
  const t = useTranslations("Dashboard.today");
  const status = useTranslations("Dashboard.status");
  const locale = useLocale();
  const headingId = useId();
  const items = today?.items.slice(0, SHOWN) ?? [];
  const more = today === null ? 0 : today.total - items.length;
  const giftsDue = today?.giftsDue ?? 0;
  const link = `inline-flex min-h-11 items-center text-sm ${LINK}`;
  const own = calendar === "own";
  const unconnected = calendar === "google_none" || calendar === "google_reconnect";

  return (
    <section aria-labelledby={headingId}>
      <Card className="p-0">
        <h2 id={headingId} className="px-5 pt-5 pb-3 text-h3">
          {t("title")}{" "}
          {today !== null && today.total > 0 && (
            <span className="font-normal text-muted-foreground">{today.total}</span>
          )}
        </h2>
        {today === null ? (
          <p className="border-t px-5 py-3.5 text-sm text-muted-foreground">{t("unknown")}</p>
        ) : (
          <>
            {items.length === 0 ? (
              <p className="border-t px-5 py-3.5 text-sm text-foreground">{t("none")}</p>
            ) : (
              <ul>
                {items.map((one) => (
                  <li key={one.id} className="flex gap-4 border-t px-5 py-3.5 text-sm">
                    <span className="shrink-0 font-medium tabular-nums">
                      {one.ends_at === null ? (
                        <bdi dir="ltr">{clockOf(one.starts_at, timeZone)}</bdi>
                      ) : (
                        <Times
                          from={clockOf(one.starts_at, timeZone)}
                          to={clockOf(one.ends_at, timeZone)}
                        />
                      )}
                    </span>
                    {/* `items-start`: a `<bdi>` takes its direction from its own words, and stretched across the column a
                      name in the other one would sit at the far edge. */}
                    <span className="flex min-w-0 flex-col items-start gap-0.5 wrap-anywhere">
                      <bdi className="font-semibold">{one.customer_name}</bdi>
                      <bdi className="text-small text-muted-foreground">{one.service_name}</bdi>
                    </span>
                    {one.gift && (
                      <Badge tone="brand" className="ms-auto shrink-0 self-center" data-mark="gift">
                        {t("gift")}
                      </Badge>
                    )}
                  </li>
                ))}
              </ul>
            )}
            <div className="border-t px-5 py-3.5 text-small text-muted-foreground">
              {giftsDue > 0 && (
                <p className="font-semibold text-foreground" data-gifts-due>
                  {t("giftsDue", { count: giftsDue })}
                </p>
              )}
              {more > 0 && <p>{t("more", { count: more })}</p>}
              {!own && calendar !== "google_none" && calendar !== "demo" && <p>{t("onlyHers")}</p>}
              <p>{t("tomorrow", { count: today.tomorrow })}</p>
              {unconnected && (
                <p>
                  {t("noCalendar")}{" "}
                  <a
                    href={getPathname({ href: integrationsPath(businessId), locale })}
                    className={link}
                  >
                    {status("toConnections")}
                  </a>
                </p>
              )}
              {own && (
                <a href={getPathname({ href: diaryPath(businessId), locale })} className={link}>
                  {t("openDiary")}
                </a>
              )}
              {calendar === "google" && (
                <a
                  href={GOOGLE_CALENDAR}
                  target="_blank"
                  rel="noopener noreferrer"
                  className={link}
                >
                  {t("openGoogle")}
                </a>
              )}
            </div>
          </>
        )}
      </Card>
    </section>
  );
}
