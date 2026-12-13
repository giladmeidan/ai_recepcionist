import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AuthUnavailableError } from "../auth/session";
import { relayInterview, relayMessage } from "./relay";

const ID = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d";
const CHAT = "33333333-3333-4333-8333-333333333333";
const KEY = "44444444-4444-4444-8444-444444444444";
const TOKEN = "header.payload.SECRET-SIGNATURE";
const TEXT = "מה המחיר של תספורת? SECRET-CUSTOMER-TEXT";
const ENV = { API_BASE_URL: "http://127.0.0.1:8046" };
const HOST = "salon.example";
const PARAMS = { locale: "he", id: ID, conversationId: CHAT };

type Fetch = (url: string, init: RequestInit) => Promise<Response>;
const sse = (...chunks: string[]) =>
  new Response(
    new ReadableStream({
      start(controller) {
        for (const chunk of chunks) controller.enqueue(new TextEncoder().encode(chunk));
        controller.close();
      },
    }),
    { status: 200, headers: { "content-type": "text/event-stream" } },
  );
const upstream = (make: () => Response = () => sse("event: done\ndata: {}\n\n")) =>
  vi.fn<Fetch>(async () => make());
const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
const envelope = (code: string) => ({
  error: { code, message: "SECRET-UPSTREAM-TEXT", request_id: "req-9" },
});

type Over = {
  headers?: Record<string, string | null>;
  body?: BodyInit | null;
  signal?: AbortSignal;
};
function post(over: Over = {}): Request {
  const headers: Record<string, string> = {
    host: HOST,
    origin: `http://${HOST}`,
    "sec-fetch-site": "same-origin",
    "content-type": "application/json",
    cookie: "sb-x-auth-token=SECRET-COOKIE",
    referer: `http://${HOST}/businesses/${ID}/playground`,
    "x-forwarded-for": "10.0.0.1",
  };
  for (const [name, value] of Object.entries(over.headers ?? {})) {
    if (value === null) delete headers[name];
    else headers[name] = value;
  }
  return new Request(`http://${HOST}/businesses/${ID}/playground/conversations/${CHAT}/messages`, {
    method: "POST",
    headers,
    body: over.body === undefined ? JSON.stringify({ message_key: KEY, text: TEXT }) : over.body,
    signal: over.signal,
  });
}

let log: ReturnType<typeof vi.spyOn>;
beforeEach(() => {
  log = vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
});

const session = vi.fn(async () => ({ claims: {}, accessToken: TOKEN }) as never);
function relay(request: Request, fetcher = upstream(), who: () => Promise<never> = session) {
  return relayMessage(request, PARAMS, { fetch: fetcher as typeof fetch, env: ENV, session: who });
}
const codeOf = async (response: Response) =>
  ((await response.json()) as { error: { code: string } }).error.code;

describe("who may post", () => {
  it.each([
    ["a foreign Origin", { origin: "http://evil.example" }],
    ["no Origin at all", { origin: null }],
    ["the string null", { origin: "null" }],
    ["an Origin that is not a URL", { origin: "%%%" }],
    ["the right Origin but a cross-site fetch", { "sec-fetch-site": "cross-site" }],
    ["the right Origin but a same-site fetch from a sibling", { "sec-fetch-site": "same-site" }],
  ])("refuses %s before it looks at the session, the body or the API", async (_name, headers) => {
    const fetcher = upstream();
    const asked = vi.fn(session);
    const response = await relay(post({ headers }), fetcher, asked as never);
    expect(response.status).toBe(403);
    expect(await codeOf(response)).toBe("forbidden_origin");
    expect(fetcher).not.toHaveBeenCalled();
    expect(asked).not.toHaveBeenCalled();
  });

  it("takes the host a proxy forwarded, like the framework's own check for server actions", async () => {
    const request = post({
      headers: { host: "127.0.0.1:3000", "x-forwarded-host": HOST, origin: `https://${HOST}` },
    });
    expect((await relay(request)).status).toBe(200);
  });

  it("answers 401 without a session and 503 when Auth cannot say", async () => {
    const fetcher = upstream();
    const none = await relay(post(), fetcher, (async () => null) as never);
    expect(none.status).toBe(401);
    expect(await codeOf(none)).toBe("unauthenticated");
    const down = await relay(post(), fetcher, (async () => {
      throw new AuthUnavailableError("down");
    }) as never);
    expect(down.status).toBe(503);
    expect(await codeOf(down)).toBe("auth_unavailable");
    expect(fetcher).not.toHaveBeenCalled();
  });
});

