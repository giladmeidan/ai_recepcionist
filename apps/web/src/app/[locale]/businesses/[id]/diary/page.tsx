import type { Metadata } from "next";
import { hasLocale } from "next-intl";
import { getTranslations } from "next-intl/server";
import {
  businessParams,
  loadBrain,
  loadBusiness,
  loadDiaryAppointments,
  loadDiaryStaff,
  loadDiaryTimeOff,
  loadDiaryUse,
} from "../../../../../business/load";
import { parseDay } from "../../../../../business/diary-day";
import { addDays, localDay, startOfDay } from "../../../../../business/diary-time";
import { canBook, canEdit } from "../../../../../business/labels";
import { diaryPath } from "../../../../../business/sections";
import { DetailsLoadError } from "../../../../../components/details-load-error";
import { DiaryGoogle } from "../../../../../components/diary-google";
import { DiaryScreen } from "../../../../../components/diary-screen";
import { routing } from "../../../../../i18n/routing";

// The furthest a switch can look: the top of the API's `diary_switch_days` (`MAX_LIST_DAYS`), so that no
// setting of it hides an appointment here.
const AHEAD_DAYS = 366;

type Props = {
  params: Promise<{ locale: string; id: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
};

export async function generateMetadata({ params }: Pick<Props, "params">): Promise<Metadata> {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) return {};
  const t = await getTranslations({ locale, namespace: "Diary" });
  return { title: t("day.pageTitle") };
}

// "יומן" (T349): one day, `?day=YYYY-MM-DD` by the business's clock. The layout above has decided 404 and sign-in.
// A business that books through Google has no diary here, but for one that went back to it (T354): while appointments of
// our diary are ahead they stay here to read, and nothing can be changed. There is no `loading.tsx` here or above
// (`route-boundaries.test.ts`): a change of day shows its own pending state.
export default async function DiaryPage({ params, searchParams }: Props) {
  const { locale, id } = await businessParams(params);
  const asked = (await searchParams).day;
  const t = await getTranslations({ locale, namespace: "Diary" });
  const failed = (
    <DetailsLoadError
      locale={locale}
      title={t("day.title")}
      text={t("day.loadError")}
      path={diaryPath(id, typeof asked === "string" ? parseDay(asked, "") : "")}
    />
  );
  const business = await loadBusiness(locale, id);
  if (business.status === "error") return failed;
  const { time_zone: timeZone, role } = business.business;
  const use = await loadDiaryUse(locale, id);
  if (use === null) return failed;
  const google = use.mode === "google";

  const today = localDay(new Date(), timeZone);
  const day = parseDay(asked, today);
  if (google) {
    const [start, end] = [today, addDays(today, AHEAD_DAYS)].map((one) =>
      startOfDay(one, timeZone).toISOString(),
    ) as [string, string];
    const ahead = await loadDiaryAppointments(locale, id, start, end);
    if (ahead.status === "error") return failed;
    if (!ahead.entries.some((one) => one.status === "booked")) return <DiaryGoogle />;
  }
  const from = startOfDay(day, timeZone).toISOString();
  const to = startOfDay(addDays(day, 1), timeZone).toISOString();
  const [staff, brain, appointments, timeOff] = await Promise.all([
    loadDiaryStaff(locale, id),
    loadBrain(locale, id),
    loadDiaryAppointments(locale, id, from, to),
    loadDiaryTimeOff(locale, id, from, to),
  ]);
  if (
    staff.status === "error" ||
    brain.status === "error" ||
    appointments.status === "error" ||
    timeOff.status === "error"
  ) {
    return failed;
  }
  return (
    <DiaryScreen
      businessId={id}
      timeZone={timeZone}
      day={day}
      today={today}
      desk={canBook(role)}
      manage={canEdit(role)}
      locked={google ? "before" : use.paused ? "paused" : null}
      staff={staff.staff}
      services={brain.brain.services.map((service) => ({
        id: service.id,
        name: service.name,
        duration: service.duration_minutes ?? null,
      }))}
      appointments={appointments.entries}
      gift={appointments.gift ?? null}
      timeOff={timeOff.entries}
      dated={brain.brain.hours.filter((one) => one.on_date != null)}
      waitlist={!google && !use.paused && use.waitlist}
    />
  );
}
