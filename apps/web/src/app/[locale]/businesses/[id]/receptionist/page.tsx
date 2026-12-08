import type { Metadata } from "next";
import { hasLocale } from "next-intl";
import { getTranslations } from "next-intl/server";
import {
  businessParams,
  loadDetails,
  loadPreferenceDefaults,
  loadReview,
} from "../../../../../business/load";
import { rememberedApproval } from "../../../../../business/saved-change";
import { receptionistPath } from "../../../../../business/sections";
import { DetailsLoadError } from "../../../../../components/details-load-error";
import { ReceptionistSettings } from "../../../../../components/receptionist-settings";
import { routing } from "../../../../../i18n/routing";

type Props = { params: Promise<{ locale: string; id: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) return {};
  const t = await getTranslations({ locale, namespace: "Receptionist" });
  return { title: t("pageTitle") };
}

// How the receptionist speaks (T211). The layout above has decided 404, sign-in and the state where the business
// itself cannot be read; here the Brain or the live version can still be missing, and what was suggested (and the two
// fixed texts that tell a standard suggestion) can be, and the page is drawn without them. There is no `loading.tsx`
// here or above (`route-boundaries.test.ts`).
export default async function ReceptionistPage({ params }: Props) {
  const { locale, id } = await businessParams(params);
  const [details, review, defaults] = await Promise.all([
    loadDetails(locale, id),
    loadReview(locale, id),
    loadPreferenceDefaults(locale, id),
  ]);
  if (details.status === "error") {
    const t = await getTranslations({ locale, namespace: "Receptionist" });
    return (
      <DetailsLoadError
        locale={locale}
        title={t("title")}
        text={t("loadError")}
        path={receptionistPath(id)}
      />
    );
  }
  return (
    <ReceptionistSettings
      details={details}
      review={review}
      defaults={defaults}
      approved={await rememberedApproval()}
    />
  );
}