describe("what it will read", () => {
  it.each([
    ["a locale that is not ours", { ...PARAMS, locale: "fr" }],
    ["a business id that is not a UUID", { ...PARAMS, id: "../etc" }],
    ["a chat id that is not a UUID", { ...PARAMS, conversationId: "x/../y" }],
  ])("is a 404 for %s, and calls nothing", async (_name, params) => {
    const fetcher = upstream();
    const response = await relayMessage(post(), params, {
      fetch: fetcher as typeof fetch,
      env: ENV,
      session,
    });
    expect(response.status).toBe(404);
    expect(fetcher).not.toHaveBeenCalled();
  });

  it.each([
    ["no content type", { "content-type": null }, 415],
    ["form data", { "content-type": "application/x-www-form-urlencoded" }, 415],
    ["text", { "content-type": "text/plain" }, 415],
  ])("refuses %s with %i", async (_name, headers, status) => {
    const fetcher = upstream();
    const response = await relay(post({ headers }), fetcher);
    expect(response.status).toBe(status);
    expect(await codeOf(response)).toBe("unsupported_media_type");
    expect(fetcher).not.toHaveBeenCalled();
  });

  it("takes application/json with a charset", async () => {
    const request = post({ headers: { "content-type": "Application/JSON; charset=utf-8" } });
    expect((await relay(request)).status).toBe(200);
  });

  it.each([
    ["not JSON", "{"],
    ["an array", "[]"],
    ["null", "null"],
    ["a body with an extra key", JSON.stringify({ message_key: KEY, text: "x", channel: "voice" })],
    ["a body with no key", JSON.stringify({ text: "x" })],
    ["a message key that is not a UUID", JSON.stringify({ message_key: "1", text: "x" })],
    ["a text that is not text", JSON.stringify({ message_key: KEY, text: 5 })],
  ])("refuses %s with 400", async (_name, body) => {
    const fetcher = upstream();
    const response = await relay(post({ body }), fetcher);
    expect(response.status).toBe(400);
    expect(await codeOf(response)).toBe("bad_request");
    expect(fetcher).not.toHaveBeenCalled();
  });

  it("refuses bytes that are not UTF-8", async () => {
    const response = await relay(post({ body: new Uint8Array([0x7b, 0xff, 0xfe, 0x7d]) }));
    expect(response.status).toBe(400);
  });

  it("refuses a body that is too large, by its length and by counting what comes", async () => {
    const fetcher = upstream();
    const big = JSON.stringify({ message_key: KEY, text: "א".repeat(20_000) });
    const counted = await relay(post({ body: big }), fetcher);
    expect(counted.status).toBe(413);
    expect(await codeOf(counted)).toBe("payload_too_large");
    // A body that does not say how long it is (chunked) is counted as it is read.
    const chunked = new ReadableStream({
      start(controller) {
        controller.enqueue(new TextEncoder().encode(big));
        controller.close();
      },
    });
    const streamed = await relay(
      new Request(post().url, {
        method: "POST",
        headers: post().headers,
        body: chunked,
        duplex: "half",
      } as RequestInit),
      fetcher,
    );
    expect(streamed.status).toBe(413);
    expect(fetcher).not.toHaveBeenCalled();
  });

  // A body that stops coming, or breaks, is read before the session is looked at: it must end in a plain 400
  // and not hold the request open, or throw out of the handler (the log then holds a stack, not our line).
  const streamBody = (start: (controller: ReadableStreamDefaultController<Uint8Array>) => void) =>
    new Request(post().url, {
      method: "POST",
      headers: post().headers,
      body: new ReadableStream<Uint8Array>({ start }),
      duplex: "half",
    } as RequestInit);

  it("gives up on a body that stops coming, with a 400 and without asking the session or the API", async () => {
    const fetcher = upstream();
    const who = vi.fn(session);
    const response = await relayMessage(
      streamBody((controller) => controller.enqueue(new TextEncoder().encode("{"))),
      PARAMS,
      { fetch: fetcher as typeof fetch, env: ENV, session: who, bodyTimeoutMs: 20 },
    );
    expect(response.status).toBe(400);
    expect(await codeOf(response)).toBe("bad_request");
    expect(who).not.toHaveBeenCalled();
    expect(fetcher).not.toHaveBeenCalled();
  });

  it("answers 400, and does not throw, when the connection breaks in the middle of the body", async () => {
    const fetcher = upstream();
    const response = await relayMessage(
      streamBody((controller) => {
        controller.enqueue(new TextEncoder().encode("{"));
        setTimeout(() => controller.error(new Error("aborted ECONNRESET")), 5);
      }),
      PARAMS,
      { fetch: fetcher as typeof fetch, env: ENV, session },
    );
    expect(response.status).toBe(400);
    expect(await codeOf(response)).toBe("bad_request");
    expect(fetcher).not.toHaveBeenCalled();
    expect(log.mock.calls.flat().join(" ")).not.toContain("ECONNRESET");
  });
});

