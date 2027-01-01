import { describe, expect, it } from "vitest";
import {
  initial,
  isRunning,
  keyFor,
  parseInterviewEvent,
  reduce,
  stageOf,
  type InterviewTurn,
} from "./state";

const BIZ = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d";
const replied = (turn: number): InterviewTurn => ({
  turn,
  owner_text: `a${turn}`,
  state: "replied",
  reply: "q",
  asked: "location.city",
  changes: [],
  nones: [],
  suggestions: 0,
  suggestions_later: false,
  refused: 0,
  left_out: [],
});

describe("the setup chat's reducer", () => {
  it("a send shows the text, grows the question, and ends once with the stored turn", () => {
    let state = reduce(initial(BIZ, []), { type: "type", text: "a1" });
    state = reduce(state, { type: "send", chat: BIZ, key: "k1", text: "a1" });
    expect(state.draft).toBe("");
    expect(isRunning(state)).toBe(true);
    state = reduce(state, {
      type: "event",
      chat: BIZ,
      key: "k1",
      event: { type: "partial", text: "באיזו" },
    });
    expect(state.pending?.partial).toBe("באיזו");
    expect(state.announcement).toBeNull();
    state = reduce(state, {
      type: "event",
      chat: BIZ,
      key: "k1",
      event: { type: "done", turn: replied(1) },
    });
    expect(state.pending).toBeNull();
    expect(state.turns).toEqual([replied(1)]);
    expect(state.announcement?.n).toBe(1);
  });

  // T224: `recorded` is a stage of the running turn, never an ending: the turn stays pending, the screen reader is
  // told nothing here, and the stored turn still ends it.
  it("`recorded` moves the stage and keeps the turn running; it never ends it", () => {
    let state = reduce(initial(BIZ, []), { type: "send", chat: BIZ, key: "k1", text: "a1" });
    expect(state.pending?.recorded).toBeNull();
    const counts = {
      type: "recorded",
      changes: 2,
      nones: 1,
      suggestions: 0,
      suggestions_later: false,
      refused: 0,
      left_out: [],
      confirmations: 0,
    } as const;
    state = reduce(state, { type: "event", chat: BIZ, key: "k1", event: counts });
    expect(state.pending?.recorded).toEqual(counts);
    expect(isRunning(state)).toBe(true);
    expect(state.turns).toEqual([]);
    expect(state.announcement).toBeNull();
    // The question grows after it, and the stage is kept.
    state = reduce(state, {
      type: "event",
      chat: BIZ,
      key: "k1",
      event: { type: "partial", text: "באיזו" },
    });
    expect(state.pending).toMatchObject({ partial: "באיזו", recorded: counts });
    state = reduce(state, {
      type: "event",
      chat: BIZ,
      key: "k1",
      event: { type: "done", turn: replied(1) },
    });
    expect(state.pending).toBeNull();
    expect(state.announcement?.n).toBe(1);
  });

  it("a recorded event of another send, or with no send, changes nothing; a failed turn has no stage left", () => {
    const counts = {
      type: "recorded",
      changes: 1,
      nones: 0,
      suggestions: 0,
      suggestions_later: false,
      refused: 0,
      left_out: [],
      confirmations: 0,
    } as const;
    const idle = initial(BIZ, []);
    expect(reduce(idle, { type: "event", chat: BIZ, key: "k1", event: counts })).toBe(idle);
    let state = reduce(idle, { type: "send", chat: BIZ, key: "k1", text: "a1" });
    const other = reduce(state, { type: "event", chat: BIZ, key: "k0", event: counts });
    expect(other).toBe(state);
    state = reduce(state, { type: "event", chat: BIZ, key: "k1", event: counts });
    state = reduce(state, {
      type: "event",
      chat: BIZ,
      key: "k1",
      event: {
        type: "failed",
        turn: {
          turn: 1,
          owner_text: "a1",
          state: "failed",
          failure_code: "model_error",
        } as InterviewTurn,
      },
    });
    expect(state.pending).toBeNull();
    expect(state.turns[0]?.state).toBe("failed");
  });

  it("a read after an undo while a send runs leaves the send alone, and the send still ends with its turn", () => {
    let state = reduce(initial(BIZ, [replied(1)]), {
      type: "send",
      chat: BIZ,
      key: "k2",
      text: "a2",
    });
    // The undo's read comes back before the turn is stored: it holds only the first turn.
    state = reduce(state, { type: "refreshed", turns: [{ ...replied(1), reply: "undone" }] });
    expect(state.pending?.key).toBe("k2");
    expect(state.notice).toBeNull();
    state = reduce(state, {
      type: "event",
      chat: BIZ,
      key: "k2",
      event: { type: "done", turn: replied(2) },
    });
    expect(state.turns.map((turn) => turn.turn)).toEqual([1, 2]);
    expect(state.notice).toBeNull();
    // With nothing running, a read is taken as it is.
    expect(reduce(state, { type: "refreshed", turns: [replied(1)] }).turns).toEqual([replied(1)]);
  });

  it("a reply refused after a sentence was shown is replaced by the fallback on done", () => {
    let state = reduce(initial(BIZ, [replied(1)]), {
      type: "send",
      chat: BIZ,
      key: "k2",
      text: "a2",
    });
    state = reduce(state, {
      type: "event",
      chat: BIZ,
      key: "k2",
      event: { type: "partial", text: "נרשם פן." },
    });
    expect(state.pending?.partial).toBe("נרשם פן.");
    const refused: InterviewTurn = { ...replied(2), reply: null, fallback: "ungrounded" };
    state = reduce(state, {
      type: "event",
      chat: BIZ,
      key: "k2",
      event: { type: "done", turn: refused },
    });
    expect(state.pending).toBeNull();
    expect(state.turns.at(-1)).toEqual(refused);
  });

  it("drops what belongs to another send", () => {
    const sent = reduce(initial(BIZ, []), { type: "send", chat: BIZ, key: "k1", text: "a1" });
    const other = reduce(sent, {
      type: "event",
      chat: BIZ,
      key: "k0",
      event: { type: "partial", text: "x" },
    });
    expect(other).toBe(sent);
  });

  it("a refusal keeps the text: back in an empty composer, with its key when the API may have it", () => {
    let state = reduce(initial(BIZ, []), { type: "type", text: "a1" });
    state = reduce(state, { type: "send", chat: BIZ, key: "k1", text: "a1" });
    state = reduce(state, {
      type: "refused",
      chat: BIZ,
      key: "k1",
      refusal: "unavailable",
      reuse: true,
    });
    expect(state.draft).toBe("a1");
    expect(state.notice).toMatchObject({ kind: "refusal", restored: true, key: "k1" });
    expect(keyFor(state, "a1", () => "fresh")).toBe("k1");
    expect(keyFor(state, "other", () => "fresh")).toBe("fresh");
  });

  it("a broken stream whose read finds no new turn is a refusal that keeps the text and the key", () => {
    let state = reduce(initial(BIZ, [replied(1)]), {
      type: "send",
      chat: BIZ,
      key: "k2",
      text: "a2",
    });
    state = reduce(state, { type: "broken", chat: BIZ, key: "k2" });
    expect(state.notice).toEqual({ kind: "lost" });
    state = reduce(state, { type: "read", chat: BIZ, key: "k2", turns: [replied(1)] });
    expect(state.notice).toMatchObject({ kind: "refusal", refusal: "unavailable", reuse: true });
    expect(state.draft).toBe("a2");
  });

  it("a read of a turn that was running ends it, and is announced", () => {
    const running = { ...replied(1), state: "running" as const, reply: null };
    const state = reduce(initial(BIZ, [running]), {
      type: "read",
      chat: BIZ,
      key: null,
      turns: [replied(1)],
    });
    expect(isRunning(state)).toBe(false);
    expect(state.announcement?.turn).toEqual(replied(1));
  });
});

