import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AuthUnavailableError } from "../auth/session";
import { MAX_FILE_BYTES } from "./limits";
import { relayUpload } from "./relay";

const ID = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d";
const TOKEN = "header.payload.SECRET-SIGNATURE";
const ENV = { API_BASE_URL: "http://127.0.0.1:8046" };
const HOST = "salon.example";
const PARAMS = { locale: "he", id: ID };
const BYTES = new Uint8Array([37, 80, 68, 70, 45, 49, 46, 52, 0, 255]); // "%PDF-1.4" and two odd bytes

type Fetch = (url: string, init: RequestInit) => Promise<Response>;
const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
const taken = { source: { id: ID, name: "מחירון.pdf", status: "queued" }, duplicate: false };
const upstream = (make: () => Response = () => json(201, taken)) =>
  vi.fn<Fetch>(async () => make());
const envelope = (code: string) => ({
  error: { code, message: "SECRET-UPSTREAM-TEXT", request_id: "req-9" },
});

type Over = { headers?: Record<string, string | null>; body?: BodyInit | null; name?: string };
function post(over: Over = {}): Request {
  const headers: Record<string, string> = {
    host: HOST,
    origin: `http://${HOST}`,
    "sec-fetch-site": "same-origin",
    "content-type": "application/pdf",
    cookie: "sb-x-auth-token=SECRET-COOKIE",
  };
  for (const [key, value] of Object.entries(over.headers ?? {})) {
    if (value === null) delete headers[key];
    else headers[key] = value;
  }
  const query = new URLSearchParams({ name: over.name ?? "מחירון.pdf" });
  return new Request(`http://${HOST}/businesses/${ID}/sources/files?${query}`, {
    method: "POST",
    headers,
    body: over.body === undefined ? BYTES : over.body,
    ...(over.body instanceof ReadableStream ? { duplex: "half" } : {}),
  } as RequestInit);
}

