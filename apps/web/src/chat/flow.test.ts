import { afterEach, describe, expect, it, vi } from "vitest";
import {
  browserClock,
  FIRST_READ_MS,
  FOLLOW_LIMIT_MS,
  READ_EVERY_MS,
  followChat,
  sendMessage,
  type FlowDeps,
  type ReadResult,
} from "./flow";
import { INITIAL, isRunning, keyFor, reduce, type Action, type State } from "./state";
import type { SendOutcome } from "./client";
import type { ChatEvent, TurnView } from "./sse";

const CHAT = { id: "c1", version: 1, greeting: "שלום" };
const reply = (turn: number, text = "תשובה"): TurnView => ({
  turn,
  customer_text: `q${turn}`,
  state: "replied",
  reply: {
    outcome: "answered",
    parts: [{ type: "text", text }],
    facts: [],
    dropped_facts: 0,
    held_back: 0,
  },
  actions: [],
  facts_used: [],
});
const running = (turn: number) =>
  ({ turn, customer_text: `q${turn}`, state: "running" }) as TurnView;

// A fake clock: sleeping moves the clock, so a long wait takes no time, and the sleeps are recorded.
function harness(options: {
  reads?: (ReadResult | Error)[];
  stream?: (onEvent: (event: ChatEvent) => void) => Promise<SendOutcome> | SendOutcome;
}) {
  let state: State = reduce(INITIAL, { type: "open", chat: CHAT, turns: [] });
  const actions: Action[] = [];
  let at = 0;
  const sleeps: number[] = [];
  const reads = [...(options.reads ?? [])];
  const streams: { afterTurn?: number }[] = [];
  const read = vi.fn(async (): Promise<ReadResult> => {
    const next = reads.length > 1 ? reads.shift()! : reads[0]!;
    if (next instanceof Error) throw next;
    return next;
  });
  // The page's own actions ("open") go to the same reducer.
  const dispatch = (action: Action) => {
    actions.push(action);
    state = reduce(state, action);
  };
  const deps: FlowDeps = {
    dispatch,
    read,
    stream: async (streamed) => {
      streams.push(streamed);
      return options.stream!(streamed.onEvent);
    },
    clock: {
      now: () => at,
      sleep: async (ms) => {
        sleeps.push(ms);
        at += ms;
      },
    },
  };
  return {
    deps,
    dispatch,
    read,
    sleeps,
    streams,
    actions,
    state: () => state,
    signal: new AbortController().signal,
  };
}
const ok = (turns: TurnView[], running = false): ReadResult => ({ status: "ok", turns, running });
const URL_ = "/x";

