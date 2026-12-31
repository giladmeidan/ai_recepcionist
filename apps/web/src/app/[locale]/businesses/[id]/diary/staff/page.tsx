import type { Metadata } from "next";
import { hasLocale } from "next-intl";
import { getTranslations } from "next-intl/server";
import {
  businessParams,
  loadBrain,
  loadBusiness,
  loadDiaryDraftIfRead,
  loadDiaryStaff,
  loadDiaryTimeOff,
} from "../../../../../../business/load";
import { addDays, DAYS_AHEAD, localDay, startOfDay } from "../../../../../../business/diary-time";
import { staffFill } from "../../../../../../business/diary-draft";
import { canEdit } from "../../../../../../business/labels";
import { staffPath } from "../../../../../../business/sections";
import { DetailsLoadError } from "../../../../../../components/details-load-error";
import { DiaryStaffScreen } from "../../../../../../components/diary-staff-screen";
import { routing } from "../../../../../../i18n/routing";

type Props = { params: Promise<{ locale: string; id: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) return {};
  const t = await getTranslations({ locale, namespace: "Diary" });
  return { title: t("pageTitle") };
}

// "צוות" (T348). The layout above has decided 404 and sign-in. The page opens in both booking modes; only the
// sidebar's entry depends on it. The time off read is from the start of today (the business's) for as far as a day can
// be chosen. There is no `loading.tsx` here or above (`route-boundaries.test.ts`).
export default async function StaffPage({ params }: Props) {
  const { locale, id } = await businessParams(params);
  const t = await getTranslations({ locale, namespace: "Diary" });
  const failed = (
    <DetailsLoadError
      locale={locale}
      title={t("title")}
      text={t("loadError")}
      path={staffPath(id)}
    />
  );
  const business = await loadBusiness(locale, id);
  if (business.status === "error") return failed;
  const { time_zone: timeZone, role } = business.business;
  const manage = canEdit(role);
  const today = localDay(new Date(), timeZone);
  const [staff, brain, timeOff, draft] = await Promise.all([
    loadDiaryStaff(locale, id),
    loadBrain(locale, id),
    loadDiaryTimeOff(
      locale,
      id,
      startOfDay(today, timeZone).toISOString(),
      startOfDay(addDays(today, DAYS_AHEAD + 1), timeZone).toISOString(),
    ),
    // Only for a link: the screen is drawn without it when it cannot be read.
    manage ? loadDiaryDraftIfRead(locale, id) : null,
  ]);
  if (staff.status === "error" || brain.status === "error" || timeOff.status === "error") {
    return failed;
  }
  return (
    <DiaryStaffScreen
      businessId={id}
      timeZone={timeZone}
      manage={manage}
      staff={staff.staff}
      services={brain.brain.services.map((service) => ({
        id: service.id,
        name: service.name,
        duration: service.duration_minutes ?? null,
      }))}
      timeOff={timeOff.entries}
      today={today}
      fill={staffFill(draft, brain.brain.employees, staff.staff)}
    />
  );
}
