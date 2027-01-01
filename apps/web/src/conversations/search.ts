// The search of "שיחות" (T367): the words go to the page's own route in a POST body, after a short pause in typing, one
// question at a time: a newer one aborts the older. The screen's redraw asks for what is shown again, every page of it, and
// changes it at once, so nothing flickers; if that fails the last answer stays. A 401, or sign-out, ends the asking. The
// words are held here and in the box only: never in an address, a log or storage. No React, so one test proves the timing.
import type { InboxRow } from "../api/conversations";
import { SEARCH_PAUSE_MS, type InboxFilter } from "./constants";
import { CALL_TIMEOUT_MS, onSignOut } from "./poller";

type Answer = { rows: InboxRow[]; next: string | null };

// `off`: nothing is typed, the list is the page's own. `rows` under `searching` are the answer to the words before (never
// another tab's); under `failed` there are none.
export type Search =
  | { status: "off" }
  | (Answer & {
      status: "searching" | "found" | "failed" | "signedOut";
      query: string;
      filter: InboxFilter;
      // The next page ("עוד לקוחות"): being asked, or could not be.
      more: "idle" | "asking" | "failed";
    });

export type Searcher = {
  type: (typed: string, filter: InboxFilter) => void;
  more: () => Promise<void>;
  // The screen drew itself again.
  again: () => Promise<void>;
  stop: () => void;
};

type Deps = { fetch?: typeof fetch; page?: Document; Channel?: typeof BroadcastChannel };

const toAnswer = (body: unknown): Answer | null => {
  const { rows, next_cursor: next } = (body ?? {}) as { rows?: unknown; next_cursor?: unknown };
  if (!Array.isArray(rows) || (next !== null && typeof next !== "string")) return null;
  return { rows: rows as InboxRow[], next };
};

// Each customer once, in the order first met: pages asked one after another may overlap when she wrote in between.
const once = (rows: InboxRow[]) => [...new Map(rows.map((row) => [row.contact_id, row])).values()];

export function customerSearch(
  options: { url: string; onChange: (search: Search) => void },
  deps: Deps = {},
): Searcher {
  let query = "";
  let filter: InboxFilter = "all";
  let state: Search = { status: "off" };
  // How many pages of the answer are shown.
  let pages = 1;
  let pause: ReturnType<typeof setTimeout> | null = null;
  let inFlight: AbortController | null = null;
  let stopped = false;
  let signedOut = false;

  function set(next: Search) {
    state = next;
    options.onChange(next);
  }
  const put = (
    status: Exclude<Search["status"], "off">,
    { rows, next }: Answer,
    more: "idle" | "asking" | "failed" = "idle",
  ) => set({ status, query, filter, more, rows, next });

  function cancel() {
    if (pause !== null) clearTimeout(pause);
    pause = null;
    inFlight?.abort();
    inFlight = null;
  }

  async function one(cursor: string | null, call: AbortController) {
    const timer = setTimeout(() => call.abort(), CALL_TIMEOUT_MS);
    try {
      const response = await (deps.fetch ?? fetch)(options.url, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ query, filter, cursor }),
        cache: "no-store",
        redirect: "manual",
        signal: call.signal,
      });
      if (response.status === 401) return "signedOut";
      return response.status === 200 ? toAnswer(await response.json()) : null;
    } catch {
      return null;
    } finally {
      clearTimeout(timer);
    }
  }

  // Up to `count` pages from `cursor`. Undefined: a newer question took this one's place, and nothing is done with it.
  async function read(cursor: string | null, count: number) {
    const call = new AbortController();
    inFlight = call;
    let rows: InboxRow[] = [];
    let next = cursor;
    let got = 0;
    do {
      const answer = await one(next, call);
      if (inFlight !== call) return undefined;
      if (answer === null || answer === "signedOut") {
        inFlight = null;
        return answer;
      }
      rows = [...rows, ...answer.rows];
      next = answer.next;
      got += 1;
    } while (got < count && next !== null);
    inFlight = null;
    return { rows: once(rows), next, got };
  }

  // Signed out: nothing more is asked, and what is shown says so. `rows`: what may stay under the words typed, never
  // those of the words before.
  function end(rows: InboxRow[] = []) {
    signedOut = true;
    stop();
    if (query !== "") put("signedOut", { rows, next: null });
  }
  const signedOutByAnswer = () => end(state.status === "found" ? state.rows : []);

  // The first page of new words or a new tab, and a redraw's pages.
  async function ask() {
    const answer = await read(null, pages);
    if (answer === undefined) return;
    if (answer === "signedOut") return signedOutByAnswer();
    if (answer !== null) {
      pages = answer.got;
      return put("found", { rows: answer.rows, next: answer.next });
    }
    // A redraw that failed keeps the last answer; new words that failed have none.
    if (state.status !== "found") put("failed", { rows: [], next: null });
  }

  function stop() {
    if (stopped) return;
    stopped = true;
    cancel();
    forgetSignOut();
  }
  const forgetSignOut = onSignOut(() => end(), deps);

  return {
    type(typed, tab) {
      const words = typed.trim();
      if (words === query && tab === filter) return;
      const sameTab = tab === filter;
      query = words;
      filter = tab;
      cancel();
      if (words === "") return set({ status: "off" });
      if (signedOut) return end();
      if (stopped) return;
      const before = sameTab && state.status !== "off" ? state.rows : [];
      put("searching", { rows: before, next: null });
      pages = 1;
      pause = setTimeout(
        () => {
          pause = null;
          void ask();
        },
        sameTab ? SEARCH_PAUSE_MS : 0,
      );
    },
    async more() {
      if (stopped || state.status !== "found" || state.next === null) return;
      if (state.more === "asking") return;
      // The person's question is newer than a redraw's.
      cancel();
      const shown = state;
      put("found", shown, "asking");
      const answer = await read(shown.next, 1);
      if (answer === undefined) return;
      if (answer === "signedOut") return signedOutByAnswer();
      if (answer === null) return put("found", shown, "failed");
      pages += 1;
      put("found", { rows: once([...shown.rows, ...answer.rows]), next: answer.next });
    },
    async again() {
      if (stopped || query === "" || pause !== null || inFlight !== null) return;
      await ask();
    },
    stop,
  };
}
