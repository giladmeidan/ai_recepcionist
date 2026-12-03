"use client";

import { useEffect, useId, useReducer, useRef, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Button, Card, cn, Label, Select, Textarea } from "@aibos/ui";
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
import { Transcript } from "./playground-parts";

// The playground (T105): a version picker and "new chat", then the transcript of one chat and its composer.
// What happens on the page, step by step, is the reducer's (`chat/state.ts`) and the two long-running things
// are plain functions (`chat/flow.ts`: a send, and the reading of the chat again until a turn is stored);
// this file is the wiring: the start form (a server action), the focus, the scrolling, the announcements and
// what is drawn. Opening another chat aborts whatever the old one was doing, and everything that still
// arrives from it is dropped by the reducer. The chat's id is in the address (`?chat=`), so a reload shows
// the same chat. Nothing the model or the customer wrote is ever markup.
const MAX_CHARS = 2000;
type StartProblem = Exclude<StartState["status"], "ok">;

export type PlaygroundProps = {
  businessId: string;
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
        <Button type="button" variant="outline" size="sm" onClick={onCheckAgain}>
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
                  className="font-medium underline underline-offset-4 hover:text-primary-hover"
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
        <Button type="button" size="sm" onClick={onNewChat}>
          {newChatLabel}
        </Button>
      )}
      {retryable && notice.text !== "" && (
        <Button type="button" variant="outline" size="sm" onClick={() => onRetry(notice)}>
          {t("tryAgain")}
        </Button>
      )}
    </div>
  );
}

export function Playground({ businessId, versions, truncated, initial, problem }: PlaygroundProps) {
  const t = useTranslations("Playground");
  const locale = useLocale();
  const [state, dispatch] = useReducer(reduce, undefined, () =>
    initial === null ? INITIAL : reduce(INITIAL, { type: "open", ...initial }),
  );
  const [starting, setStarting] = useState(false);
  const [startError, setStartError] = useState<StartProblem | null>(null);
  // The version the NEXT chat will run on ("" is the live one). The open chat has its own, shown above it.
  const [pick, setPick] = useState("");
  const composer = useRef<HTMLTextAreaElement>(null);
  const form = useRef<HTMLFormElement>(null);
  const end = useRef<HTMLDivElement>(null);
  // One controller per open chat: aborted when another chat is opened or the page is left.
  const session = useRef<AbortController>(new AbortController());
  // The send that is on its way, so a second submit in the same moment is not a second message.
  const inFlight = useRef<symbol | null>(null);
  const focusNewChat = useRef(false);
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
  const newChatLabel = t("newChatOn", { version: pickedVersion ?? "" });
  const liveVersion = versions.find((version) => version.is_live)?.version;
  const live = state.chat !== null && state.chat.version === liveVersion;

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
      if (result.status === "ok") {
        const href = getPathname({
          href: { pathname: playgroundPath(businessId), query: { chat: result.chat.id } },
          locale,
        });
        window.history.replaceState(null, "", href);
        openChat(result.chat);
      } else {
        setStartError(result.status);
      }
    } catch {
      setStartError("unavailable");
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
        <h1 className="text-2xl font-medium">{t("title")}</h1>
        <p className={cn("mt-1 text-sm text-muted-foreground", compact && "max-sm:hidden")}>
          {t("intro")}
        </p>
      </header>

      <Card>
        <form
          ref={form}
          onSubmit={start}
          className={cn("flex items-end gap-3", compact ? "flex-nowrap sm:flex-wrap" : "flex-wrap")}
        >
          <input type="hidden" name="locale" value={locale} />
          <input type="hidden" name="business" value={businessId} />
          <div
            className={cn(
              "flex min-w-0 flex-1 flex-col gap-1.5",
              compact ? "basis-40 sm:basis-60" : "basis-60",
            )}
          >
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
              {versions.map((version) => (
                <option key={version.version} value={version.is_live ? "" : version.version}>
                  {t(version.is_live ? "versionLive" : "versionOld", { version: version.version })}
                </option>
              ))}
            </Select>
          </div>
          <Button
            type="submit"
            variant={closed ? "outline" : "default"}
            disabled={starting}
            className={cn(
              "shrink-0",
              compact && "max-sm:shrink max-sm:px-3 max-sm:leading-tight max-sm:whitespace-normal",
            )}
          >
            {starting ? t("starting") : newChatLabel}
          </Button>
        </form>
        <p className={cn("mt-3 text-small text-muted-foreground", compact && "max-sm:hidden")}>
          {t("versionHelp")}
          {truncated && <> {t("versionsTruncated")}</>}
        </p>
        <div role="alert" className="text-small text-destructive not-empty:mt-3">
          {startError !== null && t(`startError.${startError}`)}
        </div>
      </Card>

      {problem !== null && state.chat === null && (
        <div role="alert" className="text-sm text-muted-foreground">
          {problem.kind === "gone" ? (
            t("chatGone")
          ) : (
            <>
              <p>{t("chatLoadError")}</p>
              <a
                href={getPathname({
                  href: { pathname: playgroundPath(businessId), query: { chat: problem.chat } },
                  locale,
                })}
                className="mt-2 inline-block font-medium text-primary underline underline-offset-4 hover:text-primary-hover"
              >
                {t("tryAgain")}
              </a>
            </>
          )}
        </div>
      )}

      {state.chat === null ? (
        problem === null && <p className="text-sm text-muted-foreground">{t("empty")}</p>
      ) : (
        <>
          <Transcript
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
          <div className="sticky bottom-0 border-t bg-background py-3">
            {/* Both are in the page from the start and empty until there is something to say, so what comes is
                announced. The calm one is for what repairs itself; the red one is for what needs the person. */}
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
              {refusalOrCheck !== null && (
                <NoticeText
                  notice={refusalOrCheck}
                  signInHref={signInHref}
                  newChatLabel={newChatLabel}
                  onNewChat={() => form.current?.requestSubmit()}
                  onRetry={(message) => send(message.text)}
                  onCheckAgain={checkAgain}
                />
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
                  aria-describedby={hint}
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
                <Button type="submit" disabled={busy || closed || state.draft.trim() === ""}>
                  {running ? t("sending") : t("send")}
                </Button>
              </div>
              <p id={hint} className="text-small text-muted-foreground">
                {t("composerHint")}
              </p>
            </form>
          </div>
        </>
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
