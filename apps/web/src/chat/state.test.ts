import { describe, expect, it } from "vitest";
import { INITIAL, isClosed, isRunning, keyFor, reduce, type Action, type State } from "./state";
import type { TurnView } from "./sse";

const CHAT = { id: "c1", version: 2, greeting: "שלום" };
const OTHER = { id: "c2", version: 3, greeting: "היי" };
const reply = (turn: number, text: string, over: Partial<TurnView> = {}): TurnView => ({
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
const running = (turn: number, text = `q${turn}`) =>
  ({ turn, customer_text: text, state: "running" }) as TurnView;
const run = (actions: Action[], from: State = INITIAL) => actions.reduce(reduce, from);
const open = (turns: TurnView[] = [], chat = CHAT): Action => ({ type: "open", chat, turns });
const send = (text = "q1", key = "k1", chat = CHAT.id): Action => ({
  type: "send",
  chat,
  key,
  text,
});
const done = (turn: TurnView, key = "k1", chat = CHAT.id): Action => ({
  type: "event",
  chat,
  key,
  event: { type: "done", turn },
});
const partial = (text: string, key = "k1", chat = CHAT.id): Action => ({
  type: "event",
  chat,
  key,
  event: { type: "partial", text },
});
const refused = (
  refusal: Parameters<typeof reduce>[1] extends infer A
    ? A extends { type: "refused"; refusal: infer R }
      ? R
      : never
    : never,
  reuse = false,
  key: string | null = "k1",
): Action => ({ type: "refused", chat: CHAT.id, key, refusal, reuse });
const broken = (key = "k1"): Action => ({ type: "broken", chat: CHAT.id, key });
const read = (turns: TurnView[], key: string | null = "k1", chat = CHAT.id): Action => ({
  type: "read",
  chat,
  key,
  turns,
});

describe("a send that is answered", () => {
  it("shows the text grow, collects the actions, and ends with the stored turn and one announcement", () => {
    const action = { tool: "take_message", version: 1, result: "message_taken", repeat: false };
    const mid = run([
      open(),
      send(),
      partial("ש"),
      partial("שלום"),
      {
        type: "event",
        chat: CHAT.id,
        key: "k1",
        event: { type: "action", action: action as never },
      },
    ]);
    expect(mid.pending).toMatchObject({ partial: "שלום", actions: [action] });
    expect(mid.announcement).toBeNull();
    expect(isRunning(mid)).toBe(true);

    const end = reduce(mid, done(reply(1, "שלום לך", { actions: [action as never] })));
    expect(end.pending).toBeNull();
    expect(end.turns).toHaveLength(1);
    // What the reader of a screen hears is the action first, then the reply.
    expect(end.announcement).toEqual({
      n: 1,
      kind: "reply",
      text: "שלום לך",
      actions: ["message_taken"],
    });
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
      [done(reply(1, "אותו דבר")), send("עוד", "k2"), done(reply(2, "אותו דבר"), "k2")],
      state,
    );
    expect(two.announcement).toMatchObject({ n: 2, kind: "reply", text: "אותו דבר" });
  });

  it("ignores events when no send is waiting", () => {
    const state = run([open(), partial("x")]);
    expect(state.pending).toBeNull();
  });
});

describe("a send that ends failed", () => {
  it("keeps the turn and says it once; the composer stays empty, the text is on the retry", () => {
    const state = run([
      open(),
      send("שאלה"),
      { type: "event", chat: CHAT.id, key: "k1", event: { type: "failed", turn: failed(1) } },
    ]);
    expect(state.turns[0]!.state).toBe("failed");
    expect(state.draft).toBe("");
    expect(state.announcement).toEqual({ n: 1, kind: "failed", code: "model_overloaded" });
  });

  it("does not touch what was typed in the meantime", () => {
    const state = run([
      open(),
      send("שאלה"),
      { type: "type", text: "משהו אחר" },
      { type: "event", chat: CHAT.id, key: "k1", event: { type: "failed", turn: failed(1) } },
    ]);
    expect(state.draft).toBe("משהו אחר");
  });
});

describe("a send that is refused", () => {
  it("stores nothing, and keeps the message with its text and its key", () => {
    const state = run([open(), send("שאלה"), refused("overloaded")]);
    expect(state.turns).toEqual([]);
    expect(state.pending).toBeNull();
    expect(state.notice).toEqual({
      kind: "refusal",
      refusal: "overloaded",
      text: "שאלה",
      key: "k1",
      reuse: false,
      restored: true,
    });
    // The composer was empty, so the text goes back into it.
    expect(state.draft).toBe("שאלה");
  });

  it("never overwrites what the person typed while it was on its way; the text stays on the notice", () => {
    const state = run([
      open(),
      send("A first message"),
      { type: "type", text: "B" },
      refused("unavailable"),
    ]);
    expect(state.draft).toBe("B");
    expect(state.notice).toMatchObject({
      kind: "refusal",
      text: "A first message",
      restored: false,
    });
  });

  it("clears the refusal at the next send", () => {
    const state = run([open(), send(), refused("busy"), send("שוב", "k2")]);
    expect(state.notice).toBeNull();
  });

  it("is closed while the chat is full or gone, and not for the others", () => {
    for (const kind of ["full", "gone"] as const) {
      expect(isClosed(run([open(), send(), refused(kind)]))).toBe(true);
    }
    for (const kind of ["busy", "overloaded", "unavailable", "invalidText"] as const) {
      expect(isClosed(run([open(), send(), refused(kind)]))).toBe(false);
    }
    expect(isClosed(INITIAL)).toBe(false);
  });
});

describe("which key a send uses", () => {
  const fresh = () => "fresh";

  it("reuses the key of a message that may have been stored, only for the same text", () => {
    const unclear = run([open(), send("שאלה", "k9"), refused("unavailable", true, "k9")]);
    expect(keyFor(unclear, "שאלה", fresh)).toBe("k9");
    expect(keyFor(unclear, "שאלה אחרת", fresh)).toBe("fresh");
  });

  it("makes a new key when the API refused before it stored anything", () => {
    const sure = run([open(), send("שאלה", "k9"), refused("overloaded", false, "k9")]);
    expect(keyFor(sure, "שאלה", fresh)).toBe("fresh");
  });

  it("makes a new key for a failed turn's retry and for any send with no refusal in front of it", () => {
    expect(keyFor(run([open(), send(), done(failed(1))]), "q1", fresh)).toBe("fresh");
    expect(keyFor(run([open()]), "x", fresh)).toBe("fresh");
  });

  it("forgets the key once another message was sent", () => {
    const state = run([
      open(),
      send("שאלה", "k9"),
      refused("unavailable", true, "k9"),
      send("אחרת", "k10"),
      done(reply(1, "x"), "k10"),
    ]);
    expect(keyFor(state, "שאלה", fresh)).toBe("fresh");
  });
});

describe("a stale answer from another send or another chat is dropped", () => {
  it("drops a late done of the old chat after a new one was opened", () => {
    const state = run([
      open(),
      send("old q", "kOld"),
      open([], OTHER),
      send("new q", "kNew", OTHER.id),
      done(reply(1, "120 from v1", { customer_text: "old q" }), "kOld", CHAT.id),
    ]);
    expect(state.chat).toEqual(OTHER);
    expect(state.turns).toEqual([]);
    expect(state.pending).toMatchObject({ key: "kNew", text: "new q", partial: "" });
    const end = reduce(
      state,
      done(reply(1, "140 from v2", { customer_text: "new q" }), "kNew", OTHER.id),
    );
    expect(end.turns).toHaveLength(1);
    expect(end.turns[0]!.reply!.parts[0]).toMatchObject({ text: "140 from v2" });
  });

  it.each<[string, Action]>([
    ["a partial", partial("x", "kOld", CHAT.id)],
    ["a refusal", { type: "refused", chat: CHAT.id, key: "kOld", refusal: "full", reuse: false }],
    ["a break", { type: "broken", chat: CHAT.id, key: "kOld" }],
    ["a read", read([reply(1, "x")], "kOld", CHAT.id)],
    ["a failed read", { type: "readFailed", chat: CHAT.id, key: "kOld" }],
    ["a give up", { type: "giveUp", chat: CHAT.id, key: "kOld" }],
  ])("drops %s of a chat that is no longer open", (_name, stale) => {
    const state = run([open(), send("a", "kOld"), open([], OTHER), send("b", "kNew", OTHER.id)]);
    expect(reduce(state, stale)).toEqual(state);
  });

  it("drops what carries the key of a send that has ended, in the same chat", () => {
    const state = run([open(), send("a", "k1"), done(reply(1, "x"), "k1"), send("b", "k2")]);
    for (const stale of [
      partial("late", "k1"),
      broken("k1"),
      refused("full", false, "k1"),
      read([reply(1, "x")], "k1"),
    ]) {
      expect(reduce(state, stale)).toEqual(state);
    }
  });
});

describe("a broken stream and a reload", () => {
  it("keeps waiting while the chat says a turn is running, keeps the text shown so far, and ends when it is stored", () => {
    const broken1 = run([open(), send("q1"), partial("ש"), broken()]);
    expect(broken1.notice).toEqual({ kind: "lost" });
    expect(isRunning(broken1)).toBe(true);
    expect(broken1.pending!.partial).toBe("ש");

    const still = reduce(broken1, read([running(1)]));
    expect(isRunning(still)).toBe(true);
    expect(still.pending!.partial).toBe("ש");
    expect(still.announcement).toBeNull();

    const end = reduce(still, read([reply(1, "הנה התשובה")]));
    expect(isRunning(end)).toBe(false);
    expect(end.notice).toBeNull();
    expect(end.announcement).toMatchObject({ n: 1, kind: "reply", text: "הנה התשובה" });
  });

  it("keeps the message, with its key, when it never reached the API: the same key is safe if it did after all", () => {
    const state = run([open(), send("אבוד", "k5"), broken("k5"), read([], "k5")]);
    expect(state.pending).toBeNull();
    expect(state.draft).toBe("אבוד");
    expect(state.notice).toEqual({
      kind: "refusal",
      refusal: "unavailable",
      text: "אבוד",
      key: "k5",
      reuse: true,
      restored: true,
    });
    expect(keyFor(state, "אבוד", () => "fresh")).toBe("k5");
  });

  it("ends a chat opened with a running turn the same way, and announces its reply", () => {
    const loaded = run([open([running(1)])]);
    expect(isRunning(loaded)).toBe(true);
    const end = reduce(loaded, read([reply(1, "x")], null));
    expect(end.announcement).toMatchObject({ kind: "reply", text: "x" });
  });

  it("does not announce a read that finds nothing new", () => {
    const state = run([open([reply(1, "x")]), read([reply(1, "x")], null)]);
    expect(state.announcement).toBeNull();
  });

  it("says when a read failed and when it gave up waiting, for the send that waits", () => {
    const waiting = run([open(), send(), broken()]);
    expect(reduce(waiting, { type: "readFailed", chat: CHAT.id, key: "k1" }).notice).toEqual({
      kind: "readFailed",
    });
    expect(reduce(waiting, { type: "giveUp", chat: CHAT.id, key: "k1" }).notice).toEqual({
      kind: "stillRunning",
    });
    // After a reload there is no send; the chat id is all that is checked.
    const reloaded = run([open([running(1)])]);
    expect(reduce(reloaded, { type: "readFailed", chat: CHAT.id, key: null }).notice).toEqual({
      kind: "readFailed",
    });
  });

  it("when another tab's turn is still running, the refused message stays, and it can go once she has answered", () => {
    const state = run([
      open(),
      send("שלי", "k1"),
      refused("busy"),
      read([running(1, "של מישהו אחר")], null),
    ]);
    expect(isRunning(state)).toBe(true);
    expect(state.notice).toMatchObject({ kind: "refusal", refusal: "busy", text: "שלי" });
    const end = reduce(state, read([reply(1, "ענתה", { customer_text: "של מישהו אחר" })], null));
    expect(isRunning(end)).toBe(false);
    // The message is still there to send; the words no longer say she is busy.
    expect(end.notice).toMatchObject({ kind: "refusal", refusal: "unavailable", text: "שלי" });
    expect(end.announcement).toMatchObject({ kind: "reply", text: "ענתה" });
  });

  it("says the chat is gone when it is not found, keeping the message", () => {
    const state = run([open(), send("שלי"), broken(), refused("gone", false, "k1")]);
    expect(isClosed(state)).toBe(true);
    expect(state.draft).toBe("שלי");
  });
});

describe("checking again", () => {
  it("clears the notice that offered it, and only that one", () => {
    const stuck = run([open(), send(), broken(), { type: "giveUp", chat: CHAT.id, key: "k1" }]);
    expect(reduce(stuck, { type: "checking", chat: CHAT.id }).notice).toBeNull();
    const refusedState = run([open(), send(), refused("busy")]);
    expect(reduce(refusedState, { type: "checking", chat: CHAT.id }).notice).toBe(
      refusedState.notice,
    );
    expect(reduce(stuck, { type: "checking", chat: "other" })).toBe(stuck);
  });
});

describe("opening a chat", () => {
  it("starts from nothing, whatever the page held before, except what is typed", () => {
    const state = run([
      open([reply(1, "x")]),
      send("y"),
      refused("full"),
      { type: "type", text: "z" },
      open(),
    ]);
    expect(state).toEqual({ ...INITIAL, chat: CHAT, draft: "z" });
  });

  it("keeps the text of a full chat for the new one", () => {
    const state = run([open(), send("ההודעה ה-41"), refused("full"), open([], OTHER)]);
    expect(state.draft).toBe("ההודעה ה-41");
    expect(state.notice).toBeNull();
    expect(isClosed(state)).toBe(false);
  });
});
