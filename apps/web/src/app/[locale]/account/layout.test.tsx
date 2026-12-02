import { beforeEach, describe, expect, it, vi } from "vitest";
import { redirectTarget } from "../../../auth/test-support";
import {
  catalogues,
  expectHeaderAccountEntries,
  expectHeaderFrame,
  html,
} from "../../../test-support/businesses";

vi.mock("next/navigation", async (original) =>
  (await import("../../../test-support/navigation")).withNavigation(await original()),
);
const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../../../auth/session", async (original) => ({
  ...(await original<typeof import("../../../auth/session")>()),
  requireUser: session.requireUser,
}));

import { AuthUnavailableError, redirectToSignIn } from "../../../auth/session";
import AccountLayout from "./layout";

const layout = (locale: string) =>
  AccountLayout({ params: Promise.resolve({ locale }), children: <main>page body</main> });

beforeEach(() => {
  session.requireUser.mockReset();
});

// `loading.tsx` wraps the page, not the layout. A redirect thrown inside the page is sent after the
// loading shell, so it reaches the browser as a 200 with a meta refresh. The layout runs before
// that boundary, so its redirect is a real 307.
describe("account layout", () => {
  it("checks the session before anything under it renders", async () => {
    session.requireUser.mockResolvedValue({ claims: {}, accessToken: "t" });
    const out = html("en", await layout("en"));
    expect(session.requireUser).toHaveBeenCalledWith("en", "/account");
    expectHeaderFrame(out, "en");
    expect(out).toContain("<main>page body</main>");
  });

  // T075 D2: on `/account` the link to the account is the current page; sign-out is the frame's.
  // The layout passes the prop on every branch: a forgotten one is an owner who cannot leave.
  it.each(["he", "en"] as const)(
    "the header has the account link (current page) and the sign-out form, once each (%s)",
    async (locale) => {
      session.requireUser.mockResolvedValue({ claims: {}, accessToken: "t" });
      expectHeaderAccountEntries(html(locale, await layout(locale)), locale, { current: true });
    },
  );

  it("redirects to sign-in without rendering the page when there is no session", async () => {
    session.requireUser.mockImplementation(() => redirectToSignIn("en", "/account"));
    expect(await redirectTarget(() => layout("en"))).toBe("/en/sign-in?next=%2Faccount");
  });

  it("is a 404 for a locale that does not exist, and checks no session", async () => {
    await expect(layout("xx")).rejects.toMatchObject({ digest: expect.stringContaining("404") });
    expect(session.requireUser).not.toHaveBeenCalled();
  });

  it("shows the error state instead of the page when Auth is unavailable", async () => {
    session.requireUser.mockRejectedValue(new AuthUnavailableError("down"));
    const out = html("he", await layout("he"));
    expectHeaderFrame(out, "he");
    expect(out).toContain(catalogues.he.Account.loadError);
    expect(out).not.toContain("page body");
  });

  it.each(["he", "en"] as const)(
    "Auth unavailable: the error state still has the account link and the sign-out form (%s)",
    async (locale) => {
      session.requireUser.mockRejectedValue(new AuthUnavailableError("down"));
      expectHeaderAccountEntries(html(locale, await layout(locale)), locale, { current: true });
    },
  );
});
