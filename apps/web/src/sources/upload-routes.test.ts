import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AuthUnavailableError } from "../auth/session";
import { finishUploadRoute, startUploadRoute } from "./upload-routes";

// Our two routes of an upload straight to storage (T378): small JSON only, the session read on the server.
const ID = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d";
const SOURCE = "55555555-5555-4555-8555-555555555555";
const TOKEN = "header.payload.SECRET-SIGNATURE";
const ENV = { API_BASE_URL: "http://127.0.0.1:8046" };
const HOST = "salon.example";
const PARAMS = { locale: "he", id: ID };
const SIGNED = "http://127.0.0.1:54328/documents/a/b?X-Amz-Signature=SECRET-MARKER";

type Fetch = (url: string, init: RequestInit) => Promise<Response>;
const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
const source = { id: SOURCE, name: "מחירון.pdf", status: "uploading" };
const upload = {
  url: SIGNED,
  headers: { "content-type": "application/pdf", "if-none-match": "*" },
  expires_at: "2027-01-01T10:10:00Z",
};
const upstream = (make: () => Response = () => json(201, { source, upload })) =>
  vi.fn<Fetch>(async () => make());
const envelope = (code: string) => ({
  error: { code, message: "SECRET-UPSTREAM-TEXT", request_id: "req-9" },
});

type Over = { headers?: Record<string, string | null>; body?: BodyInit | null };
function post(over: Over = {}, path = `/businesses/${ID}/sources/uploads`): Request {
  const headers: Record<string, string> = {
    host: HOST,
    origin: `http://${HOST}`,
    "sec-fetch-site": "same-origin",
    "content-type": "application/json",
    cookie: "sb-x-auth-token=SECRET-COOKIE",
  };
  for (const [key, value] of Object.entries(over.headers ?? {})) {
    if (value === null) delete headers[key];
    else headers[key] = value;
  }
  return new Request(`http://${HOST}${path}`, {
    method: "POST",
    headers,
    body: over.body === undefined ? JSON.stringify({ name: "מחירון.pdf", size: 10 }) : over.body,
  });
}
const done = (over: Over = {}) =>
  post(
    { ...over, body: over.body ?? null, headers: { "content-type": null, ...over.headers } },
    `/businesses/${ID}/sources/uploads/${SOURCE}/finished`,
  );

