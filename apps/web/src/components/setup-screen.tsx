"use client";

import { useEffect, useId, useReducer, useRef, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Button, buttonVariants, Card, cn, Label, Textarea } from "@aibos/ui";
import { streamEvents } from "../chat/client";
import { failureWords, type FailureCode, type RefusalKind } from "../chat/failure";
import { browserClock, followChat, sendMessage, type FlowDeps } from "../chat/flow";
import { newKey } from "../chat/uuid";
import { detailsPath } from "../business/sections";
import { getPathname } from "../i18n/navigation";
import {
  moveStepAction,
  readSetupAction,
  skipAction,
  startSetupAction,
  undoRecordedAction,
  type Problem,
} from "../setup/actions";
import { setupPath, setupSendPath } from "../setup/paths";
import {
  initial,
  isRunning,
  keyFor,
  parseInterviewEvent,
  reduce,
  type InterviewEvent,
  type InterviewTurn,
  type Refused,
} from "../setup/state";
import {
  askedNow,
  changesOf,
  nextStep,
  openQuestion,
  previousStep,
  publishWarning,
  questionOf,
  skippable,
  STEPS,
  isStep,
  type OnboardingSession,
  type OnboardingState,
  type OnboardingStatus,
} from "../setup/view";
import { PublishForm } from "./publish-form";
import {
  AgentBubble,
  CatalogQuestion,
  Echo,
  OwnerBubble,
  ReadinessPanel,
  Stepper,
  Why,
  type UndoSlot,
} from "./setup-parts";
import type { UndoProblem } from "../business/undo-action";

// The setup screen (T203): the stepper, the chat with the setup agent beside the Brain's panel, and the moves between
// steps. What happens in the chat, step by step, is the reducer's (`setup/state.ts`); the send and the following of a
// running turn are the playground's flows (`chat/flow.ts`); this file is the wiring. After every turn, undo, skip and
// move the screen reads the session, the readiness and the interview again, so the panel is what the API says.
// Leaving is the pause (SA-3): a reload or another browser shows the same interview and the next question.
const MAX_CHARS = 2000;
const RETRYABLE: readonly RefusalKind[] = [
  "busy",
  "modelUnavailable",
  "signedOut",
  "unavailable",
  "overloaded",
];

export type SetupScreenProps = {
  businessId: string;
  // Owner and administrator answer, skip, undo and move; operator and viewer read (decision 9). The API decides.
  writes: boolean;
  publishes: boolean;
  session: OnboardingSession;
  readiness: OnboardingStatus;
  turns: InterviewTurn[];
  // How many suggestions wait in "מוח עסקי", for the REVIEW step. Null: not known.
  waiting: number | null;
};

function form(locale: string, businessId: string, fields: Record<string, string> = {}): FormData {
  const data = new FormData();
  data.set("locale", locale);
  data.set("business", businessId);
  for (const [name, value] of Object.entries(fields)) data.set(name, value);
  return data;
}

// One undo of what an answer recorded: its button, then what came of it (which gets the focus, since the button goes).
function UndoButton({
  target,
  run,
}: {
  target: { kind: "change" | "none"; id: string; name: string };
  run: (kind: "change" | "none", id: string) => Promise<UndoProblem | null>;
}) {
  const t = useTranslations("Setup.echo");
  const undo = useTranslations("Undo");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<UndoProblem | null>(null);
  const message = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    if (problem !== null) message.current?.focus();
  }, [problem]);
  return (
    <div className="flex flex-col items-end gap-1">
      <Button
        type="button"
        variant="secondary"
        size="sm"
        className="min-h-11 sm:min-h-8"
        disabled={busy}
        aria-label={t("undoOf", { name: target.name })}
        onClick={async () => {
          setBusy(true);
          setProblem(null);
          const found = await run(target.kind, target.id).catch((): UndoProblem => "unavailable");
          setBusy(false);
          setProblem(found);
        }}
      >
        {busy ? t("undoing") : t("undo")}
      </Button>
      {problem !== null && (
        <p ref={message} tabIndex={-1} className="text-small text-destructive">
          {undo(`problems.${problem}`)}
        </p>
      )}
    </div>
  );
}