describe("the interview's events", () => {
  it("include `recorded`, with its four counts", () => {
    const body = { type: "recorded", changes: 2, nones: 0, suggestions: 1, refused: 0 };
    expect(parseInterviewEvent("recorded", JSON.stringify(body))).toEqual(body);
    expect(parseInterviewEvent("recorded", '{"type":"recorded","changes":2}')).toBeNull();
    expect(
      parseInterviewEvent(
        "recorded",
        '{"type":"recorded","changes":-1,"nones":0,"suggestions":0,"refused":0}',
      ),
    ).toBeNull();
    expect(
      parseInterviewEvent(
        "recorded",
        '{"type":"recorded","changes":"2","nones":0,"suggestions":0,"refused":0}',
      ),
    ).toBeNull();
    expect(parseInterviewEvent("partial", JSON.stringify(body))).toBeNull();
  });

  it("take `confirmations` when present and do not need it (the API leaves it out at 0)", () => {
    const counts = { type: "recorded", changes: 0, nones: 0, suggestions: 0, refused: 0 };
    const withOne = { ...counts, confirmations: 1 };
    expect(parseInterviewEvent("recorded", JSON.stringify(counts))).toEqual(counts);
    expect(parseInterviewEvent("recorded", JSON.stringify(withOne))).toEqual(withOne);
    for (const bad of [-1, "1", 1.5, null]) {
      expect(
        parseInterviewEvent("recorded", JSON.stringify({ ...counts, confirmations: bad })),
      ).toBeNull();
    }
  });

  it("say a confirmation in the stage only when nothing else was recorded", () => {
    const base = { type: "recorded", changes: 0, nones: 0, suggestions: 0, refused: 0 } as const;
    expect(stageOf(base).key).toBe("nothing");
    expect(stageOf({ ...base, confirmations: 0 }).key).toBe("nothing");
    expect(stageOf({ ...base, confirmations: 1 }).key).toBe("confirmed");
    expect(stageOf({ ...base, changes: 2, confirmations: 1 })).toEqual({
      key: "recorded",
      count: 2,
    });
  });

  it("say no recorded line for an answer to an offer that confirmed nothing (U1)", () => {
    const base = { type: "recorded", changes: 0, nones: 0, suggestions: 0, refused: 0 } as const;
    // a "no", or a "yes" code refused: not "nothing found to record"
    expect(stageOf(base, true).key).toBe("none");
    expect(stageOf({ ...base, confirmations: 1 }, true).key).toBe("confirmed");
    expect(stageOf({ ...base, changes: 1 }, true).key).toBe("recorded");
    expect(stageOf(base, false).key).toBe("nothing");
    expect(stageOf(base).key).toBe("nothing");
  });

  it("are the contract's, else nothing", () => {
    expect(parseInterviewEvent("partial", '{"type":"partial","text":"x"}')).toEqual({
      type: "partial",
      text: "x",
    });
    expect(
      parseInterviewEvent("done", JSON.stringify({ type: "done", turn: replied(2) })),
    ).toMatchObject({ type: "done" });
    expect(parseInterviewEvent("done", '{"type":"done","turn":{"turn":1}}')).toBeNull();
    expect(parseInterviewEvent("action", '{"type":"action"}')).toBeNull();
    expect(parseInterviewEvent("partial", "not json")).toBeNull();
    expect(parseInterviewEvent("partial", '{"type":"done","text":"x"}')).toBeNull();
  });
});
