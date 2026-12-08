import { useTranslations } from "next-intl";
import { Alert } from "@aibos/ui";
import type { LiveVersion } from "../api/brain";

// The banner of a screen whose changes reach nobody yet, for every details page: the kit's warning `Alert`, with no
// role, because it is part of the page when it loads (docs/design-system.md, "Alert"). It names the version customers
// are answered from. It does not say whether the details differ from it: nothing tells us that before a publish.
export function DraftBanner({ live }: { live: LiveVersion | null }) {
  const t = useTranslations("Details");
  return (
    <Alert tone="warning">
      <p>{live === null ? t("draftNever") : t("draftLive", { version: live.version })}</p>
    </Alert>
  );
}
