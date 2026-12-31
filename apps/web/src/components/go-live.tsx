"use client";

import { useEffect, useId, useRef, useState, useTransition } from "react";
import { unstable_rethrow, useRouter } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";
import { Alert, Button, buttonVariants, Card, CheckIcon, cn } from "@aibos/ui";
import { doneCount, goLiveSteps, type GoLive, type Step } from "../business/go-live";
import { answerBookingAction, readGoLiveAction } from "../business/go-live-actions";
import {
  detailsPath,
  integrationsPath,
  publishPath,
  receptionistPath,
  simulationPath,
} from "../business/sections";
import { getPathname } from "../i18n/navigation";
import { setupPath } from "../setup/paths";
import { useActionForm, useFocusBack } from "./diary-staff-status";
import { LINK } from "./overview-parts";
import { useItemNames } from "./publish-gates";

// The go-live checklist (T365): what is left until customers get answers, one step a row, each open one with the way to
// where it is done. "סקירה" draws it until the first publish and the setup's last chapter always, from the same reads and
// the same function (`business/go-live.ts`), so they cannot say two things.

// The setup's list of what the Brain still misses, right under the checklist there: the first step leads to it.
export const MISSING_ID = "setup-missing";

type Props = {
  businessId: string;
  data: GoLive;
  // Owner and administrator act; an operator and a viewer read. The API decides.
  writes: boolean;
  publishes: boolean;
  // On the setup's own screen the missing details are on the page.
  inSetup?: boolean;
  // After the booking question was answered: read again.
  onAnswered: () => void;
};

type Shown = {
  detail: string | null;
  link: { label: string; href: string } | null;
};

// What each step says under its title, and where it leads. `null` link: nothing to do there, or not this person's.
function useShown({ businessId, data, publishes, inSetup }: Props) {
  const t = useTranslations("GoLive");
  const dashboard = useTranslations("Dashboard");
  const gates = useTranslations("Publish.gates");
  const publish = useTranslations("Publish");
  const locale = useLocale();
  const handoffNames = useItemNames("handoff");
  const documentNames = useItemNames("document");
  const calendarNames = useItemNames("calendar");
  const whatsappNames = useItemNames("whatsapp");
  const simulationNames = useItemNames("simulation");
  const to = (label: string, path: string) => ({
    label,
    href: getPathname({ href: path, locale }),
  });

  return (step: Step): Shown => {
    if (step.state === "unknown") return { detail: t("unknown"), link: null };
    const open = step.state !== "done";
    switch (step.id) {
      case "brain": {
        if (!open || step.gate === null) return { detail: null, link: null };
        if (data.setup === "created") {
          return {
            detail: t("brain.start"),
            link: to(dashboard("setupStart"), setupPath(businessId)),
          };
        }
        if (step.gate.id === "critical_conflicts") {
          return {
            detail: t("brain.conflicts"),
            link: to(
              gates("critical_conflicts.toSuggestions"),
              `${detailsPath(businessId)}?view=suggestions`,
            ),
          };
        }
        if (step.gate.id === "document") {
          return {
            detail: documentNames(step.gate.items)[0] ?? null,
            link: to(gates("document.toDetails"), detailsPath(businessId)),
          };
        }
        return {
          detail: t("brain.missing", { count: step.gate.items.length }),
          link: inSetup
            ? { label: t("brain.toList"), href: `#${MISSING_ID}` }
            : to(dashboard("setupLink"), setupPath(businessId)),
        };
      }
      case "handoff":
        return {
          detail: handoffNames(step.gate?.items ?? [])[0] ?? null,
          link: to(gates("handoff.toSettings"), receptionistPath(businessId)),
        };
      case "booking": {
        const change = to(t("booking.change"), receptionistPath(businessId));
        if (step.booking === true) return { detail: t("booking.on"), link: change };
        if (step.booking === false) return { detail: t("booking.off"), link: change };
        return { detail: t("booking.undecided"), link: null };
      }
      case "calendar":
        return {
          detail:
            step.gate !== null
              ? (calendarNames(step.gate.items)[0] ?? null)
              : step.calendar === null || step.calendar === "google_none"
                ? t("calendar.open")
                : dashboard(`chips.${step.calendar}`),
          link: open ? to(gates("calendar.toIntegrations"), integrationsPath(businessId)) : null,
        };
      case "whatsapp":
        return {
          detail:
            step.gate !== null
              ? (whatsappNames(step.gate.items)[0] ?? null)
              : step.whatsapp === null || step.whatsapp === "not_connected"
                ? t("whatsapp.open")
                : dashboard(`chips.${step.whatsapp}`),
          link: open ? to(gates("whatsapp.toIntegrations"), integrationsPath(businessId)) : null,
        };
      case "simulation":
        return {
          detail: open ? (simulationNames(step.gate?.items ?? [])[0] ?? null) : null,
          link: open
            ? to(
                step.state === "running" ? t("simulation.watch") : gates("simulation.toSimulation"),
                simulationPath(businessId),
              )
            : null,
        };
      case "publish":
        if (!open) {
          return {
            detail: data.published ? t("publish.version", data.published) : null,
            link: null,
          };
        }
        if (!publishes) return { detail: publish("ownerOnly"), link: null };
        return {
          detail: t(step.ready ? "publish.ready" : "publish.conditions"),
          link: to(publish("link"), publishPath(businessId)),
        };
    }
  };
}

