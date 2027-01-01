"use client";

import { useActionState, useEffect, useRef, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Alert, buttonVariants, Card, PageHeader, SegmentedControl } from "@aibos/ui";
import type { RunDetail, RunMode, ScenarioDetail, SimulationOverview } from "../api/simulation";
import { orUnavailable } from "../business/or-unavailable";
import { detailsPath, publishPath, staffPath } from "../business/sections";
import { getPathname } from "../i18n/navigation";
import { readRunAction, startRunAction, type StartState } from "../simulation/actions";
import { cannotRefresh, endedAs, type Ended, watchRun } from "../simulation/poll";
import { revealOnPhone } from "../simulation/reveal";
import {
  Counters,
  rowsOfOverview,
  rowsOfRun,
  ScenarioList,
  ScenarioPanel,
} from "./simulation-parts";
import { NotTested, SHORT_RUN, ShortTestCard, useWhyNotShort } from "./short-test";
import { shortToShow, whyOfRefusal } from "../simulation/short";
import { SubmitButton } from "./submit-button";

// The simulation screen (T306, the design's Simulation): the header with "run all scenarios" (as text or as WhatsApp
// delivers it) and the way to publishing, the counters, the scenarios of the run and the chosen one with its chat, its
// checks and why it failed. The page reads everything once on the server; while the run is going this screen asks for
// it again every few seconds (`simulation/poll.ts`) and stops when it is no longer running or the screen goes away.
// Anyone in the business reads; only an owner or administrator runs (`can_run`, the API decides again).

const START: StartState = { status: "idle" };
const start = orUnavailable<StartState>(startRunAction, () => ({ status: "unavailable" }));

export type SimulationScreenProps = {
  businessId: string;
  timeZone: string;
  overview: SimulationOverview;
  // The run shown: the latest on the draft, else the latest at all.
  run: RunDetail | null;
  chosen: string | null;
  scenario: ScenarioDetail | null;
  // The run or the scenario could not be read.
  detailError: boolean;
};

type Live = { detail: RunDetail; chosen: string | null; scenario: ScenarioDetail | null };

const DOCUMENT_CODES = ["no_services", "no_weekly_hours", "document_too_large"] as const;

function Blockers({ codes }: { codes: string[] }) {
  const t = useTranslations("Publish.gates");
  return (
    <ul className="mt-1 list-disc ps-5">
      {codes.map((code, index) => {
        const known = DOCUMENT_CODES.find((item) => item === code);
        return <li key={index}>{known ? t(`document.${known}`) : t("unknownItem")}</li>;
      })}
    </ul>
  );
}

function Refusal({
  state,
  businessId,
  nobodyAtAll,
}: {
  state: StartState;
  businessId: string;
  nobodyAtAll: boolean;
}) {
  const t = useTranslations("Simulation");
  const locale = useLocale();
  const why = useWhyNotShort(nobodyAtAll);
  if (state.status === "refused") {
    // The short test run again from its results: why it may not (T369).
    const short = state.code === "simulation_not_ready" ? whyOfRefusal(state.blockers) : null;
    if (short !== null) {
      return (
        <Alert tone="warning" role="alert">
          {why(short)}
        </Alert>
      );
    }
    return (
      <Alert tone="warning" role="alert">
        {t(`refusal.${state.code}`)}
        {state.code === "simulation_not_ready" && <Blockers codes={state.blockers} />}
        {state.code === "simulation_not_ready" && (
          <a
            href={getPathname({ href: detailsPath(businessId), locale })}
            className={buttonVariants({ variant: "secondary", size: "sm", className: "mt-2" })}
          >
            {t("notReady.toDetails")}
          </a>
        )}
      </Alert>
    );
  }
  if (state.status === "forbidden" || state.status === "unavailable" || state.status === "error") {
    return (
      <Alert tone="danger" role="alert">
        {t(`refusal.${state.status}`)}
      </Alert>
    );
  }
  return null;
}

