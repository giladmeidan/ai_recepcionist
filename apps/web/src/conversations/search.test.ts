// The search of "שיחות" (T367): asked after a pause in typing, one question at a time, asked again by the screen's redraw
// without losing what is shown. Fake timers, a fake page and a fake fetch.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { InboxRow } from "../api/conversations";
import { SEARCH_PAUSE_MS } from "./constants";
import { announceSignOut, CALL_TIMEOUT_MS } from "./poller";
import { customerSearch, type Search } from "./search";

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

const row = (id: string) => ({ contact_id: id, conversation_id: `chat-${id}` }) as InboxRow;
const page = (ids: string[], next: string | null = null) =>
  Response.json({ rows: ids.map(row), next_cursor: next });
const tick = (ms: number) => vi.advanceTimersByTimeAsync(ms);

type Asked = { query: string; filter: string; cursor: string | null };

function start(reply: (asked: Asked, call: number, signal: AbortSignal) => Promise<Response>) {
  const listeners = new Map<string, () => void>();
  const doc = {
    addEventListener: (type: string, listener: () => void) => listeners.set(type, listener),
    removeEventListener: (type: string) => listeners.delete(type),
    dispatchEvent: (event: Event) => {
      listeners.get(event.type)?.();
      return true;
    },
  } as unknown as Document;
  const asked: Asked[] = [];
  const signals: AbortSignal[] = [];
  const fetcher = vi.fn((_url: string, init: RequestInit) => {
    const body = JSON.parse(init.body as string) as Asked;
    asked.push(body);
    signals.push(init.signal!);
    return reply(body, asked.length, init.signal!);
  });
  let state: Search = { status: "off" };
  const seen: Search[] = [];
  const search = customerSearch(
    {
      url: "/search",
      onChange: (next) => {
        state = next;
        seen.push(next);
      },
    },
    { fetch: fetcher as unknown as typeof fetch, page: doc, Channel: undefined },
  );
  const ids = () => (state.status === "off" ? null : state.rows.map((r) => r.contact_id));
  return {
    search,
    asked,
    signals,
    fetcher,
    seen,
    ids,
    doc,
    get state() {
      return state;
    },
  };
}
const hang = (_asked: Asked, _call: number, signal: AbortSignal) =>
  new Promise<Response>((_resolve, reject) => {
    signal.addEventListener("abort", () => reject(new Error("aborted")));
  });

