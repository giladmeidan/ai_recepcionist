import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { hasLocale } from "next-intl";
import { getTranslations } from "next-intl/server";
import { BusinessDashboard } from "../../../../components/business-dashboard";
import { BusinessFrame } from "../../../../components/business-frame";
import { BusinessLoadError } from "../../../../components/business-load-error";
import { OverviewRefresh } from "../../../../components/overview-refresh";
import { loadBusiness } from "../../../../business/load";
import { loadDashboard } from "../../../../business/overview-load";
import { parseBusinessId } from "../../../../business/id";
import { getPathname } from "../../../../i18n/navigation";
import { routing } from "../../../../i18n/routing";

type Props = { params: Promise<{ locale: string; id: string }> };

// The title names no business: the page title is the same for every dashboard.
export async function generateMetadata({ params }: Pick<Props, "params">): Promise<Metadata> {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) return {};
  const t = await getTranslations({ locale, namespace: "Dashboard" });
  return { title: t("pageTitle") };
}

// One business's dashboard. The layout has already decided 404, sign-in and the error state; the page
// asks `loadBusiness` for the same cached answer. It must not generate static params: with
// `dynamicParams = false` above it, that would 404 every id it did not list.
//
// The page draws itself again while it is open (T366). `BusinessFrame` keeps what it showed when one redraw cannot
// read the business.
export default async function BusinessPage({ params }: Props) {
  const { locale, id: rawId } = await params;
  if (!hasLocale(routing.locales, locale)) notFound();
  const id = parseBusinessId(rawId);
  if (id === null) notFound();

  const result = await loadBusiness(locale, id);
  const tree =
    result.status === "error" ? null : (
      <BusinessDashboard
        business={result.business}
        data={await loadDashboard(locale, result.business)}
      />
    );
  const pageUrl = getPathname({ href: `/businesses/${id}`, locale });
  return (
    <OverviewRefresh
      waitingUrl={getPathname({ href: `/businesses/${id}/conversations/waiting`, locale })}
      pageUrl={pageUrl}
    >
      <BusinessFrame businessId={id} tree={tree} failed={<BusinessLoadError id={id} />} />
    </OverviewRefresh>
  );
}