export function SimulationScreen(props: SimulationScreenProps) {
  const { businessId, timeZone, overview, detailError } = props;
  const t = useTranslations("Simulation");
  const locale = useLocale();
  const [state, formAction] = useActionState(start, START);

  // What the poll read, until the page is drawn again with newer data.
  const [live, setLive] = useState<Live | null>(null);
  // How the run ended while this screen watched it ("finished" or "stalled"), for the live region.
  const [ended, setEnded] = useState<Ended | null>(null);
  // Polls in a row that could not read: a few, and the screen says it quietly.
  const [misses, setMisses] = useState(0);
  const [shortStarted, setShortStarted] = useState(false);
  const [seen, setSeen] = useState({ run: props.run, scenario: props.scenario });
  if (seen.run !== props.run || seen.scenario !== props.scenario) {
    setSeen({ run: props.run, scenario: props.scenario });
    setLive(null);
    setEnded(null);
    setMisses(0);
  }
  const detail = live?.detail ?? props.run;
  const chosen = live ? live.chosen : props.chosen;
  const scenario = live ? live.scenario : props.scenario;
  const run = detail?.run ?? null;
  const going = run?.state === "running";
  const saysStarted = ended === null && (shortStarted || state.status === "started") && going;
  const runId = run?.id ?? null;

  // The scenario the owner is looking at stays the one shown while the run goes on, whatever fails meanwhile: the poll
  // asks for the one on screen (a ref, so the effect that started it does not hold the first one for ever), and the
  // server picks only when there was none.
  const shown = useRef(chosen);
  useEffect(() => {
    shown.current = chosen;
  });
  useEffect(() => {
    if (!going || runId === null) return;
    return watchRun({
      read: async () => {
        const form = new FormData();
        form.set("locale", locale);
        form.set("business", businessId);
        form.set("run", runId);
        form.set("scenario", shown.current ?? "");
        try {
          const read = await readRunAction(form);
          return read.status === "ok" ? read : null;
        } catch {
          return null;
        }
      },
      onRead: (read) => {
        setLive({ detail: read.detail, chosen: read.chosen, scenario: read.scenario });
        setMisses(0);
        setEnded(endedAs(read.detail.run.state));
      },
      onUnread: () => setMisses((count) => count + 1),
    });
  }, [going, runId, businessId, locale]);

  // Choosing a row on a phone brings its detail into view (a link keeps the scroll position, so nothing seemed to happen).
  const panelRef = useRef<HTMLElement>(null);
  const was = useRef(props.chosen);
  useEffect(() => {
    if (was.current === props.chosen) return;
    was.current = props.chosen;
    if (props.chosen !== null) {
      revealOnPhone(
        panelRef.current,
        (query) => window.matchMedia(query),
        window.matchMedia("(prefers-reduced-motion: reduce)").matches,
      );
    }
  }, [props.chosen]);

  const canRun = overview.can_run;
  const ready = overview.draft.ready;
  const stale = run !== null && !run.matches_draft;
  // T369: the short test, when the draft is a small change; why not, when it is not. Said only when it tells something:
  // not when this draft was already tested (`shortToShow`), nor before anything was ever run.
  const short = overview.short ?? null;
  const offered = short !== null && short.why_not == null;
  const shortCard = shortToShow(overview, ended !== null && run?.scope === "full");
  const card = shortCard?.why_not === "no_full_pass" && run === null ? null : shortCard;
  const wasShort = run?.scope === "short";
  // T387: nobody works at any open time. Said once: by the short test's card when that is its own reason.
  const nobodyNotice = overview.nobody_works && card?.why_not !== "nobody_works_then";
  // Review E2: a full run that asked by the diary's hours (`-team-` in its name) and failed to book, while there are notes
  // about the team, which she answers by.
  const notesDisagree =
    overview.team_notes &&
    !overview.nobody_works &&
    run?.state === "finished" &&
    !stale &&
    run.generator_version.includes("-team-") &&
    detail?.scenarios.some((item) => item.key === "booking_free" && item.state === "failed");
  // With no result for this draft, the next step is to run, not to publish. A run that could not be read is not
  // "never run", and whoever cannot run has no other step to be offered.
  const runFirst = canRun && (stale || (run === null && !detailError));
  const status = detail?.scenarios.find((item) => item.key === chosen) ?? null;
  const rows = detail === null ? rowsOfOverview(overview.scenarios) : rowsOfRun(detail.scenarios);
  const versionLabel =
    run === null
      ? ""
      : run.version === null
        ? t("detail.draft")
        : t("detail.version", { version: run.version });

  const form = (mode: RunMode, rerun: boolean) => (
    <form action={formAction} className="flex flex-wrap items-center gap-2">
      <input type="hidden" name="locale" value={locale} />
      <input type="hidden" name="business" value={businessId} />
      {rerun ? (
        <>
          <input type="hidden" name="mode" value={mode} />
          {/* Running a short test again is the short test again, while the draft may have one. */}
          {wasShort && offered && <input type="hidden" name="scope" value={SHORT_RUN.scope} />}
          <SubmitButton
            variant="secondary"
            label={t(wasShort && offered ? "short.rerun" : "rerun")}
            pendingLabel={t("rerunning")}
            disabled={going || !ready}
          />
        </>
      ) : (
        <>
          <SegmentedControl
            name="mode"
            aria-label={t("modeLabel")}
            defaultValue={mode}
            options={[
              { value: "text", label: t("mode.text") },
              { value: "whatsapp", label: t("mode.whatsapp") },
            ]}
          />
          <SubmitButton
            variant={runFirst && !offered ? "primary" : "secondary"}
            label={t("run")}
            pendingLabel={t("running")}
            disabled={going || !ready}
            describedBy={going ? "simulation-going" : undefined}
          />
        </>
      )}
    </form>
  );

  return (
    <main className="flex flex-col gap-6">
      <PageHeader
        title={t("title")}
        description={t("lead")}
        actions={
          <>
            {canRun && form(run?.mode ?? "text", false)}
            <a
              href={getPathname({ href: publishPath(businessId), locale })}
              className={buttonVariants({ variant: runFirst ? "secondary" : "primary" })}
            >
              {t("toPublish")}
            </a>
          </>
        }
      />

      {/* Always in the page, so that what is put in it is announced. */}
      <p role="status" className="text-small text-muted-foreground empty:hidden">
        {ended === "stalled"
          ? t("stalled.title")
          : ended === "finished"
            ? t("finished")
            : saysStarted
              ? t("started")
              : null}
      </p>
      {going && cannotRefresh(misses) && (
        <p data-poll-failed className="text-small text-muted-foreground">
          {t("pollFailed")}
        </p>
      )}
      {/* One line, not two: just after a start the line above says it. This one stays for the button it describes. */}
      {going && (
        <p
          id="simulation-going"
          className={saysStarted ? "sr-only" : "text-small text-muted-foreground"}
        >
          {t("refusal.simulation_running")}
        </p>
      )}
      {!canRun && <p className="text-sm text-muted-foreground">{t("viewerOnly")}</p>}
      <Refusal state={state} businessId={businessId} nobodyAtAll={overview.nobody_works} />
      {!ready && (
        <Alert tone="warning" title={t("notReady.title")}>
          {t("notReady.text")}
          <Blockers codes={overview.draft.blockers} />
          <a
            href={getPathname({ href: detailsPath(businessId), locale })}
            className={buttonVariants({ variant: "secondary", size: "sm", className: "mt-2" })}
          >
            {t("notReady.toDetails")}
          </a>
        </Alert>
      )}
      {stale && (
        <Alert tone="warning" title={t("stale.title")}>
          {t("stale.text", { label: versionLabel })}
        </Alert>
      )}
      {run?.state === "stalled" && (
        <Alert tone="warning" title={t("stalled.title")}>
          {t("stalled.text")}
        </Alert>
      )}
      {detailError && (
        <Alert tone="danger" role="alert">
          {t("unreadable")}
        </Alert>
      )}

      {/* T387: by the diary, no booking the full test asks for can rightly be made. It runs and counts as ever. */}
      {nobodyNotice && (
        <Alert
          tone="warning"
          title={t("nobodyWorks.title")}
          actions={
            <a
              href={getPathname({ href: staffPath(businessId), locale })}
              className={buttonVariants({ variant: "secondary", size: "sm" })}
            >
              {t("short.toStaff")}
            </a>
          }
        >
          {t("nobodyWorks.text")}
        </Alert>
      )}

      {card !== null && (
        <ShortTestCard
          businessId={businessId}
          short={card}
          canRun={canRun}
          going={going}
          onStarted={() => setShortStarted(true)}
          nobodyAtAll={overview.nobody_works}
        />
      )}
      {wasShort && (
        <Alert tone="info" title={t("short.wasTitle")}>
          {t("short.wasText")}
          {run?.state === "finished" && run.failed > 0 && !stale && short?.team_note != null && (
            <p data-team-note className="mt-1">
              {t(
                short.team_note === "diary"
                  ? "short.teamNote.after"
                  : "short.teamNote.afterOpeningHours",
              )}
            </p>
          )}
          {/* The offer above says it already. */}
          {!(card !== null && card.why_not == null) && <NotTested done />}
        </Alert>
      )}

      {notesDisagree && (
        <Alert tone="info">
          <p data-notes-disagree>{t("notesDisagree")}</p>
        </Alert>
      )}

      <Counters run={run} scenarios={overview.scenarios.length} mark={overview.mark} />

      {detail === null && !detailError && (
        <Card className="flex flex-col gap-1.5">
          <h2 className="text-h3">{t("never.title")}</h2>
          <p className="text-sm text-muted-foreground">
            {overview.scenarios.length > 0 ? t("never.text") : t("never.none")}
          </p>
        </Card>
      )}

      {(detail !== null || overview.scenarios.length > 0) && (
        <div
          className={
            status === null
              ? "grid gap-4"
              : "grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,2fr)] lg:items-start"
          }
        >
          <ScenarioList
            businessId={businessId}
            rows={rows}
            chosen={chosen}
            going={going}
            linked={detail !== null}
          />
          {status !== null && (
            // Beside the list on a wide screen the detail stays in view (and scrolls inside itself when it is taller
            // than the window); on a phone it comes under the list and the screen scrolls to it on a choice.
            <section
              ref={panelRef}
              tabIndex={0}
              aria-label={t("detail.label")}
              className="min-w-0 outline-offset-4 lg:sticky lg:top-4 lg:max-h-[calc(100dvh-2rem)] lg:overflow-y-auto"
            >
              <ScenarioPanel
                businessId={businessId}
                detail={scenario}
                status={status}
                timeZone={timeZone}
                rerun={canRun && run !== null && !going ? form(run.mode, true) : null}
              />
            </section>
          )}
        </div>
      )}
    </main>
  );
}
