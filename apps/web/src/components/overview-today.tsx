import { useId } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Card } from "@aibos/ui";
import { clockOf } from "../business/diary-time";
import type { TodayList } from "../business/overview";
import { diaryPath } from "../business/sections";
import { getPathname } from "../i18n/navigation";
import { Times } from "./diary-text";
import { LINK } from "./overview-parts";

const GOOGLE_CALENDAR = "https://calendar.google.com/calendar/";

// "התורים היום" (T366): the diary's booked appointments with our diary; with Google only what she booked, said so, with
// the way to Google. A customer's name is text in `<bdi>`.
export function OverviewToday({
  businessId,
  timeZone,
  today,
  own,
}: {
  businessId: string;
  timeZone: string;
  // Null: could not be read.
  today: TodayList | null;
  own: boolean;
}) {
  const t = useTranslations("Dashboard.today");
  const locale = useLocale();
  const headingId = useId();
  const more = today === null ? 0 : today.total - today.items.length;
  const link = `inline-flex min-h-11 items-center text-sm ${LINK}`;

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
            {today.items.length === 0 ? (
              <p className="border-t px-5 py-3.5 text-sm text-foreground">{t("none")}</p>
            ) : (
              <ul>
                {today.items.map((one) => (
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
                    <span className="flex min-w-0 flex-col gap-0.5 wrap-anywhere">
                      <bdi className="font-semibold">{one.customer_name}</bdi>
                      <bdi className="text-small text-muted-foreground">{one.service_name}</bdi>
                    </span>
                  </li>
                ))}
              </ul>
            )}
            <div className="border-t px-5 py-3.5 text-small text-muted-foreground">
              {more > 0 && <p>{t("more", { count: more })}</p>}
              {!own && <p>{t("onlyHers")}</p>}
              <p>{t("tomorrow", { count: today.tomorrow })}</p>
              {own ? (
                <a href={getPathname({ href: diaryPath(businessId), locale })} className={link}>
                  {t("openDiary")}
                </a>
              ) : (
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
