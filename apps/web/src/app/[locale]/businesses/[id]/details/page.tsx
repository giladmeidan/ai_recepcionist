import type { Metadata } from "next";
import { hasLocale } from "next-intl";
import { getTranslations } from "next-intl/server";
import { businessParams, loadDetails } from "../../../../../business/load";
import { detailsPath } from "../../../../../business/sections";
import { DetailsLoadError } from "../../../../../components/details-load-error";
import { DetailsOverview } from "../../../../../components/details-overview";
import { routing } from "../../../../../i18n/routing";

type Props = { params: Promise<{ locale: string; id: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) return {};
  const t = await getTranslations({ locale, namespace: "Details" });
  return { title: t("pageTitle") };
}

// The landing page of a business's details. The layout has already decided 404, sign-in and the state
// where the business itself cannot be read; here the Brain or the live version can still be missing. There
// is no `loading.tsx` here or above (`route-boundaries.test.ts`).
export default async function DetailsPage({ params }: Props) {
  const { locale, id } = await businessParams(params);
  const details = await loadDetails(locale, id);
  if (details.status === "error") {
    const t = await getTranslations({ locale, namespace: "Details" });
    return <DetailsLoadError locale={locale} title={t("title")} path={detailsPath(id)} />;
  }
  const { business, brain, live } = details;
  return <DetailsOverview business={business} brain={brain} live={live} />;
}
