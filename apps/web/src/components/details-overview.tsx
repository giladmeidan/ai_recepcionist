import { useFormatter, useLocale, useTranslations } from "next-intl";
import { buttonVariants, Card, cn } from "@aibos/ui";
import type { Brain, LiveVersion } from "../api/brain";
import type { BusinessView } from "../api/businesses";
import {
  conflictCount,
  factCount,
  VIEWS,
  viewHref,
  waitingSections,
  type View,
} from "../business/details-view";
import { canEdit, canPublish } from "../business/labels";
import type { Review } from "../business/load";
import { detailsPath, type Section } from "../business/sections";
import { getPathname } from "../i18n/navigation";
import { prefillAddress, type SourceView } from "../sources/view";
import { BrainFacts } from "./brain-facts";
import { ChangesCard } from "./changes-card";
import { DraftBanner } from "./draft-banner";
import { PublishForm, type PublishWarning } from "./publish-form";
import { ScrollRow } from "./scroll-row";
import { SourcesPanel } from "./sources-panel";
import { StatusPill } from "./status-pill";
import { WaitingSuggestions } from "./waiting-suggestions";

// The first page of the Business Brain (T213, the owner's mockup of 2026-12-05): the title with a small bar of the live
// version and the publish button, the banner, a row of numbers, and three tabs: what waits, what the receptionist
// knows, the last changes. One tab is drawn at a time; each is an address of its own (`business/details-view.ts`).

// The live version, with the owner's publish button or who may press it.
function VersionBar({
  business,
  live,
  warning,
}: {
  business: BusinessView;
  live: LiveVersion | null;
  warning: PublishWarning;
}) {
  const t = useTranslations("Publish");
  const format = useFormatter();
  const owner = canPublish(business.role);
  const status = (
    <div className="min-w-0">
      <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm font-medium">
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
      {!owner && <p className="text-small text-muted-foreground">{t("ownerOnly")}</p>}
    </div>
  );
  return (
    <Card role="group" aria-label={t("title")} className="w-full px-4 py-2.5 sm:w-auto sm:max-w-md">
      {owner ? (
        <PublishForm businessId={business.id} warning={warning}>
          {status}
        </PublishForm>
      ) : (
        status
      )}
    </Card>
  );
}

// What the suggestions, the quotes and the last changes are when they could not be read: not "there are none".
// `retry` is the tab it is on.
function ReviewError({ retry }: { retry: string }) {
  const t = useTranslations("Details");
  const businesses = useTranslations("Businesses");
  return (
    <Card className="flex flex-col items-start gap-3">
      <p className="text-sm">{t("reviewError")}</p>
      <a href={retry} className={buttonVariants({ variant: "secondary" })}>
        {businesses("retry")}
      </a>
    </Card>
  );
}

type Stat = { key: "facts" | "waiting" | "conflicts"; view: View; value: number; more?: boolean };

// The row of numbers, each a way to its tab. Without the suggestions only the facts can be counted. A number is in a
// direction of its own, so "100+" is not read backwards.
function Stats({ page, stats }: { page: string; stats: Stat[] }) {
  const t = useTranslations("Details");
  const tone = { facts: "", waiting: "text-warning", conflicts: "text-destructive" } as const;
  return (
    <ul aria-label={t("statsLabel")} className="grid grid-cols-3 gap-2 sm:gap-2.5">
      {stats.map(({ key, view, value, more }) => (
        <li key={key}>
          <a
            href={viewHref(page, view)}
            className="block h-full rounded-xl border bg-card px-3 py-2.5 hover:border-accent-border sm:px-4 sm:py-3"
          >
            <bdi
              dir="ltr"
              className={cn("block text-2xl leading-tight font-medium", value > 0 && tone[key])}
            >
              {value}
              {more && "+"}
            </bdi>
            <span className="text-small text-muted-foreground">
              {t(`stats.${key}`, { count: value })}
            </span>
          </a>
        </li>
      ))}
    </ul>
  );
}

