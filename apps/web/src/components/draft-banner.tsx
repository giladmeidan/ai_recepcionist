import { useLocale, useTranslations } from "next-intl";
import { Alert, buttonVariants } from "@aibos/ui";
import type { LiveVersion } from "../api/brain";
import type { PublishView } from "../api/snapshots";
import { nothingWaits } from "../business/publish-state";
import { publishPath } from "../business/sections";
import { getPathname } from "../i18n/navigation";

// The banner of the "מוח עסקי" pages (T363): whether something waits to be published. No role, because it is part of
// the page when it loads (docs/design-system.md, "Alert"). Never published, or changes wait: a warning with the way to
// publishing. Nothing waits: no banner. The publish view could not be read (`view` is null): a neutral sentence that
// claims no waiting change.
export function DraftBanner({
  businessId,
  live,
  view,
}: {
  businessId: string;
  live: LiveVersion | null;
  view: PublishView | null;
}) {
  const t = useTranslations("Details");
  const locale = useLocale();
  if (live !== null) {
    if (view === null) {
      return (
        <Alert tone="info">
          <p>{t("draftLive", { version: live.version })}</p>
        </Alert>
      );
    }
    if (nothingWaits(view)) return null;
  }
  return (
    <Alert
      tone="warning"
      actions={
        // Not the version bar's "לפרסום", which is on the same page.
        <a
          href={getPathname({ href: publishPath(businessId), locale })}
          className={buttonVariants({ variant: "secondary" })}
        >
          {t("draftLink")}
        </a>
      }
    >
      <p>{live === null ? t("draftNever") : t("draftWaiting", { version: live.version })}</p>
    </Alert>
  );
}
