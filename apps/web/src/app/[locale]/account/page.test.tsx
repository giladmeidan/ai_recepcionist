import { AuthRetryableFetchError } from "@supabase/supabase-js";
import { NextIntlClientProvider } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import en from "../../../../messages/en.json";
import he from "../../../../messages/he.json";
import { redirectTarget } from "../../../auth/test-support";
import {
  expectHeaderAccountEntries,
  expectNoAccountEntries,
} from "../../../test-support/businesses";

vi.mock("next/navigation", async (original) =>
  (await import("../../../test-support/navigation")).withNavigation(await original()),
);
const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../../../auth/session", async (original) => ({
  ...(await original<typeof import("../../../auth/session")>()),
  requireUser: session.requireUser,
}));
const api = vi.hoisted(() => ({ fetchMe: vi.fn() }));
vi.mock("../../../api/me", () => api);
vi.mock("next-intl/server", () => ({ getTranslations: vi.fn() }));

import { AuthUnavailableError } from "../../../auth/session";
import AccountLayout from "./layout";
import AccountPage from "./page";

const ID = "11111111-1111-1111-1111-111111111111";
// The id in the token claims differs from the one the API answers with, so a test can tell which is shown.
const CLAIM_ID = "99999999-9999-9999-9999-999999999999";
const catalogues = { he, en } as const;

function html(locale: "he" | "en", element: React.ReactNode) {
  return renderToStaticMarkup(
    <NextIntlClientProvider locale={locale} messages={catalogues[locale]} timeZone="Asia/Jerusalem">
      {element}
    </NextIntlClientProvider>,
  );
}
const page = (locale: string) => AccountPage({ params: Promise.resolve({ locale }) });

beforeEach(() => {
  session.requireUser.mockReset();
  api.fetchMe.mockReset();
  session.requireUser.mockResolvedValue({ claims: { sub: CLAIM_ID }, accessToken: "tok" });
  api.fetchMe.mockResolvedValue({ status: "ok", me: { id: ID, email: "a@example.com" } });
});

describe("account page", () => {
  it("checks the session on the server, for its own path, before anything else", async () => {
    await page("en");
    expect(session.requireUser).toHaveBeenCalledWith("en", "/account");
    expect(session.requireUser.mock.invocationCallOrder[0]).toBeLessThan(
      api.fetchMe.mock.invocationCallOrder[0] ?? 0,
    );
  });

  it("forwards the access token to the API", async () => {
    await page("en");
    expect(api.fetchMe).toHaveBeenCalledWith("tok");
  });

  it("does not ask the API when the session check redirects", async () => {
    const { redirectToSignIn } = await import("../../../auth/session");
    session.requireUser.mockImplementation(() => redirectToSignIn("he", "/account"));
    expect(await redirectTarget(() => page("he"))).toBe("/sign-in?next=%2Faccount");
    expect(api.fetchMe).not.toHaveBeenCalled();
  });

  it("shows the user's own email and id", async () => {
    const out = html("en", await page("en"));
    expect(out).toContain("a@example.com");
    expect(out).toContain(ID);
    // What the page shows is the API's answer, not the token's claims.
    expect(out).not.toContain(CLAIM_ID);
  });

  it("is a 404 for a locale that does not exist, and checks no session", async () => {
    await expect(page("xx")).rejects.toMatchObject({ digest: expect.stringContaining("404") });
    expect(session.requireUser).not.toHaveBeenCalled();
  });

  it("shows the error state, with no redirect, when Auth is unavailable", async () => {
    session.requireUser.mockRejectedValue(new AuthUnavailableError("down"));
    const out = html("he", await page("he"));
    expect(out).toContain(he.Account.loadError);
    expect(api.fetchMe).not.toHaveBeenCalled();
  });

  it("does not swallow other errors", async () => {
    session.requireUser.mockRejectedValue(new AuthRetryableFetchError("x", 0));
    await expect(page("en")).rejects.toBeInstanceOf(AuthRetryableFetchError);
  });

  it("redirects to sign-in when the API refuses the token", async () => {
    api.fetchMe.mockResolvedValue({ status: "unauthenticated" });
    expect(await redirectTarget(() => page("en"))).toBe("/en/sign-in?next=%2Faccount");
  });

  it("shows the error state when the API fails", async () => {
    api.fetchMe.mockResolvedValue({ status: "error" });
    const out = html("en", await page("en"));
    expect(out).toContain(en.Account.loadError);
    expect(out).toContain(`>${en.Account.retry}</a>`);
  });

  it("shows the no-email state for an account with no email", async () => {
    api.fetchMe.mockResolvedValue({ status: "ok", me: { id: ID, email: null } });
    expect(html("en", await page("en"))).toContain(en.Account.noEmail);
  });
});

// T075 A4/D4: the page and its layout together. Sign-out and the link to the account are the frame's,
// once each, in every state; the page's own body has neither.
describe.each(["he", "en"] as const)("account page inside its layout in %s", (locale) => {
  const whole = async () =>
    html(
      locale,
      await AccountLayout({
        params: Promise.resolve({ locale }),
        children: await page(locale),
      }),
    );

  it("the details: the header has both entries once, and the body has neither", async () => {
    const out = await whole();
    expectHeaderAccountEntries(out, locale, { current: true });
    expectNoAccountEntries(/<main\b.*<\/main>/s.exec(out)![0], locale);
  });

  it("the API's error state: the same", async () => {
    api.fetchMe.mockResolvedValue({ status: "error" });
    const out = await whole();
    expect(out).toContain(catalogues[locale].Account.loadError);
    expectHeaderAccountEntries(out, locale, { current: true });
    expectNoAccountEntries(/<main\b.*<\/main>/s.exec(out)![0], locale);
  });

  it("Auth unavailable: the same", async () => {
    session.requireUser.mockRejectedValue(new AuthUnavailableError("down"));
    const out = await whole();
    expect(out).toContain(catalogues[locale].Account.loadError);
    expectHeaderAccountEntries(out, locale, { current: true });
  });
});
