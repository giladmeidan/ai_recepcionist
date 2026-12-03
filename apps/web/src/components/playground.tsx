"use client";

import { useEffect, useId, useReducer, useRef, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Button, Card, Label, Select, Textarea } from "@aibos/ui";
import type { VersionChoice } from "../api/chat";
import { readChatAction, startChatAction, type StartState } from "../chat/actions";
import { streamMessage } from "../chat/client";
import { refusalOf, type RefusalKind } from "../chat/failure";
import { playgroundPath, sendPath } from "../chat/paths";
import { INITIAL, isRunning, reduce, type Chat, type Notice } from "../chat/state";
import type { TurnView } from "../chat/sse";
import { newKey } from "../chat/uuid";
import { failureWords } from "../chat/failure";
import { getPathname } from "../i18n/navigation";
import { Transcript } from "./playground-parts";

// The playground (T105): a version picker and "new chat", then the transcript of one chat and its composer.
// What happens on the page, step by step, is the reducer's (`chat/state.ts`); this file is the wiring: the
// start form (a server action), the send (a POST to the relay that streams back, `chat/client.ts`), the
// reading of the chat again when a stream breaks or a turn is still running after a reload, and the focus,
// the scrolling and the announcements. The chat's id is in the address (`?chat=`), so a reload shows the
// same chat. Nothing the model or the customer wrote is ever markup.
const POLL_FIRST_MS = 800;
const POLL_MS = 1500;
const POLL_GIVE_UP_MS = 100_000;
const MAX_CHARS = 2000;
type StartProblem = Exclude<StartState["status"], "ok">;
const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

export type PlaygroundProps = {
  businessId: string;
  versions: VersionChoice[];
  truncated: boolean;
  // The chat named in the address, read on the server.
  initial: { chat: Chat; turns: TurnView[] } | null;
  // The address names a chat that cannot be shown.
  problem: "gone" | "unreadable" | null;
};

