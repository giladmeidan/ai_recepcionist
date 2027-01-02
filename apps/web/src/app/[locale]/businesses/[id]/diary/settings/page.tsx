import type { Metadata } from "next";
import { hasLocale } from "next-intl";
import { getTranslations } from "next-intl/server";
import {
  businessParams,
  loadBookingTemplates,
  loadBrain,
  loadBusiness,
  loadDiarySettings,
} from "../../../../../../business/load";
import { rulesOf } from "../../../../../../business/diary-settings";
import { canEdit } from "../../../../../../business/labels";
import { diarySettingsPath } from "../../../../../../business/sections";
import { DetailsLoadError } from "../../../../../../components/details-load-error";
import { DiarySettingsScreen } from "../../../../../../components/diary-settings-screen";
import { routing } from "../../../../../../i18n/routing";

type Props = { params: Promise<{ locale: string; id: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) return {};
  const t = await getTranslations({ locale, namespace: "Diary" });
  return { title: t("setup.pageTitle") };
}

// "הגדרת התורים" (T350). The layout above has decided 404 and sign-in. Like "צוות", the page opens in both booking
// modes; only the sidebar's entry depends on it. There is no `loading.tsx` here or above
// (`route-boundaries.test.ts`).
export default async function DiarySettingsPage({ params }: Props) {
  const { locale, id } = await businessParams(params);
  const t = await getTranslations({ locale, namespace: "Diary" });
  const failed = (
    <DetailsLoadError
      locale={locale}
      title={t("setup.title")}
      text={t("setup.loadError")}
      path={diarySettingsPath(id)}
    />
  );
  const business = await loadBusiness(locale, id);
  if (business.status === "error") return failed;
  const [settings, list, brain] = await Promise.all([
    loadDiarySettings(locale, id),
    loadBookingTemplates(locale, id),
    loadBrain(locale, id),
  ]);
  if (settings.status === "error" || list.status === "error" || brain.status === "error") {
    return failed;
  }
  return (
    <DiarySettingsScreen
      businessId={id}
      manage={canEdit(business.business.role)}
      category={business.business.category}
      settings={rulesOf(settings.settings)}
      waitlist={settings.settings.mode === "own" ? settings.settings.waitlist : null}
      templates={list.templates}
      defaults={rulesOf(list.defaults)}
      services={brain.brain.services.map((service) => ({
        id: service.id,
        name: service.name,
        duration: service.duration_minutes ?? null,
      }))}
    />
  );
}
