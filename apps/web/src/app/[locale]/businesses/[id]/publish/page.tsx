import type { Metadata } from "next";
import { hasLocale } from "next-intl";
import { getTranslations } from "next-intl/server";
import {
  businessParams,
  loadBusiness,
  loadPublishView,
  loadSimulationOverview,
} from "../../../../../business/load";
import { nothingWaits, simulationRunning } from "../../../../../business/publish-state";
import { publishPath } from "../../../../../business/sections";
import { DetailsLoadError } from "../../../../../components/details-load-error";
import { PublishScreen } from "../../../../../components/publish-screen";
import { routing } from "../../../../../i18n/routing";

type Props = { params: Promise<{ locale: string; id: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) return {};
  const t = await getTranslations({ locale, namespace: "Publish" });
  return { title: t("pageTitle") };
}

// Publishing (T307). The layout above has decided 404, sign-in and the state where the business itself cannot be
// read. The view (the draft's hash, the gates, the changes, the history) is the page's one read: with no view there
// is nothing to approve, so the page says so and offers a retry instead of a publish button. There is no
// `loading.tsx` here or above (`route-boundaries.test.ts`). While the simulation's condition is not met, the simulation is
// read too: the run to follow while one is going (T363), and whether a short test will do (T369).
export default async function PublishPage({ params }: Props) {
  const { locale, id } = await businessParams(params);
  const [business, read] = await Promise.all([
    loadBusiness(locale, id),
    loadPublishView(locale, id),
  ]);
  if (business.status === "error" || read.status === "error") {
    const t = await getTranslations({ locale, namespace: "Publish" });
    return (
      <DetailsLoadError
        locale={locale}
        title={t("title")}
        text={t("loadError")}
        path={publishPath(id)}
      />
    );
  }
  const { view } = read;
  const waits = !nothingWaits(view);
  const following = waits && view.gates.some(simulationRunning);
  const untested = waits && view.gates.some((gate) => gate.id === "simulation" && !gate.passed);
  const simulation = untested ? await loadSimulationOverview(locale, id) : null;
  return (
    <PublishScreen
      business={business.business}
      view={view}
      running={following}
      runId={following ? (simulation?.latest_on_draft?.id ?? null) : null}
      simulation={simulation}
    />
  );
}