export function SetupScreen(props: SetupScreenProps) {
  const { businessId, writes, publishes } = props;
  const t = useTranslations("Setup");
  const locale = useLocale();
  const [state, dispatch] = useReducer(reduce, undefined, () => initial(businessId, props.turns));
  const [session, setSession] = useState(props.session);
  const [readiness, setReadiness] = useState(props.readiness);
  // What a move, a start or a skip came to, when it was not done: said in the alert region.
  const [problem, setProblem] = useState<Problem | "stale" | "not_allowed" | "not_started" | null>(
    null,
  );
  const [moving, setMoving] = useState(false);
  const [skipping, setSkipping] = useState(false);
  const [skipped, setSkipped] = useState(false);
  const composer = useRef<HTMLTextAreaElement>(null);
  const end = useRef<HTMLDivElement>(null);
  const controller = useRef<AbortController>(new AbortController());
  const inFlight = useRef<symbol | null>(null);
  const ids = useId();

  const running = isRunning(state);
  const started = session.state !== "created";
  const suggestionsHref = getPathname({
    href: `${detailsPath(businessId)}?view=suggestions`,
    locale,
  });

  // Reads the session, the readiness and the interview again; the turns go to the reducer, which keeps a send that
  // is on its way.
  async function refresh(): Promise<void> {
    const result = await readSetupAction(form(locale, businessId)).catch(() => null);
    if (result?.status !== "ok") return;
    setSession(result.session);
    setReadiness(result.readiness);
    if (!running) dispatch({ type: "read", chat: businessId, key: null, turns: result.turns });
  }

  const deps: FlowDeps<InterviewTurn, InterviewEvent> = {
    dispatch: (action) => {
      dispatch(action);
      // A turn that ended changed the Brain: the panel follows.
      if (action.type === "event" && action.event.type !== "partial") {
        void readSetupAction(form(locale, businessId))
          .then((result) => {
            if (result.status !== "ok") return;
            setSession(result.session);
            setReadiness(result.readiness);
          })
          .catch(() => undefined);
      }
    },
    read: async () => {
      const result = await readSetupAction(form(locale, businessId));
      if (result.status !== "ok") return result;
      setSession(result.session);
      setReadiness(result.readiness);
      return { status: "ok", turns: result.turns, running: result.running };
    },
    stream: (options) => streamEvents(options, parseInterviewEvent),
    clock: browserClock,
  };

  // A turn running when the page was opened (a reload in the middle of it, another tab) is followed until stored.
  useEffect(() => {
    // A new controller per mount (the development build mounts twice), aborted when the page is left.
    const opened = new AbortController();
    controller.current = opened;
    if (props.turns.some((turn) => turn.state === "running")) {
      void followChat(deps, { chat: businessId, key: null, signal: opened.signal });
    }
    return () => opened.abort();
    // Once, for the interview the page was opened on.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // New text is followed when the end of the chat is near the bottom of the window.
  useEffect(() => {
    const target = end.current;
    if (target && target.getBoundingClientRect().top < window.innerHeight + 200) {
      target.scrollIntoView({ block: "nearest" });
    }
  }, [state.turns.length, state.pending?.partial]);

  // A refused message is back in the composer: the cursor goes there, so it can be sent again.
  useEffect(() => {
    if (state.notice?.kind === "refusal") composer.current?.focus();
  }, [state.notice]);

  function send(text: string) {
    if (!writes || running || inFlight.current !== null) return;
    const token = Symbol("send");
    inFlight.current = token;
    setSkipped(false);
    const key = keyFor(state, text, newKey);
    composer.current?.focus();
    void sendMessage(deps, {
      chat: businessId,
      key,
      text,
      url: getPathname({ href: setupSendPath(businessId), locale }),
      signal: controller.current.signal,
    }).finally(() => {
      if (inFlight.current === token) inFlight.current = null;
    });
  }

  function submit() {
    const text = state.draft.trim();
    if (text !== "") send(text);
  }

  async function start() {
    setMoving(true);
    setProblem(null);
    const result = await startSetupAction(form(locale, businessId)).catch(
      () => ({ status: "unavailable" }) as const,
    );
    setMoving(false);
    if (result.status === "ok") {
      setSession(result.session);
      await refresh();
      setTimeout(() => composer.current?.focus(), 0);
    } else setProblem(result.status);
  }

  async function move(to: OnboardingState) {
    setMoving(true);
    setProblem(null);
    const result = await moveStepAction(
      form(locale, businessId, { from: session.state, to }),
    ).catch(() => ({ status: "unavailable" }) as const);
    setMoving(false);
    setSkipped(false);
    if (result.status === "ok") {
      setSession(result.session);
      await refresh();
      return;
    }
    setProblem(result.status === "refused" ? result.reason : result.status);
    // Stale: another tab moved it. Show where it is now.
    if (result.status === "refused") await refresh();
  }

  async function skip(requirement: string) {
    setSkipping(true);
    setProblem(null);
    const result = await skipAction(form(locale, businessId, { requirement })).catch(
      () => ({ status: "unavailable" }) as const,
    );
    setSkipping(false);
    if (result.status === "ok") {
      setSession(result.session);
      setSkipped(true);
      await refresh();
      composer.current?.focus();
    } else setProblem(result.status);
  }

  async function runUndo(kind: "change" | "none", id: string): Promise<UndoProblem | null> {
    const result = await undoRecordedAction(form(locale, businessId, { kind, id }));
    await refresh();
    return result.status === "undone" ? null : result.problem;
  }

  const undoSlot: UndoSlot = (target) =>
    writes ? <UndoButton key={target.id} target={target} run={runUndo} /> : null;

  const signInHref = getPathname({
    href: { pathname: "/sign-in", query: { next: setupPath(businessId) } },
    locale,
  });

  const header = (
    <header className="flex flex-wrap items-end justify-between gap-3">
      <div className="min-w-0">
        <h1 className="text-2xl font-medium">{t("title")}</h1>
        {isStep(session.state) && (
          <p className="mt-1 text-sm text-muted-foreground">
            {t("stepOf", { step: STEPS.indexOf(session.state) + 1, total: STEPS.length })}
          </p>
        )}
      </div>
      {writes && started && (
        <div className="flex flex-wrap gap-2">
          {previousStep(session.state) !== null && (
            <Button
              type="button"
              variant="secondary"
              disabled={moving || running}
              onClick={() => move(previousStep(session.state)!)}
            >
              {t("back")}
            </Button>
          )}
          {nextStep(session.state) !== null && (
            <Button
              type="button"
              disabled={moving || running}
              onClick={() => move(nextStep(session.state)!)}
            >
              {moving ? t("moving") : t("next")}
            </Button>
          )}
        </div>
      )}
    </header>
  );

  const problemRegion = (
    <div
      role="alert"
      className="text-small text-destructive not-empty:rounded-lg not-empty:bg-destructive-soft not-empty:px-3 not-empty:py-2.5"
    >
      {problem !== null && t(`problems.${problem}`)}
    </div>
  );

  if (!started) {
    return (
      <main className="flex flex-col gap-5">
        {header}
        <Card className="flex max-w-2xl flex-col items-start gap-3">
          <h2 className="text-lg font-medium">{t("start.title")}</h2>
          <p className="text-sm text-muted-foreground">{t("start.text")}</p>
          {writes ? (
            <Button type="button" disabled={moving} onClick={start}>
              {moving ? t("start.starting") : t("start.button")}
            </Button>
          ) : (
            <p className="text-sm">{t("start.notStarted")}</p>
          )}
        </Card>
        {problemRegion}
      </main>
    );
  }

  const shown =
    state.pending === null ? state.turns : state.turns.filter((turn) => turn.state !== "running");
  const idle = !running;
  const open =
    state.pending === null ? openQuestion(state.turns, session, readiness.candidates) : null;
  const asked = askedNow(state.turns, session, readiness.candidates);
  const canSkip =
    writes && idle && skippable(asked, session) && state.turns.length + (open ? 1 : 0) > 0;
  const lastTurn = shown.at(-1);
  const refusal = state.notice?.kind === "refusal" ? state.notice : null;

  // The finished turn is read out once: its question (or failure), and how much it recorded.
  const said = state.announcement;
  const announce = (slot: 0 | 1) => {
    if (said === null || said.n % 2 !== slot) return "";
    const turn = said.turn;
    if (turn.state === "failed")
      return t(`failure.${failureWords(turn.failure_code as FailureCode)}`);
    const recorded = changesOf(turn).length + turn.nones.length;
    const question = questionOf(turn);
    return [
      recorded > 0 ? t("announce.recorded", { count: recorded }) : "",
      question?.kind === "text" ? question.text : "",
    ]
      .filter(Boolean)
      .join(" ");
  };

  return (
    <main className="flex flex-col gap-5">
      {header}
      <Stepper state={session.state} />
      {!writes && <p className="text-sm text-muted-foreground">{t("readOnly")}</p>}
      {problemRegion}
      <StepNote
        state={session.state}
        waiting={props.waiting}
        suggestionsHref={suggestionsHref}
        businessId={businessId}
        publishes={publishes}
        readiness={readiness}
      />
      <div className="flex flex-wrap items-start gap-4">
        <section
          aria-label={t("chatLabel")}
          className="flex min-w-0 flex-[3_1_520px] flex-col rounded-xl border bg-card"
        >
          <div className="flex items-center gap-2.5 border-b px-4.5 py-3.5">
            <span aria-hidden="true" className="size-2 rounded-full bg-primary" />
            <span className="text-[15px] font-medium">{t("agent")}</span>
          </div>
          <ol className="flex list-none flex-col gap-3.5 p-4.5">
            <li className="flex flex-col">
              <AgentBubble>
                <p>{t("opening")}</p>
              </AgentBubble>
            </li>
            {shown.map((turn, index) => {
              const question = questionOf(turn);
              const last = index === shown.length - 1 && state.pending === null;
              return (
                <li key={turn.turn} className="flex flex-col gap-2">
                  <OwnerBubble text={turn.owner_text} />
                  <Echo turn={turn} undo={undoSlot} suggestionsHref={suggestionsHref} />
                  {question !== null && (
                    <AgentBubble>
                      {question.kind === "text" && (
                        <>
                          <p dir="auto" className="whitespace-pre-line wrap-anywhere">
                            {question.text}
                          </p>
                          <Why requirement={turn.asked} />
                        </>
                      )}
                      {question.kind === "hint" && (
                        <CatalogQuestion requirement={question.requirement} />
                      )}
                      {question.kind === "nothingLeft" && <p>{t("nothingLeft")}</p>}
                    </AgentBubble>
                  )}
                  {turn.state === "failed" && (
                    <div className="flex flex-col items-start gap-2 rounded-lg bg-destructive-soft px-3 py-2.5 text-small text-destructive">
                      <p>{t(`failure.${failureWords(turn.failure_code as FailureCode)}`)}</p>
                      {last && idle && writes && (
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          onClick={() => send(turn.owner_text)}
                        >
                          {t("tryAgain")}
                        </Button>
                      )}
                    </div>
                  )}
                  {turn.state === "running" && (
                    <AgentBubble>
                      <p className="text-muted-foreground">{t("waiting")}</p>
                    </AgentBubble>
                  )}
                </li>
              );
            })}
            {state.pending !== null && (
              <li className="flex flex-col gap-2" aria-busy="true">
                <OwnerBubble text={state.pending.text} />
                <AgentBubble>
                  {state.pending.partial === "" ? (
                    <p className="text-muted-foreground">{t("writing")}</p>
                  ) : (
                    <p dir="auto" className="whitespace-pre-line wrap-anywhere">
                      {state.pending.partial}
                    </p>
                  )}
                </AgentBubble>
              </li>
            )}
            {open !== null && (
              <li className="flex flex-col gap-2">
                {skipped && (
                  <p className="self-center text-small text-muted-foreground">{t("skipped")}</p>
                )}
                <AgentBubble>
                  <CatalogQuestion requirement={open} />
                </AgentBubble>
              </li>
            )}
            {canSkip && lastTurn?.state !== "failed" && (
              <li className="flex">
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  className="min-h-11"
                  disabled={skipping}
                  onClick={() => skip(asked!)}
                >
                  {skipping ? t("skipping") : t("skip")}
                </Button>
              </li>
            )}
          </ol>
          <div ref={end} className="scroll-mb-40" />
          {writes && (
            <div className="sticky bottom-0 rounded-b-xl border-t bg-card p-3">
              <div
                role="status"
                className="text-small text-info not-empty:mb-2 not-empty:rounded-lg not-empty:bg-info-soft not-empty:px-3 not-empty:py-2.5"
              >
                {state.notice?.kind === "lost" && t("notice.lost")}
              </div>
              <div
                role="alert"
                className="text-small text-destructive not-empty:mb-2 not-empty:rounded-lg not-empty:bg-destructive-soft not-empty:px-3 not-empty:py-2.5"
              >
                {refusal !== null && (
                  <RefusalText
                    refusal={refusal}
                    signInHref={signInHref}
                    onRetry={(text) => send(text)}
                  />
                )}
                {(state.notice?.kind === "readFailed" || state.notice?.kind === "stillRunning") && (
                  <div className="flex flex-col items-start gap-2">
                    <p>{t(`notice.${state.notice.kind}`)}</p>
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      onClick={() => {
                        dispatch({ type: "checking" });
                        void followChat(deps, {
                          chat: businessId,
                          key: state.pending?.key ?? null,
                          signal: controller.current.signal,
                          firstMs: 0,
                        });
                      }}
                    >
                      {t("notice.checkAgain")}
                    </Button>
                  </div>
                )}
              </div>
              <form
                onSubmit={(event) => {
                  event.preventDefault();
                  submit();
                }}
                className="flex flex-col gap-1.5"
              >
                <Label htmlFor={`${ids}-text`} className="sr-only">
                  {t("composerLabel")}
                </Label>
                <div className="flex items-end gap-2">
                  <Textarea
                    ref={composer}
                    id={`${ids}-text`}
                    rows={1}
                    maxLength={MAX_CHARS}
                    value={state.draft}
                    placeholder={t("composerPlaceholder")}
                    aria-describedby={`${ids}-hint`}
                    className="min-h-11 max-h-40 resize-none"
                    dir="auto"
                    onChange={(event) => dispatch({ type: "type", text: event.target.value })}
                    onKeyDown={(event) => {
                      if (
                        event.key === "Enter" &&
                        !event.shiftKey &&
                        !event.nativeEvent.isComposing
                      ) {
                        event.preventDefault();
                        submit();
                      }
                    }}
                  />
                  <Button type="submit" disabled={running || state.draft.trim() === ""}>
                    {running ? t("sending") : t("send")}
                  </Button>
                </div>
                <p id={`${ids}-hint`} className="text-small text-muted-foreground">
                  {t("composerHint")}
                </p>
              </form>
            </div>
          )}
        </section>
        <aside aria-label={t("panel.title")} className="min-w-0 flex-[2_1_340px]">
          <ReadinessPanel
            readiness={readiness}
            session={session}
            suggestionsHref={suggestionsHref}
          />
        </aside>
      </div>
      {/* The finished turn is read out once, in the one of two regions whose turn it is; the growing text never. */}
      <div role="status" className="sr-only">
        {announce(0)}
      </div>
      <div role="status" className="sr-only">
        {announce(1)}
      </div>
    </main>
  );
}

function RefusalText({
  refusal,
  signInHref,
  onRetry,
}: {
  refusal: Refused;
  signInHref: string;
  onRetry: (text: string) => void;
}) {
  const t = useTranslations("Setup");
  const kind = refusal.refusal;
  const retryable = RETRYABLE.includes(kind) && refusal.text !== "";
  return (
    <div className="flex flex-col items-start gap-2">
      <p>
        {kind === "signedOut"
          ? t.rich("refusal.signedOut", {
              link: (text) => (
                <a
                  href={signInHref}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="font-medium underline underline-offset-4"
                >
                  {text}
                </a>
              ),
            })
          : t(`refusal.${kind}`)}
        {retryable && <> {t(refusal.restored ? "refusal.inField" : "refusal.inButton")}</>}
      </p>
      {retryable && !refusal.restored && (
        <Button type="button" variant="outline" size="sm" onClick={() => onRetry(refusal.text)}>
          {t("tryAgain")}
        </Button>
      )}
    </div>
  );
}

// The line of a step that asks nothing (SOURCES before T206, REVIEW, READY), with what it offers.
function StepNote({
  state,
  waiting,
  suggestionsHref,
  businessId,
  publishes,
  readiness,
}: {
  state: OnboardingState;
  waiting: number | null;
  suggestionsHref: string;
  businessId: string;
  publishes: boolean;
  readiness: OnboardingStatus;
}) {
  const t = useTranslations("Setup.stepText");
  const publish = useTranslations("Publish");
  switch (state) {
    case "sources":
      return <Card className="text-sm">{t("sources")}</Card>;
    case "review":
      return (
        <Card className="flex flex-wrap items-center justify-between gap-3 text-sm">
          <p>{waiting === null ? null : t("review", { count: waiting })}</p>
          <a href={suggestionsHref} className={cn(buttonVariants({ variant: "secondary" }))}>
            {t("reviewLink")}
          </a>
        </Card>
      );
    case "preferences":
      return <p className="text-sm text-muted-foreground">{t("preferences")}</p>;
    case "ready":
      return (
        <Card className="text-sm">
          {publishes ? (
            <PublishForm businessId={businessId} warning={publishWarning(readiness)}>
              <p className="min-w-0 flex-1">{t("ready")}</p>
            </PublishForm>
          ) : (
            <p>
              {t("ready")} {publish("ownerOnly")}
            </p>
          )}
        </Card>
      );
    default:
      return null;
  }
}
