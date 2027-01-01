"use client";

import { useEffect, useId, useReducer, useRef, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Alert, Button, buttonVariants, Card, cn, EmptyState, Label, Select } from "@aibos/ui";
import type { VersionChoice } from "../api/chat";
import { readChatAction, startChatAction, type StartState } from "../chat/actions";
import { actionWords } from "../chat/action-words";
import { streamMessage } from "../chat/client";
import { failureWords, type RefusalKind } from "../chat/failure";
import { browserClock, followChat, sendMessage, type FlowDeps } from "../chat/flow";
import { playgroundPath, sendPath } from "../chat/paths";
import {
  INITIAL,
  isClosed,
  isRunning,
  keyFor,
  reduce,
  type Chat,
  type Notice,
  type RefusedMessage,
} from "../chat/state";
import type { TurnView } from "../chat/sse";
import { newKey } from "../chat/uuid";
import { getPathname } from "../i18n/navigation";
import { useStillHere } from "./business-navigation";
import { ChatComposer, ChatIcon } from "./chat-parts";
import { Transcript } from "./playground-parts";
import { useDocumentFixes, useItemNames } from "./publish-gates";

// The playground (T105): a version picker and "new chat", then the transcript of one chat and its composer.
// What happens on the page, step by step, is the reducer's (`chat/state.ts`) and the two long-running things
// are plain functions (`chat/flow.ts`: a send, and the reading of the chat again until a turn is stored);
// this file is the wiring: the start form (a server action), the focus, the scrolling, the announcements and
// what is drawn. Opening another chat aborts whatever the old one was doing, and everything that still
// arrives from it is dropped by the reducer. The chat's id is in the address (`?chat=`), so a reload shows
// the same chat. Nothing the model or the customer wrote is ever markup.
const MAX_CHARS = 2000;
type StartProblem = Exclude<StartState, { status: "ok" }>;

export type PlaygroundProps = {
  businessId: string;
  // Whether "טיוטה" is offered: an owner or administrator (T368). The API checks it again.
  canTryDraft: boolean;
  versions: VersionChoice[];
  truncated: boolean;
  // The chat named in the address, read on the server.
  initial: { chat: Chat; turns: TurnView[] } | null;
  // The address names a chat that cannot be shown, and which one (so "try again" comes back to it).
  problem: { kind: "gone" | "unreadable"; chat: string } | null;
};

// The refusals whose message is worth sending again as it is, and so keep it on the notice with a button.
const RETRYABLE: readonly RefusalKind[] = [
  "busy",
  "modelUnavailable",
  "signedOut",
  "unavailable",
  "overloaded",
];

// Why no chat was opened. A draft that is not ready names what stops it in the words of "פרסום", with its links.
function StartProblemText({ problem, businessId }: { problem: StartProblem; businessId: string }) {
  const t = useTranslations("Playground");
  const names = useItemNames("document");
  const fixes = useDocumentFixes(businessId);
  if (problem.status !== "draft_not_ready") return t(`startError.${problem.status}`);
  return (
    <>
      <p>{t("startError.draft_not_ready")}</p>
      <ul className="mt-1 list-disc ps-5">
        {names(problem.blockers).map((name, index) => (
          <li key={`${index}-${name}`}>{name}</li>
        ))}
      </ul>
      <div className="mt-2 flex flex-wrap gap-2">
        {fixes(problem.blockers).map((fix) => (
          <a
            key={fix.href}
            href={fix.href}
            className={buttonVariants({ variant: "secondary", size: "sm" })}
          >
            {fix.label}
          </a>
        ))}
      </div>
    </>
  );
}

