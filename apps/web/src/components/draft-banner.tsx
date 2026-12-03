import { useTranslations } from "next-intl";
import type { LiveVersion } from "../api/brain";

// The design's banner of a screen whose changes reach nobody yet (Config.dc.html), for every details page.
// It names the version customers are answered from. It does not say whether the details differ from it:
// nothing tells us that before a publish.
export function DraftBanner({ live }: { live: LiveVersion | null }) {
  const t = useTranslations("Details");
  return (
    <div className="flex items-start gap-3 rounded-xl bg-warning-soft px-4 py-3 text-sm text-warning">
      <svg
        aria-hidden="true"
        width="16"
        height="16"
        viewBox="0 0 16 16"
        strokeWidth="1.5"
        strokeLinecap="round"
        strokeLinejoin="round"
        className="mt-0.75 shrink-0 fill-none stroke-current"
      >
        <path d="M8 2l6 11H2zM8 6v3M8 11v.5" />
      </svg>
      <p>{live === null ? t("draftNever") : t("draftLive", { version: live.version })}</p>
    </div>
  );
}
