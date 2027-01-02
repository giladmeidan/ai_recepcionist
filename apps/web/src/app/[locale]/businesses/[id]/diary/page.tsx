import type { Metadata } from "next";
import { hasLocale } from "next-intl";
import { getTranslations } from "next-intl/server";
import {
  businessParams,
  loadBrain,
  loadBusiness,
  loadDiaryAppointments,
  loadDiaryMode,
  loadDiaryStaff,
  loadDiaryTimeOff,
} from "../../../../../business/load";
import { parseDay } from "../../../../../business/diary-day";
import { addDays, localDay, startOfDay } from "../../../../../business/diary-time";
import { canBook, canEdit } from "../../../../../business/labels";
import { diaryPath } from "../../../../../business/sections";
import { DetailsLoadError } from "../../../../../components/details-load-error";
import { DiaryGoogle } from "../../../../../components/diary-google";
import { DiaryScreen } from "../../../../../components/diary-screen";
import { routing } from "../../../../../i18n/routing";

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
// A business that books through Google has no diary here. There is no `loading.tsx` here or above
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
  const mode = await loadDiaryMode(locale, id);
  if (mode === null) return failed;
  if (mode === "google") return <DiaryGoogle />;

  const today = localDay(new Date(), timeZone);
  const day = parseDay(asked, today);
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
    />
  );
}
