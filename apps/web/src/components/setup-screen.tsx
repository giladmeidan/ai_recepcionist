"use client";

import { useEffect, useId, useReducer, useRef, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Alert, Button, buttonVariants, Card, cn } from "@aibos/ui";
import { streamEvents } from "../chat/client";
import { failureWords, type FailureCode, type RefusalKind } from "../chat/failure";
import { browserClock, followChat, sendMessage, type FlowDeps } from "../chat/flow";
import { newKey } from "../chat/uuid";
import { detailsPath, receptionistPath } from "../business/sections";
import { getPathname } from "../i18n/navigation";
import {
  chooseSourcesAction,
  moveStepAction,
  readSetupAction,
  skipAction,
  startSetupAction,
  undoRecordedAction,
  type Problem,
  type SetupRead,
} from "../setup/actions";
import { readSourcesAction } from "../sources/actions";
import { setupPath, setupSendPath } from "../setup/paths";
import {
  initial,
  isRunning,
  keyFor,
  parseInterviewEvent,
  reduce,
  recordedCount,
  type InterviewEvent,
  type InterviewTurn,
  type Refused,
} from "../setup/state";
import {
  changesOf,
  chatItems,
  nextStep,
  openBubble,
  previousStep,
  publishWarning,
  questionAfter,
  questionOf,
  settingsAnchor,
  skippable,
  sourcesAnswer,
  STEPS,
  isStep,
  type OnboardingSession,
  type OnboardingState,
  type OnboardingStatus,
  type OpenQuestion,
} from "../setup/view";
import { heardOf, isActive, type SourceView } from "../sources/view";
import { watchSources } from "../sources/watch";
import { ChatBar, ChatComposer, ChatNote, ChatProblem } from "./chat-parts";
import { PublishForm } from "./publish-form";
import { SourceBubble } from "./source-bubble";
import { SourcesPanel } from "./sources-panel";
import {
  AgentBubble,
  CatalogQuestion,
  Echo,
  OwnerBubble,
  ReadinessPanel,
  ReadyMissing,
  Stepper,
  ThinkingStages,
  useCatalog,
  WorkingLine,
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
type Fresh = Extract<SetupRead, { status: "ok" }>;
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
  // What the owner is asked now: the server's (`InterviewView.open_question`), the one the next answer is read
  // against. Null: this step asks nothing, or nothing is left.
  question: OpenQuestion | null;
  // How many suggestions wait in "מוח עסקי", for the REVIEW step. Null: not known.
  waiting: number | null;
  // The uploaded documents, for the sources step (T206). Null: they could not be read.
  sources: SourceView[] | null;
  // The business's time zone, for the day a website was read (T207).
  timeZone: string;
  // Where the website form starts: the Brain's website when it plainly is an address, else "".
  website: string;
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
  run: (target: {
    kind: "change" | "none";
    id: string;
    name: string;
  }) => Promise<UndoProblem | null>;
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
          const found = await run(target).catch((): UndoProblem => "unavailable");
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
  const [question, setQuestion] = useState(props.question);
  // The documents and websites, for the sources step and for the chat's bubbles about what each reading found (T207).
  // The step's list keeps this one up to date; on another step it is asked again here while one is being read.
  const [sources, setSources] = useState(props.sources);
  const documents = useTranslations("Documents");
  const website = useTranslations("Website");
  // What a move, a start or a skip came to, when it was not done: said in the alert region.
  const [problem, setProblem] = useState<Problem | "stale" | "not_allowed" | "not_started" | null>(
    null,
  );
  const [moving, setMoving] = useState(false);
  // Which button of the sources step is going out.
  const [picked, setPicked] = useState<"continue" | "none" | null>(null);
  const [skipping, setSkipping] = useState(false);
  const [skipped, setSkipped] = useState(false);
  // What a screen reader is told once, besides the stream: a finished turn, an undo, the question after a start, a skip
  // or a move. Two regions take turns (`n`), so the same words twice are read twice.
  const [said, setSaid] = useState<{ n: number; text: string } | null>(null);
  const say = (text: string) => {
    if (text !== "") setSaid((before) => ({ n: (before?.n ?? 0) + 1, text }));
  };
  // After an undo, the "בוטל" that replaced its button takes the focus.
  const [undoneFocus, setUndoneFocus] = useState<string | null>(null);
  const stepLine = useRef<HTMLParagraphElement>(null);
  const [stepFocus, setStepFocus] = useState(0);
  const catalog = useCatalog();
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
  // is on its way (it decides on its current state, never on this render's). Null: not read.
  async function refresh(): Promise<Fresh | null> {
    const result = await readSetupAction(form(locale, businessId)).catch(() => null);
    if (result?.status !== "ok") return null;
    setSession(result.session);
    setReadiness(result.readiness);
    setQuestion(result.question);
    dispatch({ type: "refreshed", turns: result.turns });
    return result;
  }

  function turnText(turn: InterviewTurn): string {
    if (turn.state === "failed") {
      return t(`failure.${failureWords(turn.failure_code as FailureCode)}`);
    }
    const recorded = changesOf(turn).length + turn.nones.length;
    const question = questionOf(turn);
    return [
      recorded > 0 ? t("announce.recorded", { count: recorded }) : "",
      question?.kind === "text" ? question.text : "",
    ]
      .filter(Boolean)
      .join(" ");
  }

  // The agent's line at the bottom of the chat after a start, a skip or a move, for the screen reader: the open
  // question, or that this step asks nothing. Empty: the stored question stands, it was read with its turn.
  function bottomLine(fresh: Fresh): string {
    if (fresh.session.state === "sources") return t("sourcesStep.intro");
    if (fresh.question === null) {
      return t(nextStep(fresh.session.state) === null ? "noQuestions" : "nothingLeft");
    }
    const open = openBubble(fresh.turns, fresh.question);
    if (open === null) return "";
    return open.text ?? catalog(open.requirement, "hint") ?? "";
  }

  const deps: FlowDeps<InterviewTurn, InterviewEvent> = {
    dispatch: (action) => {
      dispatch(action);
      // A turn that ended changed the Brain: the panel follows, and the open question is its own until the
      // server's is read.
      // (`partial` and `recorded` are stages of a running turn, never its end.)
      if (
        action.type === "event" &&
        (action.event.type === "done" || action.event.type === "failed")
      ) {
        const ended = action.event.turn;
        setQuestion((before) => questionAfter(ended, before));
        void readSetupAction(form(locale, businessId))
          .then((result) => {
            if (result.status !== "ok") return;
            setSession(result.session);
            setReadiness(result.readiness);
            setQuestion(result.question);
          })
          .catch(() => undefined);
      }
    },
    read: async () => {
      const result = await readSetupAction(form(locale, businessId));
      if (result.status !== "ok") return result;
      setSession(result.session);
      setReadiness(result.readiness);
      setQuestion(result.question);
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

  // A document or website read while the owner is on another step: the bubble comes when it ends, and a screen reader
  // hears it. (On the sources step the list does this itself and tells `setSources`.)
  const reading = (sources ?? []).some(isActive);
  const onSourcesStep = session.state === "sources";
  const heardSources = useRef<SourceView[] | null>(sources);
  useEffect(() => {
    heardSources.current = sources;
  }, [sources]);
  useEffect(() => {
    if (!reading || onSourcesStep) return;
    return watchSources({
      read: async () => {
        const result = await readSourcesAction(form(locale, businessId)).catch(() => null);
        return result !== null && result.status === "ok" ? result.sources : null;
      },
      known: () => heardSources.current,
      onEnded: (now) => {
        const heard = heardOf(now);
        say(
          heard === "stalledWebsite"
            ? website("announce.stalled", { name: now.name })
            : documents(`announce.${heard}`, { name: now.name }),
        );
      },
      onSources: setSources,
    });
  }, [reading, onSourcesStep, locale, businessId, documents, website]);

  // New text is followed when the end of the chat is near the bottom of the window.
  useEffect(() => {
    const target = end.current;
    if (target && target.getBoundingClientRect().top < window.innerHeight + 200) {
      target.scrollIntoView({ block: "nearest" });
    }
  }, [state.turns.length, state.pending?.partial]);

  // The finished turn is read out once: its question (or failure), and how much it recorded. Taken in the render
  // that sees the reducer's new announcement (state from props of the reducer, not an effect).
  const [heard, setHeard] = useState(state.announcement);
  if (heard !== state.announcement) {
    setHeard(state.announcement);
    if (state.announcement !== null) say(turnText(state.announcement.turn));
  }

  // The stage "recorded" of a running turn is read out once, politely (T224); the other stages only show.
  const recordedNow = state.pending?.recorded ?? null;
  const [heardRecorded, setHeardRecorded] = useState(recordedNow);
  if (heardRecorded !== recordedNow) {
    setHeardRecorded(recordedNow);
    if (recordedNow !== null) {
      const count = recordedCount(recordedNow);
      say(count > 0 ? t("chapters.stage.recorded", { count }) : t("chapters.stage.nothing"));
    }
  }

  useEffect(() => {
    if (undoneFocus === null) return;
    document.querySelector<HTMLElement>(`[data-undone="${undoneFocus}"]`)?.focus();
  }, [undoneFocus]);

  // After a move the focus goes to the step's line, which reads "שלב N מתוך 5: <name>" (the move buttons change or go).
  useEffect(() => {
    if (stepFocus > 0) stepLine.current?.focus();
  }, [stepFocus]);

  // A step's refusal is shown where the owner can see it: next to the sources buttons, or at the top when the session
  // moved (stale). The region is drawn again where it now belongs, so the effect follows `where` too (U1).
  const alertEl = useRef<HTMLDivElement>(null);
  const alertWhere = session.state === "sources" && writes ? "sources" : "top";
  useEffect(() => {
    if (problem !== null) alertEl.current?.scrollIntoView?.({ block: "nearest" });
  }, [problem, alertWhere]);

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
      const fresh = await refresh();
      if (fresh !== null) say(bottomLine(fresh));
      setTimeout(() => composer.current?.focus(), 0);
    } else setProblem(result.status);
  }

  async function move(to: OnboardingState) {
    await advance(() => moveStepAction(form(locale, businessId, { from: session.state, to })));
  }

  // "ממשיכים" and "אין לי, נמשיך" (T223): says whether the owner gave a website or files, and moves on to the
  // interview, in one call. A source that counts (not failed, not stuck) is what the owner gave; the buttons wait for
  // the list, so an unread one never sends "false" by accident.
  async function choose(button: "continue" | "none") {
    const has = sourcesAnswer(button, sources);
    if (has === null) return;
    setPicked(button);
    await advance(() => chooseSourcesAction(form(locale, businessId, { has: String(has) })));
    setPicked(null);
  }

  // A move of the step: what came of it is said in the alert region; a refusal (the session is not where this tab
  // thought: stale) shows where it is now.
  async function advance(run: () => Promise<Awaited<ReturnType<typeof moveStepAction>>>) {
    setMoving(true);
    setProblem(null);
    const result = await run().catch(() => ({ status: "unavailable" }) as const);
    setMoving(false);
    setSkipped(false);
    if (result.status === "ok") {
      setSession(result.session);
      setStepFocus((n) => n + 1);
      const fresh = await refresh();
      if (fresh !== null) say(bottomLine(fresh));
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
      const fresh = await refresh();
      if (fresh !== null) say([t("skipped"), bottomLine(fresh)].filter(Boolean).join(" "));
      composer.current?.focus();
    } else setProblem(result.status);
  }

  async function runUndo(target: {
    kind: "change" | "none";
    id: string;
    name: string;
  }): Promise<UndoProblem | null> {
    const result = await undoRecordedAction(
      form(locale, businessId, { kind: target.kind, id: target.id }),
    );
    const fresh = await refresh();
    if (result.status !== "undone") return result.problem;
    say(t("announce.undone", { name: target.name }));
    if (fresh !== null) setUndoneFocus(target.id);
    return null;
  }

  const undoSlot: UndoSlot = (target) =>
    writes ? <UndoButton key={target.id} target={target} run={runUndo} /> : null;

  const signInHref = getPathname({
    href: { pathname: "/sign-in", query: { next: setupPath(businessId) } },
    locale,
  });

  // The composer is there while the step asks something (or a turn or a notice is on): then sending is the view's one
  // primary action and "לשלב הבא" is secondary; on a step that asks nothing, moving on is the primary.
  const composing = writes && started && (question !== null || running || state.notice !== null);

  const header = (
    <header className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
      <div className="min-w-0">
        <h1 className="text-h1">{t("title")}</h1>
        {isStep(session.state) && (
          <p ref={stepLine} tabIndex={-1} className="mt-1 rounded-sm text-sm text-muted-foreground">
            <span aria-hidden="true">
              {t("stepOf", { step: STEPS.indexOf(session.state) + 1, total: STEPS.length })}
            </span>
            <span className="sr-only">
              {t("announce.step", {
                step: STEPS.indexOf(session.state) + 1,
                total: STEPS.length,
                name: t(`steps.${session.state}`),
              })}
            </span>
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
          {nextStep(session.state) !== null && session.state !== "sources" && (
            <Button
              type="button"
              variant={composing ? "secondary" : "default"}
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

  // A live region in the page from the start. Empty, its negative margin takes back the stack's gap above it, so the
  // space under the stepper is one gap, not two (T221); filled, it holds the kit's danger Alert.
  // On the sources step the one alert sits under its buttons (U1), where the owner just clicked; elsewhere above the step.
  const alertRegion = (className: string) => (
    <div role="alert" ref={alertEl} className={className}>
      {problem !== null && (
        <Alert tone="danger">
          <p>{t(`problems.${problem}`)}</p>
        </Alert>
      )}
    </div>
  );
  const problemRegion = alertRegion("empty:-mt-5");

  if (!started) {
    return (
      <main className="flex flex-col gap-5">
        {header}
        <Card className="flex max-w-2xl flex-col items-start gap-3">
          <h2 className="text-h3">{t("start.title")}</h2>
          <p className="text-sm text-muted-foreground">{t("start.text")}</p>
          {writes ? (
            <Button type="button" disabled={moving} onClick={start}>
              {moving ? t("start.starting") : t("start.button")}
            </Button>
          ) : (
            <p className="text-sm text-muted-foreground">{t("start.notStarted")}</p>
          )}
        </Card>
        {problemRegion}
      </main>
    );
  }

  const shown =
    state.pending === null ? state.turns : state.turns.filter((turn) => turn.state !== "running");
  const idle = !running;
  // The open question is the server's. None (SOURCES, REVIEW and READY, or a step with nothing left, decision 7): no
  // "לא עכשיו", no composer; the agent says so, and the step's own action is above the chat. After a failed turn it
  // is drawn again under it, so what is being answered stays in view.
  const asking = question !== null;
  const onSources = session.state === "sources";
  const hasSource = sourcesAnswer("continue", sources) === true;
  const alertBySources = alertWhere === "sources";
  const open = state.pending === null ? openBubble(state.turns, question) : null;
  const asked = question?.requirement ?? null;
  const canSkip =
    writes && idle && skippable(asked, session) && state.turns.length + (open ? 1 : 0) > 0;
  const lastTurn = shown.at(-1);
  const lastSaysNothingLeft =
    lastTurn !== undefined && questionOf(lastTurn)?.kind === "nothingLeft";
  const refusal = state.notice?.kind === "refusal" ? state.notice : null;
  const readNotice =
    state.notice?.kind === "readFailed" || state.notice?.kind === "stillRunning"
      ? state.notice
      : null;
  const announce = (slot: 0 | 1) => (said !== null && said.n % 2 === slot ? said.text : "");

  return (
    <main className="flex flex-col gap-5">
      {header}
      <Stepper state={session.state} />
      {!writes && (
        <Alert tone="info">
          <p>{t("readOnly")}</p>
        </Alert>
      )}
      {!alertBySources && problemRegion}
      <StepNote
        state={session.state}
        waiting={props.waiting}
        suggestionsHref={suggestionsHref}
        businessId={businessId}
        writes={writes}
        publishes={publishes}
        readiness={readiness}
        onComplete={() => void move("discovery")}
        busy={moving || running}
      />
      {/* The chat (3 parts) beside the Brain's panel (2 parts) from lg (T221: 1024 px); the panel goes below it on a
          narrower window and on a phone. */}
      <div className="grid items-start gap-4 lg:grid-cols-5">
        <section
          aria-labelledby={`${ids}-chat`}
          className="flex min-w-0 flex-col rounded-xl border bg-card shadow-xs lg:col-span-3"
        >
          <h2 id={`${ids}-chat`} className="sr-only">
            {t("chatLabel")}
          </h2>
          <ChatBar>
            <span className="text-sm font-medium">{t("agent")}</span>
          </ChatBar>
          <ol className="flex list-none flex-col gap-3.5 p-4.5">
            <li className="flex flex-col">
              <AgentBubble>
                <p>{t("opening")}</p>
              </AgentBubble>
            </li>
            {onSources && (
              <li className="flex flex-col">
                <AgentBubble>
                  <p>{t("sourcesStep.intro")}</p>
                  {!writes && (
                    <p className="mt-1.5 text-small text-muted-foreground">
                      {t("stepText.sourcesReadOnly")}
                    </p>
                  )}
                </AgentBubble>
              </li>
            )}
            {chatItems(shown, sources).map((item) => {
              if (item.kind === "source") {
                return (
                  <li key={`source-${item.source.id}`} className="flex flex-col">
                    <SourceBubble source={item.source} reviewHref={suggestionsHref} />
                  </li>
                );
              }
              const { turn } = item;
              const question = questionOf(turn);
              const last = turn === shown.at(-1) && state.pending === null;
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
                    <ChatProblem
                      retry={
                        last && idle && writes
                          ? { label: t("tryAgain"), onClick: () => send(turn.owner_text) }
                          : null
                      }
                    >
                      <p>{t(`failure.${failureWords(turn.failure_code as FailureCode)}`)}</p>
                    </ChatProblem>
                  )}
                  {turn.state === "running" && (
                    <AgentBubble>
                      <WorkingLine />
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
                    <ThinkingStages recorded={state.pending.recorded} />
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
                {skipped && <ChatNote>{t("skipped")}</ChatNote>}
                <AgentBubble>
                  {open.text === null ? (
                    <CatalogQuestion requirement={open.requirement} />
                  ) : (
                    <>
                      <p dir="auto" className="whitespace-pre-line wrap-anywhere">
                        {open.text}
                      </p>
                      <Why requirement={open.requirement} />
                    </>
                  )}
                </AgentBubble>
              </li>
            )}
            {onSources && (
              <li className="flex flex-col gap-4">
                <SourcesPanel
                  businessId={businessId}
                  initial={sources}
                  uploads={writes}
                  refresh
                  timeZone={props.timeZone}
                  website={props.website}
                  onChange={setSources}
                  foldList
                />
                {writes && (
                  <div className="flex flex-wrap gap-2">
                    <Button
                      type="button"
                      variant={hasSource ? "default" : "secondary"}
                      className="min-h-11 sm:min-h-9"
                      disabled={moving || sources === null}
                      onClick={() => choose("continue")}
                    >
                      {picked === "continue" ? t("sourcesStep.moving") : t("sourcesStep.continue")}
                    </Button>
                    <Button
                      type="button"
                      variant="secondary"
                      className="min-h-11 sm:min-h-9"
                      disabled={moving || sources === null}
                      onClick={() => choose("none")}
                    >
                      {picked === "none" ? t("sourcesStep.moving") : t("sourcesStep.none")}
                    </Button>
                  </div>
                )}
                {alertBySources && alertRegion("empty:-mt-4")}
              </li>
            )}
            {!onSources && !asking && idle && !lastSaysNothingLeft && (
              <li className="flex flex-col gap-2">
                <AgentBubble>
                  <p>{t(nextStep(session.state) === null ? "noQuestions" : "nothingLeft")}</p>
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
          {composing && (
            <ChatComposer
              id={`${ids}-text`}
              hintId={`${ids}-hint`}
              label={t("composerLabel")}
              hint={t("composerHint")}
              hintWhere="keyboard"
              placeholder={t("composerPlaceholder")}
              value={state.draft}
              maxLength={MAX_CHARS}
              inputRef={composer}
              onValueChange={(text) => dispatch({ type: "type", text })}
              onSubmit={submit}
              sendLabel={running ? t("sending") : t("send")}
              sendDisabled={running || state.draft.trim() === ""}
              status={state.notice?.kind === "lost" && t("notice.lost")}
              alert={
                refusal !== null || readNotice !== null ? (
                  <>
                    {refusal !== null && (
                      <RefusalText
                        refusal={refusal}
                        signInHref={signInHref}
                        onRetry={(text) => send(text)}
                      />
                    )}
                    {readNotice !== null && (
                      <div className="flex flex-col items-start gap-2">
                        <p>{t(`notice.${readNotice.kind}`)}</p>
                        <Button
                          type="button"
                          variant="secondary"
                          size="sm"
                          className="min-h-11 sm:min-h-8"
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
                  </>
                ) : null
              }
            />
          )}
        </section>
        <aside aria-label={t("panel.title")} className="min-w-0 lg:col-span-2">
          <ReadinessPanel
            readiness={readiness}
            session={session}
            suggestionsHref={suggestionsHref}
          />
        </aside>
      </div>
      {/* Each announcement is read out once, in the one of two regions whose turn it is; the growing text never. */}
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
        <Button
          type="button"
          variant="secondary"
          size="sm"
          className="min-h-11 sm:min-h-8"
          onClick={() => onRetry(refusal.text)}
        >
          {t("tryAgain")}
        </Button>
      )}
    </div>
  );
}

// What a step that asks nothing offers (REVIEW, READY). The sources step has its card in the chat itself (T223).
// READY (spec 3.7): what is still missing with the fix of each, the receptionist's settings card, then publish.
function StepNote({
  state,
  waiting,
  suggestionsHref,
  businessId,
  writes,
  publishes,
  readiness,
  onComplete,
  busy,
}: {
  state: OnboardingState;
  waiting: number | null;
  suggestionsHref: string;
  businessId: string;
  writes: boolean;
  publishes: boolean;
  readiness: OnboardingStatus;
  onComplete: () => void;
  busy: boolean;
}) {
  const t = useTranslations("Setup.stepText");
  const ready = useTranslations("Setup.readyStep");
  const card = useTranslations("Receptionist.setupCard");
  const publish = useTranslations("Publish");
  const locale = useLocale();
  const settingsHref = (requirement: string | null) => {
    const anchor = requirement === null ? null : settingsAnchor(requirement);
    return (
      getPathname({ href: receptionistPath(businessId), locale }) + (anchor ? `#${anchor}` : "")
    );
  };
  switch (state) {
    case "review":
      return (
        <Card className="flex flex-wrap items-center justify-between gap-3 text-sm">
          <p>{waiting === null ? null : t("review", { count: waiting })}</p>
          <a href={suggestionsHref} className={cn(buttonVariants({ variant: "secondary" }))}>
            {t("reviewLink")}
          </a>
        </Card>
      );
    case "ready":
      return (
        <div className="flex flex-col gap-4">
          <Card className="flex flex-col gap-3 text-sm">
            <h2 className="text-h3">{ready("missingTitle")}</h2>
            <ReadyMissing
              readiness={readiness}
              suggestionsHref={suggestionsHref}
              settingsHref={settingsHref}
              onComplete={writes ? onComplete : null}
              busy={busy}
            />
          </Card>
          <Card className="flex flex-wrap items-center justify-between gap-3 text-sm">
            <p className="min-w-0 flex-1 basis-80">{card("text")}</p>
            <a href={settingsHref(null)} className={cn(buttonVariants({ variant: "secondary" }))}>
              {card("link")}
            </a>
          </Card>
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
        </div>
      );
    default:
      return null;
  }
}