// The tabs: a link each, the one shown marked as the current page, each with how much is in it.
function Tabs({
  page,
  view,
  counts,
}: {
  page: string;
  view: View;
  counts: Record<View, number | null>;
}) {
  const t = useTranslations("Details");
  return (
    <nav aria-label={t("tabsLabel")} className="border-b">
      {/* Four tabs do not fit one row at 375 px: two by two on a phone (none is ever cut off or out of view), one scrolling row from 640 px up. */}
      <ScrollRow className="grid grid-cols-2 gap-x-1 sm:flex sm:overflow-x-auto">
        {VIEWS.map((one) => {
          const count = counts[one];
          const current = one === view;
          return (
            <li key={one} className="shrink-0">
              <a
                href={viewHref(page, one)}
                aria-current={current ? "page" : undefined}
                className={cn(
                  "flex min-h-11 items-center gap-2 border-b-2 px-3.5 text-sm sm:whitespace-nowrap",
                  current
                    ? "border-primary text-foreground"
                    : "border-transparent text-muted-foreground hover:text-foreground",
                )}
              >
                {t(`tabs.${one}`)}
                {count !== null && (
                  <span
                    className={cn(
                      "rounded-full px-2 text-xs",
                      one === "suggestions" && count > 0
                        ? "bg-warning-soft text-warning"
                        : "bg-muted text-muted-foreground",
                    )}
                  >
                    {count}
                  </span>
                )}
              </a>
            </li>
          );
        })}
      </ScrollRow>
    </nav>
  );
}

export function DetailsOverview({
  business,
  brain,
  live,
  review,
  approved,
  view,
  section,
  sources = null,
  warning = null,
}: {
  business: BusinessView;
  brain: Brain;
  live: LiveVersion | null;
  // Null when it could not be read: the facts are shown all the same.
  review: Review | null;
  // A suggestion was just approved on its own page.
  approved: boolean;
  view: View;
  // Of the facts, when they are the tab.
  section: Section;
  // The uploaded documents, read only for their tab (T206); null: not read, or could not be.
  sources?: SourceView[] | null;
  // What the publish button warns about first (T203); null: it publishes at once.
  warning?: PublishWarning;
}) {
  const t = useTranslations("Details");
  const locale = useLocale();
  const edits = canEdit(business.role);
  const page = getPathname({ href: detailsPath(business.id), locale });
  const proposals = review?.proposals ?? null;
  const facts = factCount(brain);
  const waiting = proposals?.waiting ?? null;
  const stats: Stat[] = [
    { key: "facts", view: "facts", value: facts },
    ...(waiting === null
      ? []
      : ([
          { key: "waiting", view: "suggestions", value: waiting.length, more: proposals!.more },
          { key: "conflicts", view: "suggestions", value: conflictCount(waiting) },
        ] as const)),
  ];

  return (
    <main className="flex flex-col gap-4">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0 flex-1 basis-72">
          <h1 className="text-2xl font-medium">{t("title")}</h1>
          <p className="mt-1 text-sm text-muted-foreground">{edits ? t("intro") : t("readOnly")}</p>
        </div>
        <VersionBar business={business} live={live} warning={warning} />
      </header>
      <DraftBanner live={live} />
      <Stats page={page} stats={stats} />
      <Tabs
        page={page}
        view={view}
        counts={{
          suggestions: waiting?.length ?? null,
          facts,
          changes: proposals?.changes.length ?? null,
          sources: null,
        }}
      />
      {view === "sources" ? (
        <SourcesPanel
          businessId={business.id}
          initial={sources}
          uploads={edits}
          timeZone={business.time_zone}
          website={prefillAddress(brain.location?.website)}
        />
      ) : view === "facts" ? (
        <BrainFacts
          businessId={business.id}
          brain={brain}
          origins={proposals?.origins ?? []}
          waiting={waiting === null ? new Set() : waitingSections(waiting)}
          edits={edits}
          section={section}
          page={page}
        />
      ) : review === null ? (
        <ReviewError retry={viewHref(page, view)} />
      ) : view === "changes" ? (
        <ChangesCard business={business} live={live} review={review} />
      ) : (
        <WaitingSuggestions business={business} proposals={review.proposals} approved={approved} />
      )}
    </main>
  );
}
