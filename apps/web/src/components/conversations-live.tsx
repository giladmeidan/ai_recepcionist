"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { INBOX_REFRESH_MS } from "../conversations/constants";
import { keepLast } from "../conversations/keep";
import { pollWaiting, type Poller } from "../conversations/poller";
import { ConversationsScreen, type ConversationsScreenProps } from "./conversations-screen";

// The open "שיחות" stays current by itself (T360): every 15 seconds while the tab is seen, and at once when it is seen
// again, the page is drawn again (`router.refresh`, which keeps what is typed, the focus and an open dialog). The route that
// counts who waits is asked first: with no good answer there is no draw, and the screen says it is not current. A draw that
// could not read the list or the chat keeps the last one (`keep.ts`), so the reply box is never taken away by one failure.

export function ConversationsLive({
  view,
  draw,
  waitingUrl,
  fallback,
}: {
  // What the address asks for.
  view: string;
  // What this draw read; null when the list could not be read.
  draw: Omit<ConversationsScreenProps, "redraw" | "stale"> | null;
  waitingUrl: string;
  // The page's error state, for a first load that failed.
  fallback: React.ReactNode;
}) {
  const router = useRouter();
  const [held, setHeld] = useState(() => ({ view, draw, shown: keepLast(null, view, draw) }));
  // The route did not answer well, so there was no draw.
  const [missed, setMissed] = useState(false);
  // A 401: the asking has ended, whatever is drawn after it.
  const [signedOut, setSignedOut] = useState(false);
  if (held.view !== view || held.draw !== draw) {
    setHeld({ view, draw, shown: keepLast(held.shown, view, draw) });
    setMissed(false);
  }
  const poller = useRef<Poller | null>(null);
  useEffect(() => {
    const asking = pollWaiting({
      url: waitingUrl,
      intervalMs: INBOX_REFRESH_MS,
      whileHidden: false,
      onWaiting: () => router.refresh(),
      onFailed: (ended) => (ended ? setSignedOut(true) : setMissed(true)),
    });
    poller.current = asking;
    return asking.stop;
  }, [waitingUrl, router]);
  // The watch of a reply on its way draws through the same question (`watch.ts`).
  const redraw = useCallback(() => void poller.current?.ask(), []);
  const { shown } = held;
  return shown === null ? (
    fallback
  ) : (
    <ConversationsScreen
      {...shown.props}
      redraw={redraw}
      stale={signedOut ? "signedOut" : missed || shown.stale ? "failed" : null}
    />
  );
}