describe("what it sends on", () => {
  it("posts the two fields, with the token, and nothing else of the request", async () => {
    const fetcher = upstream();
    await relay(post(), fetcher);
    const [url, init] = fetcher.mock.calls[0]!;
    expect(url).toBe(`http://127.0.0.1:8046/v1/businesses/${ID}/conversations/${CHAT}/messages`);
    expect(init.method).toBe("POST");
    expect(init.headers).toEqual({
      authorization: `Bearer ${TOKEN}`,
      accept: "text/event-stream",
      "content-type": "application/json",
    });
    expect(JSON.parse(String(init.body))).toEqual({ message_key: KEY, text: TEXT });
    expect(init.redirect).toBe("manual");
    expect(init.cache).toBe("no-store");
  });

  it("cannot forward a redirect's target: a 3xx is an upstream error", async () => {
    const response = await relay(
      post(),
      upstream(
        () => new Response(null, { status: 307, headers: { location: "http://evil.example" } }),
      ),
    );
    expect(response.status).toBe(502);
    expect(response.headers.get("location")).toBeNull();
    expect(await codeOf(response)).toBe("upstream_error");
  });

  it("cancels the call at once for a browser that had already left", async () => {
    const left = new AbortController();
    left.abort();
    const fetcher = upstream();
    await relay(post({ signal: left.signal }), fetcher);
    expect(fetcher.mock.calls[0]![1].signal!.aborted).toBe(true);
  });

  it("lets the browser's leaving cancel the call to the API", async () => {
    const leave = new AbortController();
    const fetcher = upstream();
    await relay(post({ signal: leave.signal }), fetcher);
    const signal = fetcher.mock.calls[0]![1].signal!;
    expect(signal.aborted).toBe(false);
    leave.abort();
    expect(signal.aborted).toBe(true);
  });
});

