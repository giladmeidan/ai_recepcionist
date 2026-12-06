import type { Metadata } from "next";
import { hasLocale } from "next-intl";
import { getTranslations } from "next-intl/server";
import { businessParams, loadDetails, loadReview, loadSources } from "../../../../../business/load";
import { rememberedApproval } from "../../../../../business/saved-change";
import { viewOf, type SearchParams } from "../../../../../business/details-view";
import { detailsPath } from "../../../../../business/sections";
import { DetailsLoadError } from "../../../../../components/details-load-error";
import { DetailsOverview } from "../../../../../components/details-overview";
import { routing } from "../../../../../i18n/routing";
import { loadReadiness } from "../../../../../setup/load";
import { publishWarning } from "../../../../../setup/view";

type Props = { params: Promise<{ locale: string; id: string }> };
// The tab and the section of the facts (`business/details-view.ts`).
type PageProps = Props & { searchParams: Promise<SearchParams> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) return {};
  const t = await getTranslations({ locale, namespace: "Details" });
  return { title: t("pageTitle") };
}

// The first page of the Business Brain. The layout has already decided 404, sign-in and the state where the
// business itself cannot be read; here the Brain or the live version can still be missing. What was suggested
// and changed can be missing too, and the page is drawn without it. There is no `loading.tsx` here or above
// (`route-boundaries.test.ts`).
export default async function DetailsPage({ params, searchParams }: PageProps) {
  const { locale, id } = await businessParams(params);
  const { view, section } = viewOf(await searchParams);
  // How ready the Brain is, for the publish warning (T203): without it the button publishes at once, as before.
  // The uploaded documents are read for their tab only (T206).
  const [details, review, readiness, sources] = await Promise.all([
    loadDetails(locale, id),
    loadReview(locale, id),
    loadReadiness(locale, id),
    view === "sources" ? loadSources(locale, id) : null,
  ]);
  if (details.status === "error") {
    const t = await getTranslations({ locale, namespace: "Details" });
    return <DetailsLoadError locale={locale} title={t("title")} path={detailsPath(id)} />;
  }
  const { business, brain, live } = details;
  const approved = await rememberedApproval();
  return (
    <DetailsOverview
      business={business}
      brain={brain}
      live={live}
      review={review}
      approved={approved}
      view={view}
      section={section}
      sources={sources}
      warning={publishWarning(readiness)}
    />
  );
}
