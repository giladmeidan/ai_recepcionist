import { AuthRetryableFetchError } from "@supabase/supabase-js";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { redirectTarget } from "../../../../auth/test-support";
import {
  catalogues,
  esc,
  expectHeaderAccountEntries,
  expectHeaderFrame,
  html,
} from "../../../../test-support/businesses";

vi.mock("next/navigation", async (original) =>
  (await import("../../../../test-support/navigation")).withNavigation(await original()),
);
const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../../../../auth/session", async (original) => ({
  ...(await original<typeof import("../../../../auth/session")>()),
  requireUser: session.requireUser,
}));
vi.mock("../../../../business/actions", () => ({ createBusinessAction: vi.fn() }));
vi.mock("next-intl/server", () => ({ getTranslations: vi.fn() }));

import { AuthUnavailableError, redirectToSignIn } from "../../../../auth/session";
import { keepDraft, registerDraftReader } from "../../../../business/create-draft";
import { timeZoneOptions } from "../../../../business/rules";
import NewBusinessPage from "./page";

const page = (locale: string) => NewBusinessPage({ params: Promise.resolve({ locale }) });

beforeEach(() => {
  session.requireUser.mockReset();
  session.requireUser.mockResolvedValue({ claims: {}, accessToken: "tok" });
});

describe("the create-business page: the session", () => {
  it.each(["he", "en"] as const)(
    "checks the session for its own constant path (%s)",
    async (locale) => {
      await page(locale);
      expect(session.requireUser).toHaveBeenCalledTimes(1);
      expect(session.requireUser).toHaveBeenCalledWith(locale, "/businesses/new");
    },
  );

  it.each([
    ["he", "/sign-in?next=%2Fbusinesses%2Fnew"],
    ["en", "/en/sign-in?next=%2Fbusinesses%2Fnew"],
  ])("signed out (%s): redirects to sign-in", async (locale, target) => {
    session.requireUser.mockImplementation(() =>
      redirectToSignIn(locale as "he", "/businesses/new"),
    );
    expect(await redirectTarget(() => page(locale))).toBe(target);
  });

  it("is a 404 for a locale that does not exist, and checks no session", async () => {
    await expect(page("xx")).rejects.toMatchObject({ digest: expect.stringContaining("404") });
    expect(session.requireUser).not.toHaveBeenCalled();
  });

  it("does not swallow other errors", async () => {
    session.requireUser.mockRejectedValue(new AuthRetryableFetchError("x", 0));
    await expect(page("en")).rejects.toBeInstanceOf(AuthRetryableFetchError);
  });
});