let log: ReturnType<typeof vi.spyOn>;
beforeEach(() => {
  log = vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => vi.restoreAllMocks());

const session = vi.fn(async () => ({ claims: {}, accessToken: TOKEN }) as never);
function relay(request: Request, fetcher = upstream(), who: () => Promise<never> = session) {
  return relayUpload(request, PARAMS, { fetch: fetcher as typeof fetch, env: ENV, session: who });
}
const codeOf = async (response: Response) =>
  ((await response.json()) as { error: { code: string } }).error.code;

describe("what it refuses before the API is asked", () => {
  it.each([
    ["a foreign Origin", { origin: "http://evil.example" }],
    ["no Origin", { origin: null }],
    ["a cross-site fetch", { "sec-fetch-site": "cross-site" }],
  ])("is a 403 for %s, before the session or the body", async (_name, headers) => {
    const fetcher = upstream();
    const asked = vi.fn(session);
    const response = await relay(post({ headers }), fetcher, asked as never);
    expect(response.status).toBe(403);
    expect(await codeOf(response)).toBe("forbidden_origin");
    expect(asked).not.toHaveBeenCalled();
    expect(fetcher).not.toHaveBeenCalled();
  });

  it("is a 404 for a business id or a locale that is not ours", async () => {
    const fetcher = upstream();
    const bad = { fetch: fetcher as typeof fetch, env: ENV, session };
    expect((await relayUpload(post(), { locale: "he", id: "../x" }, bad)).status).toBe(404);
    expect((await relayUpload(post(), { locale: "fr", id: ID }, bad)).status).toBe(404);
    expect(fetcher).not.toHaveBeenCalled();
  });

  it.each([
    ["a name of 1001 characters", { name: "x".repeat(1001) }, 400, "bad_request"],
    ["no name", { name: "" }, 400, "bad_request"],
    [
      "a form instead of the file",
      { headers: { "content-type": "multipart/form-data; boundary=x" } },
      415,
      "unsupported_media_type",
    ],
    [
      "a body declared over 10 MB",
      { headers: { "content-length": String(MAX_FILE_BYTES + 1) } },
      413,
      "payload_too_large",
    ],
  ] as const)("is a %s: %i %s", async (_name, over, status, code) => {
    const fetcher = upstream();
    const response = await relay(post(over as Over), fetcher);
    expect(response.status).toBe(status);
    expect(await codeOf(response)).toBe(code);
    expect(fetcher).not.toHaveBeenCalled();
  });

  it("counts what arrives, not only what the header says", async () => {
    const fetcher = upstream();
    const big = new ReadableStream<Uint8Array>({
      pull(controller) {
        controller.enqueue(new Uint8Array(1024 * 1024));
      },
    });
    const response = await relay(post({ body: big }), fetcher);
    expect(response.status).toBe(413);
    expect(fetcher).not.toHaveBeenCalled();
  });

  it("reads the session before a byte of the body: an anonymous client cannot make it hold 10 MB", async () => {
    let pulled = 0;
    const big = new ReadableStream<Uint8Array>({
      pull(controller) {
        pulled += 1;
        controller.enqueue(new Uint8Array(1024 * 1024));
      },
    });
    const none = vi.fn(async () => null);
    const response = await relay(post({ body: big }), upstream(), none as never);
    expect(response.status).toBe(401);
    expect(pulled).toBeLessThanOrEqual(1); // the stream's own first pull, no reader read it
  });

  it("is a 401 with no session and a 503 when Auth cannot say", async () => {
    const none = vi.fn(async () => null);
    expect((await relay(post(), upstream(), none as never)).status).toBe(401);
    const down = vi.fn(async () => {
      throw new AuthUnavailableError();
    });
    const response = await relay(post(), upstream(), down as never);
    expect(response.status).toBe(503);
    expect(await codeOf(response)).toBe("auth_unavailable");
  });
});

describe("what it sends on", () => {
  it("posts the same bytes with the name in the query and the token, and nothing else of the request", async () => {
    const fetcher = upstream();
    const response = await relay(post(), fetcher);
    expect(response.status).toBe(201);
    const [url, init] = fetcher.mock.calls[0]!;
    expect(url).toBe(
      `http://127.0.0.1:8046/v1/businesses/${ID}/sources/files?name=${encodeURIComponent("מחירון.pdf")}`,
    );
    expect(init.method).toBe("POST");
    expect(init.redirect).toBe("manual");
    expect(init.headers).toEqual({
      authorization: `Bearer ${TOKEN}`,
      accept: "application/json",
      "content-type": "application/octet-stream",
    });
    expect(Array.from(init.body as Uint8Array)).toEqual(Array.from(BYTES));
  });
});

describe("what comes back", () => {
  it("gives the source with the status the API gave: 201 new, 200 the same file again", async () => {
    const created = await relay(post(), upstream());
    expect(created.status).toBe(201);
    expect(await created.json()).toEqual(taken);
    const again = await relay(
      post(),
      upstream(() => json(200, { ...taken, duplicate: true })),
    );
    expect(again.status).toBe(200);
    expect(((await again.json()) as { duplicate: boolean }).duplicate).toBe(true);
  });

  it.each([
    [422, "file_no_text"],
    [413, "file_too_large"],
    [415, "file_is_image"],
    [429, "upload_in_progress"],
    [503, "unavailable"],
    [403, "forbidden"],
  ])("gives the API's %i as its code and request id only", async (status, code) => {
    const response = await relay(
      post(),
      upstream(() => json(status, envelope(code))),
    );
    expect(response.status).toBe(status);
    const text = await response.text();
    expect(JSON.parse(text)).toEqual({ error: { code, request_id: "req-9" } });
    expect(text).not.toContain("SECRET");
  });

  it("is a 502 for an answer that is not the envelope, and a 503 when nothing answers", async () => {
    const odd = await relay(
      post(),
      upstream(() => new Response("<html>", { status: 500 })),
    );
    expect(odd.status).toBe(502);
    expect(await codeOf(odd)).toBe("upstream_error");
    const down = vi.fn<Fetch>(async () => {
      throw new TypeError("connect ECONNREFUSED secret-host:1");
    });
    const unreachable = await relay(post(), down);
    expect(unreachable.status).toBe(503);
    expect(await codeOf(unreachable)).toBe("api_unreachable");
  });

  it("logs a reason, a status and a code: never the name, the bytes, the token or the cookie", async () => {
    await relay(
      post({ name: "SECRET-NAME.pdf" }),
      upstream(() => json(422, envelope("file_no_text"))),
    );
    await relay(post({ headers: { origin: "http://evil.example" } }));
    const lines = log.mock.calls.map((call: unknown[]) => String(call[0])).join("\n");
    expect(lines).toContain("failed: status=422");
    expect(lines).not.toMatch(/SECRET|PDF|%|0a1b2c3d/);
  });
});
