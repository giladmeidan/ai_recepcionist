import type { RunDetail } from "../api/simulation";

// While a run is going on, the screen reads it again every 3 seconds (a scenario takes seconds). It lives here, with no
// React in it, so that one test proves the timing: a slow answer is not asked over, the poll stops itself when the run is
// no longer `running` (finished or stalled), and the function it returns stops it when the screen goes away.
export const POLL_MS = 3000;
// Reads that fail in a row before the screen says it cannot refresh (one dropped answer is not news).
export const MISSES_BEFORE_SAYING = 3;

export type Ended = "finished" | "stalled";

// How a run that is no longer going ended, for the live region: a stalled run is not a finished one.
export const endedAs = (state: RunDetail["run"]["state"]): Ended | null =>
  state === "finished" || state === "stalled" ? state : null;

export const cannotRefresh = (misses: number): boolean => misses >= MISSES_BEFORE_SAYING;

export type RunWatch<Read extends { detail: RunDetail }> = {
  read: () => Promise<Read | null>;
  onRead: (read: Read) => void;
  // The poll could not read (no answer): nothing changes on the screen, the next tick asks again.
  onUnread?: () => void;
  intervalMs?: number;
};

export function watchRun<Read extends { detail: RunDetail }>(watch: RunWatch<Read>): () => void {
  let busy = false;
  let stopped = false;
  const timer = setInterval(async () => {
    if (busy || stopped) return;
    busy = true;
    try {
      const read = await watch.read();
      if (stopped) return;
      if (read === null) {
        watch.onUnread?.();
        return;
      }
      watch.onRead(read);
      if (read.detail.run.state !== "running") {
        stopped = true;
        clearInterval(timer);
      }
    } finally {
      busy = false;
    }
  }, watch.intervalMs ?? POLL_MS);
  return () => {
    stopped = true;
    clearInterval(timer);
  };
}
