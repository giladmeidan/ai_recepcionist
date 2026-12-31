import { useId } from "react";
import { useLocale, useTranslations } from "next-intl";
import { buttonVariants, Card } from "@aibos/ui";
import type { BusinessView } from "../api/businesses";
import { canEdit } from "../business/labels";
import type { DashboardData } from "../business/overview-load";
import { publishPath } from "../business/sections";
import { getPathname } from "../i18n/navigation";
import { setupPath } from "../setup/paths";
import { isStep, nextStep, setupCard, STEPS, type OnboardingState, type Step } from "../setup/view";
import { LINK } from "./overview-parts";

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

// The setup, on the page until it is READY and a version was published (T366); then it is gone, as it is for a business
// published with a setup that never started. First on the page until a version was published, then below the status
// (`BusinessDashboard`). A setup that could not be read says so. Until READY it
// links to the setup agent (T203, owner decision 5), and at READY to the publish while nothing was ever published; only
// for someone who may answer (`setupCard`): that link is the page's one primary button.
export function OverviewSetup({
  business,
  setup,
  published,
}: {
  business: BusinessView;
  setup: DashboardData["setup"];
  published: DashboardData["published"];
}) {
  const t = useTranslations("Dashboard");
  const steps = useTranslations("Setup");
  const locale = useLocale();
  const headingId = useId();
  const wasPublished = published === null ? null : published !== false;
  if (wasPublished === true && (setup === "ready" || setup === "created")) return null;
  // Not read: say so, with the way there.
  if (setup === null) {
    return (
      <Card className="text-sm text-muted-foreground">
        <p>
          {t("setupUnknown")}{" "}
          <a href={getPathname({ href: setupPath(business.id), locale })} className={LINK}>
            {t("setupUnknownLink")}
          </a>
        </p>
      </Card>
    );
  }
  const card = setupCard(setup, wasPublished, canEdit(business.role));
  const progress = setupProgress(setup);
  const words = {
    start: { title: "setupTitle", text: "setupText", link: "setupStart" },
    continue: { title: "setupTitle", text: "setupText", link: "setupLink" },
    publish: { title: "publishTitle", text: "publishText", link: "publishLink" },
  } as const;
  return (
    <section aria-labelledby={headingId}>
      <Card className="flex flex-col gap-5 lg:flex-row lg:items-center lg:justify-between lg:gap-8">
        <div className="min-w-0 flex-1">
          <h2 id={headingId} className="text-h3">
            {card === null ? steps("title") : t(words[card].title)}
          </h2>
          {card !== null && (
            <p className="mt-1 text-sm text-muted-foreground">{t(words[card].text)}</p>
          )}
          <div className="mt-4 flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 text-small">
            <span className="font-medium text-foreground">
              {progress.step === 0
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
  );
}
