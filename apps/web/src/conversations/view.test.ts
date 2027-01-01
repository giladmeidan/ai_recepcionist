import { describe, expect, it } from "vitest";
import type { InboxDetail, InboxRow } from "../api/conversations";
import {
  controlsOf,
  countsOf,
  deliveryTone,
  deliveryWord,
  headerControl,
  pausedShown,
  kindWord,
  longNumber,
  lastActivity,
  latestHandoff,
  namesGiven,
  blockReasonWord,
  blockWho,
  isWaiting,
  nextStep,
  NON_TEXT_MARKER,
  reasonWord,
  servicesNamed,
  timeline,
  whatSaid,
  WINDOW_CLOSED_MARKER,
} from "./view";
import { conversationsPath, parseQuery } from "./params";

describe("a number only a manager can search (T367)", () => {
  it.each(["76543", "052-987-6543", "+972 52 987 6543", "(052) 9876543", "\u202a05298\u202c"])(
    "%s is five digits or more",
    (typed) => expect(longNumber(typed)).toBe(true),
  );
  it.each(["6543", "+ (65) 43", "Noa 76543", "76543.", "", "\u0667\u0666\u0665\u0664\u0663"])(
    "%s is not",
    (typed) => expect(longNumber(typed)).toBe(false),
  );
});

describe("who sees which control", () => {
  const chat = (over = {}) => ({
    paused: true,
    window_open: true,
    live: true,
    blocked: false,
    ...over,
  });

  it("a paused chat with an open window: the box and the way back, never the take-over", () => {
    expect(controlsOf(chat(), true)).toEqual({
      reply: true,
      windowClosedNotice: false,
      blockedNotice: false,
      resume: true,
      takeOver: false,
    });
  });

  it("a paused chat with a closed window: the notice and the way back, no box", () => {
    expect(controlsOf(chat({ window_open: false }), true)).toEqual({
      reply: false,
      windowClosedNotice: true,
      blockedNotice: false,
      resume: true,
      takeOver: false,
    });
  });

  it("a blocked contact is written to by no one: no box, no take-over, the notice in their place; giving the chat back still works", () => {
    // And no way back to the receptionist while she is blocked: the block is what the chat says (U1).
    expect(controlsOf(chat({ blocked: true }), true)).toEqual({
      reply: false,
      windowClosedNotice: false,
      blockedNotice: true,
      resume: false,
      takeOver: false,
    });
    expect(pausedShown({ paused: true, blocked: true })).toBe(false);
    expect(pausedShown({ paused: true, blocked: false })).toBe(true);
    expect(pausedShown({ paused: false, blocked: false })).toBe(false);
    expect(controlsOf(chat({ blocked: true, paused: false }), true)).toMatchObject({
      reply: false,
      blockedNotice: true,
      resume: false,
      takeOver: false,
    });
    expect(controlsOf(chat({ blocked: true, window_open: false }), true).windowClosedNotice).toBe(
      false,
    );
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
          blockedNotice: false,
          resume: false,
          takeOver: false,
        });
      }
    }
    expect(controlsOf(chat({ blocked: true }), false).blockedNotice).toBe(false);
  });
});

