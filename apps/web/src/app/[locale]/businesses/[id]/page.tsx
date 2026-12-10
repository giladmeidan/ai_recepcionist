import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { hasLocale } from "next-intl";
import { getTranslations } from "next-intl/server";
import { BusinessDashboard } from "../../../../components/business-dashboard";
import { BusinessLoadError } from "../../../../components/business-load-error";
import { loadBusiness, loadLiveVersion } from "../../../../business/load";
import { parseBusinessId } from "../../../../business/id";
import { routing } from "../../../../i18n/routing";
import { loadReadiness, loadSession } from "../../../../setup/load";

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
export default async function BusinessPage({ params }: Props) {
  const { locale, id: rawId } = await params;
  if (!hasLocale(routing.locales, locale)) notFound();
  const id = parseBusinessId(rawId);
  if (id === null) notFound();

  // Whether a version was ever published, for the setup card at READY; not known, no card then.
  // How full the Brain is, for "the setup is complete": only at 100% (T307).
  const [result, session, live, readiness] = await Promise.all([
    loadBusiness(locale, id),
    loadSession(locale, id),
    loadLiveVersion(locale, id),
    loadReadiness(locale, id),
  ]);
  if (result.status === "error") return <BusinessLoadError id={id} />;
  return (
    <BusinessDashboard
      business={result.business}
      setup={session?.state ?? null}
      published={live.status === "ok" ? live.live !== null : null}
      percent={readiness?.percent ?? null}
    />
  );
}
