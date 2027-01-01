import { useFormatter, useTranslations } from "next-intl";
import { Badge, type BadgeTone, Card, cn, StrokeIcon } from "@aibos/ui";
import type { RunSummary, ScenarioDetail, ScenarioInfo, ScenarioStatus } from "../api/simulation";
import { scenarioPath } from "../simulation/choose";
import { Link } from "../i18n/navigation";
import { SimulationTranscript } from "./simulation-transcript";
import { detailLink } from "../simulation/detail-link";
import { useCheckWords, useScenarioTitle, type CheckLike } from "./simulation-words";

// The pieces of the simulation screen (T306, after the design's Simulation.dc.html, cut down to what exists: no voice, no
// proposed fix, no new scenario). Pure drawing: what the run is and what to do about it is `simulation-screen.tsx`.

// ---- the counters -----------------------------------------------------------------------------------------------

export type Counts = { passed: number; failed: number; running: number; total: number } | null;

// What the five tiles say about a run: `running` is the scenario being played now (one at a time: the chain), so it is
// 1 while the run goes on and has something left, never the number of those waiting.
export function countsOf(run: RunSummary | null): Counts {
  if (run === null) return null;
  const left = run.scenario_count - run.finished;
  return {
    passed: run.passed,
    failed: run.failed,
    running: run.state === "running" && left > 0 ? 1 : 0,
    total: run.scenario_count,
  };
}

function Tile({
  label,
  value,
  tone,
}: {
  label: string;
  value: string;
  tone?: "success" | "danger" | "warning";
}) {
  return (
    <div className="min-w-0 rounded-xl border bg-card px-4 py-3.5 shadow-xs">
      <dt className="text-small text-muted-foreground">{label}</dt>
      <dd
        className={cn(
          "mt-1.5 text-h2 font-medium tabular-nums",
          tone === "success" && "text-success",
          tone === "danger" && "text-destructive",
          tone === "warning" && "text-warning",
        )}
      >
        <bdi>{value}</bdi>
      </dd>
    </div>
  );
}

export function Counters({
  run,
  scenarios,
  mark,
}: {
  run: RunSummary | null;
  // How many scenarios there are to run when there is no run to count.
  scenarios: number;
  mark: number;
}) {
  const t = useTranslations("Simulation.counters");
  const format = useFormatter();
  const counts = countsOf(run);
  const dash = "–";
  return (
    <section aria-label={t("label")}>
      <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
        <Tile
          label={t("passed")}
          value={counts === null ? dash : `${counts.passed}/${counts.total}`}
          tone="success"
        />
        <Tile
          label={t("failed")}
          value={counts === null ? dash : format.number(counts.failed)}
          tone={counts !== null && counts.failed > 0 ? "danger" : undefined}
        />
        <Tile
          label={t("running")}
          value={counts === null ? dash : format.number(counts.running)}
          tone={counts !== null && counts.running > 0 ? "warning" : undefined}
        />
        {/* A short test (T369) passes only when all of it does. */}
        <Tile
          label={t("mark")}
          value={format.number(run?.scope === "short" ? 1 : mark, { style: "percent" })}
        />
        <Tile label={t("scenarios")} value={format.number(counts?.total ?? scenarios)} />
      </dl>
    </section>
  );
}

// ---- the list ---------------------------------------------------------------------------------------------------

type Row = Pick<ScenarioStatus, "key" | "title" | "subject" | "ordinal"> & {
  state: ScenarioStatus["state"] | "never";
  safety_failed: boolean;
};

// The design's check mark, at the size of the others (the kit's `CheckIcon` takes its size from a badge).
function TickIcon({ className }: { className?: string }) {
  return (
    <StrokeIcon className={className}>
      <path d="M3 8.5l3 3 7-7" />
    </StrokeIcon>
  );
}

function StateIcon({ state }: { state: Row["state"] }) {
  const common = "shrink-0";
  switch (state) {
    case "passed":
      return <TickIcon className={cn(common, "text-success")} />;
    case "failed":
      return (
        <StrokeIcon className={cn(common, "text-destructive")}>
          <path d="M4 4l8 8M12 4l-8 8" />
        </StrokeIcon>
      );
    default:
      return (
        <StrokeIcon className={cn(common, "text-muted-foreground")}>
          <circle cx="8" cy="8" r="6" />
          <path d="M8 5v3l2 2" />
        </StrokeIcon>
      );
  }
}

const PILL_TONE: Record<"never" | "passed" | "failed" | "running" | "waiting", BadgeTone> = {
  never: "neutral",
  passed: "success",
  failed: "danger",
  running: "warning",
  waiting: "neutral",
};

