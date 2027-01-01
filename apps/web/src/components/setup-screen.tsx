"use client";

import { useEffect, useId, useReducer, useRef, useState, useSyncExternalStore } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Alert, Button, Card, Dialog } from "@aibos/ui";
import { streamEvents } from "../chat/client";
import { failureWords, type FailureCode } from "../chat/failure";
import { browserClock, followChat, sendMessage, type FlowDeps } from "../chat/flow";
import { newKey } from "../chat/uuid";
import type { LiveVersion } from "../api/brain";
import { detailsPath } from "../business/sections";
import { getPathname } from "../i18n/navigation";
import {
  chooseSourcesAction,
  moveChapterAction,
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
  stageOf,
  type InterviewEvent,
  type InterviewTurn,
  type Recorded,
} from "../setup/state";
import { isAsking, sequence, type Chapter } from "../setup/chapters";
import {
  alwaysOpen,
  chapterItems,
  chapterProgress,
  changesOf,
  closingLine,
  completeMove,
  isOffer,
  offerParts,
  endsAfterReply,
  openBubble,
  questionHidden,
  redrawnOnLoad,
  optionalOf,
  questionAfter,
  questionOf,
  skippable,
  sourcesAnswer,
  type ChapterItem,
  type ChapterMoveView,
  type OnboardingSession,
  type OnboardingStatus,
  type OpenQuestion,
} from "../setup/view";
import { countsAsSource } from "../setup/view";
import { listForm, signedOutMidway, uploader } from "../sources/upload";
import {
  heardOf,
  isActive,
  isPending,
  readingOver,
  withUploaded,
  type SourceView,
} from "../sources/view";
import { watchSources } from "../sources/watch";
import { ChatBar, ChatComposer, ChatNote, ChatProblem } from "./chat-parts";
import {
  ChapterHeader,
  EndCard,
  OptionalCard,
  RecapLine,
  useEstimate,
  WaitCard,
} from "./setup-chapter";
import { ClosingText } from "./setup-after";
import { ChapterNote, RefusalText, UndoButton } from "./setup-chapter-parts";
import { ChapterPanel } from "./setup-panel";
import { SetupAnswer } from "./setup-answer";
import { SourceBubble } from "./source-bubble";
import { SourcesPanel, UploadStatus } from "./sources-panel";
import {
  AgentBubble,
  CatalogQuestion,
  Echo,
  OwnerBubble,
  ThinkingStages,
  useCatalog,
  WorkingLine,
  Why,
  type UndoSlot,
} from "./setup-parts";
import type { UndoProblem } from "../business/undo-action";

// The setup screen (T203): the chapter header, the chat with the setup agent beside the Brain's panel, and the moves between
// steps. What happens in the chat, step by step, is the reducer's (`setup/state.ts`); the send and the following of a
// running turn are the playground's flows (`chat/flow.ts`); this file is the wiring. After every turn, undo, skip and
// move the screen reads the session, the readiness and the interview again, so the panel is what the API says.
// Leaving is the pause (SA-3): a reload or another browser shows the same interview and the next question.
const MAX_CHARS = 2000;
// How many missing items the phone's dialog lists before "and N more".
const PHONE_MISSING_SHOWN = 3;
// The words of a linked phrase, for the screen reader's line.
const plain = (chunks: string) => chunks;
type Fresh = Extract<SetupRead, { status: "ok" }>;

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
  // Where the owner moved the setup and when (`InterviewView.moves`): which chapter each turn and each source belongs to.
  moves: ChapterMoveView[];
  // How many suggestions wait in "מוח עסקי" when the page is drawn, for the REVIEW step. Null: not known.
  waiting: number | null;
  // The uploaded documents, for the sources step (T206). Null: they could not be read.
  sources: SourceView[] | null;
  // The business's time zone, for the day a website was read (T207).
  timeZone: string;
  // Where the website form starts: the Brain's website when it plainly is an address, else "".
  website: string;
  // The live version when the page is drawn (T370). Null: none yet, or not known.
  live: LiveVersion | null;
  // The offer of our diary, drawn on the last chapter for who may decide (T351).
  diaryOffer?: React.ReactNode;
};

