import { AuthRetryableFetchError } from "@supabase/supabase-js";
import { buttonVariants } from "@aibos/ui";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { redirectTarget } from "../../../../auth/test-support";
import {
  catalogues,
  esc,
  expectHeaderAccountEntries,
  expectHeaderFrame,
  expectNoAccountEntries,
  html,
  ID,
  OTHER_ID,
  view,
} from "../../../../test-support/businesses";

vi.mock("next/navigation", async (original) =>
  (await import("../../../../test-support/navigation")).withNavigation(await original()),
);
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
  BusinessesLayout({ params: Promise.resolve({ locale }), children: <main>page body</main> });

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
    const out = html(locale, await layout(locale));
    expectHeaderFrame(out, locale);
    expect(out).toContain("<main>page body</main>");
    expect(session.requireUser).toHaveBeenCalledWith(locale, "/businesses");
  });

  // T072: the call to action is a link to the create page: `Businesses.createCta`, exactly once.
  const createLinks = (out: string) =>
    [...out.matchAll(/<a [^>]*href="([^"]*\/businesses\/new)"[^>]*>(.*?)<\/a>/g)].map((m) => [
      m[1],
      m[2],
    ]);

  it("empty: the title, the empty text and the call to action under it, with no list", async () => {
    api.listBusinesses.mockResolvedValue({ status: "ok", businesses: [] });
    const out = html(locale, await page(locale));
    expect(out).toMatch(new RegExp(`<h1 class="text-h1[^"]*">${m.Businesses.title}</h1>`));
    expect(out).toContain(esc(m.Businesses.empty));
    expect(out).not.toContain("<ul");
    expect(out).not.toContain("<button");
    expect(createLinks(out)).toEqual([[`${prefix}/businesses/new`, m.Businesses.createCta]]);
    // QA-8: it is the primary button, not a bare link.
    expect(out).toContain(`<a class="${esc(buttonVariants())}" href="${prefix}/businesses/new">`);
    expect(out.match(/<a /g)).toHaveLength(1);
    // Under the empty text, in the empty state (T218), not in the page header with the title.
    expect(out.indexOf(esc(m.Businesses.empty))).toBeLessThan(out.indexOf("<a "));
    expect(out.indexOf('data-slot="empty-state"')).toBeLessThan(out.indexOf("<a "));
    const header = /<div data-slot="page-header".*?<\/h1>.*?<\/div>/s.exec(out)![0];
    expect(header).not.toContain("<a ");
  });

  it("list: the call to action is in the page header with the title, once", async () => {
    api.listBusinesses.mockResolvedValue({ status: "ok", businesses: [view()] });
    const out = html(locale, await page(locale));
    expect(createLinks(out)).toEqual([[`${prefix}/businesses/new`, m.Businesses.createCta]]);
    expect(out).toContain(`<a class="${esc(buttonVariants())}" href="${prefix}/businesses/new">`);
    // T218: the kit's PageHeader: the title first in the markup, so it is at the start, and the link at the
    // end, in a row that wraps on a phone.
    const header =
      /<div data-slot="page-header" class="([^"]*)">.*?<h1 [^>]*>([^<]*)<\/h1>.*?<a [^>]*href="([^"]*)"/s.exec(
        out,
      );
    expect(header, "the h1 and the link are in one header").toBeTruthy();
    expect(header![1]).toContain("justify-between");
    expect(header![1]).toContain("flex-wrap");
    expect(header![2]).toBe(m.Businesses.title);
    expect(header![3]).toBe(`${prefix}/businesses/new`);
  });

  // Not sorted by id, name or created_at (ascending or descending), so a page that re-sorts fails.
  const THIRD_ID = "ffffffff-ffff-4fff-8fff-ffffffffffff";
  const unsorted = [
    view({
      id: OTHER_ID,
      name: "Zed Hair",
      category: "nail_studio",
      role: "viewer",
      created_at: "2026-12-03T10:00:00Z",
    }),
    view({
      id: THIRD_ID,
      name: "Alpha Nails",
      category: "other",
      role: "operator",
      created_at: "2026-12-01T10:00:00Z",
    }),
    view({
      id: ID,
      name: "סלון דנה",
      category: "barbershop",
      role: "owner",
      created_at: "2026-12-02T10:00:00Z",
    }),
  ];

  it("list: one link per business in the API's order (not re-sorted), labels from the catalogue", async () => {
    api.listBusinesses.mockResolvedValue({ status: "ok", businesses: unsorted });
    const out = html(locale, await page(locale));
    const links = [...out.matchAll(/<a [^>]*href="([^"]*)"[^>]*>(.*?)<\/a>/g)].filter(
      (l) => !l[1]!.endsWith("/businesses/new"),
    );
    expect(links.map((l) => l[1])).toEqual([
      `${prefix}/businesses/${OTHER_ID}`,
      `${prefix}/businesses/${THIRD_ID}`,
      `${prefix}/businesses/${ID}`,
    ]);
    expect(links[0]![2]).toMatch(/<bdi>Zed Hair<\/bdi>/);
    expect(links[0]![2]).toContain(m.Categories.nail_studio);
    expect(links[0]![2]).toContain(m.Businesses.roleViewer);
    expect(links[1]![2]).toMatch(/<bdi>Alpha Nails<\/bdi>/);
    expect(links[1]![2]).toContain(m.Categories.other);
    expect(links[1]![2]).toContain(m.Businesses.roleOperator);
    expect(links[2]![2]).toMatch(/<bdi>סלון דנה<\/bdi>/);
    expect(links[2]![2]).toContain(m.Categories.barbershop);
    expect(links[2]![2]).toContain(m.Businesses.roleOwner);
    expect(out).not.toContain(esc(m.Businesses.empty));
    // The codes are never shown as text.
    expect(out).not.toMatch(/>(barbershop|nail_studio|other|viewer|owner|operator)</);
  });

  // UX-1: the name's block inherits the page direction (a Latin name in Hebrew aligns to the start,
  // like the category line); the <bdi> only isolates its text and is inline (no `block`, no `dir`).
  it("list: the name is an inline <bdi> inside a block that sets no direction", async () => {
    api.listBusinesses.mockResolvedValue({ status: "ok", businesses: unsorted });
    const out = html(locale, await page(locale));
    for (const name of ["Zed Hair", "Alpha Nails", "סלון דנה"]) {
      const match = out.match(new RegExp(`<span class="([^"]*)"><bdi>${name}</bdi></span>`));
      expect(match, name).toBeTruthy();
      expect(match![1]!.split(" ")).toContain("block");
    }
    expect(out).not.toMatch(/<bdi[^>]*(class|dir)=/);
    expect(out).not.toContain("<span dir=");
  });

  // QA-8: a 120-character name with no space must wrap, not widen the page (measured at 1241 px
  // before the fix). The list is a flex column (a grid track grows to its content), its items can
  // shrink (`min-w-0`) and the name breaks anywhere.
  it("list: keeps the classes that make a long name wrap", async () => {
    api.listBusinesses.mockResolvedValue({ status: "ok", businesses: unsorted });
    const out = html(locale, await page(locale));
    expect(out).toMatch(/<ul class="[^"]*\bflex flex-col\b[^"]*">/);
    expect(out).not.toMatch(/<ul class="[^"]*\bgrid\b/);
    expect(out).toMatch(/<li class="[^"]*\bmin-w-0\b[^"]*">/);
    expect(out).toMatch(/<span class="[^"]*\bwrap-anywhere\b[^"]*"><bdi>/);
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

  it("error: the alert text and a retry link to this page, no sign-out of its own (the frame has it), no redirect", async () => {
    api.listBusinesses.mockResolvedValue({ status: "error" });
    const out = html(locale, await page(locale));
    expect(out).toMatch(new RegExp(`<p role="alert"[^>]*>${esc(m.Businesses.loadError)}</p>`));
    expect(out).toMatch(
      new RegExp(`<a href="${prefix}/businesses"[^>]*>${m.Businesses.retry}</a>`),
    );
    // T075 D4: sign-out moved to the layout's header, so the page body holds neither entry.
    expectNoAccountEntries(out, locale);
    expect(out).not.toContain("<form");
    expect(out).not.toContain("<button");
    // The error state has no call to action.
    expect(out).not.toContain("/businesses/new");
    expect(out).not.toContain(m.Businesses.createCta);
  });

  it("error: Auth unavailable shows the same state from the page and from the layout, with no API call", async () => {
    session.requireUser.mockRejectedValue(new AuthUnavailableError("down"));
    for (const element of [await page(locale), await layout(locale)]) {
      const out = html(locale, element);
      expect(out).toContain(esc(m.Businesses.loadError));
      expect(out).not.toContain("page body");
    }
    expect(api.listBusinesses).not.toHaveBeenCalled();
    // The layout's own error state is the whole page, so the layout gives it the header.
    expectHeaderFrame(html(locale, await layout(locale)), locale);
    expectHeaderAccountEntries(html(locale, await layout(locale)), locale);
  });

  // T075 D2/A3/A4: the layout is what carries the account link and sign-out for every state of the
  // list: the page, its error state (the retry link stays in the page) and the layout's own Auth-down.
  it("layout: the header holds the account link and the sign-out form once each, around the page", async () => {
    const out = html(locale, await layout(locale));
    expectHeaderFrame(out, locale);
    expectHeaderAccountEntries(out, locale);
  });

  it("the list and its error state, inside the layout: still once each", async () => {
    for (const result of [
      { status: "ok", businesses: [view()] },
      { status: "ok", businesses: [] },
      { status: "error" },
    ]) {
      api.listBusinesses.mockResolvedValue(result);
      const inside = BusinessesLayout({
        params: Promise.resolve({ locale }),
        children: await page(locale),
      });
      expectHeaderAccountEntries(html(locale, await inside), locale);
    }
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
