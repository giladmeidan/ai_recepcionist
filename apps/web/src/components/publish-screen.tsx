import { useFormatter, useLocale, useTranslations } from "next-intl";
import { Card, PageHeader } from "@aibos/ui";
import type { PublishView } from "../api/snapshots";
import type { BusinessView } from "../api/businesses";
import { canPublish } from "../business/labels";
import { getPathname } from "../i18n/navigation";
import { PublishChanges } from "./publish-changes";
import { PublishGates } from "./publish-gates";
import { PublishPanel } from "./publish-panel";
import { StatusPill } from "./status-pill";
import { VersionHistory } from "./version-history";

// The publish screen (T307, the design's Publish): the version customers are answered from, the conditions to
// publish, what changes from it, the history with its restore and, last, the approval and the button. All of it from
// one read of the API (`GET /snapshots/publish`): the draft is only a hash, the gates are the server's, and a publish
// is refused unless it carries that hash. Anyone in the business reads it; only the owner publishes and restores.
export function PublishScreen({ business, view }: { business: BusinessView; view: PublishView }) {
  const t = useTranslations("Publish");
  const format = useFormatter();
  const locale = useLocale();
  const owner = canPublish(business.role);
  const live = view.live ?? null;
  const ready = view.gates.every((gate) => gate.passed);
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
        <p className="text-small text-muted-foreground">
          {t("draftNext", { version: view.next_version })}
        </p>
      </Card>

      <PublishGates gates={view.gates} businessId={business.id} />
      <PublishChanges changes={view.changes ?? null} liveVersion={live?.version ?? null} />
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
        unchanged={view.unchanged}
        mayPublish={owner}
        playgroundHref={getPathname({ href: `/businesses/${business.id}/playground`, locale })}
      />
    </main>
  );
}