describe("the transcript", () => {
  it("puts the team's words among the turns by time, the turn first at the same instant", () => {
    const turn = (n: number, at: string) => ({ turn: n, at }) as never;
    const reply = (id: string, at: string) => ({ id, created_at: at }) as never;
    const entries = timeline({
      turns: [turn(1, "2026-12-17T10:00:00Z"), turn(2, "2026-12-17T10:05:00Z")],
      staff_replies: [reply("a", "2026-12-17T10:05:00Z"), reply("b", "2026-12-17T10:02:00Z")],
      held_messages: [],
      newest_chat: true,
    });
    expect(
      entries.map((e) =>
        e.kind === "turn" ? `t${e.turn.turn}` : e.kind === "staff" ? e.reply.id : "",
      ),
    ).toEqual(["t1", "b", "t2", "a"]);
  });

  it("puts a message she sent while blocked among the lines by time, after the others at the same instant (T321)", () => {
    const held = (id: string, at: string) => ({ id, at, kind: "text", text: id }) as never;
    const entries = timeline({
      turns: [{ turn: 1, at: "2026-12-17T10:00:00Z" } as never],
      staff_replies: [{ id: "a", created_at: "2026-12-17T10:05:00Z" } as never],
      held_messages: [held("h2", "2026-12-17T10:05:00Z"), held("h1", "2026-12-17T10:01:00Z")],
      newest_chat: true,
    });
    expect(
      entries.map((e) =>
        e.kind === "turn" ? "turn" : e.kind === "staff" ? e.reply.id : e.message.id,
      ),
    ).toEqual(["turn", "h1", "a", "h2"]);
    // An older chat of hers does not end with what she wrote after it (R2).
    const older = timeline({
      turns: [{ turn: 1, at: "2026-12-01T10:00:00Z" } as never],
      staff_replies: [],
      held_messages: [held("h1", "2026-12-10T10:01:00Z")],
      newest_chat: false,
    });
    expect(older.map((e) => e.kind)).toEqual(["turn"]);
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
    expect(
      deliveryWord({ delivery_status: "failed", delivery_error_code: "contact_blocked_at_send" }),
    ).toBe("contactBlockedAtSend");
    // Only a failed one: the code means nothing on a reply that went out.
    expect(
      deliveryWord({ delivery_status: "sent", delivery_error_code: "contact_blocked_at_send" }),
    ).toBe("sent");
    expect(deliveryTone("contactBlockedAtSend")).toBe("danger");
    expect(deliveryTone("failed")).toBe("danger");
    expect(deliveryTone("unknown")).toBe("warning");
    expect(deliveryTone("queued")).toBe("neutral");
  });

  it("words a block's reason by its four codes and says who did it without a name (T321)", () => {
    for (const code of ["spam", "abuse", "not_a_customer", "other"]) {
      expect(blockReasonWord(code)).toBe(code);
    }
    expect(blockReasonWord(null)).toBeNull();
    expect(blockReasonWord("free text from nowhere")).toBeNull();
    expect(blockWho(true)).toBe("you");
    expect(blockWho(false)).toBe("other");
    expect(blockWho(null)).toBe("other");
  });

  it("has words for the kinds and reasons it knows and a general one for the rest", () => {
    expect(kindWord("audio")).toBe("audio");
    expect(kindWord("sticker")).toBe("other");
    expect(kindWord(null)).toBe("other");
    expect(reasonWord("owner_took_over")).toBe("owner_took_over");
    expect(reasonWord("receptionist_failed")).toBe("receptionist_failed");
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
    expect(parseQuery({ filter: "blocked" }).filter).toBe("blocked");
    expect(conversationsPath("0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d", { filter: "blocked" })).toBe(
      "/businesses/0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d/conversations?filter=blocked",
    );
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
});

// ---- T325: what the details panel and the chat's header read ---------------------------------------------------------
describe("the details panel's readings (T325)", () => {
  const base = {
    contact_id: "c1",
    started_at: "2026-12-17T10:00:00Z",
    turns: [] as InboxDetail["turns"],
    staff_replies: [] as InboxDetail["staff_replies"],
    bookings: [] as InboxDetail["bookings"],
    messages_taken: [] as InboxDetail["messages_taken"],
    leads: [] as InboxDetail["leads"],
    customer_name: null as string | null,
    handoffs: [] as InboxDetail["handoffs"],
    other_chats: [] as InboxDetail["other_chats"],
  };
  const booking = (name: string, service: string) =>
    ({ customer_name: name, service_name: service }) as InboxDetail["bookings"][number];
  const lead = (name: string, service: string | null) =>
    ({ customer_name: name, service_name: service }) as InboxDetail["leads"][number];

  it("the last activity is the newest turn or staff reply, else when the chat started", () => {
    expect(lastActivity(base)).toBe("2026-12-17T10:00:00Z");
    expect(
      lastActivity({
        ...base,
        turns: [{ at: "2026-12-17T10:05:00Z" }] as InboxDetail["turns"],
        staff_replies: [{ created_at: "2026-12-17T10:07:00Z" }] as InboxDetail["staff_replies"],
      }),
    ).toBe("2026-12-17T10:07:00Z");
  });

  it("names and services come only from what she gave, once each, never empty", () => {
    const detail = {
      ...base,
      bookings: [booking("דנה", "צבע"), booking(" דנה ", "צבע")],
      messages_taken: [{ customer_name: "" }] as InboxDetail["messages_taken"],
      leads: [lead("דנה לוי", null), lead("דנה לוי", "תספורת")],
    };
    expect(namesGiven(detail)).toEqual(["דנה", "דנה לוי"]);
    expect(servicesNamed(detail)).toEqual(["צבע", "תספורת"]);
    expect(namesGiven(base)).toEqual([]);
    // The header's name, the newest over all her chats, comes first, even when this chat holds none (T367).
    expect(namesGiven({ ...base, customer_name: "נועה" })).toEqual(["נועה"]);
    expect(namesGiven({ ...detail, customer_name: "דנה לוי" })).toEqual(["דנה לוי", "דנה"]);
  });

  it("the counts are the list row's when her row is on the page, else what the chat holds", () => {
    const counts = {
      chats: 4,
      bookings: 2,
      messages_taken: 0,
      leads: 0,
      handoffs: 1,
      unanswered: 3,
      failed_turns: 0,
      refused_tools: 0,
    };
    expect(countsOf(base, [{ contact_id: "c1", counts } as InboxRow])).toBe(counts);
    const fallback = countsOf(
      {
        ...base,
        bookings: [booking("a", "b")],
        turns: [
          { state: "failed", failure_code: "model_timeout" },
          { state: "failed", failure_code: "paused" },
        ] as InboxDetail["turns"],
      },
      [{ contact_id: "other", counts } as InboxRow],
    );
    expect(fallback).toMatchObject({ chats: 1, bookings: 1, failed_turns: 1, unanswered: 0 });
  });

  it("the latest handoff is the newest by time", () => {
    expect(latestHandoff([])).toBeNull();
    expect(
      latestHandoff([
        { id: "a", created_at: "2026-12-17T10:05:00Z" },
        { id: "b", created_at: "2026-12-17T10:09:00Z" },
        { id: "c", created_at: "2026-12-17T10:01:00Z" },
      ])?.id,
    ).toBe("b");
  });

  it("the next step follows the chat's state and who reads it", () => {
    const chat = {
      paused: false,
      window_open: true,
      live: true,
      resumed: false,
      outcome: "paused" as const,
    };
    expect(nextStep({ ...chat, paused: true }, true)).toBe("answerThenResume");
    expect(nextStep({ ...chat, paused: true, window_open: false }, true)).toBe(
      "windowClosedResume",
    );
    expect(nextStep({ ...chat, paused: true }, false)).toBe("waitingForTeam");
    expect(nextStep(chat, true)).toBe("canTakeOver");
    expect(nextStep(chat, false)).toBe("receptionistAnswers");
    expect(nextStep({ ...chat, window_open: false }, true)).toBe("receptionistAnswers");
    expect(nextStep({ ...chat, resumed: true }, true)).toBe("resumed");
    expect(nextStep({ ...chat, live: false }, true)).toBe("over");
  });

  it("an answered chat is no longer said to wait for an answer (T360)", () => {
    const chat = { paused: true, window_open: true, live: true, resumed: false };
    const answered = { ...chat, outcome: "staff_answered" as const };
    expect(nextStep(answered, true)).toBe("answered");
    expect(nextStep(answered, false)).toBe("answeredViewer");
    expect(nextStep({ ...answered, window_open: false }, true)).toBe("windowClosedResume");
    expect(isWaiting(answered)).toBe(false);
    expect(isWaiting({ paused: true, outcome: "paused" })).toBe(true);
    expect(isWaiting({ paused: false, outcome: "handed_off" })).toBe(false);
  });

  it("the header has one control at most, the same as the controls allow", () => {
    for (const paused of [true, false]) {
      for (const window_open of [true, false]) {
        for (const live of [true, false]) {
          for (const manage of [true, false]) {
            const controls = controlsOf({ paused, window_open, live, blocked: false }, manage);
            const one = headerControl(controls);
            if (controls.resume) expect(one).toBe("resume");
            else if (controls.takeOver) expect(one).toBe("takeOver");
            else expect(one).toBeNull();
            expect(controls.resume && controls.takeOver).toBe(false);
          }
        }
      }
    }
  });
});
