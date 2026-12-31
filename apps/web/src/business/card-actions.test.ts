// "המשך להזנת הכרטיס" (T460): nothing starts without the tick, and the browser goes only to a checked address.
import { beforeEach, describe, expect, it, vi } from "vitest";
import { redirectTarget } from "../auth/test-support";
import { ID } from "../test-support/businesses";

const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../auth/session", async (original) => ({
  ...(await original<typeof import("../auth/session")>()),
  requireUser: session.requireUser,
}));
const api = vi.hoisted(() => ({ startCardSetup: vi.fn() }));
vi.mock("../api/billing", () => api);
const jar = vi.hoisted(() => ({ set: vi.fn() }));
vi.mock("next/headers", () => ({ cookies: async () => jar }));

import { startCardSetupAction } from "./card-actions";
import { CARD_COOKIE, isCardPageAddress } from "./card-setup";

const SEALED = "0a1b2c3d.k1.nonce.sealed";
const TEST_PAGE = `/businesses/${ID}/billing/test-card`;

const data = (fields: Record<string, string> = { consent: "yes" }, locale = "he") => {
  const out = new FormData();
  for (const [name, value] of Object.entries({ locale, business: ID, ...fields })) {
    out.set(name, value);
  }
  return out;
};
const start = (formData = data()) => startCardSetupAction({ status: "idle" }, formData);
const answer = (redirectUrl: string, testPage: boolean) =>
  api.startCardSetup.mockResolvedValue({
    status: "ok",
    value: { redirectUrl, attempt: SEALED, testPage },
  });

beforeEach(() => {
  vi.resetAllMocks();
  session.requireUser.mockResolvedValue({ claims: { sub: "u" }, accessToken: "tok" });
  answer(TEST_PAGE, true);
});

describe("startCardSetupAction", () => {
  it.each([
    ["he", TEST_PAGE],
    ["en", `/en${TEST_PAGE}`],
  ])(
    "in %s: sends the consent's version, keeps the attempt and goes to the test page",
    async (locale, target) => {
      expect(await redirectTarget(() => start(data({ consent: "yes" }, locale)))).toBe(target);
      expect(api.startCardSetup).toHaveBeenCalledExactlyOnceWith("tok", ID, "2026-12-31");
      expect(jar.set).toHaveBeenCalledExactlyOnceWith(CARD_COOKIE, `${locale}.${ID}.${SEALED}`, {
        httpOnly: true,
        sameSite: "lax",
        path: "/",
        maxAge: 7200,
      });
    },
  );

  it("goes to a provider's https page as it is", async () => {
    answer("https://pay.example.test/card/abc", false);
    expect(await redirectTarget(() => start())).toBe("https://pay.example.test/card/abc");
  });

  it("without the tick nothing is sent", async () => {
    expect(await start(data({}))).toEqual({ status: "consent_missing" });
    expect(api.startCardSetup).not.toHaveBeenCalled();
    expect(jar.set).not.toHaveBeenCalled();
  });

  it.each([
    ["http://pay.example.test/card", false],
    ["javascript:alert(1)", false],
    [TEST_PAGE, false],
    ["https://evil.example.test", true],
    [`//evil.example.test${TEST_PAGE}`, true],
  ])("never goes to %s (test page: %s)", async (url, testPage) => {
    answer(url, testPage);
    expect(await start()).toEqual({ status: "error" });
    expect(isCardPageAddress(url, testPage, ID)).toBe(false);
    expect(jar.set).not.toHaveBeenCalled();
  });

  it.each([
    ["forbidden", "forbidden"],
    ["unavailable", "unavailable"],
    ["not_found", "gone"],
    ["invalid", "error"],
  ])("the API's %s is %s, and nothing is kept", async (from, status) => {
    api.startCardSetup.mockResolvedValue({ status: from });
    expect(await start()).toEqual({ status });
    expect(jar.set).not.toHaveBeenCalled();
  });
});