describe.each(["he", "en"] as const)("the create-business page in %s", (locale) => {
  const m = catalogues[locale];
  const prefix = locale === "he" ? "" : "/en";

  // T073 D1: the create page has the header, not the sidebar, and in both of its states one link back
  // to the list, inside `<main>` and above the title.
  it.each([
    ["the form", () => {}],
    [
      "Auth unavailable",
      () => session.requireUser.mockRejectedValue(new AuthUnavailableError("down")),
    ],
  ])(
    "%s: in the header frame, with the link back to the businesses list",
    async (_state, arrange) => {
      arrange();
      const out = html(locale, await page(locale));
      expectHeaderFrame(out, locale);
      // T075 D2/A4: the account link and sign-out are in the header, once each, in both states.
      expectHeaderAccountEntries(out, locale);
      const links = [...out.matchAll(/<a [^>]*href="([^"]*)"[^>]*>([^<]*)<\/a>/g)].filter(
        (link) => link[2] === m.Sidebar.allBusinesses,
      );
      expect(links.map((link) => link[1])).toEqual([`${prefix}/businesses`]);
      expect(out.indexOf("<main")).toBeLessThan(links[0]!.index);
      expect(links[0]!.index).toBeLessThan(out.indexOf("<h1"));
    },
  );

  // T218 (review UX #2), T221 (design-system §14: a single form sits on the page ground): the form, open, as a
  // section with its heading and its explanation, then, under it at every width, what happens next as a quiet
  // section: no card anywhere, no link, no button.
  it("shows the title, the open form, what happens next under it, with the server's zone list", async () => {
    const out = html(locale, await page(locale));
    expect(out).toMatch(new RegExp(`<h1 class="text-h1[^"]*">${esc(m.CreateBusiness.title)}</h1>`));
    const main = /<main\b.*<\/main>/s.exec(out)![0];
    expect(main).not.toContain('data-slot="card"');
    const form = /<section aria-labelledby="([^"]+)"[^>]*>(.*?)<\/section>/s.exec(main)!;
    expect(form[2]).toMatch(
      new RegExp(`^<h2 id="${form[1]}" class="text-h3">${esc(m.CreateBusiness.formTitle)}</h2>`),
    );
    expect(form[2]).toContain(esc(m.CreateBusiness.formLead));
    expect(form[2]).toContain("<form");
    const panel = /<aside aria-labelledby="[^"]+"[^>]*>.*<\/aside>/s.exec(main)![0];
    expect(main.indexOf("</form>")).toBeLessThan(main.indexOf("<aside"));
    expect(panel).not.toMatch(/<(a|button|form)\b|data-slot="card"/);
    expect(main).not.toMatch(/\b(sm|md|lg|xl):grid-cols-\[/);
    expect(panel).toContain(esc(m.CreateBusiness.nextTitle));
    expect(panel).toContain(esc(m.CreateBusiness.nextNote));
    expect([...panel.matchAll(/<li\b/g)]).toHaveLength(4);
    for (const key of ["interview", "sources", "publish", "try"] as const) {
      expect(panel).toContain(esc(m.CreateBusiness.next[key].title));
      expect(panel).toContain(esc(m.CreateBusiness.next[key].text));
    }
    // Two forms: sign-out in the header, and the create form. Only the create form is
    // inside `<main>`.
    expect(out.match(/<form\b/g)).toHaveLength(2);
    expect(main.match(/<form\b/g)).toHaveLength(1);
    expect(main).toContain(`name="locale" value="${locale}"`);
    // T361: Israel's zone is ready and no list is shown.
    expect(main).toContain('<input type="hidden" name="time_zone" value="Asia/Jerusalem"/>');
    expect(main).not.toContain("<select");
  });

  it("the list, once there, offers the server's zones", async () => {
    // A draft with another zone, as the language switch leaves one, shows the list from the start.
    const unregister = registerDraftReader(() => ({ name: "", timeZone: "UTC", category: "" }));
    keepDraft();
    const out = html(locale, await page(locale));
    unregister();
    const offered = [...out.matchAll(/<option value="([^"]*)"/g)].map((match) => match[1]);
    expect(offered).toEqual([...timeZoneOptions()]);
    expect(out).toContain('<option value="UTC" selected="">');
  });

  it("Auth unavailable: the error state, with no create form, no redirect and no other check", async () => {
    session.requireUser.mockRejectedValue(new AuthUnavailableError("down"));
    const out = html(locale, await page(locale));
    expect(out).toMatch(new RegExp(`<h1 class="text-h1[^"]*">${esc(m.CreateBusiness.title)}</h1>`));
    expect(out).toMatch(new RegExp(`<p role="alert"[^>]*>${esc(m.CreateBusiness.loadError)}</p>`));
    // T218: the list's error look: the message in a danger alert, after the title.
    expect(out).toContain('data-slot="alert" data-tone="danger"');
    expect(out).toMatch(
      new RegExp(`<a href="${prefix}/businesses/new"[^>]*>${esc(m.Businesses.retry)}</a>`),
    );
    // The one form is the header's sign-out form (T075 D4: the page's own button is gone), and
    // nothing of the page's `<main>` is a form.
    expect(out.match(/<form\b/g)).toHaveLength(1);
    const main = /<main\b.*<\/main>/s.exec(out)![0];
    expect(main).not.toContain("<form");
    expect(main).not.toContain("<button");
    expect(out).toMatch(new RegExp(`<button[^>]*>.*${esc(m.Account.signOut)}.*</button>`));
    expect(out).not.toContain("time_zone");
    expect(out).not.toContain('name="category"');
    expect(out).not.toContain('name="name"');
    expect(session.requireUser).toHaveBeenCalledWith(locale, "/businesses/new");
  });
});

describe("the create-business page: metadata", () => {
  it("has the page title from CreateBusiness.pageTitle", async () => {
    const { getTranslations } = await import("next-intl/server");
    vi.mocked(getTranslations).mockImplementation(
      (async ({ locale }: { locale: "he" | "en" }) =>
        (key: string) =>
          (catalogues[locale].CreateBusiness as Record<string, unknown>)[key]) as never,
    );
    const { generateMetadata } = await import("./page");
    for (const locale of ["he", "en"] as const) {
      expect(await generateMetadata({ params: Promise.resolve({ locale }) })).toEqual({
        title: catalogues[locale].CreateBusiness.pageTitle,
      });
    }
    expect(await generateMetadata({ params: Promise.resolve({ locale: "xx" }) })).toEqual({});
  });
});
