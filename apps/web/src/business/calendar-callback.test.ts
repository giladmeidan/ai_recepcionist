import { describe, expect, it, vi } from "vitest";
import { AuthUnavailableError } from "../auth/session";
import { ID } from "../test-support/businesses";
import { calendarCallback, parseNotice } from "./calendar-callback";
import { CALENDAR_RETURN_COOKIE, parseCalendarReturn } from "./calendar-return";
import { HEAD } from "../app/[locale]/auth/google-calendar/route";

const CODE = "fakecode.SECRET-CODE";
const STATE = "SECRET-STATE-abcdefghijklmnopqrstuvwxyz0123456789";
const OTHER = "11111111-2222-4333-8444-555555555555";
const signedIn = async () => ({ claims: {}, accessToken: "tok" });
const query = (fields: Record<string, string>) => new URLSearchParams(fields);

async function run(
  fields: Record<string, string>,
  {
    cookie,
    finish = vi.fn(),
    session = signedIn,
    locale = "he" as "he" | "en",
  }: {
    cookie?: string;
    finish?: ReturnType<typeof vi.fn>;
    session?: () => Promise<unknown>;
    locale?: "he" | "en";
  } = {},
) {
  const response = await calendarCallback(query(fields), locale, cookie, {
    session: session as never,
    finish: finish as never,
  });
  return { response, finish, location: response.headers.get("location") ?? "" };
}

const landing = (outcome: string, businessId: string | null = ID, locale: string | null = "he") =>
  vi.fn(async () => ({ status: "ok", landing: { outcome, businessId, locale } }));

describe("calendarCallback", () => {
  it("posts the state and the code with the user's token and lands on the card without them", async () => {
    const finish = landing("connected", ID, "en");
    const { response, location } = await run({ state: STATE, code: CODE, scope: "x" }, { finish });
    expect(finish).toHaveBeenCalledExactlyOnceWith("tok", {
      state: STATE,
      code: CODE,
      error: null,
    });
    expect(response.status).toBe(303);
    expect(location).toBe(`/en/businesses/${ID}/integrations?calendar=connected#`);
    expect(location).not.toContain(CODE);
    expect(location).not.toContain(STATE);
    expect(response.headers.get("cache-control")).toBe("private, no-store");
    expect(response.headers.get("referrer-policy")).toBe("no-referrer");
    expect(response.headers.get("set-cookie")).toContain(`${CALENDAR_RETURN_COOKIE}=;`);
  });

  it("lands Hebrew with no prefix, and a refusal is the notice", async () => {
    const { location } = await run(
      { state: STATE, error: "access_denied" },
      { finish: landing("cancelled") },
    );
    expect(location).toBe(`/businesses/${ID}/integrations?calendar=cancelled#`);
  });

  it("uses the connect this browser started when the API cannot say which business", async () => {
    const { location } = await run(
      { state: STATE, code: CODE },
      { finish: landing("unknown_state", null, null), cookie: `en.${OTHER}` },
    );
    expect(location).toBe(`/en/businesses/${OTHER}/integrations?calendar=unknown_state#`);
    const nothing = await run(
      { state: STATE, code: CODE },
      {
        finish: landing("unknown_state", null, null),
      },
    );
    expect(nothing.location).toBe("/businesses#");
  });

  it("never calls the API without a state", async () => {
    const { finish, location } = await run({ code: CODE }, { cookie: `he.${ID}` });
    expect(finish).not.toHaveBeenCalled();
    expect(location).toBe(`/businesses/${ID}/integrations?calendar=google_error#`);
  });

  it("sends a signed-out browser to sign in, back to the card, with no code", async () => {
    const { finish, location } = await run(
      { state: STATE, code: CODE },
      { session: async () => null, cookie: `he.${ID}` },
    );
    expect(finish).not.toHaveBeenCalled();
    expect(location).toBe(`/sign-in?next=${encodeURIComponent(`/businesses/${ID}/integrations`)}#`);
  });

  it("says unavailable when Auth or the API is down", async () => {
    const down = await run(
      { state: STATE, code: CODE },
      {
        session: async () => {
          throw new AuthUnavailableError("down");
        },
        cookie: `he.${ID}`,
      },
    );
    expect(down.location).toBe(`/businesses/${ID}/integrations?calendar=unavailable#`);
    const api = await run(
      { state: STATE, code: CODE },
      { finish: vi.fn(async () => ({ status: "unavailable" })), cookie: `he.${ID}` },
    );
    expect(api.location).toBe(`/businesses/${ID}/integrations?calendar=unavailable#`);
  });

  it("answers HEAD with 405, so a preview cannot spend the code", async () => {
    const response = await HEAD();
    expect(response.status).toBe(405);
    expect(response.headers.get("allow")).toBe("GET");
  });
});

describe("parseCalendarReturn and parseNotice", () => {
  it.each([
    [`he.${ID}`, { businessId: ID, locale: "he" }],
    [`en.${ID.toUpperCase()}`, { businessId: ID, locale: "en" }],
    [`fr.${ID}`, null],
    [`he.${ID}.x`, null],
    ["he.not-an-id", null],
    [undefined, null],
  ])("%s is %j", (value, expected) => {
    expect(parseCalendarReturn(value)).toEqual(expected);
  });

  it("knows only the outcomes", () => {
    expect(parseNotice("missing_scope")).toBe("missing_scope");
    expect(parseNotice("<script>")).toBeNull();
    expect(parseNotice(["connected"])).toBeNull();
  });
});
