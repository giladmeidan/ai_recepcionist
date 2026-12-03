import { useFormatter, useLocale, useTranslations } from "next-intl";
import { Card } from "@aibos/ui";
import type { Brain, LiveVersion } from "../api/brain";
import type { BusinessView } from "../api/businesses";
import { canEdit, canPublish } from "../business/labels";
import { detailsPath, filledIn, SECTIONS, type Section } from "../business/sections";
import { getPathname } from "../i18n/navigation";
import { DraftBanner } from "./draft-banner";
import { PublishForm } from "./publish-form";

// The landing page of a business's details: what is live, the publish button, and one row per section.
// From the design's `Publish` and `Knowledge` (cards, rows, header) and `Config` (the banner), cut down to
// what exists: no gates, no diff, no history.

// The live version, with the owner's publish button or who may press it.
function PublishPanel({ business, live }: { business: BusinessView; live: LiveVersion | null }) {
  const t = useTranslations("Publish");
  const format = useFormatter();
  const status = (
    <div className="min-w-0 flex-1 basis-60">
      <p className="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-base font-medium">
        {live === null ? (
          t("never")
        ) : (
          <>
            {t("liveVersion", { version: live.version })}
            <span className="inline-flex h-5.5 items-center rounded-sm bg-accent px-2 text-xs font-normal text-accent-foreground">
              {t("live")}
            </span>
          </>
        )}
      </p>
      {live !== null && (
        <p className="text-small text-muted-foreground">
          {t("publishedAt", {
            date: format.dateTime(new Date(live.created_at), {
              dateStyle: "long",
              timeStyle: "short",
              timeZone: business.time_zone,
            }),
          })}
        </p>
      )}
      <p className="mt-2 text-small text-muted-foreground">
        {canPublish(business.role) ? t("explain") : t("ownerOnly")}
      </p>
    </div>
  );
  return (
    <Card>
      <h2 className="mb-3 text-small text-muted-foreground">{t("title")}</h2>
      {canPublish(business.role) ? (
        <PublishForm businessId={business.id}>{status}</PublishForm>
      ) : (
        status
      )}
    </Card>
  );
}

// How much is in a section, or that nothing is.
function Summary({ section, brain }: { section: Section; brain: Brain }) {
  const t = useTranslations("Details");
  const filled = filledIn(section, brain);
  if (filled === "filled") return t("filled");
  if (filled.length > 0) {
    return filled.map(({ of, count }) => t(`counts.${of}`, { count })).join(" · ");
  }
  return (
    <span className="inline-flex h-5.5 items-center rounded-sm bg-muted px-2 text-xs text-muted-foreground">
      {t("notFilled")}
    </span>
  );
}

export function DetailsOverview({
  business,
  brain,
  live,
}: {
  business: BusinessView;
  brain: Brain;
  live: LiveVersion | null;
}) {
  const t = useTranslations("Details");
  const locale = useLocale();

  return (
    <main className="flex flex-col gap-5">
      <header>
        <h1 className="text-2xl font-medium">{t("title")}</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          {canEdit(business.role) ? t("intro") : t("readOnly")}
        </p>
      </header>
      <DraftBanner live={live} />
      <PublishPanel business={business} live={live} />
      <Card className="p-0">
        <h2 className="px-5 pt-4.5 pb-3 text-small text-muted-foreground">{t("sectionsTitle")}</h2>
        <ul>
          {SECTIONS.map((section) => (
            <li key={section} className="group border-t">
              {/* A plain anchor, like the sidebar's items: the layout runs again. */}
              <a
                href={getPathname({ href: detailsPath(business.id, section), locale })}
                className="flex items-center gap-4 px-5 py-3.5 transition-[background-color] group-last:rounded-b-xl hover:bg-secondary"
              >
                <span className="flex min-w-0 flex-1 flex-col gap-x-6 gap-y-1.5 sm:flex-row sm:items-center sm:justify-between">
                  <span className="min-w-0">
                    <span className="block text-base">{t(`sections.${section}.title`)}</span>
                    <span className="block text-small text-muted-foreground">
                      {t(`sections.${section}.description`)}
                    </span>
                  </span>
                  <span className="text-small sm:shrink-0">
                    <Summary section={section} brain={brain} />
                  </span>
                </span>
                <svg
                  aria-hidden="true"
                  width="16"
                  height="16"
                  viewBox="0 0 16 16"
                  strokeWidth="1.5"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  className="shrink-0 fill-none stroke-muted-foreground rtl:-scale-x-100"
                >
                  <path d="M6 3l5 5-5 5" />
                </svg>
              </a>
            </li>
          ))}
        </ul>
      </Card>
    </main>
  );
}
