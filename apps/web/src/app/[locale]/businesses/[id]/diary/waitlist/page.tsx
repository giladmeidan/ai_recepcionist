import type { Metadata } from "next";
import { hasLocale } from "next-intl";
import { getTranslations } from "next-intl/server";
import {
  businessParams,
  loadBrain,
  loadBusiness,
  loadDiaryStaff,
  loadDiaryUse,
  loadWaitlist,
} from "../../../../../../business/load";
import { localDay } from "../../../../../../business/diary-time";
import { canBook, canEdit } from "../../../../../../business/labels";
import { waitlistPath } from "../../../../../../business/sections";
import { DetailsLoadError } from "../../../../../../components/details-load-error";
import {
  NoWaitlist,
  WaitlistScreen,
  type NoList,
} from "../../../../../../components/diary-waitlist-screen";
import { routing } from "../../../../../../i18n/routing";

type Props = { params: Promise<{ locale: string; id: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) return {};
  const t = await getTranslations({ locale, namespace: "Diary" });
  return { title: t("waitlist.pageTitle") };
}

// "רשימת המתנה" (T394). `loadBusiness` decides 404 and sign-in here too: a move in the browser does not run the layout.
// Off, on Google or while the diary is paused nothing of the list is asked. There is no `loading.tsx` here or above
// (`route-boundaries.test.ts`).
export default async function WaitlistPage({ params }: Props) {
  const { locale, id } = await businessParams(params);
  const t = await getTranslations({ locale, namespace: "Diary" });
  const failed = (
    <DetailsLoadError
      locale={locale}
      title={t("waitlist.title")}
      text={t("waitlist.loadError")}
      path={waitlistPath(id)}
    />
  );
  const business = await loadBusiness(locale, id);
  if (business.status === "error") return failed;
  const { role, time_zone: timeZone } = business.business;
  const use = await loadDiaryUse(locale, id);
  if (use === null) return failed;
  const none = (why: NoList) => <NoWaitlist businessId={id} why={why} manage={canEdit(role)} />;
  if (use.mode === "google") return none("google");
  if (use.paused) return none("paused");
  if (!use.waitlist) return none("off");

  const [list, staff, brain] = await Promise.all([
    loadWaitlist(locale, id),
    loadDiaryStaff(locale, id),
    loadBrain(locale, id),
  ]);
  if (list.status === "error" || staff.status === "error" || brain.status === "error") {
    return failed;
  }
  // Turned off between the two reads.
  if (!list.list.on) return none("off");
  return (
    <WaitlistScreen
      businessId={id}
      timeZone={timeZone}
      today={localDay(new Date(), timeZone)}
      desk={canBook(role)}
      list={list.list}
      staff={staff.staff}
      services={brain.brain.services.map((service) => ({
        id: service.id,
        name: service.name,
        duration: service.duration_minutes ?? null,
      }))}
    />
  );
}
