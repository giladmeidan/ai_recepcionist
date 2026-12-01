import { AuthRetryableFetchError } from "@supabase/supabase-js";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { redirectTarget } from "../../../../auth/test-support";
import { catalogues, esc, html, ID, OTHER_ID, view } from "../../../../test-support/businesses";

const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../../../../auth/session", async (original) => ({
  ...(await original<typeof import("../../../../auth/session")>()),
  requireUser: session.requireUser,
}));
const api = vi.hoisted(() => ({ listBusinesses: vi.fn() }));
vi.mock("../../../../api/businesses", () => api);
vi.mock("next-intl/server", () => ({ getTranslations: vi.fn() }));

import { AuthUnavailableError } from "../../../../auth/session";
import BusinessesLayout from "./layout";
import BusinessesPage from "./page";

const page = (locale: string) => BusinessesPage({ params: Promise.resolve({ locale }) });
const layout = (locale: string) =>
  BusinessesLayout({ params: Promise.resolve({ locale }), children: <p>page body</p> });

beforeEach(() => {
  session.requireUser.mockReset();
  api.listBusinesses.mockReset();
  session.requireUser.mockResolvedValue({ claims: {}, accessToken: "tok" });
  api.listBusinesses.mockResolvedValue({ status: "ok", businesses: [view()] });
});

describe("businesses page: the session and the API call", () => {
  it("checks the session for its own path, before asking the API", async () => {
    await page("en");
    expect(session.requireUser).toHaveBeenCalledWith("en", "/businesses");
    expect(session.requireUser.mock.invocationCallOrder[0]).toBeLessThan(
      api.listBusinesses.mock.invocationCallOrder[0] ?? 0,
    );
  });

  it("forwards the access token to the API", async () => {
    await page("he");
    expect(api.listBusinesses).toHaveBeenCalledWith("tok");
  });

  it.each([
    ["he", "/sign-in?next=%2Fbusinesses"],
    ["en", "/en/sign-in?next=%2Fbusinesses"],
  ])("signed out (%s): redirects to sign-in and does not ask the API", async (locale, target) => {
    const { redirectToSignIn } = await import("../../../../auth/session");
    session.requireUser.mockImplementation(() => redirectToSignIn(locale as "he", "/businesses"));
    expect(await redirectTarget(() => page(locale))).toBe(target);
    expect(await redirectTarget(() => layout(locale))).toBe(target);
    expect(api.listBusinesses).not.toHaveBeenCalled();
  });

  it.each([
    ["he", "/sign-in?next=%2Fbusinesses"],
    ["en", "/en/sign-in?next=%2Fbusinesses"],
  ])("redirects to sign-in when the API refuses the token (%s)", async (locale, target) => {
    api.listBusinesses.mockResolvedValue({ status: "unauthenticated" });
    expect(await redirectTarget(() => page(locale))).toBe(target);
  });

  it("is a 404 for a locale that does not exist, and checks no session", async () => {
    await expect(page("xx")).rejects.toMatchObject({ digest: expect.stringContaining("404") });
    await expect(layout("xx")).rejects.toMatchObject({ digest: expect.stringContaining("404") });
    expect(session.requireUser).not.toHaveBeenCalled();
  });

  it("does not swallow other errors", async () => {
    session.requireUser.mockRejectedValue(new AuthRetryableFetchError("x", 0));
    await expect(page("en")).rejects.toBeInstanceOf(AuthRetryableFetchError);
    await expect(layout("en")).rejects.toBeInstanceOf(AuthRetryableFetchError);
  });
});

