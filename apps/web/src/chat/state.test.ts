import { describe, expect, it } from "vitest";
import { INITIAL, isRunning, reduce, type Action, type State } from "./state";
import type { TurnView } from "./sse";

const CHAT = { id: "c1", version: 2, greeting: "שלום" };
const reply = (turn: number, text: string, over: Partial<TurnView> = {}): TurnView => ({
  turn,
  customer_text: `q${turn}`,
  state: "replied",
  reply: { outcome: "answered", parts: [{ type: "text", text }], facts: [], dropped_facts: 0 },
  actions: [],
  facts_used: [],
  ...over,
});
const failed = (turn: number, code: TurnView["failure_code"] = "model_overloaded"): TurnView => ({
  turn,
  customer_text: `q${turn}`,
  state: "failed",
  failure_code: code,
  actions: [],
  facts_used: [],
});
const run = (actions: Action[], from: State = INITIAL) => actions.reduce(reduce, from);
const open = (turns: TurnView[] = []): Action => ({ type: "open", chat: CHAT, turns });
const send = (text = "q1", key = "k1"): Action => ({ type: "send", key, text });

describe("a send that is answered", () => {
  it("shows the text grow, collects the actions, and ends with the stored turn and one announcement", () => {
    const action = { tool: "take_message", version: 1, result: "message_taken", repeat: false };
    const mid = run([
      open(),
      send(),
      { type: "event", event: { type: "partial", text: "ש" } },
      { type: "event", event: { type: "partial", text: "שלום" } },
      { type: "event", event: { type: "action", action: action as never } },
    ]);
    expect(mid.pending).toMatchObject({ partial: "שלום", actions: [action] });
    expect(mid.announcement).toBeNull();
    expect(isRunning(mid)).toBe(true);

    const end = reduce(mid, { type: "event", event: { type: "done", turn: reply(1, "שלום לך") } });
    expect(end.pending).toBeNull();
    expect(end.turns).toHaveLength(1);
    expect(end.announcement).toEqual({ n: 1, kind: "reply", text: "שלום לך" });
    expect(isRunning(end)).toBe(false);
  });

  it("leaves the composer alone when what is sent (a choice, a retry) is not what it holds", () => {
    const state = run([open(), { type: "type", text: "מחצית משפט" }, send("תשובה מוכנה")]);
    expect(state.draft).toBe("מחצית משפט");
  });

  it("clears the composer when it sends, and counts each announcement", () => {
    const state = run([open(), { type: "type", text: "שלום" }, send("שלום")]);
    expect(state.draft).toBe("");
    const two = run(
      [
        { type: "event", event: { type: "done", turn: reply(1, "אותו דבר") } },
        send("עוד", "k2"),
        { type: "event", event: { type: "done", turn: reply(2, "אותו דבר") } },
      ],
      state,
    );
    expect(two.announcement).toEqual({ n: 2, kind: "reply", text: "אותו דבר" });
  });

  it("ignores events when no send is waiting", () => {
    const state = run([open(), { type: "event", event: { type: "partial", text: "x" } }]);
    expect(state.pending).toBeNull();
  });
});

describe("a send that ends failed", () => {
  it("keeps the turn, says it once, and gives the text back to an empty composer", () => {
    const state = run([
      open(),
      send("שאלה"),
      { type: "event", event: { type: "failed", turn: failed(1) } },
    ]);
    expect(state.turns[0]!.state).toBe("failed");
    expect(state.draft).toBe("שאלה");
    expect(state.announcement).toEqual({ n: 1, kind: "failed", code: "model_overloaded" });
  });

  it("does not overwrite what was typed in the meantime", () => {
    const state = run([
      open(),
      send("שאלה"),
      { type: "type", text: "משהו אחר" },
      { type: "event", event: { type: "failed", turn: failed(1) } },
    ]);
    expect(state.draft).toBe("משהו אחר");
  });
});

describe("a send that is refused", () => {
  it("stores nothing, keeps the text, and names the refusal", () => {
    const state = run([open(), send("שאלה"), { type: "refused", refusal: "full" }]);
    expect(state.turns).toEqual([]);
    expect(state.pending).toBeNull();
    expect(state.draft).toBe("שאלה");
    expect(state.notice).toEqual({ kind: "refusal", refusal: "full" });
  });

  it("clears the refusal at the next send", () => {
    const state = run([open(), send(), { type: "refused", refusal: "busy" }, send("שוב", "k2")]);
    expect(state.notice).toBeNull();
  });
});

describe("a broken stream and a reload", () => {
  it("keeps waiting while the chat says a turn is running, and ends when it is stored", () => {
    const broken = run([
      open(),
      send("q1"),
      { type: "event", event: { type: "partial", text: "ש" } },
      { type: "broken" },
    ]);
    expect(broken.notice).toEqual({ kind: "lost" });
    expect(isRunning(broken)).toBe(true);

    const still = reduce(broken, {
      type: "read",
      turns: [{ turn: 1, customer_text: "q1", state: "running" } as TurnView],
    });
    expect(isRunning(still)).toBe(true);
    expect(still.announcement).toBeNull();

    const end = reduce(still, { type: "read", turns: [reply(1, "הנה התשובה")] });
    expect(isRunning(end)).toBe(false);
    expect(end.notice).toBeNull();
    expect(end.announcement).toEqual({ n: 1, kind: "reply", text: "הנה התשובה" });
  });

  it("puts the text back when the message never reached the API", () => {
    const state = run([open(), send("אבוד"), { type: "broken" }, { type: "read", turns: [] }]);
    expect(state.pending).toBeNull();
    expect(state.draft).toBe("אבוד");
    expect(state.notice).toEqual({ kind: "refusal", refusal: "unavailable" });
  });

  it("ends a chat opened with a running turn the same way, and announces its reply", () => {
    const running = { turn: 1, customer_text: "q1", state: "running" } as TurnView;
    const loaded = run([open([running])]);
    expect(isRunning(loaded)).toBe(true);
    const end = reduce(loaded, { type: "read", turns: [reply(1, "x")] });
    expect(end.announcement).toMatchObject({ kind: "reply", text: "x" });
  });

  it("does not announce a read that finds nothing new", () => {
    const state = run([open([reply(1, "x")]), { type: "read", turns: [reply(1, "x")] }]);
    expect(state.announcement).toBeNull();
  });

  it("says when a read failed and when it gave up waiting", () => {
    expect(run([open(), { type: "readFailed" }]).notice).toEqual({ kind: "readFailed" });
    expect(run([open(), { type: "giveUp" }]).notice).toEqual({ kind: "stillRunning" });
  });
});

describe("opening a chat", () => {
  it("starts from nothing, whatever the page held before", () => {
    const state = run([open([reply(1, "x")]), send("y"), { type: "type", text: "z" }, open()]);
    expect(state).toEqual({ ...INITIAL, chat: CHAT });
  });
});