// The question whether she books, with an answer a tap away.
function BookingQuestion({
  businessId,
  inSetup,
  onAnswered,
}: {
  businessId: string;
  inSetup: boolean;
  onAnswered: () => void;
}) {
  const t = useTranslations("GoLive.booking");
  const results = useTranslations("Diary.results");
  const form = useActionForm(businessId);
  const [running, start] = useTransition();
  // Saved: the buttons stay off until what is stored is read, and then they are gone.
  const [saved, setSaved] = useState(false);
  const pending = running || saved;
  const [sent, setSent] = useState<"yes" | "no" | null>(null);
  const [problem, setProblem] = useState<"forbidden" | "unavailable" | "error" | null>(null);
  const press = useFocusBack(pending);
  const answer = (book: "yes" | "no") =>
    start(async () => {
      setSent(book);
      setProblem(null);
      const result = await answerBookingAction(
        form({ book, on: inSetup ? "setup" : "overview" }),
      ).catch((error: unknown) => {
        unstable_rethrow(error);
        return { status: "unavailable" } as const;
      });
      if (result.status === "saved") {
        setSaved(true);
        onAnswered();
      } else {
        setProblem(result.status);
        // It may have been saved all the same: what is stored is read, before another answer is given.
        if (result.status === "unavailable") onAnswered();
      }
    });
  return (
    <div className="flex flex-col items-start gap-2">
      <p className="text-sm text-muted-foreground">{t("ask")}</p>
      <div className="flex flex-wrap gap-2">
        {(["yes", "no"] as const).map((one) => (
          <Button
            key={one}
            type="button"
            variant="secondary"
            className="h-auto min-h-11 py-1.5 whitespace-normal sm:min-h-9"
            disabled={pending}
            loading={pending && sent === one}
            onClick={(event) => {
              press(event.currentTarget);
              answer(one);
            }}
          >
            {t(one)}
          </Button>
        ))}
      </div>
      <p role="alert" className={problem === null ? "sr-only" : "text-sm text-destructive"}>
        {problem !== null && results(problem)}
      </p>
    </div>
  );
}