describe("what comes back", () => {
  it("passes the stream on as it arrives, unbuffered and uncached", async () => {
    let push!: (text: string) => void;
    let end!: () => void;
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        push = (text) => controller.enqueue(new TextEncoder().encode(text));
        end = () => controller.close();
      },
    });
    const response = await relay(
      post(),
      upstream(
        () => new Response(body, { status: 200, headers: { "content-type": "text/event-stream" } }),
      ),
    );
    expect(response.status).toBe(200);
    expect(response.headers.get("content-type")).toBe("text/event-stream; charset=utf-8");
    expect(response.headers.get("cache-control")).toBe("no-store, no-transform");
    expect(response.headers.get("x-accel-buffering")).toBe("no");
    expect(response.headers.get("x-content-type-options")).toBe("nosniff");
    const reader = response.body!.getReader();
    push("event: partial\n");
    expect(new TextDecoder().decode((await reader.read()).value)).toBe("event: partial\n");
    push("data: {}\n\n"); // the first chunk was read before this one existed
    expect(new TextDecoder().decode((await reader.read()).value)).toBe("data: {}\n\n");
    end();
    expect((await reader.read()).done).toBe(true);
  });

  it("gives the API's refusal as its code and request id, and never its text", async () => {
    const response = await relay(
      post(),
      upstream(() => json(409, envelope("turn_in_progress"))),
    );
    expect(response.status).toBe(409);
    expect(response.headers.get("cache-control")).toBe("no-store");
    const text = await response.text();
    expect(JSON.parse(text)).toEqual({ error: { code: "turn_in_progress", request_id: "req-9" } });
    expect(text).not.toContain("SECRET");
  });

  it.each([
    [404, "not_found"],
    [422, "validation_error"],
    [503, "model_unavailable"],
    [401, "unauthenticated"],
    [429, "receptionist_busy"],
  ])("keeps a %i %s", async (status, code) => {
    const response = await relay(
      post(),
      upstream(() => json(status, envelope(code))),
    );
    expect(response.status).toBe(status);
    expect(await codeOf(response)).toBe(code);
  });

  it("is a 502 for an error body that is not the envelope, or a code that is not a plain token", async () => {
    for (const make of [
      () => new Response("<html>SECRET-HTML</html>", { status: 500 }),
      () => json(500, { error: { code: "x\nforged log line" } }),
      () => json(200, { ok: true }),
    ]) {
      const response = await relay(post(), upstream(make));
      expect(response.status).toBe(502);
      expect(await codeOf(response.clone())).toBe("upstream_error");
      const text = await response.text();
      expect(text).not.toContain("SECRET");
      expect(text).not.toContain("forged");
    }
  });

  it("is 503 api_unreachable when nothing answers, and when the headers take too long", async () => {
    const down = vi.fn<Fetch>(async () => {
      throw new TypeError("connect ECONNREFUSED SECRET-HOST");
    });
    const refused = await relay(post(), down);
    expect(refused.status).toBe(503);
    expect(await codeOf(refused)).toBe("api_unreachable");

    vi.useFakeTimers();
    const slow = vi.fn<Fetch>(
      (_url, init) =>
        new Promise((_resolve, reject) => {
          init.signal!.addEventListener("abort", () => reject(new DOMException("x", "AbortError")));
        }),
    );
    const waiting = relay(post(), slow);
    await vi.advanceTimersByTimeAsync(20_000);
    const late = await waiting;
    expect(late.status).toBe(503);
    expect(await codeOf(late)).toBe("api_unreachable");
  });

  it("is 503 api_unreachable when the API's address is not usable", async () => {
    const response = await relayMessage(post(), PARAMS, {
      fetch: upstream() as typeof fetch,
      env: { API_BASE_URL: "not a url" },
      session,
    });
    expect(response.status).toBe(503);
  });
});