function form(locale: string, businessId: string, fields: Record<string, string> = {}): FormData {
  const data = new FormData();
  data.set("locale", locale);
  data.set("business", businessId);
  for (const [name, value] of Object.entries(fields)) data.set(name, value);
  return data;
}

export function SetupScreen(props: SetupScreenProps) {
  const { businessId, writes, publishes } = props;
  const t = useTranslations("Setup");
  const locale = useLocale();
  const [state, dispatch] = useReducer(reduce, undefined, () => initial(businessId, props.turns));
  const [session, setSession] = useState(props.session);
  const [readiness, setReadiness] = useState(props.readiness);
  const [question, setQuestion] = useState(props.question);
  const [moves, setMoves] = useState(props.moves);
  const [live, setLive] = useState(props.live);
  // How many suggestions wait, as of the last read; for who writes only. Null: not known, and never shown as 0.
  const [waitingCount, setWaitingCount] = useState(props.waiting);
  // The requirement the server's open question became when the owner moved the setup after a reply that asked nothing:
  // that question is drawn again (`openBubble`). Null: none was; reset when a turn ends.
  const [redrawn, setRedrawn] = useState(() =>
    redrawnOnLoad(props.turns, props.moves, props.question),
  );
  // Chapters whose recap is unfolded, and the cards the owner dismissed ("לענות בעצמכם", "לענות עליהן"): on this page
  // only, after a reload the card shows again.
  const [unfolded, setUnfolded] = useState<string[]>([]);
  const [dismissed, setDismissed] = useState<string[]>([]);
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
  // The readiness panel in its dialog (a phone, T224).
  const [panelOpen, setPanelOpen] = useState(false);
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
  const [stepFocus, setStepFocus] = useState(0);
  const estimate = useEstimate();
  const chapterWords = useTranslations("Setup.chapters");
  const after = useTranslations("Setup.after");
  const catalog = useCatalog();
  const composer = useRef<HTMLTextAreaElement>(null);
  const end = useRef<HTMLDivElement>(null);
  const controller = useRef<AbortController>(new AbortController());
  const inFlight = useRef<symbol | null>(null);
  const ids = useId();

  const running = isRunning(state);
  // No "nothing found" stage for an answer to an offer (T235), nor, where nothing is asked, for one that left only a
  // suggestion (T370): the line under it says what happened.
  const noStage = (recorded: Recorded | null): boolean =>
    isOffer(state.turns.at(-1)) || (!isAsking(session.chapter) && (recorded?.suggestions ?? 0) > 0);
  const started = session.state !== "created";
  const suggestionsHref = getPathname({
    href: `${detailsPath(businessId)}?view=suggestions`,
    locale,
  });

  // Reads the session, the readiness and the interview again; the turns go to the reducer, which keeps a send that
  // is on its way (it decides on its current state, never on this render's). Null: not read.
  function apply(result: Fresh) {
    setSession(result.session);
    setReadiness(result.readiness);
    setQuestion(result.question);
    setMoves(result.moves);
    if (writes) setWaitingCount(result.waiting);
    if (result.live !== undefined) setLive(result.live);
  }

  async function refresh(): Promise<Fresh | null> {
    const result = await readSetupAction(form(locale, businessId)).catch(() => null);
    if (result?.status !== "ok") return null;
    apply(result);
    dispatch({ type: "refreshed", turns: result.turns });
    return result;
  }

  // The line a chapter opens with: what it is about and how long it takes.
  function introOf(chapter: Chapter): string {
    const length = estimate(chapter);
    return chapterWords(`intro.${chapter}` as "intro.later", { estimate: length ?? "" });
  }

  // `staged`: the turn's own stage "recorded" was announced while it ran, so the count is not said a second time.
  function turnText(turn: InterviewTurn, staged: boolean): string {
    if (turn.state === "failed") {
      return t(`failure.${failureWords(turn.failure_code as FailureCode)}`);
    }
    const recorded = changesOf(turn).length + turn.nones.length;
    const question = questionOf(turn);
    const closing = alwaysOpen(session.chapter, live) ? closingLine(turn, live, publishes) : null;
    return [
      recorded > 0 && !staged ? t("announce.recorded", { count: recorded }) : "",
      turn.left_out.length > 0 ? after("leftOut", { count: turn.left_out.length }) : "",
      question?.kind === "text" ? question.text : "",
      closing === null ? "" : after.markup(`line.${closing}`, { publish: plain, review: plain }),
    ]
      .filter(Boolean)
      .join(" ");
  }

  // The agent's line at the bottom of the chat after a start, a skip or a move, for the screen reader: the open
  // question, or that this step asks nothing. Empty: the stored question stands, it was read with its turn.
  function bottomLine(fresh: Fresh): string {
    if (fresh.session.state === "sources") return t("sourcesStep.intro");
    if (fresh.question === null) {
      const chapter = fresh.session.chapter;
      if (!isAsking(chapter)) return introOf(chapter);
      const { done, total } = chapterProgress(fresh.readiness, chapter);
      return chapterWords(`end.done.${chapter}` as "end.done.business", { done, total });
    }
    // A start, a skip and a move are each what draws the question again after a reply that asked nothing.
    const open = openBubble(fresh.turns, fresh.question, fresh.question.requirement);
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
        setRedrawn(null);
        void readSetupAction(form(locale, businessId))
          .then((result) => {
            if (result.status === "ok") apply(result);
          })
          .catch(() => undefined);
      }
    },
    read: async () => {
      const result = await readSetupAction(form(locale, businessId));
      if (result.status !== "ok") return result;
      apply(result);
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

  // A file of this tab whose upload is still going when the owner moves on: its row is the list's too, so its end is
  // heard here, and the other steps show how far it got, why it stopped, and the way to try again.
  const upload = useSyncExternalStore(
    uploader.subscribe,
    () => uploader.get(businessId),
    () => null,
  );
  const sent = upload?.source ?? null;
  const uploadCard = useRef<HTMLLIElement>(null);
  // A refusal is kept over the moves between the steps, until the setup is left.
  useEffect(() => () => uploader.dismiss(businessId), [businessId]);
  const [taken, setTaken] = useState<SourceView | null>(null);
  if (taken !== sent) {
    setTaken(sent);
    if (sent !== null) setSources((list) => withUploaded(list ?? [], sent));
  }
  // A document or website on its way while the owner is on another step: the bubble comes when it ends, and a screen
  // reader hears it. (On the sources step the list does this itself and tells `setSources`.)
  const reading = !signedOutMidway(upload) && (sources ?? []).some(isPending);
  const onSourcesStep = session.state === "sources";
  const heardSources = useRef<SourceView[] | null>(sources);
  useEffect(() => {
    heardSources.current = sources;
  }, [sources]);
  useEffect(() => {
    if (!reading || onSourcesStep) return;
    return watchSources({
      read: async () => {
        const read = listForm(locale, businessId, uploader.get(businessId));
        const result = await readSourcesAction(read).catch(() => null);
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
        // What it found waits for approval. Only the number is taken: a turn may be running, or a question open.
        // Not read: not known, since the number from before the reading may be wrong now.
        if (writes) {
          void readSetupAction(form(locale, businessId))
            .catch(() => null)
            .then((result) => setWaitingCount(result?.status === "ok" ? result.waiting : null));
        }
      },
      onSources: setSources,
    });
  }, [reading, onSourcesStep, writes, locale, businessId, documents, website]);

  // New text is followed when the end of the chat is near the bottom of the window. So is a chapter's end card, which
  // comes after the turn that ended the chapter (T237: with the message box under it, a card left below the fold would
  // sit behind the box).
  const endCardDue = question === null && !running;
  useEffect(() => {
    const target = end.current;
    if (target && target.getBoundingClientRect().top < window.innerHeight + 200) {
      target.scrollIntoView({ block: "nearest" });
    }
  }, [state.turns.length, state.pending?.partial, endCardDue]);

  // The finished turn is read out once: its question (or failure), and how much it recorded. Taken in the render
  // that sees the reducer's new announcement (state from props of the reducer, not an effect).
  const [heard, setHeard] = useState(state.announcement);
  const [staged, setStaged] = useState(false);
  if (heard !== state.announcement) {
    setHeard(state.announcement);
    if (state.announcement !== null) {
      say(turnText(state.announcement.turn, staged));
      setStaged(false);
    }
  }

  // The stage "recorded" of a running turn is read out once, politely (T224); the other stages only show.
  const recordedNow = state.pending?.recorded ?? null;
  const [heardRecorded, setHeardRecorded] = useState(recordedNow);
  if (heardRecorded !== recordedNow) {
    setHeardRecorded(recordedNow);
    if (recordedNow !== null) {
      setStaged(true);
      const { key, count } = stageOf(recordedNow, noStage(recordedNow));
      if (key !== "none") say(t(`chapters.stage.${key}`, { count }));
    }
  }

  useEffect(() => {
    if (undoneFocus === null) return;
    document.querySelector<HTMLElement>(`[data-undone="${undoneFocus}"]`)?.focus();
  }, [undoneFocus]);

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

  // `focus: false` for a tap on an answer panel: the owner is not typing, and on a phone the cursor in the composer would
  // open the keyboard over the panel being answered. A refused message still comes back to the composer (the effect above).
  function send(text: string, focus = true) {
    if (!writes || running || inFlight.current !== null) return;
    const token = Symbol("send");
    inFlight.current = token;
    setSkipped(false);
    // Once live the box is open beside a card (T370): who writes there left the card, and sees the question as usual.
    if (waiting) setDismissed((before) => [...before, `wait:${chapter}`]);
    if (optionalCard) setDismissed((before) => [...before, `optional:${chapter}`]);
    const key = keyFor(state, text, newKey);
    if (focus) composer.current?.focus();
    // The newest turn this page shows (T235): a bare "yes" is read against that reply, so a tab that is behind
    // approves nothing. Absent before the first turn.
    const newest = state.turns.at(-1)?.turn;
    void sendMessage(deps, {
      chat: businessId,
      key,
      text,
      url: getPathname({ href: setupSendPath(businessId), locale }),
      signal: controller.current.signal,
      ...(newest === undefined ? {} : { afterTurn: newest }),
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
      if (fresh !== null) setRedrawn(fresh.question?.requirement ?? null);
      if (fresh !== null) say(bottomLine(fresh));
      setTimeout(() => composer.current?.focus(), 0);
    } else setProblem(result.status);
  }

  // One move between chapters (T224 D1): from the chapter this screen is in, which the API compares with the stored one
  // (a move from a stale tab is refused). `requirement` opens that question first; `passing` is what "ממשיכים" lets go.
  async function move(
    to: Chapter,
    riders: { requirement?: string; passing?: string[] } = {},
  ): Promise<boolean> {
    const fields: Record<string, string> = { from: session.chapter, to };
    if (riders.requirement) fields.requirement = riders.requirement;
    if (riders.passing && riders.passing.length > 0) fields.passing = riders.passing.join(",");
    return advance(() => moveChapterAction(form(locale, businessId, fields)));
  }

  // "להשלמה עם סוכן ההקמה" on the last chapter: the chapter that asks that requirement, with it as the question.
  async function complete(requirement: string) {
    const target = completeMove(session, requirement);
    if (target === null) return;
    // The server remembers what it opened (`readiness.focus`): that question comes before the optional card, also
    // after a reload.
    await move(target.to_chapter, { requirement });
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
  async function advance(
    run: () => Promise<Awaited<ReturnType<typeof moveChapterAction>>>,
  ): Promise<boolean> {
    setMoving(true);
    setProblem(null);
    const result = await run().catch(() => ({ status: "unavailable" }) as const);
    setSkipped(false);
    // The screen is read again as a whole before it can be moved again: the buttons stay off until then, so none of
    // them goes out with the chapter of one read and the neighbours of another.
    if (result.status === "ok") {
      const fresh = await refresh();
      if (fresh === null) {
        setSession(result.session);
        setWaitingCount(null);
      } else setRedrawn(fresh.question?.requirement ?? null);
      setStepFocus((n) => n + 1);
      setMoving(false);
      if (fresh !== null) say(bottomLine(fresh));
      return true;
    }
    setProblem(result.status === "refused" ? result.reason : result.status);
    // Stale: another tab moved it. Show where it is now.
    if (result.status === "refused") await refresh();
    setMoving(false);
    return false;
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
      if (fresh !== null) setRedrawn(fresh.question?.requirement ?? null);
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

  // What this chapter asks, and what stands in its place (T224). The chapter is the stored one.
  const chapter = session.chapter;
  const asking = isAsking(chapter);
  // A document or a website being read while the owner is on hours or services: what it finds may answer them.
  const readingNow = (sources ?? []).find(isActive);
  const waiting =
    asking &&
    question !== null &&
    (chapter === "hours" || chapter === "services") &&
    readingNow !== undefined &&
    !dismissed.includes(`wait:${chapter}`);
  // The critical questions are answered and some useful ones are left: the optional card, until "לענות עליהן".
  const optional = optionalOf(readiness, session, chapter);
  // Not while the open question is the one "להשלמה" opened (`readiness.focus`, the server's, so also after a reload):
  // the owner asked for that one. It is never one of the questions "ממשיכים" passes.
  const optionalCard =
    asking &&
    question !== null &&
    readiness.focus === null &&
    optional.length > 0 &&
    !dismissed.includes(`optional:${chapter}`);
  // The chapter's last answer was answered and asked nothing (v2, T237): the end card is drawn under that reply and the
  // owner may keep typing, so the composer stays (v1's `chapter_done` is no reply: no composer, as before).
  const keepsTalking = question === null && endsAfterReply(state.turns, moves);
  // The question, its answer panel and "לא עכשיו" are on the screen: no card stands in their place.
  const asksHere = asking && !waiting && !optionalCard;
  // Where the owner may always write (T370): the last two chapters, and every chapter but the sources once live.
  const openBox = alwaysOpen(chapter, live);
  // The composer is there while the chapter asks something (or a turn or a notice is on) and no card stands in the way.
  const composing =
    writes &&
    started &&
    (openBox ||
      (asksHere && (question !== null || running || state.notice !== null || keepsTalking)));

  const header = (
    <ChapterHeader
      chapter={chapter}
      hasSources={session.has_sources}
      focusKey={stepFocus}
      title={t("title")}
    >
      <div className="flex flex-wrap items-center gap-2">
        {asking && (
          <Button
            type="button"
            variant="secondary"
            className="min-h-11 tabular-nums lg:hidden"
            aria-label={chapterWords("panel.open", { percent: readiness.percent })}
            aria-haspopup="dialog"
            onClick={() => setPanelOpen(true)}
          >
            <bdi dir="ltr" aria-hidden="true">
              {readiness.percent}%
            </bdi>
          </Button>
        )}
        {writes && started && readiness.previous_chapter !== null && (
          <Button
            type="button"
            variant="secondary"
            disabled={moving || running}
            onClick={() => move(readiness.previous_chapter!)}
          >
            {chapterWords("back")}
          </Button>
        )}
      </div>
    </ChapterHeader>
  );

  // A live region in the page from the start. Empty, its negative margin takes back the stack's gap above it, so the
  // space under the header is one gap, not two (T221); filled, it holds the kit's danger Alert.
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
        <header>
          <h1 className="text-h1">{t("title")}</h1>
        </header>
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
  // The open question is the server's. None (SOURCES, REVIEW and READY, or a chapter with nothing left, decision 7): no
  // "לא עכשיו", no composer; the chapter's end card says so. After a failed turn it is drawn again under it, so what
  // is being answered stays in view.
  const onSources = session.state === "sources";
  const hasSource = sourcesAnswer("continue", sources) === true;
  const alertBySources = alertWhere === "sources";
  // Once it is uploaded and its reading has ended, the chat's own bubble says how.
  const uploadOver = upload?.phase === "done" && readingOver(upload.source.id, sources ?? []);
  const open = state.pending === null ? openBubble(state.turns, question, redrawn) : null;
  // The question stands but nothing on the screen shows it (the last reply asked nothing): no panel under that reply, no
  // "לא עכשיו" for a question the owner cannot see.
  const hidden = state.pending === null && questionHidden(state.turns, question, redrawn);
  const asked = question?.requirement ?? null;
  const lastTurn = shown.at(-1);
  // The answer panel (T225) is drawn under the open question, wherever that is drawn: for the owner who can write,
  // while no turn runs, and not while a card (a reading in progress, the optional questions) stands in the way. It
  // waits, hidden, while the owner types in the composer. The key is the question, so a new question has a new panel.
  const answerPanel =
    composing && asksHere && !running && !hidden && question?.panel ? (
      <SetupAnswer
        key={`${question.requirement}:${question.text ?? ""}`}
        requirement={question.requirement}
        panel={question.panel}
        legend={question.text ?? catalog(question.requirement, "hint") ?? ""}
        hidden={state.draft !== ""}
        onSend={(sentence) => send(sentence, false)}
        onFree={() => composer.current?.focus()}
      />
    ) : null;
  // "לא עכשיו" sits in the composer row (spec 3.4): not in `later` (D4: it would loop what was put off), not after a
  // failed turn (its retry is the way on), and off while a turn runs, where the owner sees it held.
  const canSkip =
    writes &&
    asksHere &&
    !hidden &&
    skippable(asked, session) &&
    (state.turns.length > 0 || question !== null) &&
    lastTurn?.state !== "failed" &&
    chapter !== "later";
  const refusal = state.notice?.kind === "refusal" ? state.notice : null;
  const readNotice =
    state.notice?.kind === "readFailed" || state.notice?.kind === "stillRunning"
      ? state.notice
      : null;
  const announce = (slot: 0 | 1) => (said !== null && said.n % 2 === slot ? said.text : "");

  // The chat of the current chapter is its own: what was said in the others is a recap line each, which unfolds
  // read-only (no composer, no retry), the undo in it still working.
  const items = chapterItems(shown, sources, moves);
  const inChapter = (one: Chapter) => items.filter((item) => item.chapter === one);
  const recapChapters = sequence(session.has_sources, true).filter(
    (one) => one !== chapter && one !== "review" && one !== "ready",
  );
  const position = sequence(session.has_sources, true);

  function renderItem(item: ChapterItem, current: boolean) {
    if (item.kind === "source") {
      return (
        <li key={`source-${item.source.id}`} className="flex flex-col">
          <SourceBubble source={item.source} reviewHref={suggestionsHref} />
        </li>
      );
    }
    const { turn } = item;
    const question = questionOf(turn);
    const closing = alwaysOpen(item.chapter, live) ? closingLine(turn, live, publishes) : null;
    const last = current && turn === shown.at(-1) && state.pending === null;
    return (
      <li key={turn.turn} className="flex flex-col gap-2">
        <OwnerBubble text={turn.owner_text} />
        <Echo
          turn={turn}
          undo={undoSlot}
          suggestionsHref={suggestionsHref}
          businessId={businessId}
          closing={closing}
        />
        {closing !== null && (
          <AgentBubble>
            <ClosingText line={closing} businessId={businessId} suggestionsHref={suggestionsHref} />
          </AgentBubble>
        )}
        {question !== null && (
          <AgentBubble>
            {question.kind === "text" && (
              <>
                {isOffer(turn) ? (
                  // an offer (T235 U3): code's line is always Hebrew, so it is a block of its own with its own
                  // direction, whatever language the lead-in above it is in
                  <>
                    {offerParts(question.text).lead !== "" && (
                      <p dir="auto" className="whitespace-pre-line wrap-anywhere">
                        {offerParts(question.text).lead}
                      </p>
                    )}
                    <p dir="rtl" className="whitespace-pre-line wrap-anywhere">
                      {offerParts(question.text).line}
                    </p>
                  </>
                ) : (
                  <p dir="auto" className="whitespace-pre-line wrap-anywhere">
                    {question.text}
                  </p>
                )}
                <Why requirement={turn.asked} />
              </>
            )}
            {question.kind === "hint" && <CatalogQuestion requirement={question.requirement} />}
            {question.kind === "nothingLeft" && <p>{t("nothingLeft")}</p>}
          </AgentBubble>
        )}
        {last && open === null && turn.state === "replied" && turn.asked === asked && answerPanel}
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
  }

  // What a chapter the owner is out of says in one line: how much it holds and how much is missing; for the sources, how
  // many were read and how many details wait for approval.
  function recapSummary(one: Chapter): React.ReactNode {
    if (one === "sources") {
      // One still being uploaded, or lost on the way, was not read (T378).
      const read = (sources ?? []).filter(
        (source) => countsAsSource(source) && source.status !== "uploading",
      ).length;
      if (read === 0) return null;
      return waitingCount === null
        ? chapterWords("recap.sourcesOnly", { n: read })
        : chapterWords("recap.sources", { n: read, waiting: waitingCount });
    }
    const { done, total } = chapterProgress(readiness, one);
    if (total === 0) return null;
    // What is missing is what the count says it is: the total less the done, passed and put-off ones included.
    const left = total - done;
    return [
      chapterWords("recap.count", { done, total }),
      left > 0 && chapterWords("recap.missing", { n: left }),
    ]
      .filter(Boolean)
      .join(" · ");
  }

  const recaps = recapChapters.flatMap((one) => {
    const mine = inChapter(one);
    const summary = recapSummary(one);
    const passedOver = position.indexOf(one) < position.indexOf(chapter);
    if (mine.length === 0 && (summary === null || !passedOver)) return [];
    if (mine.length === 0 && one === "later") return [];
    return [
      <RecapLine
        key={one}
        chapter={one}
        summary={summary}
        canOpen={mine.length > 0}
        open={unfolded.includes(one)}
        onToggle={() =>
          setUnfolded((before) =>
            before.includes(one) ? before.filter((name) => name !== one) : [...before, one],
          )
        }
      >
        {mine.map((item) => renderItem(item, false))}
      </RecapLine>,
    ];
  });

  const next = readiness.next_chapter;
  // Review and publish carry their own card above the chat: their agent line stands above that card, not in the chat
  // under it. They have no panel either (it would hold only the overall percent).
  const lineAboveNote = chapter === "review" || chapter === "ready";

  // Once live, the last chapter is where the owner says what changed: the chat comes before the cards (T370).
  const chatFirst = chapter === "ready" && live !== null;
  const chapterNote = (
    <ChapterNote
      chapter={chapter}
      waiting={waitingCount}
      suggestionsHref={suggestionsHref}
      businessId={businessId}
      writes={writes}
      publishes={publishes}
      readiness={readiness}
      session={session}
      onComplete={(requirement) => void complete(requirement)}
      onContinue={next === null ? null : () => void move(next)}
      busy={moving || running}
      moving={moving}
      diaryOffer={props.diaryOffer}
      onSeenAgain={() => void refresh()}
    />
  );

  return (
    <main className="flex flex-col gap-5">
      {header}
      {!writes && (
        <Alert tone="info">
          <p>{t("readOnly")}</p>
        </Alert>
      )}
      {!alertBySources && problemRegion}
      {lineAboveNote && (
        <p className="text-sm" data-testid="chapter-line">
          {chatFirst
            ? after(!writes ? "introReader" : publishes ? "introLive" : "introLiveManager")
            : introOf(chapter)}
        </p>
      )}
      {!chatFirst && chapterNote}
      {/* The chat (3 parts) beside the Brain's panel (2 parts) from lg (T221: 1024 px); the panel goes below it on a
          narrower window and on a phone. */}
      <div className="grid items-start gap-4 lg:grid-cols-5">
        <section
          aria-labelledby={`${ids}-chat`}
          className={`flex min-w-0 flex-col rounded-xl border bg-card shadow-xs ${asking ? "lg:col-span-3" : "lg:col-span-5"}`}
        >
          <h2 id={`${ids}-chat`} className="sr-only">
            {t("chatLabel")}
          </h2>
          <ChatBar>
            <span className="text-sm font-medium">{t("agent")}</span>
          </ChatBar>
          <ol className="flex list-none flex-col gap-3.5 p-4.5">
            {recaps}
            {!lineAboveNote && (
              <li className="flex flex-col">
                <AgentBubble>
                  {chapter === "sources" ? <p>{t("opening")}</p> : <p>{introOf(chapter)}</p>}
                </AgentBubble>
              </li>
            )}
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
            {lineAboveNote && writes && (
              <li className="flex flex-col">
                <AgentBubble>
                  <p>{after(live === null ? "invite" : "inviteLive")}</p>
                </AgentBubble>
              </li>
            )}
            {inChapter(chapter).map((item) => renderItem(item, true))}
            {state.pending !== null && (
              <li className="flex flex-col gap-2" aria-busy="true">
                <OwnerBubble text={state.pending.text} />
                <AgentBubble>
                  {state.pending.partial === "" ? (
                    <ThinkingStages
                      recorded={state.pending.recorded}
                      afterOffer={noStage(state.pending.recorded)}
                      asksNext={asking}
                    />
                  ) : (
                    <p dir="auto" className="whitespace-pre-line wrap-anywhere">
                      {state.pending.partial}
                    </p>
                  )}
                </AgentBubble>
              </li>
            )}
            {open !== null && !waiting && !optionalCard && (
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
                {answerPanel}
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
                  keepsRefusal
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
            {waiting && readingNow !== undefined && (
              <li className="flex flex-col">
                <WaitCard
                  source={readingNow.name}
                  writes={writes}
                  onAnswer={() => setDismissed((before) => [...before, `wait:${chapter}`])}
                />
              </li>
            )}
            {optionalCard && (
              <li className="flex flex-col">
                <OptionalCard
                  count={optional.length}
                  next={next}
                  writes={writes}
                  busy={moving || running}
                  moving={moving}
                  onAnswer={() => setDismissed((before) => [...before, `optional:${chapter}`])}
                  onContinue={() => next !== null && void move(next, { passing: optional })}
                />
              </li>
            )}
            {asking && question === null && idle && (
              <li className="flex flex-col">
                <EndCard
                  chapter={chapter}
                  {...chapterProgress(readiness, chapter)}
                  next={next}
                  writes={writes}
                  busy={moving || running}
                  moving={moving}
                  onContinue={() => next !== null && void move(next)}
                />
              </li>
            )}
            {chapter === "later" && question !== null && writes && next !== null && (
              <li className="flex">
                <Button
                  type="button"
                  variant="secondary"
                  disabled={moving || running}
                  onClick={() => void move(next)}
                >
                  {moving ? chapterWords("end.continuing") : chapterWords("end.continue")}
                </Button>
              </li>
            )}
            {!onSources && upload !== null && !uploadOver && (
              <li
                ref={uploadCard}
                data-upload=""
                tabIndex={-1}
                className="flex flex-col gap-2 rounded-xl border p-4"
              >
                <UploadStatus
                  upload={upload}
                  over={false}
                  signInHref={signInHref}
                  onRetry={() => {
                    uploader.retry(businessId);
                    uploadCard.current?.focus(); // the button that was pressed is gone
                  }}
                />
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
              // With a panel open the placeholder is one short line: the long one wraps to five in the narrow box of
              // the one-row composer and the composer would cover the panel (review UX2).
              placeholder={
                answerPanel !== null
                  ? t("answer.free")
                  : isOffer(state.turns.at(-1))
                    ? t("composerPlaceholderOffer")
                    : openBox && question === null
                      ? after("placeholder")
                      : t("composerPlaceholder")
              }
              value={state.draft}
              maxLength={MAX_CHARS}
              inputRef={composer}
              compact={answerPanel !== null}
              onValueChange={(text) => dispatch({ type: "type", text })}
              onSubmit={submit}
              sendLabel={running ? t("sending") : t("send")}
              sendDisabled={running || state.draft.trim() === ""}
              status={state.notice?.kind === "lost" && t("notice.lost")}
              secondary={
                canSkip && (
                  <Button
                    type="button"
                    variant="ghost"
                    className="min-h-11 sm:min-h-9"
                    disabled={skipping || running}
                    onClick={() => skip(asked!)}
                  >
                    {skipping ? t("skipping") : t("skip")}
                  </Button>
                )
              }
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
        {/* Beside the chat from lg; on a phone it is not under it: the header's "N%" opens it in a dialog. */}
        {asking && (
          <aside aria-label={t("panel.title")} className="hidden min-w-0 lg:col-span-2 lg:block">
            <ChapterPanel
              readiness={readiness}
              session={session}
              chapter={chapter}
              suggestionsHref={suggestionsHref}
            />
          </aside>
        )}
      </div>
      {chatFirst && chapterNote}
      <Dialog
        open={panelOpen}
        onClose={() => setPanelOpen(false)}
        title={t("panel.title")}
        actions={
          panelOpen ? (
            <Button type="button" variant="secondary" onClick={() => setPanelOpen(false)}>
              {chapterWords("panel.close")}
            </Button>
          ) : undefined
        }
      >
        {panelOpen && (
          // Three items, then "and N more", and the list scrolls inside the dialog: "סגירה" stays in view on a phone.
          <div className="max-h-[55dvh] overflow-y-auto">
            <ChapterPanel
              readiness={readiness}
              session={session}
              chapter={chapter}
              suggestionsHref={suggestionsHref}
              level={3}
              limit={PHONE_MISSING_SHOWN}
            />
          </div>
        )}
      </Dialog>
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
