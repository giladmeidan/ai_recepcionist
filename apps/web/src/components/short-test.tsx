"use client";

import { useActionState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Alert, buttonVariants, Card } from "@aibos/ui";
import type { ShortTest } from "../api/simulation";
import { orUnavailable } from "../business/or-unavailable";
import { staffPath } from "../business/sections";
import { getPathname } from "../i18n/navigation";
import { startRunAction, type StartState } from "../simulation/actions";
import { WHY_NOT_SHORT } from "../simulation/short";
import { useScenarioTitle } from "./simulation-words";
import { SubmitButton } from "./submit-button";

// The short test of a small change (T369), on "סימולציה" and on "פרסום": what it will test, what it will not, and the
// button; or, when only the full test will do, why. The API decides which (`short.why_not`) and decides again when it is
// started and when the draft is published: nothing here allows anything.

// What the form sends: a short test is played as text.
export const SHORT_RUN = { mode: "text", scope: "short" } as const;

const START: StartState = { status: "idle" };
const start = orUnavailable<StartState>(startRunAction, () => ({ status: "unavailable" }));

// Why only the full test will do, in words; a code this screen does not know is said without its name.
export function useWhyNotShort() {
  const t = useTranslations("Simulation.short.why");
  return (code: string): string => {
    const known = WHY_NOT_SHORT.find((item) => item === code);
    return known ? t(known) : t("unknown");
  };
}

// What a start that was refused says.
function Refused({ state }: { state: StartState }) {
  const t = useTranslations("Simulation");
  const why = useWhyNotShort();
  if (state.status === "idle" || state.status === "started") return null;
  const text =
    state.status !== "refused"
      ? t(`refusal.${state.status}`)
      : state.code === "simulation_not_ready"
        ? why(state.blockers[0] ?? "")
        : t(`refusal.${state.code}`);
  return (
    <Alert tone={state.status === "refused" ? "warning" : "danger"} role="alert">
      {text}
    </Alert>
  );
}

export function ShortTestCard({
  businessId,
  short,
  canRun,
  going,
  onStarted,
}: {
  businessId: string;
  short: ShortTest;
  canRun: boolean;
  // A run is going on: another one waits.
  going: boolean;
  // The card is gone once its test runs, so the screen around it says that it started.
  onStarted?: () => void;
}) {
  const t = useTranslations("Simulation.short");
  const locale = useLocale();
  const title = useScenarioTitle();
  const why = useWhyNotShort();
  const [state, formAction] = useActionState(async (was: StartState, form: FormData) => {
    const now = await start(was, form);
    if (now.status === "started") onStarted?.();
    return now;
  }, START);
  const allowed = short.why_not == null;
  return (
    <section aria-labelledby="short-test" data-short={allowed ? "offered" : "refused"}>
      <Card className="flex flex-col gap-3">
        <h2 id="short-test" className="text-h3">
          {t(allowed ? "title" : "refusedTitle")}
        </h2>
        {!allowed ? (
          <>
            <p className="text-sm text-muted-foreground">{why(short.why_not ?? "")}</p>
            {short.why_not === "nobody_works_then" && (
              <a
                href={getPathname({ href: staffPath(businessId), locale })}
                className={buttonVariants({ variant: "secondary", className: "self-start" })}
              >
                {t("toStaff")}
              </a>
            )}
          </>
        ) : (
          <>
            <p className="text-sm text-foreground">
              {t("text", { version: short.base_version ?? 0, count: short.scenarios.length })}
            </p>
            <div>
              <h3 className="text-small font-medium">{t("tested")}</h3>
              <ul className="mt-1 flex list-disc flex-col gap-0.5 ps-5 text-sm">
                {short.scenarios.map((scenario) => (
                  <li key={scenario.key} dir="auto" className="wrap-anywhere">
                    {title(scenario)}
                  </li>
                ))}
              </ul>
            </div>
            {short.team_note != null && (
              <p data-team-note className="text-sm text-muted-foreground">
                {t(`teamNote.${short.team_note}`)}
              </p>
            )}
            <NotTested />
            {canRun && (
              <form action={formAction}>
                <input type="hidden" name="locale" value={locale} />
                <input type="hidden" name="business" value={businessId} />
                <input type="hidden" name="mode" value={SHORT_RUN.mode} />
                <input type="hidden" name="scope" value={SHORT_RUN.scope} />
                <SubmitButton label={t("run")} pendingLabel={t("running")} disabled={going} />
              </form>
            )}
          </>
        )}
        <Refused state={state} />
      </Card>
    </section>
  );
}

// What a short test says nothing about: before it runs, and (`done`) beside its results.
export function NotTested({ done = false }: { done?: boolean }) {
  const t = useTranslations("Simulation.short");
  return (
    <div data-not-tested>
      <h3 className="text-small font-medium">{t(done ? "wasNotTested" : "notTested")}</h3>
      <p className="mt-1 text-sm text-muted-foreground">{t("notTestedText")}</p>
    </div>
  );
}
