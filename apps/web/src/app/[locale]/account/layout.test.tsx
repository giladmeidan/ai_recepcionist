import { NextIntlClientProvider } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import he from "../../../../messages/he.json";
import { redirectTarget } from "../../../auth/test-support";

const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../../../auth/session", async (original) => ({
  ...(await original<typeof import("../../../auth/session")>()),
  requireUser: session.requireUser,
}));

import { AuthUnavailableError, redirectToSignIn } from "../../../auth/session";
import AccountLayout from "./layout";

const layout = (locale: string) =>
  AccountLayout({ params: Promise.resolve({ locale }), children: <p>page body</p> });

beforeEach(() => {
  session.requireUser.mockReset();
});

// `loading.tsx` wraps the page, not the layout. A redirect thrown inside the page is sent after the
// loading shell, so it reaches the browser as a 200 with a meta refresh. The layout runs before
// that boundary, so its redirect is a real 307.
describe("account layout", () => {
  it("checks the session before anything under it renders", async () => {
    session.requireUser.mockResolvedValue({ claims: {}, accessToken: "t" });
    const out = renderToStaticMarkup(await layout("en"));
    expect(session.requireUser).toHaveBeenCalledWith("en", "/account");
    expect(out).toContain("page body");
  });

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
    const out = renderToStaticMarkup(
      <NextIntlClientProvider locale="he" messages={he} timeZone="Asia/Jerusalem">
        {await layout("he")}
      </NextIntlClientProvider>,
    );
    expect(out).toContain(he.Account.loadError);
    expect(out).not.toContain("page body");
  });
});