describe("followChat: reading the chat again until the turn is stored", () => {
  it("waits, then reads at an interval, and stops when the turn is no longer running", async () => {
    const h = harness({ reads: [ok([running(1)], true), ok([running(1)], true), ok([reply(1)])] });
    await followChat(h.deps, { chat: "c1", key: null, signal: h.signal });
    expect(h.sleeps).toEqual([FIRST_READ_MS, READ_EVERY_MS, READ_EVERY_MS]);
    expect(h.read).toHaveBeenCalledTimes(3);
  });

  it("keeps trying through failed reads, and ends the moment one works", async () => {
    const h = harness({
      reads: [new Error("network"), { status: "error" }, { status: "unavailable" }, ok([reply(1)])],
    });
    h.dispatch({ type: "open", chat: CHAT, turns: [running(1)] });
    await followChat(h.deps, { chat: "c1", key: null, signal: h.signal });
    expect(h.read).toHaveBeenCalledTimes(4);
    expect(isRunning(h.state())).toBe(false);
    expect(h.actions.some((a) => a.type === "readFailed")).toBe(false);
  });

  it("goes on past 120 seconds, the time a dead turn takes to read as interrupted, before it gives up", async () => {
    expect(FOLLOW_LIMIT_MS).toBeGreaterThan(120_000);
    const h = harness({ reads: [ok([running(1)], true)] });
    h.dispatch({ type: "open", chat: CHAT, turns: [running(1)] });
    await followChat(h.deps, { chat: "c1", key: null, signal: h.signal });
    expect(h.sleeps.reduce((sum, ms) => sum + ms, 0)).toBeGreaterThan(120_000);
    expect(h.actions.at(-1)).toEqual({ type: "giveUp", chat: "c1", key: null });
    expect(h.state().notice).toEqual({ kind: "stillRunning" });
  });

  it("says the reads failed, not that the turn is running, when the limit comes while they fail", async () => {
    const h = harness({ reads: [{ status: "error" }] });
    h.dispatch({ type: "open", chat: CHAT, turns: [running(1)] });
    await followChat(h.deps, { chat: "c1", key: null, signal: h.signal });
    expect(h.state().notice).toEqual({ kind: "readFailed" });
  });

  it("stops at once when the chat is not found, with the chat gone", async () => {
    const h = harness({ reads: [{ status: "not_found" }] });
    h.dispatch({ type: "open", chat: CHAT, turns: [running(1)] });
    await followChat(h.deps, { chat: "c1", key: null, signal: h.signal });
    expect(h.read).toHaveBeenCalledTimes(1);
    expect(h.actions.at(-1)).toMatchObject({ type: "refused", refusal: "gone" });
  });

  it("does nothing more once the signal is aborted (a new chat, a left page)", async () => {
    const h = harness({ reads: [ok([running(1)], true)] });
    const controller = new AbortController();
    h.deps.clock.sleep = async () => controller.abort();
    await followChat(h.deps, { chat: "c1", key: null, signal: controller.signal });
    expect(h.read).not.toHaveBeenCalled();
    expect(h.actions).toEqual([]);
  });

  it("can start with no wait (a refusal because another turn runs)", async () => {
    const h = harness({ reads: [ok([reply(1)])] });
    h.dispatch({ type: "open", chat: CHAT, turns: [running(1)] });
    await followChat(h.deps, { chat: "c1", key: null, signal: h.signal, firstMs: 0 });
    expect(h.sleeps).toEqual([0]);
  });
});

