import { describe, expect, it } from "vitest";
import {
  controlsOf,
  deliveryTone,
  deliveryWord,
  kindWord,
  NON_TEXT_MARKER,
  reasonWord,
  timeline,
  whatSaid,
  WINDOW_CLOSED_MARKER,
} from "./view";
import { chosenChat, conversationsPath, parseQuery } from "./params";

describe("who sees which control", () => {
  const chat = (over = {}) => ({ paused: true, window_open: true, live: true, ...over });

  it("a paused chat with an open window: the box and the way back, never the take-over", () => {
    expect(controlsOf(chat(), true)).toEqual({
      reply: true,
      windowClosedNotice: false,
      resume: true,
      takeOver: false,
    });
  });

  it("a paused chat with a closed window: the notice and the way back, no box", () => {
    expect(controlsOf(chat({ window_open: false }), true)).toEqual({
      reply: false,
      windowClosedNotice: true,
      resume: true,
      takeOver: false,
    });
  });

  it("an active chat of hers with an open window offers the take-over; a closed window, a chat that is over or given back, none", () => {
    expect(controlsOf(chat({ paused: false }), true).takeOver).toBe(true);
    expect(controlsOf(chat({ paused: false, window_open: false }), true).takeOver).toBe(false);
    expect(controlsOf(chat({ paused: false, live: false }), true).takeOver).toBe(false);
  });

  it("a person who may not write is offered nothing, whatever the chat", () => {
    for (const paused of [true, false]) {
      for (const window_open of [true, false]) {
        expect(controlsOf(chat({ paused, window_open }), false)).toEqual({
          reply: false,
          windowClosedNotice: false,
          resume: false,
          takeOver: false,
        });
      }
    }
  });
});

describe("the transcript", () => {
  it("puts the team's words among the turns by time, the turn first at the same instant", () => {
    const turn = (n: number, at: string) => ({ turn: n, at }) as never;
    const reply = (id: string, at: string) => ({ id, created_at: at }) as never;
    const entries = timeline({
      turns: [turn(1, "2026-12-17T10:00:00Z"), turn(2, "2026-12-17T10:05:00Z")],
      staff_replies: [reply("a", "2026-12-17T10:05:00Z"), reply("b", "2026-12-17T10:02:00Z")],
    });
    expect(entries.map((e) => (e.kind === "turn" ? `t${e.turn.turn}` : e.reply.id))).toEqual([
      "t1",
      "b",
      "t2",
      "a",
    ]);
  });

  it("knows the two fixed lines of the log, whole, and nothing that only contains them", () => {
    expect(whatSaid(NON_TEXT_MARKER)).toBe("non_text");
    expect(whatSaid(WINDOW_CLOSED_MARKER)).toBe("late");
    expect(whatSaid(`${NON_TEXT_MARKER} hi`)).toBe("text");
    expect(whatSaid("שלום")).toBe("text");
  });

  it("words a delivery by its status, the window's stop apart, and never shows an error code", () => {
    expect(deliveryWord({ delivery_status: "sent", delivery_error_code: null })).toBe("sent");
    expect(
      deliveryWord({ delivery_status: "failed", delivery_error_code: "window_closed_at_send" }),
    ).toBe("windowClosedAtSend");
    expect(deliveryWord({ delivery_status: "failed", delivery_error_code: "131047" })).toBe(
      "failed",
    );
    expect(deliveryTone("failed")).toBe("danger");
    expect(deliveryTone("unknown")).toBe("warning");
    expect(deliveryTone("queued")).toBe("neutral");
  });

  it("has words for the kinds and reasons it knows and a general one for the rest", () => {
    expect(kindWord("audio")).toBe("audio");
    expect(kindWord("sticker")).toBe("other");
    expect(kindWord(null)).toBe("other");
    expect(reasonWord("owner_took_over")).toBe("owner_took_over");
    expect(reasonWord("from_the_future")).toBe("other");
  });
});

describe("the address", () => {
  const CHAT = "55555555-5555-4555-8555-555555555555";

  it("takes the filter, the cursor and the chat it knows and ignores the rest", () => {
    expect(parseQuery({ filter: "paused", cursor: "abc_-1", chat: CHAT.toUpperCase() })).toEqual({
      filter: "paused",
      cursor: "abc_-1",
      chat: CHAT,
    });
    expect(parseQuery({ filter: "everything", cursor: "a b/c", chat: "../../x" })).toEqual({
      filter: "all",
      cursor: null,
      chat: null,
    });
    expect(parseQuery({ filter: ["paused"], cursor: ["a"] })).toEqual({
      filter: "all",
      cursor: null,
      chat: null,
    });
  });

  it("writes only what is not the default", () => {
    const business = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d";
    expect(conversationsPath(business)).toBe(`/businesses/${business}/conversations`);
    expect(conversationsPath(business, { filter: "all" })).toBe(
      `/businesses/${business}/conversations`,
    );
    expect(conversationsPath(business, { filter: "unanswered", cursor: "c", chat: CHAT })).toBe(
      `/businesses/${business}/conversations?filter=unanswered&cursor=c&chat=${CHAT}`,
    );
  });

  it("opens the chat the address names, else the first row", () => {
    expect(chosenChat([{ conversation_id: "a" }, { conversation_id: "b" }], null)).toBe("a");
    expect(chosenChat([{ conversation_id: "a" }], "z")).toBe("z");
    expect(chosenChat([], null)).toBeNull();
  });
});