describe("what it logs", () => {
  it("never the text, an id, the token, the cookie or the API's words", async () => {
    await relay(post({ headers: { origin: "http://evil.example" } }));
    await relay(post({ body: "{" }));
    await relay(
      post(),
      upstream(() => json(500, envelope("internal_error"))),
    );
    await relay(
      post(),
      upstream(() => json(409, envelope("turn_in_progress"))),
    );
    await relay(
      post(),
      upstream(() => {
        throw new TypeError("connect ECONNREFUSED SECRET-HOST");
      }),
    );
    const all = log.mock.calls.map((call: unknown[]) => call.join(" ")).join("\n");
    expect(all).not.toMatch(/SECRET|evil\.example/);
    expect(all).not.toContain(ID);
    expect(all).not.toContain(CHAT);
    expect(all).not.toContain(KEY);
    expect(all).not.toContain("מחיר");
    expect(log).toHaveBeenCalled();
  });
});

describe("the setup agent's send (T203)", () => {
  it("goes to the interview's route of the checked business, with the same checks", async () => {
    const fetcher = upstream();
    const ok = await relayInterview(
      post(),
      { locale: "he", id: ID },
      {
        fetch: fetcher as typeof fetch,
        env: ENV,
        session,
      },
    );
    expect(ok.status).toBe(200);
    expect(fetcher.mock.calls[0]![0]).toBe(
      `${ENV.API_BASE_URL}/v1/businesses/${ID}/onboarding/messages`,
    );
    const foreign = await relayInterview(
      post({ headers: { origin: "http://evil.example" } }),
      { locale: "he", id: ID },
      { fetch: fetcher as typeof fetch, env: ENV, session },
    );
    expect(foreign.status).toBe(403);
    const address = await relayInterview(
      post(),
      { locale: "he", id: "../x" },
      {
        fetch: fetcher as typeof fetch,
        env: ENV,
        session,
      },
    );
    expect(address.status).toBe(404);
    expect(fetcher).toHaveBeenCalledTimes(1);
  });

  // T235: a bare "yes" is read against the reply the page showed, so the setup's body may carry `after_turn`.
  describe("after_turn", () => {
    const setup = (body: unknown, fetcher = upstream()) =>
      relayInterview(
        post({ body: JSON.stringify(body) }),
        { locale: "he", id: ID },
        { fetch: fetcher as typeof fetch, env: ENV, session },
      );

    it("goes on with the setup's body as three keys, rebuilt", async () => {
      const fetcher = upstream();
      const response = await setup({ message_key: KEY, text: TEXT, after_turn: 4 }, fetcher);
      expect(response.status).toBe(200);
      expect(JSON.parse(String(fetcher.mock.calls[0]![1].body))).toEqual({
        message_key: KEY,
        text: TEXT,
        after_turn: 4,
      });
    });

    it("is optional on the setup route: two keys still pass", async () => {
      const fetcher = upstream();
      expect((await setup({ message_key: KEY, text: TEXT }, fetcher)).status).toBe(200);
      expect(JSON.parse(String(fetcher.mock.calls[0]![1].body))).toEqual({
        message_key: KEY,
        text: TEXT,
      });
    });

    it.each([
      ["a string", "4"],
      ["a fraction", 1.5],
      ["negative", -1],
      ["beyond the API's limit", 1_000_001],
      ["null", null],
    ])("refuses an after_turn that is %s", async (_name, value) => {
      const fetcher = upstream();
      const response = await setup({ message_key: KEY, text: TEXT, after_turn: value }, fetcher);
      expect(response.status).toBe(400);
      expect(fetcher).not.toHaveBeenCalled();
    });

    it("refuses another third key on the setup route", async () => {
      const fetcher = upstream();
      const response = await setup({ message_key: KEY, text: TEXT, channel: "voice" }, fetcher);
      expect(response.status).toBe(400);
      expect(fetcher).not.toHaveBeenCalled();
    });

    it("is refused on the playground route: its body is exactly two keys", async () => {
      const fetcher = upstream();
      const body = JSON.stringify({ message_key: KEY, text: TEXT, after_turn: 4 });
      const response = await relay(post({ body }), fetcher);
      expect(response.status).toBe(400);
      expect(fetcher).not.toHaveBeenCalled();
    });
  });
});