describe("sendMessage", () => {
  const send = (h: ReturnType<typeof harness>, text = "q1", key = "k1") =>
    sendMessage(h.deps, { chat: "c1", key, text, url: URL_, signal: h.signal });

  it("sends, shows the events, and ends with the stored turn: no read is needed", async () => {
    const h = harness({
      stream: (onEvent) => {
        onEvent({ type: "partial", text: "ש" });
        onEvent({ type: "done", turn: reply(1) });
        return { kind: "ended" };
      },
    });
    await send(h);
    expect(h.state().turns).toHaveLength(1);
    expect(h.state().pending).toBeNull();
    expect(h.read).not.toHaveBeenCalled();
  });

  it("hands the newest shown turn to the stream when given, and nothing when not (T235)", async () => {
    const h = harness({ stream: () => ({ kind: "ended" }) });
    await sendMessage(h.deps, {
      chat: "c1",
      key: "k1",
      text: "כן",
      url: URL_,
      signal: h.signal,
      afterTurn: 2,
    });
    await send(h);
    expect(h.streams[0]).toHaveProperty("afterTurn", 2);
    expect(h.streams[1]).not.toHaveProperty("afterTurn");
  });

  it("after a broken stream, reads through failures and shows the reply once it is stored, with no notice left", async () => {
    const h = harness({
      stream: (onEvent) => {
        onEvent({ type: "partial", text: "ש" });
        return { kind: "broken" };
      },
      reads: [{ status: "error" }, ok([running(1)], true), ok([reply(1, "הנה")])],
    });
    await send(h);
    expect(h.state().turns[0]?.state).toBe("replied");
    expect(h.state().notice).toBeNull();
    expect(h.state().announcement).toMatchObject({ n: 1, text: "הנה" });
  });

  it("after a broken stream where the API never got the message: keeps it, and a second try uses the same key", async () => {
    const h = harness({ stream: () => ({ kind: "broken" }), reads: [ok([])] });
    await send(h, "אבוד", "k7");
    const state = h.state();
    expect(state.notice).toMatchObject({ kind: "refusal", text: "אבוד", key: "k7", reuse: true });
    expect(keyFor(state, "אבוד", () => "fresh")).toBe("k7");
  });

  it.each([
    ["api_unreachable", true],
    ["upstream_error", true],
    [null, true],
    ["conversation_full", false],
    ["receptionist_busy", false],
    ["unauthenticated", false],
  ])(
    "a refusal with the code %s keeps the message, and its key is reused: %s",
    async (code, reuse) => {
      const h = harness({ stream: () => ({ kind: "refused", code }) });
      await send(h, "שלי", "k8");
      expect(h.state().notice).toMatchObject({ kind: "refusal", text: "שלי", key: "k8", reuse });
      expect(h.read).not.toHaveBeenCalled();
    },
  );

  it("when another turn of the chat runs, reads at once and waits for it, keeping the message", async () => {
    const h = harness({
      stream: () => ({ kind: "refused", code: "turn_in_progress" }),
      reads: [ok([running(1)], true), ok([reply(1, "של אחרת")])],
    });
    await send(h, "שלי");
    expect(h.sleeps[0]).toBe(0);
    expect(h.state().turns[0]?.reply?.parts[0]).toMatchObject({ text: "של אחרת" });
    expect(h.state().notice).toMatchObject({ kind: "refusal", text: "שלי" });
  });

  it("does nothing after the stream when the page has left the chat", async () => {
    const controller = new AbortController();
    const h = harness({
      stream: () => {
        controller.abort();
        return { kind: "broken" };
      },
      reads: [ok([])],
    });
    await sendMessage(h.deps, {
      chat: "c1",
      key: "k1",
      text: "x",
      url: URL_,
      signal: controller.signal,
    });
    expect(h.read).not.toHaveBeenCalled();
    expect(h.actions.filter((a) => a.type !== "send")).toEqual([]);
  });

  it("opening another chat while a stream runs: the old stream's late end never reaches the new chat", async () => {
    let finish!: () => void;
    const late = new Promise<void>((resolve) => (finish = resolve));
    const h = harness({
      stream: async (onEvent) => {
        await late;
        onEvent({ type: "done", turn: reply(1, "120 מהגרסה הישנה") });
        return { kind: "ended" };
      },
    });
    const old = send(h, "שאלה ישנה", "kOld");
    h.dispatch({ type: "open", chat: { id: "c2", version: 2, greeting: "היי" }, turns: [] });
    h.deps.dispatch({ type: "send", chat: "c2", key: "kNew", text: "שאלה חדשה" });
    finish();
    await old;
    expect(h.state().chat?.id).toBe("c2");
    expect(h.state().turns).toEqual([]);
    expect(h.state().pending).toMatchObject({ key: "kNew", text: "שאלה חדשה" });
  });
});

describe("browserClock", () => {
  afterEach(() => vi.useRealTimers());

  it("sleeps for the time given, and not a moment less", async () => {
    vi.useFakeTimers();
    let woke = false;
    void browserClock.sleep(1000, new AbortController().signal).then(() => (woke = true));
    await vi.advanceTimersByTimeAsync(999);
    expect(woke).toBe(false);
    await vi.advanceTimersByTimeAsync(1);
    expect(woke).toBe(true);
  });

  it("wakes at once when the signal is aborted, or already was", async () => {
    vi.useFakeTimers();
    const controller = new AbortController();
    const sleeping = browserClock.sleep(60_000, controller.signal);
    controller.abort();
    await sleeping;
    await browserClock.sleep(60_000, controller.signal);
    expect(vi.getTimerCount()).toBe(0);
  });
});
