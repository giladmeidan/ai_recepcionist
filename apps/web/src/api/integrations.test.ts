import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  checkCalendar,
  disconnectCalendar,
  finishCalendarConnect,
  isGoogleAuthorization,
  readIntegrations,
  startCalendarConnect,
} from "./integrations";

const ID = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d";
const TOKEN = "header.payload.SECRET-SIGNATURE";
const ENV = { API_BASE_URL: "http://127.0.0.1:8046" };
const BASE = `http://127.0.0.1:8046/v1/businesses/${ID}/integrations`;
const CODE = "SECRET-GOOGLE-CODE";
const STATE = "SECRET-STATE-0123456789";

const answering = (status: number, body?: unknown) =>
  vi.fn<(url: string, init: RequestInit) => Promise<Response>>(
    async () => new Response(body === undefined ? null : JSON.stringify(body), { status }),
  );
const options = (fetcher: unknown) => ({ fetch: fetcher as typeof fetch, env: ENV });
const logged = () =>
  vi
    .mocked(console.error)
    .mock.calls.map((call) => call.join(" "))
    .join("\n");

beforeEach(() => {
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => vi.restoreAllMocks());

const CARD = {
  status: "connected",
  account_email: "salon@example.com",
  capabilities: ["check_availability", "create_booking"],
  connected_at: "2026-12-12T09:00:00Z",
  last_checked_at: null,
  last_check_code: null,
};

describe("readIntegrations", () => {
  it("gives the card, or no connection", async () => {
    const fetcher = answering(200, { configured: true, google_calendar: CARD });
    expect(await readIntegrations(TOKEN, ID, options(fetcher))).toEqual({
      status: "ok",
      view: { configured: true, google_calendar: CARD },
    });
    expect(fetcher.mock.calls[0]![0]).toBe(BASE);
    const none = answering(200, { configured: false, google_calendar: null });
    expect(await readIntegrations(TOKEN, ID, options(none))).toEqual({
      status: "ok",
      view: { configured: false, google_calendar: null },
    });
  });

  it.each([
    ["no configured", { google_calendar: null }],
    ["an unknown status", { configured: true, google_calendar: { ...CARD, status: "odd" } }],
    ["no capabilities", { configured: true, google_calendar: { ...CARD, capabilities: 1 } }],
  ])("is an error for a body with %s", async (_name, body) => {
    expect(await readIntegrations(TOKEN, ID, options(answering(200, body)))).toEqual({
      status: "error",
    });
  });
});

describe("isGoogleAuthorization", () => {
  it.each([
    ["https://accounts.google.com/o/oauth2/v2/auth?x=1", true],
    ["https://accounts.google.com.evil.example/o/oauth2", false],
    ["https://accounts.google.com@evil.example/", false],
    ["http://accounts.google.com/o/oauth2/v2/auth", false],
    ["https://evil.example/?https://accounts.google.com/", false],
    ["javascript:alert(1)", false],
    [undefined, false],
  ])("%s is %s", (url, expected) => {
    expect(isGoogleAuthorization(url)).toBe(expected);
  });
});

describe("startCalendarConnect", () => {
  it("gives Google's address and sends the locale", async () => {
    const url = "https://accounts.google.com/o/oauth2/v2/auth?state=s";
    const fetcher = answering(200, { authorization_url: url });
    expect(await startCalendarConnect(TOKEN, ID, "en", options(fetcher))).toEqual({
      status: "ok",
      url,
    });
    const [called, init] = fetcher.mock.calls[0]!;
    expect(called).toBe(`${BASE}/google-calendar/connect`);
    expect(JSON.parse(init.body as string)).toEqual({ locale: "en" });
  });

  it("refuses an address that is not Google's", async () => {
    const fetcher = answering(200, { authorization_url: "https://evil.example/" });
    expect(await startCalendarConnect(TOKEN, ID, "he", options(fetcher))).toEqual({
      status: "error",
    });
  });

  it.each([
    [403, "forbidden"],
    [404, "not_found"],
    [503, "unavailable"],
  ])("maps %i to %s", async (status, expected) => {
    expect(await startCalendarConnect(TOKEN, ID, "he", options(answering(status, {})))).toEqual({
      status: expected,
    });
  });
});

describe("finishCalendarConnect", () => {
  it("posts what Google sent and gives where to land", async () => {
    const fetcher = answering(200, { outcome: "connected", business_id: ID, locale: "en" });
    const back = { state: STATE, code: CODE, error: null };
    expect(await finishCalendarConnect(TOKEN, back, options(fetcher))).toEqual({
      status: "ok",
      landing: { outcome: "connected", businessId: ID, locale: "en" },
    });
    const [called, init] = fetcher.mock.calls[0]!;
    expect(called).toBe("http://127.0.0.1:8046/v1/integrations/google-calendar/callback");
    expect(JSON.parse(init.body as string)).toEqual({ state: STATE, code: CODE });
  });

  it("gives a refusal with no business as an outcome", async () => {
    const fetcher = answering(200, { outcome: "unknown_state", business_id: null, locale: null });
    expect(
      await finishCalendarConnect(
        TOKEN,
        { state: STATE, code: null, error: "x" },
        options(fetcher),
      ),
    ).toEqual({
      status: "ok",
      landing: { outcome: "unknown_state", businessId: null, locale: null },
    });
  });

  it.each([
    [401, {}, "unauthenticated"],
    [503, {}, "unavailable"],
    [422, {}, "error"],
    [200, { outcome: "odd" }, "error"],
  ])("maps %i to %s and never logs the code or the state", async (status, body, expected) => {
    const back = { state: STATE, code: CODE, error: null };
    expect(await finishCalendarConnect(TOKEN, back, options(answering(status, body)))).toEqual({
      status: expected,
    });
    expect(logged()).not.toContain(CODE);
    expect(logged()).not.toContain(STATE);
  });
});

describe("checkCalendar and disconnectCalendar", () => {
  it("gives the check's code and whether the revoke was confirmed", async () => {
    const check = answering(200, { status: "needs_reconnect", code: "invalid_grant" });
    expect(await checkCalendar(TOKEN, ID, options(check))).toEqual({
      status: "ok",
      code: "invalid_grant",
    });
    expect(check.mock.calls[0]![0]).toBe(`${BASE}/google-calendar/check`);
    const gone = answering(200, { revoked: false });
    expect(await disconnectCalendar(TOKEN, ID, options(gone))).toEqual({
      status: "ok",
      revoked: false,
    });
    expect(gone.mock.calls[0]![1].method).toBe("DELETE");
  });

  it("maps a role's refusal and a missing connection", async () => {
    expect(await checkCalendar(TOKEN, ID, options(answering(403, {})))).toEqual({
      status: "forbidden",
    });
    expect(await disconnectCalendar(TOKEN, ID, options(answering(404, {})))).toEqual({
      status: "not_found",
    });
  });
});
