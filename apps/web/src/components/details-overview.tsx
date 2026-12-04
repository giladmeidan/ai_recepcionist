import { useFormatter, useLocale, useTranslations } from "next-intl";
import { buttonVariants, Card } from "@aibos/ui";
import type { Brain, LiveVersion } from "../api/brain";
import type { BusinessView } from "../api/businesses";
import { canEdit, canPublish } from "../business/labels";
import type { Review } from "../business/load";
import { detailsPath } from "../business/sections";
import { getPathname } from "../i18n/navigation";
import { BrainFacts } from "./brain-facts";
import { ChangesCard } from "./changes-card";
import { DraftBanner } from "./draft-banner";
import { PublishForm } from "./publish-form";
import { StatusPill } from "./status-pill";
import { WaitingSuggestions } from "./waiting-suggestions";

// The first page of the Business Brain: what is live and the publish button, what waits for a decision, every
// fact with its source, and the last changes. From the design's `Knowledge` (rows), `Publish` and `Config` (the banner), cut down to what
// exists: no gates, no diff, no search, no list of sources.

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
            <StatusPill tone="approved">{t("live")}</StatusPill>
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

// What the suggestions, the quotes and the last changes are when they could not be read: not "there are none".
function ReviewError({ businessId }: { businessId: string }) {
  const t = useTranslations("Details");
  const businesses = useTranslations("Businesses");
  const locale = useLocale();
  return (
    <Card className="flex flex-col items-start gap-3">
      <p className="text-sm">{t("reviewError")}</p>
      <a
        href={getPathname({ href: detailsPath(businessId), locale })}
        className={buttonVariants({ variant: "secondary" })}
      >
        {businesses("retry")}
      </a>
    </Card>
  );
}

export function DetailsOverview({
  business,
  brain,
  live,
  review,
  approved,
}: {
  business: BusinessView;
  brain: Brain;
  live: LiveVersion | null;
  // Null when it could not be read: the facts are shown all the same.
  review: Review | null;
  // A suggestion was just approved on its own page.
  approved: boolean;
}) {
  const t = useTranslations("Details");
  const edits = canEdit(business.role);

  return (
    <main className="flex flex-col gap-5">
      <header>
        <h1 className="text-2xl font-medium">{t("title")}</h1>
        <p className="mt-1 text-sm text-muted-foreground">{edits ? t("intro") : t("readOnly")}</p>
      </header>
      <DraftBanner live={live} />
      <PublishPanel business={business} live={live} />
      {review === null ? (
        <ReviewError businessId={business.id} />
      ) : (
        <WaitingSuggestions business={business} proposals={review.proposals} approved={approved} />
      )}
      <BrainFacts
        businessId={business.id}
        brain={brain}
        origins={review?.proposals.origins ?? []}
        edits={edits}
      />
      {review !== null && <ChangesCard business={business} live={live} review={review} />}
    </main>
  );
}
