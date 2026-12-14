import type { Metadata } from "next";
import { hasLocale } from "next-intl";
import { getTranslations } from "next-intl/server";
import { businessParams, loadBusiness } from "../../../../../business/load";
import { DetailsLoadError } from "../../../../../components/details-load-error";
import { SimulationScreen } from "../../../../../components/simulation-screen";
import { routing } from "../../../../../i18n/routing";
import { SCENARIO_PARAM } from "../../../../../simulation/choose";
import { loadSimulation } from "../../../../../simulation/load";

type Props = {
  params: Promise<{ locale: string; id: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
};

export async function generateMetadata({ params }: Pick<Props, "params">): Promise<Metadata> {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) return {};
  const t = await getTranslations({ locale, namespace: "Simulation" });
  return { title: t("pageTitle") };
}

// "סימולציה" (T306): the scenarios run on the draft, as text or as WhatsApp delivers them, with what the receptionist did
// and why a scenario failed. The layout above has decided 404, sign-in and the business's own error state; the page reads
// the overview, the run it shows and, when the address has `?scenario=<key>`, that scenario, so a reload shows the same
// one. There is no `loading.tsx` here or above (`route-boundaries.test.ts`).
export default async function SimulationPage({ params, searchParams }: Props) {
  const { locale, id } = await businessParams(params);
  const raw = (await searchParams)[SCENARIO_PARAM];
  const wanted = typeof raw === "string" ? raw : null;
  const [business, data] = await Promise.all([
    loadBusiness(locale, id),
    loadSimulation(locale, id, wanted),
  ]);
  if (business.status === "error" || data.status === "error") {
    const t = await getTranslations({ locale, namespace: "Simulation" });
    return (
      <DetailsLoadError
        locale={locale}
        title={t("title")}
        text={t("loadError")}
        path={`/businesses/${id}/simulation`}
      />
    );
  }
  return (
    <SimulationScreen
      businessId={id}
      timeZone={business.business.time_zone}
      overview={data.overview}
      run={data.run}
      chosen={data.chosen}
      scenario={data.scenario}
      detailError={data.detailError}
    />
  );
}
