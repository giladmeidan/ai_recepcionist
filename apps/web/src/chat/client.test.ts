import { describe, expect, it, vi } from "vitest";
import { streamMessage } from "./client";
import type { ChatEvent } from "./sse";

const enc = new TextEncoder();
const turn = { turn: 1, customer_text: "היי", state: "replied" };
const frame = (event: { type: string; [key: string]: unknown }) =>
  `event: ${event.type}\ndata: ${JSON.stringify(event)}\n\n`;
const body = (...pieces: (string | Uint8Array | Error)[]) =>
  new ReadableStream<Uint8Array>({
    start(controller) {
      for (const piece of pieces) {
        if (piece instanceof Error) return controller.error(piece);
        controller.enqueue(typeof piece === "string" ? enc.encode(piece) : piece);
      }
      controller.close();
    },
  });
const ok = (stream: ReadableStream<Uint8Array>) =>
  new Response(stream, { status: 200, headers: { "content-type": "text/event-stream" } });

async function run(response: Response | Error, signal?: AbortSignal) {
  const events: ChatEvent[] = [];
  const fetcher = vi.fn(async () => {
    if (response instanceof Error) throw response;
    return response;
  });
  const outcome = await streamMessage({
    url: "/businesses/x/playground/conversations/y/messages",
    key: "k",
    text: "שלום",
    onEvent: (event) => events.push(event),
    signal,
    fetcher: fetcher as typeof fetch,
  });
  return { outcome, events, fetcher };
}

describe("streamMessage", () => {
  it("posts the two fields as JSON to the address, and gives the events in order until the end", async () => {
    const { outcome, events, fetcher } = await run(
      ok(body(frame({ type: "partial", text: "ש" }), frame({ type: "done", turn }))),
    );
    expect(outcome).toEqual({ kind: "ended" });
    expect(events.map((event) => event.type)).toEqual(["partial", "done"]);
    const [url, init] = fetcher.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/businesses/x/playground/conversations/y/messages");
    expect(JSON.parse(String(init.body))).toEqual({ message_key: "k", text: "שלום" });
    expect(init.method).toBe("POST");
  });

  it("adds after_turn to the body only when given (the setup agent's), else the two keys", async () => {
    const fetcher = vi.fn(async () => ok(body(frame({ type: "done", turn }))));
    await streamMessage({
      url: "/x",
      key: "k",
      text: "כן",
      afterTurn: 3,
      onEvent: () => {},
      fetcher: fetcher as typeof fetch,
    });
    const init = (fetcher.mock.calls[0] as unknown as [string, RequestInit])[1];
    expect(JSON.parse(String(init.body))).toEqual({ message_key: "k", text: "כן", after_turn: 3 });
    // 0 is a number: the first reply is turn 0 or 1, and "absent" is not "zero".
    await streamMessage({
      url: "/x",
      key: "k",
      text: "כן",
      afterTurn: 0,
      onEvent: () => {},
      fetcher: fetcher as typeof fetch,
    });
    const zero = (fetcher.mock.calls[1] as unknown as [string, RequestInit])[1];
    expect(JSON.parse(String(zero.body))).toHaveProperty("after_turn", 0);
  });

  it("reads a Hebrew letter that arrives in two chunks, and skips pings and events it does not know", async () => {
    const all = enc.encode(
      `: ping\n\n${frame({ type: "partial", text: "שלום" })}event: mystery\ndata: {"type":"mystery"}\n\n${frame({ type: "failed", turn: { ...turn, state: "failed" } })}`,
    );
    const cut = all.indexOf(0xd7) + 1;
    const { outcome, events } = await run(ok(body(all.slice(0, cut), all.slice(cut))));
    expect(outcome).toEqual({ kind: "ended" });
    expect(events).toEqual([
      { type: "partial", text: "שלום" },
      { type: "failed", turn: { ...turn, state: "failed" } },
    ]);
  });

  it("is broken when the stream stops before its end, and keeps what it had read", async () => {
    const { outcome, events } = await run(ok(body(frame({ type: "partial", text: "ש" }))));
    expect(outcome).toEqual({ kind: "broken" });
    expect(events).toHaveLength(1);
  });

  it("is broken when the connection fails in the middle, or at the start, or leaves no body", async () => {
    expect(
      (await run(ok(body(frame({ type: "partial", text: "ש" }), new Error("reset"))))).outcome,
    ).toEqual({
      kind: "broken",
    });
    expect((await run(new TypeError("Failed to fetch"))).outcome).toEqual({ kind: "broken" });
    expect((await run(new Response(null, { status: 200 }))).outcome).toEqual({ kind: "broken" });
  });

  it("is refused, with the envelope's code, for an error answer, and with none when it has no envelope", async () => {
    const refused = await run(
      new Response(JSON.stringify({ error: { code: "conversation_full" } }), { status: 409 }),
    );
    expect(refused.outcome).toEqual({ kind: "refused", code: "conversation_full" });
    expect(refused.events).toEqual([]);
    expect((await run(new Response("<html>", { status: 502 }))).outcome).toEqual({
      kind: "refused",
      code: null,
    });
  });

  it("is broken when the page leaves (an aborted call)", async () => {
    const leave = new AbortController();
    leave.abort();
    const { outcome } = await run(new DOMException("x", "AbortError") as never, leave.signal);
    expect(outcome).toEqual({ kind: "broken" });
  });
});
