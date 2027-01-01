import { isPending, POLL_MS, type SourceView } from "./view";

// The poll of the sources list (T206, T207, T378): while a file is on its way or a reading is going on, the list is
// read again every 2 seconds, what
// ended since the last list is told once (for a screen reader), and the new list replaces the old. The sources panel
// (the step and the tab) and the setup screen on any other step (so the chat's bubble comes while the owner is
// somewhere else) both run it; it is here, with no React in it, so that one test proves the timing.
//
// `read` gives the list, or null when it could not be read (then `onUnread` is told and nothing else happens).
// `known` is the list as the screen has it now. Returns what stops the poll.
export type Watch = {
  read: () => Promise<SourceView[] | null>;
  known: () => readonly SourceView[] | null;
  onSources: (sources: SourceView[]) => void;
  onEnded: (source: SourceView) => void;
  onRead?: () => void;
  onUnread?: () => void;
  intervalMs?: number;
};

// The sources that were on their way in `before` (being uploaded or read) and are done, failed or stuck in `now`.
export function ended(before: readonly SourceView[] | null, now: readonly SourceView[]) {
  return now.filter((one) => {
    const was = before?.find(({ id }) => id === one.id);
    return (
      was !== undefined &&
      isPending(was) &&
      (one.status === "done" || one.status === "failed" || one.status === "stalled")
    );
  });
}

export function watchSources(watch: Watch): () => void {
  let running = false;
  const timer = setInterval(async () => {
    if (running) return; // a slow answer is not asked over
    running = true;
    try {
      const sources = await watch.read();
      if (sources === null) {
        watch.onUnread?.();
        return;
      }
      watch.onRead?.();
      for (const one of ended(watch.known(), sources)) watch.onEnded(one);
      watch.onSources(sources);
    } finally {
      running = false;
    }
  }, watch.intervalMs ?? POLL_MS);
  return () => clearInterval(timer);
}