// The scenarios of a run (or, with no run, what would be played): one link each, with its state in words.
export function ScenarioList({
  businessId,
  rows,
  chosen,
  going,
  linked,
}: {
  businessId: string;
  rows: Row[];
  chosen: string | null;
  // The run is still going: its first scenario that has no result is the one being played.
  going: boolean;
  // Each row opens its scenario (there is a run to read it from).
  linked: boolean;
}) {
  const t = useTranslations("Simulation");
  const title = useScenarioTitle();
  const firstPending = rows.find((row) => row.state === "pending")?.key;
  return (
    <section aria-labelledby="simulation-list" className="min-w-0">
      <Card className="px-3 py-4.5">
        <div className="mb-3.5 flex items-center justify-between gap-3 px-2">
          <h2 id="simulation-list" className="text-h3">
            {t("list.title")}
          </h2>
          <span className="text-small text-muted-foreground">
            <bdi>{rows.length}</bdi>
          </span>
        </div>
        {!linked && rows.length > 0 && (
          <p className="mb-2 px-2 text-small text-muted-foreground">{t("list.preview")}</p>
        )}
        <ul aria-label={t("list.label")} className="flex list-none flex-col gap-0.5 p-0">
          {rows.map((row) => {
            const word: keyof typeof PILL_TONE =
              row.state === "pending"
                ? going
                  ? row.key === firstPending
                    ? "running"
                    : "waiting"
                  : "never"
                : row.state;
            const inner = (
              <>
                <StateIcon state={row.state} />
                <span dir="auto" className="min-w-0 flex-1 wrap-anywhere">
                  {title(row)}
                </span>
                {row.safety_failed && <Badge tone="danger">{t("state.safety")}</Badge>}
                <Badge tone={PILL_TONE[word]}>{t(`state.${word}`)}</Badge>
              </>
            );
            const base =
              "flex min-h-11 items-center gap-2.5 rounded-lg px-3 py-2 text-sm text-foreground";
            return (
              <li key={row.key}>
                {linked ? (
                  <Link
                    href={scenarioPath(businessId, row.key)}
                    scroll={false}
                    aria-current={row.key === chosen ? "true" : undefined}
                    className={cn(
                      base,
                      "transition-[background-color] hover:bg-secondary",
                      row.key === chosen && "bg-accent font-medium",
                    )}
                  >
                    {inner}
                  </Link>
                ) : (
                  <div className={base}>{inner}</div>
                )}
              </li>
            );
          })}
        </ul>
      </Card>
    </section>
  );
}

export const rowsOfOverview = (scenarios: ScenarioInfo[]): Row[] =>
  scenarios.map((scenario) => ({ ...scenario, state: "never", safety_failed: false }));

export const rowsOfRun = (scenarios: ScenarioStatus[]): Row[] => scenarios;

// ---- the chosen scenario ----------------------------------------------------------------------------------------

function ChecksCard({
  checks,
  rerun,
}: {
  checks: ScenarioDetail["checks"];
  rerun: React.ReactNode;
}) {
  const t = useTranslations("Simulation.checks");
  const state = useTranslations("Simulation.state");
  const words = useCheckWords();
  const passed = checks.filter((check) => check.passed).length;
  const failed = checks.filter((check) => !check.passed);
  return (
    <section aria-labelledby="simulation-checks">
      <Card className="flex flex-col gap-3.5">
        <div className="flex items-center justify-between gap-3">
          <h2 id="simulation-checks" className="text-h3">
            {t("title")}
          </h2>
          <span className="text-small text-muted-foreground">
            <bdi>{t("count", { passed, total: checks.length })}</bdi>
          </span>
        </div>
        {checks.length === 0 ? (
          <p className="text-sm text-muted-foreground">{t("none")}</p>
        ) : (
          <ul aria-label={t("label")} className="flex list-none flex-col p-0">
            {checks.map((check, index) => (
              <li
                key={index}
                data-check={check.code}
                data-passed={check.passed}
                className="flex items-start gap-2.5 border-t py-2.5 text-sm first:border-t-0"
              >
                {check.passed ? (
                  <TickIcon className="mt-0.5 shrink-0 text-success" />
                ) : (
                  <StrokeIcon className="mt-0.5 shrink-0 text-destructive">
                    <path d="M4 4l8 8M12 4l-8 8" />
                  </StrokeIcon>
                )}
                <span className="min-w-0 flex-1">
                  {words.label(check)}
                  {/* The words say it, not the icon alone. */}
                  <span className="sr-only">
                    {" · "}
                    {t(check.passed ? "passed" : "failed")}
                  </span>
                </span>
                {check.safety && (
                  <Badge tone={check.passed ? "neutral" : "danger"}>{state("safety")}</Badge>
                )}
              </li>
            ))}
          </ul>
        )}
        {failed.length > 0 && <WhyBox failed={failed} />}
        {rerun}
      </Card>
    </section>
  );
}