function NoticeText({
  notice,
  signInHref,
  onNewChat,
  onRetry,
}: {
  notice: Notice;
  signInHref: string;
  onNewChat: () => void;
  // Sends what the composer holds again (a new message with a new key).
  onRetry: () => void;
}) {
  const t = useTranslations("Playground");
  if (notice.kind !== "refusal") return <p>{t(`notice.${notice.kind}`)}</p>;
  const kind: RefusalKind = notice.refusal;
  return (
    <div className="flex flex-col items-start gap-2">
      <p>
        {kind === "signedOut"
          ? t.rich("refusal.signedOut", {
              link: (text) => (
                <a
                  href={signInHref}
                  className="font-medium underline underline-offset-4 hover:text-primary-hover"
                >
                  {text}
                </a>
              ),
            })
          : t(`refusal.${kind}`)}
      </p>
      {(kind === "gone" || kind === "full") && (
        <Button type="button" variant="outline" size="sm" onClick={onNewChat}>
          {t("newChat")}
        </Button>
      )}
      {(kind === "overloaded" || kind === "unavailable") && (
        <Button type="button" variant="outline" size="sm" onClick={onRetry}>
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
  const [streaming, setStreaming] = useState(false);
  const composer = useRef<HTMLTextAreaElement>(null);
  const form = useRef<HTMLFormElement>(null);
  const end = useRef<HTMLDivElement>(null);
  const leave = useRef<AbortController | null>(null);
  const focusNewChat = useRef(false);
  const ids = useId();

  const chatId = state.chat?.id ?? null;
  const running = isRunning(state);
  // A turn is running and no stream of ours is listening to it: a reload in the middle, a stream that broke,
  // another tab's turn. The page asks again until it is stored.
  const waiting = running && !streaming;
  const busy = running || starting;

  const readForm = (id: string) => {
    const data = new FormData();
    data.set("locale", locale);
    data.set("business", businessId);
    data.set("chat", id);
    return data;
  };

  useEffect(() => () => leave.current?.abort(), []);

  useEffect(() => {
    if (!waiting || chatId === null) return;
    let stopped = false;
    const started = Date.now();
    (async () => {
      for (let attempt = 0; !stopped; attempt++) {
        await sleep(attempt === 0 ? POLL_FIRST_MS : POLL_MS);
        if (stopped) return;
        if (Date.now() - started > POLL_GIVE_UP_MS) return dispatch({ type: "giveUp" });
        let result;
        try {
          result = await readChatAction(readForm(chatId));
        } catch {
          result = { status: "error" } as const;
        }
        if (stopped) return;
        if (result.status !== "ok") return dispatch({ type: "readFailed" });
        dispatch({ type: "read", turns: result.turns });
        if (!result.running) return;
      }
    })();
    return () => {
      stopped = true;
    };
    // `readForm` only closes over the business and the locale, which do not change.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [waiting, chatId]);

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
        focusNewChat.current = true;
        dispatch({ type: "open", chat: result.chat, turns: [] });
      } else {
        setStartError(result.status);
      }
    } catch {
      setStartError("unavailable");
    } finally {
      setStarting(false);
    }
  }

  async function send(text: string) {
    if (state.chat === null || busy) return;
    const chat = state.chat;
    const key = newKey();
    const controller = new AbortController();
    leave.current = controller;
    setStreaming(true);
    dispatch({ type: "send", key, text });
    composer.current?.focus();
    const outcome = await streamMessage({
      url: getPathname({ href: sendPath(businessId, chat.id), locale }),
      key,
      text,
      signal: controller.signal,
      onEvent: (message) => dispatch({ type: "event", event: message }),
    });
    setStreaming(false);
    if (outcome.kind === "broken") {
      dispatch({ type: "broken" });
    } else if (outcome.kind === "refused") {
      const refusal = refusalOf(outcome.code);
      dispatch({ type: "refused", refusal });
      if (refusal === "busy") {
        // Another turn of this chat is running (another tab): show it, and wait for it.
        const read = await readChatAction(readForm(chat.id)).catch(() => null);
        if (read?.status === "ok") dispatch({ type: "read", turns: read.turns });
      }
    }
  }

  function submit() {
    const text = state.draft.trim();
    if (text !== "") void send(text);
  }

  const signInHref = getPathname({
    href: {
      pathname: "/sign-in",
      query: {
        next:
          chatId === null
            ? playgroundPath(businessId)
            : `${playgroundPath(businessId)}?chat=${chatId}`,
      },
    },
    locale,
  });
  const hint = `${ids}-hint`;
  const parity = (state.announcement?.n ?? 0) % 2;
  const announce = (slot: 0 | 1) => {
    if (state.announcement === null || parity !== slot) return "";
    return state.announcement.kind === "reply"
      ? state.announcement.text
      : t(`failure.${failureWords(state.announcement.code)}`);
  };

  return (
    <main className="flex flex-col gap-5">
      <header>
        <h1 className="text-2xl font-medium">{t("title")}</h1>
        <p className="mt-1 text-sm text-muted-foreground">{t("intro")}</p>
      </header>

      <Card>
        <form ref={form} onSubmit={start} className="flex flex-wrap items-end gap-3">
          <input type="hidden" name="locale" value={locale} />
          <input type="hidden" name="business" value={businessId} />
          <div className="flex min-w-0 flex-1 basis-60 flex-col gap-1.5">
            <Label htmlFor={`${ids}-version`}>{t("versionLabel")}</Label>
            <Select id={`${ids}-version`} name="version" defaultValue="" disabled={starting}>
              {versions.map((version) => (
                <option key={version.version} value={version.is_live ? "" : version.version}>
                  {t(version.is_live ? "versionLive" : "versionOld", { version: version.version })}
                </option>
              ))}
            </Select>
          </div>
          <Button type="submit" disabled={starting}>
            {starting ? t("starting") : t("newChat")}
          </Button>
        </form>
        <p className="mt-3 text-small text-muted-foreground">
          {t("versionHelp")}
          {truncated && <> {t("versionsTruncated")}</>}
        </p>
        <div role="alert" className="text-small text-destructive not-empty:mt-3">
          {startError !== null && t(`startError.${startError}`)}
        </div>
      </Card>

      {problem !== null && state.chat === null && (
        <div role="alert" className="text-sm text-muted-foreground">
          {problem === "gone" ? (
            t("chatGone")
          ) : (
            <>
              <p>{t("chatLoadError")}</p>
              <a
                href={getPathname({ href: playgroundPath(businessId), locale })}
                className="mt-2 inline-block font-medium text-primary underline underline-offset-4 hover:text-primary-hover"
              >
                {t("retry")}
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
            turns={state.turns}
            pending={state.pending}
            idle={!busy}
            onChoose={(label) => void send(label)}
            onTryAgain={(text) => void send(text)}
          />
          {/* The scroll margin keeps the end of the chat above the composer, which sticks to the window's bottom. */}
          <div ref={end} className="scroll-mb-40" />
          <div className="sticky bottom-0 border-t bg-background py-3">
            {/* In the page from the start and empty until there is something to say, so it is announced. */}
            <div
              role="alert"
              className="text-small text-destructive not-empty:mb-2 not-empty:rounded-lg not-empty:bg-destructive-soft not-empty:px-3 not-empty:py-2.5"
            >
              {state.notice !== null && (
                <NoticeText
                  notice={state.notice}
                  signInHref={signInHref}
                  onNewChat={() => form.current?.requestSubmit()}
                  onRetry={submit}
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
                      if (!busy) submit();
                    }
                  }}
                />
                <Button type="submit" disabled={busy || state.draft.trim() === ""}>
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
