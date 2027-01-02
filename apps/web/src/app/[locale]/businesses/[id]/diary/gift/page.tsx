import type { Metadata } from "next";
import { hasLocale } from "next-intl";
import { getTranslations } from "next-intl/server";
import {
  businessParams,
  loadBusiness,
  loadDiaryMode,
  loadGiftRule,
  loadGiftTerms,
} from "../../../../../../business/load";
import { canEdit } from "../../../../../../business/labels";
import { giftPath } from "../../../../../../business/sections";
import { DetailsLoadError } from "../../../../../../components/details-load-error";
import { DiaryGiftGoogle, DiaryGiftScreen } from "../../../../../../components/diary-gift-screen";
import { routing } from "../../../../../../i18n/routing";

type Props = { params: Promise<{ locale: string; id: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) return {};
  const t = await getTranslations({ locale, namespace: "Diary" });
  return { title: t("gift.pageTitle") };
}

// "מתנה ללקוח קבוע" (T373). `loadBusiness` decides 404 and sign-in here too: a move from the menu does not run the
// layout. A business that books through Google has no count, and its terms are not asked. Terms that cannot be read
// leave the form: their box alone says so. There is no `loading.tsx` here or above (`route-boundaries.test.ts`).
export default async function GiftPage({ params }: Props) {
  const { locale, id } = await businessParams(params);
  const t = await getTranslations({ locale, namespace: "Diary" });
  const failed = (
    <DetailsLoadError
      locale={locale}
      title={t("gift.title")}
      text={t("gift.loadError")}
      path={giftPath(id)}
    />
  );
  const business = await loadBusiness(locale, id);
  if (business.status === "error") return failed;
  const mode = await loadDiaryMode(locale, id);
  if (mode === null) return failed;
  if (mode === "google") return <DiaryGiftGoogle />;

  const [rule, terms] = await Promise.all([loadGiftRule(locale, id), loadGiftTerms(locale, id)]);
  if (rule.status === "error") return failed;
  return (
    <DiaryGiftScreen
      businessId={id}
      manage={canEdit(business.business.role)}
      rule={rule.rule}
      terms={terms.status === "ok" ? terms.terms : null}
    />
  );
}
