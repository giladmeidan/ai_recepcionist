import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { redirectTarget } from "../auth/test-support";

// The session is the one port the action has to Auth; the API is reached through a stubbed `fetch`,
// so what the tests count and read is the request the API would get.
const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../auth/session", async (original) => ({
  ...(await original<typeof import("../auth/session")>()),
  requireUser: session.requireUser,
}));

import { AuthUnavailableError, redirectToSignIn } from "../auth/session";
import { createBusinessAction, type CreateBusinessState } from "./actions";

const TOKEN = "header.payload.SECRET-SIGNATURE";
const ID = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d";
const EMPTY: CreateBusinessState = {
  name: "",
  timeZone: "",
  category: "",
  errors: { name: null, timeZone: null, category: null, form: null },
};
const GOOD = {
  name: "סלון Dana",
  time_zone: "Asia/Jerusalem",
  category: "hair_salon",
  locale: "he",
};

function form(fields: Record<string, string | File | undefined>) {
  const data = new FormData();
  for (const [key, value] of Object.entries(fields)) if (value !== undefined) data.set(key, value);
  return data;
}
const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
const created = (over: Record<string, unknown> = {}) => ({
  id: ID,
  name: "x",
  time_zone: "Asia/Jerusalem",
  category: "hair_salon",
  role: "owner",
  created_at: "2026-12-01T10:00:00Z",
  ...over,
});
const envelope = (code: string, details?: unknown) => ({
  error: { code, message: "x", request_id: "req-1", details },
});
const unprocessable = (...fields: string[]) =>
  json(
    422,
    envelope(
      "validation_error",
      fields.map((f) => ({ loc: ["body", f], msg: "m", type: "t" })),
    ),
  );

const api = { fetch: vi.fn<typeof fetch>() };
const calls = () => api.fetch.mock.calls.length;
const sentBody = () =>
  JSON.parse(String(api.fetch.mock.calls[0]![1]!.body)) as Record<string, string>;
const run = (fields: Record<string, string | File | undefined>) =>
  createBusinessAction(EMPTY, form(fields));

