import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { hasLocale } from "next-intl";
import { getTranslations } from "next-intl/server";
import { parseBusinessId as parseId } from "../../../../../../../business/id";
import { businessParams, loadDetails, loadReview } from "../../../../../../../business/load";
import { suggestionPath } from "../../../../../../../business/sections";
import { DetailsLoadError } from "../../../../../../../components/details-load-error";
import { SuggestionView } from "../../../../../../../components/suggestion-view";
import { routing } from "../../../../../../../i18n/routing";

type Props = { params: Promise<{ locale: string; id: string; proposal: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) return {};
  const t = await getTranslations({ locale, namespace: "Suggestions" });
  return { title: t("pageTitle") };
}

// One suggestion, to correct and approve. It is looked up among what waits in this business. The API gives only
// those, so an id that was decided, one of another business and one nobody has look the same here: not waiting any
// more, with a way back. An address that is no id is a 404.
export default async function SuggestionPage({ params }: Props) {
  const { locale, id } = await businessParams(params);
  const proposalId = parseId((await params).proposal);
  if (proposalId === null) notFound();
  const [details, review] = await Promise.all([loadDetails(locale, id), loadReview(locale, id)]);
  if (details.status === "error" || review === null) {
    const t = await getTranslations({ locale, namespace: "Suggestions" });
    const path = suggestionPath(id, proposalId);
    return <DetailsLoadError locale={locale} title={t("pageName")} path={path} />;
  }
  const one = review.proposals.waiting.find((waiting) => waiting.id === proposalId) ?? null;
  return <SuggestionView details={details} one={one} />;
}
