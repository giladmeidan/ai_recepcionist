import { describe, expect, it } from "vitest";
import { createSseParser, parseChatEvent, SseTooLarge } from "./sse";

const enc = new TextEncoder();
const bytes = (text: string) => enc.encode(text);

const partial = (text: string) =>
  `event: partial\ndata: ${JSON.stringify({ type: "partial", text })}\n\n`;
const done = (turn: object) => `event: done\ndata: ${JSON.stringify({ type: "done", turn })}\n\n`;

// Every way to cut a body into two chunks gives the same events.
function feedAll(body: Uint8Array, cuts: number[]) {
  const parser = createSseParser();
  const out: { event: string; data: string }[] = [];
  let from = 0;
  for (const cut of [...cuts, body.length]) {
    out.push(...parser.push(body.slice(from, cut)));
    from = cut;
  }
  return out;
}

describe("createSseParser", () => {
  it("reads an event with a name and one line of data", () => {
    expect(feedAll(bytes(partial("שלום")), [])).toEqual([
      { event: "partial", data: '{"type":"partial","text":"שלום"}' },
    ]);
  });

  it("gives the same events wherever the body is cut, in the middle of a Hebrew character too", () => {
    const body = bytes(partial("שלום עולם") + partial("שלום עולם, מה נשמע?"));
    const whole = feedAll(body, []);
    expect(whole).toHaveLength(2);
    for (let cut = 1; cut < body.length; cut++) {
      expect(feedAll(body, [cut])).toEqual(whole);
    }
    // One byte at a time: every character and every line is split.
    expect(feedAll(body, [...Array(body.length).keys()].slice(1))).toEqual(whole);
  });

  it("does not turn a split character into replacement characters", () => {
    const body = bytes(partial("ש"));
    const at = body.indexOf(0xd7) + 1; // between the two bytes of the letter
    const [event] = feedAll(body, [at]);
    expect(event!.data).toContain("ש");
    expect(event!.data).not.toContain("�");
  });

  it("ignores comment lines (a ping) and does not end an event with one", () => {
    const out = feedAll(bytes(`: ping\n\n${partial("א")}: ping\n\n`), []);
    expect(out.map((e) => e.event)).toEqual(["partial"]);
  });

  it("reads CRLF line ends, wherever the body is cut, between the CR and its LF too", () => {
    const body = bytes(
      'event: partial\r\ndata: {"type":"partial","text":"x"}\r\n\r\nevent: partial\r\ndata: {"type":"partial","text":"y"}\r\n\r\n',
    );
    const whole = feedAll(body, []);
    expect(whole).toEqual([
      { event: "partial", data: '{"type":"partial","text":"x"}' },
      { event: "partial", data: '{"type":"partial","text":"y"}' },
    ]);
    for (let cut = 1; cut < body.length; cut++) {
      expect(feedAll(body, [cut]), `cut at ${cut}`).toEqual(whole);
    }
  });

  it("joins several data lines with a line break, and takes a value with no space after the colon", () => {
    expect(feedAll(bytes("event:a\ndata:1\ndata:2\n\n"), [])).toEqual([
      { event: "a", data: "1\n2" },
    ]);
  });

  it("does not give an event that was not finished by its blank line", () => {
    expect(feedAll(bytes("event: partial\ndata: {}\n"), [])).toEqual([]);
  });

  it("gives an event with no name the name message, and drops one with no data", () => {
    expect(feedAll(bytes("data: x\n\nevent: empty\n\n"), [])).toEqual([
      { event: "message", data: "x" },
    ]);
  });

  it("refuses a body that goes on without ever ending an event", () => {
    const parser = createSseParser(64);
    expect(() => parser.push(bytes("data: " + "x".repeat(100)))).toThrow(SseTooLarge);
  });
});

describe("parseChatEvent", () => {
  const turn = { turn: 1, customer_text: "היי", state: "replied" };

  it("reads the four events of the contract", () => {
    expect(parseChatEvent("partial", '{"type":"partial","text":"ab"}')).toEqual({
      type: "partial",
      text: "ab",
    });
    const action = { tool: "take_message", version: 1, result: "message_taken", repeat: false };
    expect(parseChatEvent("action", JSON.stringify({ type: "action", action }))).toEqual({
      type: "action",
      action,
    });
    expect(parseChatEvent("done", JSON.stringify({ type: "done", turn }))?.type).toBe("done");
    expect(
      parseChatEvent(
        "failed",
        JSON.stringify({ type: "failed", turn: { ...turn, state: "failed" } }),
      )?.type,
    ).toBe("failed");
  });

  it("is null for an event it does not know, so a newer API does not break the page", () => {
    expect(parseChatEvent("thinking", '{"type":"thinking"}')).toBeNull();
  });

  it.each([
    ["not JSON", "partial", "{"],
    ["a name that is not the data's type", "partial", '{"type":"done","turn":{}}'],
    ["a partial with no text", "partial", '{"type":"partial"}'],
    ["a done with no turn", "done", '{"type":"done"}'],
    ["a done whose turn has no number", "done", '{"type":"done","turn":{"state":"replied"}}'],
    ["an action that is not an object", "action", '{"type":"action","action":3}'],
  ])("is null for %s", (_name, event, data) => {
    expect(parseChatEvent(event, data)).toBeNull();
  });

  it("is what the parser's events turn into, end to end", () => {
    const body = bytes(partial("ש") + done(turn));
    const types = feedAll(body, [5, 23, 40]).map((e) => parseChatEvent(e.event, e.data)?.type);
    expect(types).toEqual(["partial", "done"]);
  });
});