describe("customerSearch", () => {
  it("asks once, after a pause in typing, with the words trimmed, in a POST body and nowhere else", async () => {
    const s = start(async () => page(["a"]));
    s.search.type("דנ", "all");
    await tick(SEARCH_PAUSE_MS - 1);
    s.search.type("  דנה ", "all");
    expect(s.state.status).toBe("searching");
    await tick(SEARCH_PAUSE_MS - 1);
    expect(s.fetcher).not.toHaveBeenCalled();
    await tick(1);
    expect(s.asked).toEqual([{ query: "דנה", filter: "all", cursor: null }]);
    expect(s.fetcher).toHaveBeenCalledWith(
      "/search",
      expect.objectContaining({
        method: "POST",
        headers: { "content-type": "application/json" },
        cache: "no-store",
        redirect: "manual",
      }),
    );
    expect(s.state).toMatchObject({ status: "found", query: "דנה", filter: "all", next: null });
    expect(s.ids()).toEqual(["a"]);
    // The same words again (a space more) are not a new question.
    s.search.type("דנה  ", "all");
    await tick(SEARCH_PAUSE_MS);
    expect(s.asked).toHaveLength(1);
  });

  it("aborts the older question for a newer one, whose answer alone counts", async () => {
    const s = start((asked, call, signal) =>
      call === 1 ? hang(asked, call, signal) : Promise.resolve(page(["b"])),
    );
    s.search.type("א", "all");
    await tick(SEARCH_PAUSE_MS);
    s.search.type("אב", "all");
    expect(s.signals[0]!.aborted).toBe(true);
    await tick(SEARCH_PAUSE_MS);
    expect(s.ids()).toEqual(["b"]);
    expect(s.seen.filter((x) => x.status === "failed")).toEqual([]);
  });

  it("is off, asks nothing and forgets the answer when the words are cleared", async () => {
    const s = start(async () => page(["a"]));
    s.search.type("א", "all");
    await tick(SEARCH_PAUSE_MS);
    s.search.type("   ", "all");
    expect(s.state).toEqual({ status: "off" });
    await s.search.again();
    await tick(SEARCH_PAUSE_MS);
    expect(s.asked).toHaveLength(1);
  });

  it("asks the chosen tab at once, and shows nothing of the tab before", async () => {
    const s = start(async (asked) => page([asked.filter]));
    s.search.type("א", "blocked");
    await tick(SEARCH_PAUSE_MS);
    s.search.type("א", "all");
    expect(s.state).toMatchObject({ status: "searching", filter: "all", rows: [] });
    await tick(0);
    expect(s.ids()).toEqual(["all"]);
  });

  it("keeps the rows of the words before while new words are asked, and not when that fails", async () => {
    let fail = false;
    const s = start(async () => (fail ? new Response("", { status: 503 }) : page(["a"])));
    s.search.type("א", "all");
    await tick(SEARCH_PAUSE_MS);
    fail = true;
    s.search.type("אב", "all");
    expect(s.state).toMatchObject({ status: "searching", next: null });
    expect(s.ids()).toEqual(["a"]);
    await tick(SEARCH_PAUSE_MS);
    expect(s.state).toMatchObject({ status: "failed", rows: [] });
    // The screen's next redraw tries again.
    fail = false;
    await s.search.again();
    expect(s.state.status).toBe("found");
  });

  it("adds the next page on 'more', and a redraw re-asks every page shown, changing it at once", async () => {
    let newest: string[] = [];
    const s = start(async (asked) =>
      asked.cursor === null ? page([...newest, "a", "b"], "c2") : page(["b", "c"]),
    );
    s.search.type("א", "all");
    await tick(SEARCH_PAUSE_MS);
    await s.search.more();
    expect(s.asked[1]).toEqual({ query: "א", filter: "all", cursor: "c2" });
    expect(s.ids()).toEqual(["a", "b", "c"]);

    newest = ["new"];
    const before = s.seen.length;
    await s.search.again();
    expect(s.asked.slice(2).map((a) => a.cursor)).toEqual([null, "c2"]);
    expect(s.ids()).toEqual(["new", "a", "b", "c"]);
    // One change, and never an empty or a shorter list on the way.
    expect(s.seen.slice(before)).toHaveLength(1);
  });

  it("keeps the last answer when a re-ask fails", async () => {
    let fail = false;
    const s = start(async () => {
      if (fail) throw new Error("no network");
      return page(["a"], "c2");
    });
    s.search.type("א", "all");
    await tick(SEARCH_PAUSE_MS);
    fail = true;
    await s.search.again();
    expect(s.state).toMatchObject({ status: "found", next: "c2" });
    expect(s.ids()).toEqual(["a"]);
  });

  it("says when 'more' failed, keeps the rows and can be asked again", async () => {
    let fail = true;
    const s = start(async (asked) => {
      if (asked.cursor === null) return page(["a"], "c2");
      return fail ? new Response("", { status: 503 }) : page(["b"]);
    });
    s.search.type("א", "all");
    await tick(SEARCH_PAUSE_MS);
    await s.search.more();
    expect(s.state).toMatchObject({ status: "found", more: "failed", next: "c2" });
    expect(s.ids()).toEqual(["a"]);
    fail = false;
    await s.search.more();
    expect(s.state).toMatchObject({ more: "idle", next: null });
    expect(s.ids()).toEqual(["a", "b"]);
  });

  it("does not let a redraw cut off a question in flight", async () => {
    const s = start((asked, call, signal) =>
      asked.cursor === null ? Promise.resolve(page(["a"], "c2")) : hang(asked, call, signal),
    );
    s.search.type("א", "all");
    await s.search.again(); // still waiting for the pause
    expect(s.asked).toHaveLength(0);
    await tick(SEARCH_PAUSE_MS);
    void s.search.more();
    await s.search.again();
    expect(s.asked).toHaveLength(2);
    expect(s.signals[1]!.aborted).toBe(false);
  });

  it("gives up on a call with no answer", async () => {
    const s = start(hang);
    s.search.type("א", "all");
    await tick(SEARCH_PAUSE_MS + CALL_TIMEOUT_MS);
    expect(s.state.status).toBe("failed");
  });

  it("stops asking on a 401 and says so", async () => {
    const s = start(async () => new Response("", { status: 401 }));
    s.search.type("א", "all");
    await tick(SEARCH_PAUSE_MS);
    expect(s.state.status).toBe("signedOut");
    await s.search.again();
    s.search.type("אב", "all");
    await tick(SEARCH_PAUSE_MS);
    expect(s.state.status).toBe("signedOut");
    expect(s.asked).toHaveLength(1);
  });

  it("stops, aborting the call, when sign-out is pressed, and no longer says it is searching", async () => {
    const s = start(hang);
    s.search.type("א", "all");
    await tick(SEARCH_PAUSE_MS);
    announceSignOut(s.doc, undefined);
    expect(s.signals[0]!.aborted).toBe(true);
    expect(s.state).toMatchObject({ status: "signedOut", rows: [], next: null });
    await s.search.again();
    expect(s.asked).toHaveLength(1);
  });

  it("shows no rows of the words before to who types after sign-out", async () => {
    const s = start(async () => page(["a"], "c2"));
    s.search.type("dana", "all");
    await tick(SEARCH_PAUSE_MS);
    announceSignOut(s.doc, undefined);
    expect(s.state).toMatchObject({ status: "signedOut", rows: [], next: null });
    s.search.type("noa", "all");
    await tick(SEARCH_PAUSE_MS);
    expect(s.state).toMatchObject({ status: "signedOut", query: "noa", rows: [] });
    s.search.type("", "all");
    expect(s.state).toEqual({ status: "off" });
    expect(s.asked).toHaveLength(1);
  });

  it("keeps a found answer when its redraw meets a 401, and drops the words before's", async () => {
    let status = 200;
    const s = start(async () =>
      status === 200 ? page(["a"], "c2") : new Response("", { status }),
    );
    s.search.type("א", "all");
    await tick(SEARCH_PAUSE_MS);
    status = 401;
    await s.search.again();
    expect(s.state).toMatchObject({ status: "signedOut", next: null });
    expect(s.ids()).toEqual(["a"]);

    status = 200;
    const later = start(async () => (status === 200 ? page(["a"]) : new Response("", { status })));
    later.search.type("א", "all");
    await tick(SEARCH_PAUSE_MS);
    status = 401;
    later.search.type("אב", "all");
    await tick(SEARCH_PAUSE_MS);
    expect(later.state).toMatchObject({ status: "signedOut", rows: [] });
  });
});
