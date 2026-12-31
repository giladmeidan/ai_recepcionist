import type { Metadata } from "next";
import { hasLocale } from "next-intl";
import { getTranslations } from "next-intl/server";
import {
  businessParams,
  loadBookingTemplates,
  loadBrain,
  loadBusiness,
  loadDiaryDraft,
  loadDiarySettings,
} from "../../../../../../business/load";
import { weekOf } from "../../../../../../business/diary-draft";
import { rulesOf } from "../../../../../../business/diary-settings";
import { canEdit } from "../../../../../../business/labels";
import { diaryDraftPath } from "../../../../../../business/sections";
import { DetailsLoadError } from "../../../../../../components/details-load-error";
import { DiaryDraftScreen } from "../../../../../../components/diary-draft-screen";
import { routing } from "../../../../../../i18n/routing";

type Props = { params: Promise<{ locale: string; id: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) return {};
  const t = await getTranslations({ locale, namespace: "Diary" });
  return { title: t("draft.pageTitle") };
}

// The draft of our diary (T351). The layout above has decided 404 and sign-in. The API gives the draft to the owner
// and an administrator only, so it is not asked for anyone else. There is no `loading.tsx` here or above
// (`route-boundaries.test.ts`).
export default async function DiaryDraftPage({ params }: Props) {
  const { locale, id } = await businessParams(params);
  const t = await getTranslations({ locale, namespace: "Diary" });
  const failed = (
    <DetailsLoadError
      locale={locale}
      title={t("draft.titleStart")}
      text={t("draft.loadError")}
      path={diaryDraftPath(id)}
    />
  );
  const business = await loadBusiness(locale, id);
  if (business.status === "error") return failed;
  const manage = canEdit(business.business.role);
  const [draft, list, settings, brain] = await Promise.all([
    manage ? loadDiaryDraft(locale, id) : null,
    loadBookingTemplates(locale, id),
    loadDiarySettings(locale, id),
    loadBrain(locale, id),
  ]);
  if (
    draft?.status === "error" ||
    list.status === "error" ||
    settings.status === "error" ||
    brain.status === "error"
  ) {
    return failed;
  }
  return (
    <DiaryDraftScreen
      businessId={id}
      manage={manage}
      status={draft?.draft ?? null}
      templates={list.templates}
      rules={rulesOf(settings.settings)}
      defaults={rulesOf(list.defaults)}
      mode={settings.settings.mode}
      week={weekOf(brain.brain.hours)}
    />
  );
}
