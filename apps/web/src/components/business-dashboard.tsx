import { useId } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Badge, buttonVariants, Card, PageHeader } from "@aibos/ui";
import type { BusinessView } from "../api/businesses";
import { canEdit, ROLE_LABEL_KEY } from "../business/labels";
import { getPathname } from "../i18n/navigation";
import { publishPath } from "../business/sections";
import { setupPath } from "../setup/paths";
import { isStep, nextStep, setupCard, STEPS, type OnboardingState, type Step } from "../setup/view";
import { LinkRow } from "./link-row";
import { SIDEBAR_ITEMS, type SidebarItem } from "./sidebar-items";

// Where the setup is, for the dashboard's progress: the step of the four the session is at (0 before it started)
// and the step after it (none at READY).
export function setupProgress(state: OnboardingState): {
  step: number;
  total: number;
  next: Step | null;
} {
  return {
    step: isStep(state) ? STEPS.indexOf(state) + 1 : 0,
    total: STEPS.length,
    next: state === "created" ? STEPS[0] : nextStep(state),
  };
}

// The pages the dashboard links to: the sidebar's "setup and settings" group, in its order and with its icons. Our
// diary's pages (T348) are in the sidebar only, where they are shown when the business books in it.
const LINKS = SIDEBAR_ITEMS.filter(
  (item): item is Exclude<Extract<SidebarItem, { group: "groupSetup" }>, { diary: true }> =>
    item.group === "groupSetup" && !("diary" in item),
);