describe.each(["he", "en"] as const)("businesses page states in %s", (locale) => {
  const m = catalogues[locale];
  const prefix = locale === "he" ? "" : "/en";

  it("layout: runs the session check first and renders the page after it", async () => {
    expect(html(locale, await layout(locale))).toContain("page body");
    expect(session.requireUser).toHaveBeenCalledWith(locale, "/businesses");
  });

  it("empty: the title and the empty text, with no list and no create button", async () => {
    api.listBusinesses.mockResolvedValue({ status: "ok", businesses: [] });
    const out = html(locale, await page(locale));
    expect(out).toContain(`<h1 class="text-2xl font-medium">${m.Businesses.title}</h1>`);
    expect(out).toContain(esc(m.Businesses.empty));
    expect(out).not.toContain("<ul");
    expect(out).not.toContain("<a ");
    expect(out).not.toContain("<button");
  });

  it("list: one link per business in the API's order, name in <bdi>, labels from the catalogue", async () => {
    api.listBusinesses.mockResolvedValue({
      status: "ok",
      businesses: [
        view({ name: "סלון דנה", category: "barbershop", role: "owner" }),
        view({ id: OTHER_ID, name: "Dana Nails", category: "nail_studio", role: "viewer" }),
      ],
    });
    const out = html(locale, await page(locale));
    const links = [...out.matchAll(/<a [^>]*href="([^"]*)"[^>]*>(.*?)<\/a>/g)];
    expect(links.map((l) => l[1])).toEqual([
      `${prefix}/businesses/${ID}`,
      `${prefix}/businesses/${OTHER_ID}`,
    ]);
    expect(links[0]![2]).toContain("<bdi");
    expect(links[0]![2]).toMatch(/<bdi[^>]*>סלון דנה<\/bdi>/);
    expect(links[0]![2]).toContain(m.Categories.barbershop);
    expect(links[0]![2]).toContain(m.Businesses.roleOwner);
    expect(links[1]![2]).toMatch(/<bdi[^>]*>Dana Nails<\/bdi>/);
    expect(links[1]![2]).toContain(m.Categories.nail_studio);
    expect(links[1]![2]).toContain(m.Businesses.roleViewer);
    expect(out).not.toContain(esc(m.Businesses.empty));
    // The codes are never shown as text.
    expect(out).not.toMatch(/>(barbershop|nail_studio|viewer|owner)</);
  });

  it.each([
    ["owner", "roleOwner"],
    ["administrator", "roleAdministrator"],
    ["operator", "roleOperator"],
    ["viewer", "roleViewer"],
  ] as const)("list: the %s role shows its label", async (role, key) => {
    api.listBusinesses.mockResolvedValue({ status: "ok", businesses: [view({ role })] });
    expect(html(locale, await page(locale))).toContain(m.Businesses[key]);
  });

  it("list: a business name is text, never markup", async () => {
    api.listBusinesses.mockResolvedValue({
      status: "ok",
      businesses: [view({ name: "<img src=x onerror=alert(1)>" })],
    });
    const out = html(locale, await page(locale));
    expect(out).not.toContain("<img");
    expect(out).toContain("&lt;img src=x onerror=alert(1)&gt;");
  });

  it("error: the alert text, a retry link to this page and a sign-out form, no redirect", async () => {
    api.listBusinesses.mockResolvedValue({ status: "error" });
    const out = html(locale, await page(locale));
    expect(out).toMatch(new RegExp(`<p role="alert"[^>]*>${esc(m.Businesses.loadError)}</p>`));
    expect(out).toMatch(
      new RegExp(`<a href="${prefix}/businesses"[^>]*>${m.Businesses.retry}</a>`),
    );
    expect(out).toMatch(new RegExp(`<button[^>]*>.*${m.Account.signOut}.*</button>`));
    expect(out).toContain(`name="locale" value="${locale}"`);
  });

  it("error: Auth unavailable shows the same state from the page and from the layout, with no API call", async () => {
    session.requireUser.mockRejectedValue(new AuthUnavailableError("down"));
    for (const element of [await page(locale), await layout(locale)]) {
      const out = html(locale, element);
      expect(out).toContain(esc(m.Businesses.loadError));
      expect(out).not.toContain("page body");
    }
    expect(api.listBusinesses).not.toHaveBeenCalled();
  });
});

describe("businesses page: metadata", () => {
  it("has the page title from Businesses.pageTitle", async () => {
    const { getTranslations } = await import("next-intl/server");
    vi.mocked(getTranslations).mockImplementation(
      (async ({ locale }: { locale: "he" | "en" }) =>
        (key: string) =>
          (catalogues[locale].Businesses as Record<string, string>)[key]) as never,
    );
    const { generateMetadata } = await import("./page");
    for (const locale of ["he", "en"] as const) {
      expect(await generateMetadata({ params: Promise.resolve({ locale }) })).toEqual({
        title: catalogues[locale].Businesses.pageTitle,
      });
    }
    expect(await generateMetadata({ params: Promise.resolve({ locale: "xx" }) })).toEqual({});
  });
});
