import { useFormatter, useLocale, useTranslations } from "next-intl";
import { Card, PageHeader } from "@aibos/ui";
import type { PublishView } from "../api/snapshots";
import type { BusinessView } from "../api/businesses";
import type { SimulationOverview } from "../api/simulation";
import { canPublish } from "../business/labels";
import { nothingWaits } from "../business/publish-state";
import { shortToShow } from "../simulation/short";
import { getPathname } from "../i18n/navigation";
import { PublishChanges } from "./publish-changes";
import { PublishGates, ReconnectAlerts } from "./publish-gates";
import { PublishPanel } from "./publish-panel";
import { ShortTestCard } from "./short-test";
import { SimulationWatch } from "./simulation-watch";
import { StatusPill } from "./status-pill";
import { VersionHistory } from "./version-history";

// The publish screen (T307, the design's Publish): the version customers are answered from, the conditions to
// publish, what changes from it, the history with its restore and, last, the approval and the button. All of it from
// one read of the API (`GET /snapshots/publish`): the draft is only a hash, the gates are the server's, and a publish
// is refused unless it carries that hash. Anyone in the business reads it; only the owner publishes and restores.
// With nothing waiting (T363) there is nothing to approve: one line says so, and the conditions, the changes and the
// approval are not drawn. `runId` is the simulation the screen follows while one is `running`; null then: it could not be read.
export function PublishScreen({
  business,
  view,
  running,
  runId,
  simulation,
}: {
  business: BusinessView;
  view: PublishView;
  running: boolean;
  runId: string | null;
  // Read while the simulation's condition is not met (T369); null: it is met, or it could not be read.
  simulation: SimulationOverview | null;
}) {
  const t = useTranslations("Publish");
  const format = useFormatter();
  const locale = useLocale();
  const owner = canPublish(business.role);
  const live = view.live ?? null;
  const ready = view.gates.every((gate) => gate.passed);
  const nothing = nothingWaits(view);
  // The short test, or why only the full one will do. Before the first publish there is no change to speak of.
  const short = nothing || live === null || simulation === null ? null : shortToShow(simulation);
  const last = simulation?.latest_on_draft ?? null;
  // A second short test is one of the two ways on only while the draft may have one.
  const shortFailed =
    simulation?.short?.why_not == null &&
    last?.scope === "short" &&
    last.state === "finished" &&
    last.passed < last.scenario_count;
  return (
    <main className="flex flex-col gap-6">
      <PageHeader title={t("title")} description={t("lead")} />

      <Card className="flex flex-col gap-1 px-4 py-3">
        <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm font-medium text-foreground">
          {live === null ? (
            t("never")
          ) : (
            <>
              {t("liveVersion", { version: live.version })}
              <StatusPill tone="approved">{t("live")}</StatusPill>
            </>
          )}
        </p>
        {live !== null && (
          <p className="text-small text-muted-foreground">
            {t("publishedAt", {
              date: format.dateTime(new Date(live.published_at), {
                dateStyle: "long",
                timeStyle: "short",
                timeZone: business.time_zone,
              }),
            })}
          </p>
        )}
        {nothing && live !== null ? (
          <p className="text-sm text-foreground">
            {t("nothingWaiting", { version: live.version })}
          </p>
        ) : (
          <p className="text-small text-muted-foreground">
            {t("draftNext", { version: view.next_version })}
          </p>
        )}
      </Card>

      {/* Each part keeps its place when it is left out, so the history and the panel keep their state. */}
      {nothing && <ReconnectAlerts gates={view.gates} businessId={business.id} />}
      <SimulationWatch
        businessId={business.id}
        running={running}
        runId={runId}
        newest={simulation === null ? undefined : (simulation.latest ?? null)}
        quiet={nothing}
      />
      {!nothing && (
        <PublishGates gates={view.gates} businessId={business.id} shortFailed={shortFailed} />
      )}
      {short !== null && simulation !== null && (
        <ShortTestCard
          businessId={business.id}
          short={short}
          canRun={simulation.can_run}
          going={running}
          nobodyAtAll={simulation.nobody_works}
        />
      )}
      {!nothing && (
        <PublishChanges changes={view.changes ?? null} liveVersion={live?.version ?? null} />
      )}
      <VersionHistory
        businessId={business.id}
        history={view.history}
        truncated={view.history_truncated}
        mayRestore={owner}
        timeZone={business.time_zone}
      />
      <PublishPanel
        businessId={business.id}
        hash={view.draft_hash}
        nextVersion={view.next_version}
        liveVersion={live?.version ?? null}
        first={live === null}
        ready={ready}
        nothing={nothing}
        mayPublish={owner}
        playgroundHref={getPathname({ href: `/businesses/${business.id}/playground`, locale })}
      />
    </main>
  );
}