// What the dashboard shows, for the answer of `GET /v1/businesses/{id}`: only what the API holds about a business
// (the design's KPIs and charts come with later phases). The name is user content, rendered as text inside
// `<bdi>`; the time zone is a Latin name inside a page that may be right-to-left, so it has its own left-to-right
// isolate.
//
// T218: the setup leads (where it is, of the four steps, and what comes next), then the facts, then the pages of
// the business with a line each. Until the setup is READY its card links to the setup agent (T203, owner decision
// 5), and at READY to its publish while no version was ever published; only for someone who may answer
// (`setupCard`): that link is the page's one primary button. `setup` is the session's state, or null when it could
// not be read (then no progress: the sidebar has the setup); `published` is null when not known (then no badge).
export function BusinessDashboard({
  business,
  setup = null,
  published = null,
  percent = null,
}: {
  business: BusinessView;
  setup?: OnboardingState | null;
  published?: boolean | null;
  // How much of the Brain the readiness has (0 to 100); null when it could not be read.
  percent?: number | null;
}) {
  const t = useTranslations("Dashboard");
  const steps = useTranslations("Setup");
  const sidebar = useTranslations("Sidebar");
  const locale = useLocale();
  const roles = useTranslations("Businesses");
  const categories = useTranslations("Categories");
  const setupId = useId();
  const factsId = useId();
  const linksId = useId();
  const card = setup === null ? null : setupCard(setup, published, canEdit(business.role));
  const progress = setup === null ? null : setupProgress(setup);
  // At READY with a version published, the setup is done: no "step 5 of 5: ready to publish". "Done" is said only at
  // 100%; under it (or not known) the line says how far the Brain is, or nothing.
  const afterPublish = setup === "ready" && published === true;
  const done = afterPublish && percent === 100;
  const words = {
    start: { title: "setupTitle", text: "setupText", link: "setupStart" },
    continue: { title: "setupTitle", text: "setupText", link: "setupLink" },
    publish: { title: "publishTitle", text: "publishText", link: "publishLink" },
  } as const;
  const href = (path: string) => getPathname({ href: `/businesses/${business.id}${path}`, locale });

  return (
    <main>
      <PageHeader
        title={t.rich("title", { name: () => <bdi>{business.name}</bdi> })}
        titleProps={{ className: "wrap-anywhere" }}
        description={
          published === null ? undefined : published ? (
            <Badge tone="success" check>
              {t("published")}
            </Badge>
          ) : (
            <Badge tone="neutral">{t("notPublished")}</Badge>
          )
        }
      />

      {progress !== null && setup !== null && (
        <section aria-labelledby={setupId} className="mt-8">
          <Card className="flex flex-col gap-5 lg:flex-row lg:items-center lg:justify-between lg:gap-8">
            <div className="min-w-0 flex-1">
              <h2 id={setupId} className="text-h3">
                {card === null ? steps("title") : t(words[card].title)}
              </h2>
              {card !== null && (
                <p className="mt-1 text-sm text-muted-foreground">{t(words[card].text)}</p>
              )}
              <div className="mt-4 flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 text-small">
                <span className="font-medium text-foreground">
                  {done
                    ? t("setupDone")
                    : afterPublish
                      ? percent === null
                        ? null
                        : t("brainPercent", { percent })
                      : progress.step === 0
                        ? t("setupNotStarted")
                        : steps("announce.step", {
                            step: progress.step,
                            total: progress.total,
                            name: steps(`steps.${setup as Step}`),
                          })}
                </span>
                {progress.next !== null && (
                  <span className="text-muted-foreground">
                    {t("setupNext", { name: steps(`steps.${progress.next}`) })}
                  </span>
                )}
              </div>
              {/* For the eye; the line above says the same in words. */}
              <div aria-hidden="true" className="mt-2 h-1.5 rounded-sm bg-muted">
                <div
                  className="h-1.5 rounded-sm bg-brand"
                  style={{ width: `${(progress.step / progress.total) * 100}%` }}
                />
              </div>
            </div>
            {card !== null && (
              <a
                href={getPathname({
                  href: card === "publish" ? publishPath(business.id) : setupPath(business.id),
                  locale,
                })}
                className={buttonVariants()}
              >
                {t(words[card].link)}
              </a>
            )}
          </Card>
        </section>
      )}

      <div className="mt-6 grid gap-6 lg:grid-cols-2 lg:items-start">
        <section aria-labelledby={factsId}>
          <Card>
            <h2 id={factsId} className="mb-4 text-h3">
              {t("factsTitle")}
            </h2>
            <dl className="grid gap-4 text-sm">
              <div className="grid gap-1 sm:grid-cols-[9rem_1fr] sm:gap-x-6">
                <dt className="text-muted-foreground">{t("timeZone")}</dt>
                <dd>
                  <bdi dir="ltr">{business.time_zone}</bdi>
                </dd>
              </div>
              <div className="grid gap-1 sm:grid-cols-[9rem_1fr] sm:gap-x-6">
                <dt className="text-muted-foreground">{t("category")}</dt>
                <dd>{categories(business.category)}</dd>
              </div>
              <div className="grid gap-1 sm:grid-cols-[9rem_1fr] sm:gap-x-6">
                <dt className="text-muted-foreground">{t("role")}</dt>
                <dd>{roles(ROLE_LABEL_KEY[business.role])}</dd>
              </div>
            </dl>
          </Card>
        </section>

        <section aria-labelledby={linksId}>
          <Card className="p-0">
            <h2 id={linksId} className="px-5 pt-5 pb-3 text-h3">
              {t("linksTitle")}
            </h2>
            <ul>
              {LINKS.map((item) => (
                <LinkRow key={item.path} href={href(item.path)}>
                  <span className="flex min-w-0 items-start gap-3">
                    <span
                      aria-hidden="true"
                      className="flex size-9 shrink-0 items-center justify-center rounded-tile bg-accent text-brand"
                    >
                      <item.Icon />
                    </span>
                    <span className="flex min-w-0 flex-col gap-0.5">
                      <span className="text-sm font-medium text-foreground">
                        {sidebar(item.label)}
                      </span>
                      <span className="text-small text-muted-foreground">
                        {t(`links.${item.label}`)}
                      </span>
                    </span>
                  </span>
                </LinkRow>
              ))}
            </ul>
          </Card>
        </section>
      </div>
    </main>
  );
}