export function GoLiveChecklist(props: Props) {
  const { businessId, data, writes, onAnswered } = props;
  const t = useTranslations("GoLive");
  const headingId = useId();
  const shown = useShown(props);
  const steps = goLiveSteps(data);
  const done = doneCount(steps);
  // Where the owner goes next: the first open step that is theirs to do.
  const next = writes
    ? steps.find((step) => step.state === "open" && (step.id === "booking" || shown(step).link))
    : undefined;

  // The buttons of the question are gone once it is answered: the focus goes to the step's name.
  const bookingTitle = useRef<HTMLHeadingElement>(null);
  const answered = useRef(false);
  useEffect(() => {
    if (!answered.current || data.booking === "undecided") return;
    answered.current = false;
    bookingTitle.current?.focus();
  }, [data.booking]);

  return (
    <section aria-labelledby={headingId} data-go-live="">
      <Card className="p-0">
        <div className="px-5 pt-4.5 pb-4">
          <h2 id={headingId} className="text-h3">
            {t("title")}
          </h2>
          <p className="mt-1 text-sm text-muted-foreground">
            {t("progress", { done, total: steps.length })}
          </p>
          {/* For the eye; the line above says the same in words. */}
          <div aria-hidden="true" className="mt-3 h-1.5 rounded-sm bg-muted">
            <div
              className="h-1.5 rounded-sm bg-brand"
              style={{ width: `${Math.round((done / steps.length) * 100)}%` }}
            />
          </div>
          {!writes && <p className="mt-3 text-sm text-muted-foreground">{t("readOnly")}</p>}
        </div>
        <ol className="border-t">
          {steps.map((step, index) => {
            const { detail, link } = shown(step);
            const asks = step.id === "booking" && step.booking === "undecided" && writes;
            return (
              <li
                key={step.id}
                data-step={step.id}
                data-state={step.state}
                className="flex items-start gap-3 border-t px-5 py-4 first:border-t-0"
              >
                <span
                  aria-hidden="true"
                  className={cn(
                    "mt-0.5 flex size-6 shrink-0 items-center justify-center rounded-full text-caption font-medium",
                    step.state === "done"
                      ? "bg-success-soft text-success"
                      : "bg-muted text-muted-foreground",
                  )}
                >
                  {step.state === "done" ? <CheckIcon className="size-4" /> : index + 1}
                </span>
                <div className="flex min-w-0 flex-1 flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                  <div className="min-w-0">
                    <h3
                      ref={step.id === "booking" ? bookingTitle : undefined}
                      tabIndex={step.id === "booking" ? -1 : undefined}
                      className="text-sm font-medium text-foreground"
                    >
                      {t(`${step.id}.title`)}
                      <span className="sr-only">: {t(`state.${step.state}`)}</span>
                    </h3>
                    {asks ? (
                      <BookingQuestion
                        businessId={businessId}
                        inSetup={props.inSetup ?? false}
                        onAnswered={() => {
                          answered.current = true;
                          onAnswered();
                        }}
                      />
                    ) : (
                      detail !== null && <p className="text-sm text-muted-foreground">{detail}</p>
                    )}
                  </div>
                  {writes && link !== null && (
                    <a
                      href={link.href}
                      className={
                        step.state === "done"
                          ? cn(
                              LINK,
                              "inline-flex min-h-11 shrink-0 items-center text-sm sm:min-h-0",
                            )
                          : cn(
                              buttonVariants({
                                variant: step.id === next?.id ? "default" : "secondary",
                              }),
                              "shrink-0 self-start sm:self-center",
                            )
                      }
                    >
                      {link.label}
                    </a>
                  )}
                </div>
              </li>
            );
          })}
        </ol>
      </Card>
    </section>
  );
}

// On "סקירה": the page's own reads, drawn again after an answer.
export function OverviewGoLive(props: Omit<Props, "onAnswered" | "inSetup">) {
  const router = useRouter();
  return <GoLiveChecklist {...props} onAnswered={() => router.refresh()} />;
}

// On the setup's last chapter, which the owner reaches without a new page: read when it is drawn, and again when the
// tab is seen again (a step is done on another page, often in another tab).
export function SetupGoLive({
  businessId,
  writes,
  publishes,
  onSeenAgain,
}: Pick<Props, "businessId" | "writes" | "publishes"> & {
  // The tab is seen again: what else the chapter draws is read again too, so the two never disagree.
  onSeenAgain: () => void;
}) {
  const t = useTranslations("GoLive");
  const form = useActionForm(businessId);
  const [data, setData] = useState<GoLive | null>(null);
  const [failed, setFailed] = useState(false);
  const again = useRef(onSeenAgain);
  useEffect(() => {
    again.current = onSeenAgain;
  }, [onSeenAgain]);
  const partly = data !== null && goLiveSteps(data).some((step) => step.state === "unknown");
  // Only the newest read counts.
  const asked = useRef(0);

  async function read() {
    const mine = ++asked.current;
    const result = await readGoLiveAction(form()).catch((error: unknown) => {
      unstable_rethrow(error);
      return { status: "unavailable" } as const;
    });
    if (mine !== asked.current) return;
    // What was read stays on the screen when a later read fails.
    setFailed(result.status !== "ok");
    if (result.status === "ok") setData(result.data);
  }

  useEffect(() => {
    const look = (first: boolean) => {
      if (document.visibilityState !== "visible") return;
      void read();
      if (!first) again.current();
    };
    const seen = () => look(false);
    look(true);
    document.addEventListener("visibilitychange", seen);
    return () => {
      asked.current += 1;
      document.removeEventListener("visibilitychange", seen);
    };
    // Once for the chapter; `read` takes nothing that changes while it is drawn.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [businessId]);

  return (
    <div className="flex flex-col gap-3">
      <div role="alert" className="empty:-mt-3">
        {(failed || partly) && (
          <Alert
            tone="warning"
            actions={
              <Button type="button" variant="secondary" onClick={() => void read()}>
                {t("again")}
              </Button>
            }
          >
            <p>{t(failed ? "failed" : "partly")}</p>
          </Alert>
        )}
      </div>
      {data !== null ? (
        <GoLiveChecklist
          businessId={businessId}
          data={data}
          writes={writes}
          publishes={publishes}
          inSetup
          onAnswered={() => void read()}
        />
      ) : (
        !failed && (
          <Card className="text-sm text-muted-foreground">
            <p role="status">{t("checking")}</p>
          </Card>
        )
      )}
    </div>
  );
}