// "למה זה נכשל": each failed check's reason, in plain words from its code and params; a safety check says what it costs.
function WhyBox({ failed }: { failed: CheckLike[] }) {
  const t = useTranslations("Simulation.checks");
  const words = useCheckWords();
  const safety = failed.some((check) => check.safety);
  return (
    <div
      role="group"
      aria-labelledby="simulation-why"
      className="rounded-lg border bg-background p-3.5"
    >
      <h3 id="simulation-why" className="mb-2 text-small font-medium text-brand">
        {t("why")}
      </h3>
      <ul className="flex list-none flex-col gap-2 p-0 text-sm leading-[1.6]">
        {failed.map((check, index) => (
          <li key={index} data-reason={check.code} dir="auto" className="wrap-anywhere">
            {words.reason(check)}
          </li>
        ))}
      </ul>
      {safety && <p className="mt-2.5 text-small text-muted-foreground">{t("safetyNote")}</p>}
    </div>
  );
}

// The link from a result to the detail it is about (T369).
function AboutLink({
  businessId,
  scenario,
  current,
}: {
  businessId: string;
  scenario: string;
  current: boolean;
}) {
  const t = useTranslations("Simulation.about");
  const link = detailLink(businessId, scenario, current);
  if (link === null) return null;
  return (
    <p className="mt-1 text-sm">
      <Link
        href={link.href}
        data-about={link.about}
        className="inline-flex min-h-11 items-center text-brand underline"
      >
        {t(link.about)}
      </Link>
    </p>
  );
}

// The chosen scenario: what it ran on, the chat, the checks, and the way to run again.
export function ScenarioPanel({
  businessId,
  detail,
  status,
  timeZone,
  rerun,
}: {
  businessId: string;
  // Null: the scenario has no result in this run yet.
  detail: ScenarioDetail | null;
  status: ScenarioStatus;
  timeZone: string;
  // The "הרצה חוזרת" form, or null (a viewer, or the run is going).
  rerun: React.ReactNode;
}) {
  const t = useTranslations("Simulation.detail");
  const format = useFormatter();
  const title = useScenarioTitle();
  const run = detail?.run;
  const version =
    run === undefined
      ? null
      : run.version === null
        ? t("draft")
        : t("version", { version: run.version });
  return (
    // The region (named, and scrollable beside the list) is drawn by the screen around this.
    <div className="flex min-w-0 flex-col gap-4">
      <Card className="flex flex-col gap-1 px-5 py-4">
        <h2 dir="auto" className="text-h2">
          {title(status)}
        </h2>
        {run !== undefined && version !== null && (
          <p className="text-small text-muted-foreground">
            {t("runLine", {
              mode: t(`runMode.${run.mode}`),
              date: format.dateTime(new Date(run.created_at), {
                dateStyle: "short",
                timeStyle: "short",
                timeZone,
              }),
            })}
            {" · "}
            {version}
          </p>
        )}
        {run !== undefined && (
          <p className="text-small text-muted-foreground">
            {t("cost")}:{" "}
            {t("costValue", {
              cost: format.number(run.cost_usd, {
                minimumFractionDigits: 2,
                maximumFractionDigits: 4,
              }),
            })}
          </p>
        )}
        <AboutLink
          businessId={businessId}
          scenario={status.key}
          current={run?.matches_draft ?? false}
        />
      </Card>
      {detail === null ? (
        <Card className="flex flex-col gap-2">
          <p className="text-sm text-muted-foreground">{t("pending")}</p>
          {status.lines.length > 0 && (
            <>
              <h3 className="text-small font-medium">{t("customerLines")}</h3>
              <ul className="flex list-disc flex-col gap-1 ps-5 text-sm">
                {status.lines.map((line, index) => (
                  <li key={index} dir="auto" className="wrap-anywhere">
                    {line}
                  </li>
                ))}
              </ul>
            </>
          )}
        </Card>
      ) : (
        <>
          <Card className="p-0">
            {detail.transcript === null ? (
              <p className="p-5 text-sm text-muted-foreground">{t("noTranscript")}</p>
            ) : (
              <SimulationTranscript
                transcript={detail.transcript}
                whatsapp={detail.whatsapp ?? null}
                versionLabel={version ?? ""}
              />
            )}
          </Card>
          <ChecksCard checks={detail.checks} rerun={rerun} />
        </>
      )}
    </div>
  );
}
