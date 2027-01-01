import { useFormatter, useLocale, useTranslations } from "next-intl";
import { Alert, Badge, buttonVariants, Card, cn, PageHeader, TabLink, TabsList } from "@aibos/ui";
import type { Brain, LiveVersion } from "../api/brain";
import type { PublishView } from "../api/snapshots";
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
import { lineCount } from "../business/suggestions";
import type { Review } from "../business/load";
import { detailsPath, publishPath, type Section } from "../business/sections";
import { getPathname, Link } from "../i18n/navigation";
import { prefillAddress, type SourceView } from "../sources/view";
import { BrainFacts } from "./brain-facts";
import { ChangesCard } from "./changes-card";
import { DraftBanner } from "./draft-banner";
import { SourcesPanel } from "./sources-panel";
import { StatusPill } from "./status-pill";
import { WaitingSuggestions } from "./waiting-suggestions";

// The first page of the Business Brain (T213, the owner's mockup of 2026-12-05): the title with a small bar of the live
// version and the publish button, the banner, a row of numbers, and three tabs: what waits, what the receptionist
// knows, the last changes. One tab is drawn at a time; each is an address of its own (`business/details-view.ts`). A move
// between them is made in the browser, so a file that is being uploaded goes on (T378).

// The live version, with the owner's publish button or who may press it.
function VersionBar({ business, live }: { business: BusinessView; live: LiveVersion | null }) {
  const t = useTranslations("Publish");
  const format = useFormatter();
  const locale = useLocale();
  const owner = canPublish(business.role);
  const status = (
    <div className="min-w-0">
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
  // Publishing is its own screen (T307): this only leads to it. A reader may look at it too.
  return (
    <Card role="group" aria-label={t("title")} className="w-full px-4 py-3 sm:w-auto sm:max-w-md">
      <div className="flex flex-wrap items-center justify-between gap-4">
        {status}
        <a
          href={getPathname({ href: publishPath(business.id), locale })}
          className={buttonVariants({ variant: owner ? "default" : "secondary" })}
        >
          {t("link")}
        </a>
      </div>
    </Card>
  );
}

// What the suggestions, the quotes and the last changes are when they could not be read: not "there are none".
// `retry` is the tab it is on. Part of the page when it loads, so no role (docs/design-system.md, "Alert").
function ReviewError({ retry }: { retry: string }) {
  const t = useTranslations("Details");
  const businesses = useTranslations("Businesses");
  return (
    <Alert
      tone="danger"
      actions={
        <a href={retry} className={buttonVariants({ variant: "secondary" })}>
          {businesses("retry")}
        </a>
      }
    >
      <p>{t("reviewError")}</p>
    </Alert>
  );
}

type Stat = { key: "facts" | "waiting" | "conflicts"; view: View; value: number; more?: boolean };

// The row of numbers, each a way to its tab. Without the suggestions only the facts can be counted. A number is in a
// direction of its own, so "100+" is not read backwards.
function Stats({ path, stats }: { path: string; stats: Stat[] }) {
  const t = useTranslations("Details");
  const tone = { facts: "", waiting: "text-warning", conflicts: "text-destructive" } as const;
  return (
    <ul aria-label={t("statsLabel")} className="grid grid-cols-3 gap-2 sm:gap-4">
      {stats.map(({ key, view, value, more }) => (
        <li key={key}>
          <Link
            href={viewHref(path, view)}
            className="block h-full rounded-xl border bg-card px-3 py-3 shadow-xs transition-[border-color] hover:border-accent-border sm:px-5 sm:py-4"
          >
            <bdi dir="ltr" className={cn("block text-h1 text-foreground", value > 0 && tone[key])}>
              {value}
              {more && "+"}
            </bdi>
            <span className="mt-1 block text-small text-muted-foreground">
              {t(`stats.${key}`, { count: value })}
            </span>
          </Link>
        </li>
      ))}
    </ul>
  );
}

// The tabs: the kit's tab links, the one shown marked as the current page, each with how much is in it. Four tabs with
// their counts do not fit one row on a phone or beside the sidebar on a tablet: the row wraps, each tab whole on its
// line, so none is cut off, out of view or broken over two lines.
function Tabs({
  path,
  view,
  counts,
}: {
  path: string;
  view: View;
  counts: Record<View, number | null>;
}) {
  const t = useTranslations("Details");
  return (
    <TabsList aria-label={t("tabsLabel")} wrap>
      {VIEWS.map((one) => {
        const count = counts[one];
        return (
          <TabLink key={one} asChild current={one === view}>
            <Link href={viewHref(path, one)}>
              {t(`tabs.${one}`)}
              {count !== null && (
                <Badge
                  tone={one === "suggestions" && count > 0 ? "warning" : "neutral"}
                  className="rounded-full"
                >
                  {count}
                </Badge>
              )}
            </Link>
          </TabLink>
        );
      })}
    </TabsList>
  );
}

export function DetailsOverview({
  business,
  brain,
  live,
  publish,
  review,
  approved,
  view,
  section,
  sources = null,
}: {
  business: BusinessView;
  brain: Brain;
  live: LiveVersion | null;
  // For the banner; null when it could not be read.
  publish: PublishView | null;
  // Null when it could not be read: the facts are shown all the same.
  review: Review | null;
  // A suggestion was just approved on its own page.
  approved: boolean;
  view: View;
  // Of the facts, when they are the tab.
  section: Section;
  // The uploaded documents, read only for their tab (T206); null: not read, or could not be.
  sources?: SourceView[] | null;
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
          { key: "waiting", view: "suggestions", value: lineCount(waiting), more: proposals!.more },
          { key: "conflicts", view: "suggestions", value: conflictCount(waiting) },
        ] as const)),
  ];

  return (
    <main className="flex flex-col gap-5">
      {/* The kit's page header, with the version bar beside it: under it, as wide as the page, on a phone. */}
      <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-4">
        <PageHeader
          title={t("title")}
          description={edits ? t("intro") : t("readOnly")}
          className="min-w-0 flex-[1_1_20rem]"
        />
        <VersionBar business={business} live={live} />
      </div>
      <DraftBanner businessId={business.id} live={live} view={publish} />
      <Stats path={detailsPath(business.id)} stats={stats} />
      <Tabs
        path={detailsPath(business.id)}
        view={view}
        counts={{
          suggestions: waiting === null ? null : lineCount(waiting),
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
          // A move between the tabs can draw a list read earlier (Back does): read it again.
          refresh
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