function NoticeText({
  notice,
  signInHref,
  newChatLabel,
  onNewChat,
  onRetry,
  onCheckAgain,
}: {
  notice: Exclude<Notice, { kind: "lost" }>;
  // Opens in a new tab: the chat and its text stay on this page.
  signInHref: string;
  newChatLabel: string;
  onNewChat: () => void;
  onRetry: (message: RefusedMessage) => void;
  onCheckAgain: () => void;
}) {
  const t = useTranslations("Playground");
  if (notice.kind !== "refusal") {
    return (
      <div className="flex flex-col items-start gap-2">
        <p>{t(`notice.${notice.kind}`)}</p>
        <Button type="button" variant="secondary" size="sm" onClick={onCheckAgain}>
          {t("notice.checkAgain")}
        </Button>
      </div>
    );
  }
  const kind = notice.refusal;
  const retryable = RETRYABLE.includes(kind);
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
        {retryable && notice.text !== "" && (
          <> {t(notice.restored ? "refusal.inField" : "refusal.inButton")}</>
        )}
      </p>
      {(kind === "gone" || kind === "full") && (
        <Button type="button" variant="secondary" size="sm" onClick={onNewChat}>
          {newChatLabel}
        </Button>
      )}
      {retryable && notice.text !== "" && (
        <Button type="button" variant="secondary" size="sm" onClick={() => onRetry(notice)}>
          {t("tryAgain")}
        </Button>
      )}
    </div>
  );
}