let log: ReturnType<typeof vi.spyOn>;
beforeEach(() => {
  log = vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => vi.restoreAllMocks());

const session = vi.fn(async () => ({ claims: {}, accessToken: TOKEN }) as never);
const deps = (fetcher: ReturnType<typeof upstream>, who: () => Promise<never> = session) => ({
  fetch: fetcher as typeof fetch,
  env: ENV,
  session: who,
});
const start = (request: Request, fetcher = upstream(), who?: () => Promise<never>) =>
  startUploadRoute(request, PARAMS, deps(fetcher, who));
const finish = (
  request: Request,
  fetcher = upstream(() => json(200, { ...source, status: "queued" })),
  who?: () => Promise<never>,
) => finishUploadRoute(request, { ...PARAMS, sourceId: SOURCE }, deps(fetcher, who));
const codeOf = async (response: Response) =>
  ((await response.json()) as { error: { code: string } }).error.code;

describe.each([
  ["start", start, post],
  ["finished", finish, done],
] as const)("what %s refuses before the API is asked", (_name, route, request) => {
  it.each([
    ["a foreign Origin", { origin: "http://evil.example" }],
    ["no Origin", { origin: null }],
    ["a cross-site fetch", { "sec-fetch-site": "cross-site" }],
  ])("is a 403 for %s, before the session", async (_case, headers) => {
    const fetcher = upstream();
    const asked = vi.fn(session);
    const response = await route(request({ headers }), fetcher, asked as never);
    expect(response.status).toBe(403);
    expect(await codeOf(response)).toBe("forbidden_origin");
    expect(asked).not.toHaveBeenCalled();
    expect(fetcher).not.toHaveBeenCalled();
  });

  it("is a 401 with no session and a 503 when Auth cannot say", async () => {
    const fetcher = upstream();
    const none = vi.fn(async () => null);
    expect((await route(request(), fetcher, none as never)).status).toBe(401);
    const down = vi.fn(async () => {
      throw new AuthUnavailableError();
    });
    const response = await route(request(), fetcher, down as never);
    expect(response.status).toBe(503);
    expect(await codeOf(response)).toBe("auth_unavailable");
    expect(fetcher).not.toHaveBeenCalled();
  });
});

describe("the addresses that are not ours", () => {
  it("is a 404 for a business, a source or a locale that is not one", async () => {
    const fetcher = upstream();
    const asked = deps(fetcher);
    for (const params of [
      { locale: "he", id: "../x" },
      { locale: "fr", id: ID },
    ]) {
      expect((await startUploadRoute(post(), params, asked)).status).toBe(404);
      const more = { ...params, sourceId: SOURCE };
      expect((await finishUploadRoute(done(), more, asked)).status).toBe(404);
    }
    const odd = { ...PARAMS, sourceId: "../../x" };
    expect((await finishUploadRoute(done(), odd, asked)).status).toBe(404);
    expect(fetcher).not.toHaveBeenCalled();
  });
});

describe("the start's body", () => {
  it.each([
    ["another content type", { headers: { "content-type": "application/pdf" } }, 415],
    ["a body over 16 KB", { body: "x".repeat(17 * 1024) }, 413],
    ["not JSON", { body: "%PDF-1.4" }, 400],
    ["no name", { body: JSON.stringify({ size: 1 }) }, 400],
    ["an empty name", { body: JSON.stringify({ name: "", size: 1 }) }, 400],
    [
      "a name of 1001 characters",
      { body: JSON.stringify({ name: "x".repeat(1001), size: 1 }) },
      400,
    ],
    ["a size that is not a whole number", { body: JSON.stringify({ name: "a", size: 1.5 }) }, 400],
    ["a third key", { body: JSON.stringify({ name: "a", size: 1, data: "x" }) }, 400],
  ] as const)("%s is refused (%i)", async (_name, over, status) => {
    const fetcher = upstream();
    expect((await start(post(over as Over), fetcher)).status).toBe(status);
    expect(fetcher).not.toHaveBeenCalled();
  });
});

describe("start", () => {
  it("sends the name and size with the token, and answers the source and the address, not cached", async () => {
    const fetcher = upstream();
    const response = await start(post(), fetcher);
    expect(response.status).toBe(201);
    expect(response.headers.get("cache-control")).toBe("no-store");
    expect(await response.json()).toEqual({ source, upload });
    const [url, init] = fetcher.mock.calls[0]!;
    expect(url).toBe(`http://127.0.0.1:8046/v1/businesses/${ID}/sources/uploads`);
    expect(init.method).toBe("POST");
    expect(init.redirect).toBe("manual");
    expect(init.body).toBe(JSON.stringify({ name: "מחירון.pdf", size: 10 }));
    expect(init.headers).toEqual({
      authorization: `Bearer ${TOKEN}`,
      accept: "application/json",
      "content-type": "application/json",
    });
  });

  it.each([
    [413, "file_too_large"],
    [415, "file_type_unsupported"],
    [422, "file_empty"],
    [429, "upload_limit"],
    [503, "unavailable"],
    [403, "forbidden"],
    [404, "not_found"],
  ])("gives the API's %i as its code and request id only", async (status, code) => {
    const response = await start(
      post(),
      upstream(() => json(status, envelope(code))),
    );
    expect(response.status).toBe(status);
    const text = await response.text();
    expect(JSON.parse(text)).toEqual({ error: { code, request_id: "req-9" } });
    expect(text).not.toContain("SECRET");
  });

  it("is a 502 for an answer that is not ours, and a 503 when nothing answers", async () => {
    for (const odd of [
      () => new Response("<html>", { status: 500 }),
      () => json(201, { source }),
      () => json(201, { source, upload: { url: SIGNED } }),
    ]) {
      const response = await start(post(), upstream(odd));
      expect(response.status).toBe(502);
      expect(await codeOf(response)).toBe("upstream_error");
    }
    const down = vi.fn<Fetch>(async () => {
      throw new TypeError("connect ECONNREFUSED secret-host:1");
    });
    const unreachable = await start(post(), down);
    expect(unreachable.status).toBe(503);
    expect(await codeOf(unreachable)).toBe("api_unreachable");
  });

  it("logs nothing of the signed address, the name, the token or the cookie", async () => {
    await start(post());
    await start(
      post(),
      upstream(() => json(201, { source: {}, upload })),
    );
    await start(
      post({ body: JSON.stringify({ name: "SECRET-NAME.pdf", size: 1 }) }),
      upstream(() => json(422, envelope("file_empty"))),
    );
    const lines = log.mock.calls.map((call: unknown[]) => String(call[0])).join("\n");
    expect(lines).toContain("status=422");
    expect(lines).not.toMatch(/SECRET|X-Amz|54328|0a1b2c3d/);
  });
});

describe("finished", () => {
  it("posts no body to the source's own route and answers the source", async () => {
    const fetcher = upstream(() => json(200, { ...source, status: "queued" }));
    const response = await finish(done(), fetcher);
    expect(response.status).toBe(200);
    expect(await response.json()).toEqual({ ...source, status: "queued" });
    const [url, init] = fetcher.mock.calls[0]!;
    expect(url).toBe(
      `http://127.0.0.1:8046/v1/businesses/${ID}/sources/uploads/${SOURCE}/finished`,
    );
    expect(init.method).toBe("POST");
    expect(init.body).toBeUndefined();
  });

  it("passes a 503 on, so the screen can say it again", async () => {
    const response = await finish(
      done(),
      upstream(() => json(503, envelope("unavailable"))),
    );
    expect(response.status).toBe(503);
    expect(await codeOf(response)).toBe("unavailable");
  });
});