beforeEach(() => {
  session.requireUser.mockReset();
  session.requireUser.mockResolvedValue({ claims: {}, accessToken: TOKEN });
  api.fetch.mockReset();
  api.fetch.mockImplementation(async () => json(201, created()));
  vi.stubGlobal("fetch", api.fetch);
  vi.stubEnv("API_BASE_URL", "http://127.0.0.1:8046");
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

describe("the session comes first (B3)", () => {
  it("calls requireUser with the locale and the constant path, before anything else", async () => {
    await redirectTarget(() => run({ ...GOOD, locale: "en" }));
    expect(session.requireUser).toHaveBeenCalledWith("en", "/businesses/new");
    expect(session.requireUser.mock.invocationCallOrder[0]).toBeLessThan(
      api.fetch.mock.invocationCallOrder[0] ?? Infinity,
    );
  });

  it.each([
    ["he", "/sign-in?next=%2Fbusinesses%2Fnew"],
    ["en", "/en/sign-in?next=%2Fbusinesses%2Fnew"],
  ])(
    "a missing session redirects to sign-in and nothing else runs (%s)",
    async (locale, target) => {
      session.requireUser.mockImplementation(() =>
        redirectToSignIn(locale as "he", "/businesses/new"),
      );
      expect(await redirectTarget(() => run({ ...GOOD, locale }))).toBe(target);
      expect(calls()).toBe(0);
    },
  );

  it("checks the session even when every input is wrong", async () => {
    await run({ name: "", time_zone: "", category: "" });
    expect(session.requireUser).toHaveBeenCalledTimes(1);
  });

  it("does not swallow other errors from the session check", async () => {
    session.requireUser.mockRejectedValue(new TypeError("boom"));
    await expect(run(GOOD)).rejects.toBeInstanceOf(TypeError);
    expect(calls()).toBe(0);
  });

  it("Auth being unavailable gives the unavailable error, keeps the input and calls nothing", async () => {
    session.requireUser.mockRejectedValue(new AuthUnavailableError("down"));
    expect(await run(GOOD)).toEqual({
      name: "סלון Dana",
      timeZone: "Asia/Jerusalem",
      category: "hair_salon",
      errors: { name: null, timeZone: null, category: null, form: "errorUnavailable" },
    });
    expect(calls()).toBe(0);
  });
});

describe("the locale comes from the hidden field, and a forged one is Hebrew", () => {
  it.each(["xx", "EN", "../en", "", undefined])("%j -> he", async (locale) => {
    // The success redirect is in Hebrew too: no `/en` prefix.
    expect(await redirectTarget(() => run({ ...GOOD, locale }))).toBe(`/businesses/${ID}/setup`);
    expect(session.requireUser).toHaveBeenCalledWith("he", "/businesses/new");
  });
});

// B3: each case is refused with its own message, and the API is not called.
describe("every input is checked before the API is called (B3)", () => {
  const hebrew121 = "א".repeat(121);
  const cases: [
    string,
    Record<string, string | File | undefined>,
    "name" | "timeZone" | "category",
    string,
  ][] = [
    ["name: a File", { ...GOOD, name: new File(["x"], "x.txt") }, "name", "errorNameRequired"],
    ["name: missing", { ...GOOD, name: undefined }, "name", "errorNameRequired"],
    ["name: empty", { ...GOOD, name: "" }, "name", "errorNameRequired"],
    ["name: spaces", { ...GOOD, name: "   " }, "name", "errorNameRequired"],
    ["name: 121 letters", { ...GOOD, name: hebrew121 }, "name", "errorName"],
    ["name: newline", { ...GOOD, name: "a\nb" }, "name", "errorName"],
    ["name: bidi override (Cf)", { ...GOOD, name: "\u202ebad" }, "name", "errorName"],
    ["name: zero-width space (Cf)", { ...GOOD, name: "a\u200bb" }, "name", "errorName"],
    ["name: RLM (Cf)", { ...GOOD, name: "\u200fסלון" }, "name", "errorName"],
    ["name: line separator (Zl)", { ...GOOD, name: "a\u2028b" }, "name", "errorName"],
    ["name: paragraph separator (Zp)", { ...GOOD, name: "a\u2029b" }, "name", "errorName"],
    ["name: punctuation only", { ...GOOD, name: "!!!" }, "name", "errorName"],
    ["zone: missing", { ...GOOD, time_zone: undefined }, "timeZone", "errorTimeZone"],
    ["zone: empty", { ...GOOD, time_zone: "" }, "timeZone", "errorTimeZone"],
    ["zone: lower case", { ...GOOD, time_zone: "asia/jerusalem" }, "timeZone", "errorTimeZone"],
    ["zone: Etc/GMT+2", { ...GOOD, time_zone: "Etc/GMT+2" }, "timeZone", "errorTimeZone"],
    ["zone: Factory", { ...GOOD, time_zone: "Factory" }, "timeZone", "errorTimeZone"],
    ["zone: Mars/Base", { ...GOOD, time_zone: "Mars/Base" }, "timeZone", "errorTimeZone"],
    ["zone: EST", { ...GOOD, time_zone: "EST" }, "timeZone", "errorTimeZone"],
    ["zone: a File", { ...GOOD, time_zone: new File(["x"], "x") }, "timeZone", "errorTimeZone"],
    ["category: missing", { ...GOOD, category: undefined }, "category", "errorCategory"],
    ["category: empty", { ...GOOD, category: "" }, "category", "errorCategory"],
    ["category: Hair_Salon", { ...GOOD, category: "Hair_Salon" }, "category", "errorCategory"],
    ["category: clinic", { ...GOOD, category: "clinic" }, "category", "errorCategory"],
    ["category: constructor", { ...GOOD, category: "constructor" }, "category", "errorCategory"],
    ["category: __proto__", { ...GOOD, category: "__proto__" }, "category", "errorCategory"],
  ];

  it.each(cases)("%s: the field error, and zero API calls", async (_n, fields, field, key) => {
    const state = await run(fields);
    expect(state.errors[field]).toBe(key);
    expect(state.errors.form).toBeNull();
    const others = (["name", "timeZone", "category"] as const).filter((f) => f !== field);
    for (const other of others) expect(state.errors[other]).toBeNull();
    expect(calls()).toBe(0);
  });

  it("reports all three problems at once", async () => {
    const state = await run({ name: "", time_zone: "Mars/Base", category: "clinic", locale: "he" });
    expect(state.errors).toEqual({
      name: "errorNameRequired",
      timeZone: "errorTimeZone",
      category: "errorCategory",
      form: null,
    });
    expect(calls()).toBe(0);
  });

  it("gives the zone and category back only when they are known, and the name as typed", async () => {
    expect(
      await run({ name: "  a\nb ", time_zone: "Mars/Base", category: "clinic", locale: "he" }),
    ).toMatchObject({
      name: "  a\nb ",
      timeZone: "",
      category: "",
    });
    expect(
      await run({ name: "", time_zone: "Europe/London", category: "other", locale: "he" }),
    ).toMatchObject({
      name: "",
      timeZone: "Europe/London",
      category: "other",
    });
    // A File is not a name: nothing of it comes back.
    expect(await run({ ...GOOD, name: new File(["SECRET"], "x") })).toMatchObject({ name: "" });
  });
});

describe("what reaches the API (B3, B4)", () => {
  it.each([
    ["a 120-character Hebrew name", "א".repeat(120), "א".repeat(120)],
    ["a name with spaces around it, trimmed", "  סלון Dana  ", "סלון Dana"],
    [
      "119 letters and an emoji (120 code points, 121 UTF-16 units)",
      `${"א".repeat(119)}😀`,
      `${"א".repeat(119)}😀`,
    ],
  ])("sends %s", async (_n, typed, sent) => {
    await redirectTarget(() => run({ ...GOOD, name: typed }));
    expect(calls()).toBe(1);
    expect(sentBody().name).toBe(sent);
  });

  it.each(["UTC", "Europe/London"])("sends the zone %s", async (zone) => {
    await redirectTarget(() => run({ ...GOOD, time_zone: zone }));
    expect(sentBody().time_zone).toBe(zone);
  });

  it("sends exactly name, time_zone and category, and nothing else from the form", async () => {
    const extras = {
      id: "11111111-1111-4111-8111-111111111111",
      role: "owner",
      created_by: "someone",
      business_id: "22222222-2222-4222-8222-222222222222",
      $ACTION_KEY: "k",
      $ACTION_ID_abc: "",
      next: "/evil",
    };
    await redirectTarget(() => run({ ...GOOD, ...extras }));
    expect(calls()).toBe(1);
    const [url, init] = api.fetch.mock.calls[0]!;
    expect(url).toBe("http://127.0.0.1:8046/v1/businesses");
    expect(init!.method).toBe("POST");
    expect(sentBody()).toEqual({
      name: "סלון Dana",
      time_zone: "Asia/Jerusalem",
      category: "hair_salon",
    });
    expect(Object.keys(sentBody()).sort()).toEqual(["category", "name", "time_zone"]);
    expect(new Headers(init!.headers).get("authorization")).toBe(`Bearer ${TOKEN}`);
  });

  it.each([
    ["he", `/businesses/${ID}/setup`],
    ["en", `/en/businesses/${ID}/setup`],
  ])("a 201 redirects to the new business's setup agent (T203) (%s)", async (locale, target) => {
    expect(await redirectTarget(() => run({ ...GOOD, locale }))).toBe(target);
  });

  it("the redirect target comes from the API's id, which passed the shape guard", async () => {
    const other = "33333333-3333-4333-8333-333333333333";
    api.fetch.mockImplementation(async () => json(201, created({ id: other })));
    expect(await redirectTarget(() => run(GOOD))).toBe(`/businesses/${other}/setup`);
  });

  it.each([
    ["a missing field", created({ time_zone: undefined })],
    ["an id that is not a UUID", created({ id: "../../x" })],
    ["an unknown category", created({ category: "clinic" })],
  ])("a 201 with %s is the generic error, with no redirect", async (_n, body) => {
    api.fetch.mockImplementation(async () => json(201, body));
    const result = await redirectTarget(() => run(GOOD));
    expect(result).toBeNull();
    const state = await run(GOOD);
    expect(state.errors.form).toBe("errorGeneric");
    expect(state).toMatchObject({
      name: "סלון Dana",
      timeZone: "Asia/Jerusalem",
      category: "hair_salon",
    });
  });
});

// B5: the mapping table.
describe("the API's answers (B5)", () => {
  const noErrors: CreateBusinessState["errors"] = {
    name: null,
    timeZone: null,
    category: null,
    form: null,
  };
  const table: [
    string,
    () => Response | Promise<Response>,
    Partial<CreateBusinessState["errors"]>,
  ][] = [
    ["422 on name", () => unprocessable("name"), { name: "errorName" }],
    ["422 on time_zone", () => unprocessable("time_zone"), { timeZone: "errorTimeZone" }],
    ["422 on category", () => unprocessable("category"), { category: "errorCategory" }],
    [
      "422 on two",
      () => unprocessable("name", "category"),
      { name: "errorName", category: "errorCategory" },
    ],
    [
      "422 on no known loc",
      () => json(422, envelope("validation_error", [{ loc: ["body"], msg: "m", type: "t" }])),
      { form: "errorGeneric" },
    ],
    ["422 on an unknown field", () => unprocessable("extra"), { form: "errorGeneric" }],
    [
      "422 with details null",
      () => json(422, envelope("validation_error", null)),
      { form: "errorGeneric" },
    ],
    [
      "422 with details missing",
      () => json(422, { error: { code: "validation_error" } }),
      { form: "errorGeneric" },
    ],
    ["422 that is not JSON", () => new Response("nope", { status: 422 }), { form: "errorGeneric" }],
    ["503", () => json(503, envelope("database_unavailable")), { form: "errorUnavailable" }],
    [
      "a network failure",
      () => Promise.reject(new TypeError("fetch failed")),
      { form: "errorUnavailable" },
    ],
    [
      "a timeout",
      () => Promise.reject(new DOMException("The operation timed out.", "TimeoutError")),
      { form: "errorUnavailable" },
    ],
    [
      "409 business_limit_reached",
      () => json(409, envelope("business_limit_reached")),
      { form: "errorLimit" },
    ],
    ["500", () => json(500, envelope("internal_error")), { form: "errorGeneric" }],
    ["404", () => json(404, envelope("not_found")), { form: "errorGeneric" }],
    ["409", () => json(409, envelope("conflict")), { form: "errorGeneric" }],
    ...[301, 302, 307, 308].map(
      (status) =>
        [
          String(status),
          () => new Response(null, { status, headers: { location: "http://evil.example/x" } }),
          { form: "errorGeneric" },
        ] as [string, () => Response, Partial<CreateBusinessState["errors"]>],
    ),
  ];

  it.each(table)("%s", async (_n, answer, errors) => {
    api.fetch.mockImplementation(async () => answer());
    const state = await run({ ...GOOD, locale: "en" });
    expect(state.errors).toEqual({ ...noErrors, ...errors });
    expect(calls()).toBe(1);
    // The typed name, the chosen zone and the chosen category come back (React resets the form).
    expect(state).toMatchObject({
      name: "סלון Dana",
      timeZone: "Asia/Jerusalem",
      category: "hair_salon",
    });
  });

  it.each([
    ["he", "/sign-in?next=%2Fbusinesses%2Fnew"],
    ["en", "/en/sign-in?next=%2Fbusinesses%2Fnew"],
  ])("a 401 from the API redirects to sign-in (%s)", async (locale, target) => {
    api.fetch.mockImplementation(async () => json(401, envelope("unauthenticated")));
    expect(await redirectTarget(() => run({ ...GOOD, locale }))).toBe(target);
  });

  it("keeps the input after an error that names nothing, as the typed name (not trimmed)", async () => {
    api.fetch.mockImplementation(async () => json(500, envelope("internal_error")));
    expect(await run({ ...GOOD, name: "  סלון Dana  " })).toMatchObject({ name: "  סלון Dana  " });
  });
});

describe("what the action logs", () => {
  it("nothing of its own: a refused input logs nothing, and a failed create logs only the client's line", async () => {
    const log = vi.mocked(console.error);
    await run({ name: "SECRET-NAME\n", time_zone: "Mars/Base", category: "clinic", locale: "he" });
    expect(log).not.toHaveBeenCalled();
    api.fetch.mockImplementation(async () => json(500, envelope("internal_error")));
    await run({ ...GOOD, name: "SECRET-NAME" });
    expect(log).toHaveBeenCalledTimes(1);
    const logged = JSON.stringify(log.mock.calls);
    for (const forbidden of [
      "SECRET-NAME",
      "SECRET-SIGNATURE",
      "Bearer",
      "Asia/Jerusalem",
      "hair_salon",
    ]) {
      expect(logged, forbidden).not.toContain(forbidden);
    }
  });
});