export function Playground({
  businessId,
  canTryDraft,
  versions,
  truncated,
  initial,
  problem,
}: PlaygroundProps) {
  const t = useTranslations("Playground");
  const locale = useLocale();
  const [state, dispatch] = useReducer(reduce, undefined, () =>
    initial === null ? INITIAL : reduce(INITIAL, { type: "open", ...initial }),
  );
  const [starting, setStarting] = useState(false);
  const [startError, setStartError] = useState<StartProblem | null>(null);
  const liveVersion = versions.find((version) => version.is_live)?.version;
  // What the NEXT chat will run on ("" is the live version). The draft is picked when nothing is live, and when the
  // page opens on a draft chat: its bar says a change needs a new chat, so the button must open one on the draft. The
  // open chat has its own, shown above it.
  const [pick, setPick] = useState(
    liveVersion === undefined || (canTryDraft && initial?.chat.version === null) ? "draft" : "",
  );
  const composer = useRef<HTMLTextAreaElement>(null);
  const form = useRef<HTMLFormElement>(null);
  const end = useRef<HTMLDivElement>(null);
  // One controller per open chat: aborted when another chat is opened or the page is left.
  const session = useRef<AbortController>(new AbortController());
  // The send that is on its way, so a second submit in the same moment is not a second message.
  const inFlight = useRef<symbol | null>(null);
  const focusNewChat = useRef(false);
  const stillHere = useStillHere();
  const ids = useId();

  const chatId = state.chat?.id ?? null;
  const running = isRunning(state);
  const closed = isClosed(state);
  const busy = running || starting;
  const compact = state.chat !== null;

  const deps: FlowDeps = {
    dispatch,
    read: async (chat) => {
      const data = new FormData();
      data.set("locale", locale);
      data.set("business", businessId);
      data.set("chat", chat);
      return readChatAction(data);
    },
    stream: streamMessage,
    clock: browserClock,
  };

  // A chat opened with a turn still running (a reload in the middle of it) is followed until it is stored.
  useEffect(() => {
    const controller = new AbortController();
    session.current = controller;
    if (initial !== null && initial.turns.some((turn) => turn.state === "running")) {
      void followChat(deps, { chat: initial.chat.id, key: null, signal: controller.signal });
    }
    return () => controller.abort();
    // Once, for the chat the page was opened on; `deps` closes over values that do not change.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // New text is followed when the end of the chat is near the bottom of the window.
  useEffect(() => {
    const target = end.current;
    if (target && target.getBoundingClientRect().top < window.innerHeight + 200) {
      target.scrollIntoView({ block: "nearest" });
    }
  }, [state.turns.length, state.pending?.partial, state.pending?.actions.length]);

  // After a new chat, the cursor goes to the composer (which only exists once the chat is there).
  useEffect(() => {
    if (chatId !== null && focusNewChat.current) {
      focusNewChat.current = false;
      composer.current?.focus();
    }
  }, [chatId]);

  const pickedVersion = versions.find(
    (version) => (version.is_live ? "" : String(version.version)) === pick,
  )?.version;
  const newChatLabel =
    pick === "draft" ? t("newChatOnDraft") : t("newChatOn", { version: pickedVersion ?? "" });
  // A draft chat has no version and is never live, also when nothing is (T368).
  const live = liveVersion !== undefined && state.chat?.version === liveVersion;

  function openChat(chat: Chat) {
    // Whatever the old chat was doing is left behind: its stream is closed (the API's turn goes on and is
    // stored) and nothing of it reaches the new chat.
    session.current.abort();
    session.current = new AbortController();
    inFlight.current = null;
    focusNewChat.current = true;
    dispatch({ type: "open", chat, turns: [] });
  }

  async function start(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (starting) return;
    const data = new FormData(event.currentTarget);
    setStarting(true);
    setStartError(null);
    try {
      const result = await startChatAction(data);
      if (!stillHere()) return;
      if (result.status === "ok") {
        const href = getPathname({
          href: { pathname: playgroundPath(businessId), query: { chat: result.chat.id } },
          locale,
        });
        window.history.replaceState(null, "", href);
        openChat(result.chat);
      } else {
        setStartError(result);
      }
    } catch {
      setStartError({ status: "unavailable" });
    } finally {
      setStarting(false);
    }
  }

  function send(text: string) {
    if (state.chat === null || busy || closed || inFlight.current !== null) return;
    const token = Symbol("send");
    inFlight.current = token;
    const chat = state.chat.id;
    // A message that may have reached the API goes again with its own key, so it is answered once.
    const key = keyFor(state, text, newKey);
    composer.current?.focus();
    void sendMessage(deps, {
      chat,
      key,
      text,
      url: getPathname({ href: sendPath(businessId, chat), locale }),
      signal: session.current.signal,
    }).finally(() => {
      if (inFlight.current === token) inFlight.current = null;
    });
  }

  function submit() {
    const text = state.draft.trim();
    if (text !== "") send(text);
  }

  function checkAgain() {
    if (chatId === null) return;
    dispatch({ type: "checking", chat: chatId });
    void followChat(deps, {
      chat: chatId,
      key: state.pending?.key ?? null,
      signal: session.current.signal,
      firstMs: 0,
    });
  }

  // The sign-in page opens in a new tab and returns to the playground (not to this chat: only a plain path
  // is ever accepted as `next`). The chat and the text stay on this page.
  const signInHref = getPathname({
    href: { pathname: "/sign-in", query: { next: playgroundPath(businessId) } },
    locale,
  });
  const hint = `${ids}-hint`;
  // The chat bar's words describe the composer too, where the focus goes when a chat opens.
  const bar = `${ids}-bar`;
  const parity = (state.announcement?.n ?? 0) % 2;
  const announce = (slot: 0 | 1) => {
    const said = state.announcement;
    if (said === null || parity !== slot) return "";
    if (said.kind === "failed") return t(`failure.${failureWords(said.code)}`);
    // What she did first (a message taken is the outcome that matters), then what she wrote.
    return [...said.actions.map((result) => t(`actions.${actionWords(result)}`)), said.text]
      .filter((part) => part !== "")
      .join(". ");
  };
  const refusalOrCheck =
    state.notice !== null && state.notice.kind !== "lost" ? state.notice : null;

  return (
    <main className="flex flex-col gap-5">
      <header>
        <h1 className="text-h1">{t("title")}</h1>
        <p className={cn("mt-1.5 max-w-prose text-muted-foreground", compact && "max-sm:hidden")}>
          {t("intro")}
        </p>
      </header>

      <Card>
        <form
          ref={form}
          onSubmit={start}
          className="flex flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-end"
        >
          <input type="hidden" name="locale" value={locale} />
          <input type="hidden" name="business" value={businessId} />
          <div className="flex min-w-0 flex-col gap-1.5 sm:flex-1 sm:basis-60">
            <Label htmlFor={`${ids}-version`} className={cn(compact && "max-sm:sr-only")}>
              {t("versionLabel")}
            </Label>
            <Select
              id={`${ids}-version`}
              name="version"
              value={pick}
              onChange={(event) => setPick(event.target.value)}
              disabled={starting}
            >
              {canTryDraft && <option value="draft">{t("versionDraft")}</option>}
              {versions.map((version) => (
                <option key={version.version} value={version.is_live ? "" : version.version}>
                  {t(version.is_live ? "versionLive" : "versionOld", { version: version.version })}
                </option>
              ))}
            </Select>
          </div>
          <Button
            type="submit"
            // One primary per view (T221): with a chat open, sending is the primary; with a full or gone chat
            // its notice offers the new chat itself.
            variant={!compact ? "default" : closed ? "outline" : "secondary"}
            disabled={starting}
            className="shrink-0 max-sm:w-full"
          >
            {starting ? t("starting") : newChatLabel}
          </Button>
        </form>
        <p className={cn("mt-3 text-small text-muted-foreground", compact && "max-sm:hidden")}>
          {t(pick === "draft" ? "draftHelp" : "versionHelp")}
          {truncated && <> {t("versionsTruncated")}</>}
        </p>
        <div role="alert" className="text-small text-destructive not-empty:mt-3">
          {startError !== null && <StartProblemText problem={startError} businessId={businessId} />}
        </div>
      </Card>

      {problem !== null && state.chat === null && (
        <Alert
          role="alert"
          tone={problem.kind === "gone" ? "warning" : "danger"}
          actions={
            problem.kind === "unreadable" && (
              <a
                href={getPathname({
                  href: { pathname: playgroundPath(businessId), query: { chat: problem.chat } },
                  locale,
                })}
                className={cn(buttonVariants({ variant: "secondary" }))}
              >
                {t("tryAgain")}
              </a>
            )
          }
        >
          {problem.kind === "gone" ? t("chatGone") : <p>{t("chatLoadError")}</p>}
        </Alert>
      )}

      {state.chat === null ? (
        problem === null && (
          <Card className="p-0">
            <EmptyState icon={<ChatIcon />} title={t("empty")} titleAs="p" />
          </Card>
        )
      ) : (
        <div className="flex flex-col rounded-xl border bg-card shadow-xs">
          <Transcript
            barId={bar}
            chat={state.chat}
            live={live}
            turns={state.turns}
            pending={state.pending}
            idle={!busy && !closed}
            onChoose={(label) => send(label)}
            onTryAgain={(text) => send(text)}
          />
          {/* The scroll margin keeps the end of the chat above the composer, which sticks to the window's bottom. */}
          <div ref={end} className="scroll-mb-40" />
          <ChatComposer
            id={`${ids}-text`}
            hintId={hint}
            describedBy={bar}
            label={t("composerLabel")}
            hint={t("composerHint")}
            hintWhere="keyboard"
            value={state.draft}
            maxLength={MAX_CHARS}
            inputRef={composer}
            onValueChange={(text) => dispatch({ type: "type", text })}
            onSubmit={submit}
            sendLabel={running ? t("sending") : t("send")}
            sendDisabled={busy || closed || state.draft.trim() === ""}
            status={state.notice?.kind === "lost" && t("notice.lost")}
            alert={
              refusalOrCheck !== null && (
                <NoticeText
                  notice={refusalOrCheck}
                  signInHref={signInHref}
                  newChatLabel={newChatLabel}
                  onNewChat={() => form.current?.requestSubmit()}
                  onRetry={(message) => send(message.text)}
                  onCheckAgain={checkAgain}
                />
              )
            }
          />
        </div>
      )}

      {/* The finished reply is read out once, in the one of two regions whose turn it is, so two equal
          replies in a row are still two announcements. The growing text above is never announced. */}
      <div role="status" className="sr-only">
        {announce(0)}
      </div>
      <div role="status" className="sr-only">
        {announce(1)}
      </div>
    </main>
  );
}
