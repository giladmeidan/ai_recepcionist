import { AuthRetryableFetchError } from "@supabase/supabase-js";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { redirectTarget } from "../../../../auth/test-support";
import { catalogues, esc, html, ID, view } from "../../../../test-support/businesses";

// React `cache` does not cache outside a server render, so the unit tests give it a per-"request"
// memo: `requests.reset()` starts a new request. Without this the "one API call per request" test
// could not tell a cached call from two.
const requests = vi.hoisted(() => {
  const memos: Map<string, unknown>[] = [];
  return { memos, reset: () => memos.forEach((memo) => memo.clear()) };
});
vi.mock("react", async (original) => ({
  ...(await original<typeof import("react")>()),
  cache: <F extends (...args: never[]) => unknown>(fn: F): F => {
    const memo = new Map<string, unknown>();
    requests.memos.push(memo);
    return ((...args: never[]) => {
      const key = JSON.stringify(args);
      if (!memo.has(key)) memo.set(key, fn(...args));
      return memo.get(key);
    }) as F;
  },
}));
const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../../../../auth/session", async (original) => ({
  ...(await original<typeof import("../../../../auth/session")>()),
  requireUser: session.requireUser,
}));
const api = vi.hoisted(() => ({ getBusiness: vi.fn() }));
vi.mock("../../../../api/businesses", () => api);
vi.mock("next-intl/server", () => ({ getTranslations: vi.fn() }));

import { AuthUnavailableError, redirectToSignIn } from "../../../../auth/session";
import BusinessLayout from "./layout";
import BusinessPage from "./page";

const layout = (locale: string, id: string) =>
  BusinessLayout({ params: Promise.resolve({ locale, id }), children: <p>page body</p> });
const page = (locale: string, id: string) =>
  BusinessPage({ params: Promise.resolve({ locale, id }) });
const is404 = { digest: expect.stringContaining("404") };

beforeEach(() => {
  requests.reset();
  session.requireUser.mockReset();
  api.getBusiness.mockReset();
  session.requireUser.mockResolvedValue({ claims: {}, accessToken: "tok" });
  api.getBusiness.mockResolvedValue({ status: "ok", business: view() });
});

// The malformed ids of A9 (c) and A10: the check runs first, so nothing else is called.
const MALFORMED = [
  "not-a-uuid",
  "123",
  ID.replaceAll("-", ""),
  `${ID}0`,
  ID.slice(0, -1),
  "%20",
  " ",
  `${ID}\n`,
];

describe.each([
  ["layout", layout],
  ["page", page],
] as const)("dashboard %s: the id check", (_name, render) => {
  it.each(MALFORMED)(
    "answers not-found for %j without a session check or an API call",
    async (id) => {
      await expect(render("he", id)).rejects.toMatchObject(is404);
      await expect(render("en", id)).rejects.toMatchObject(is404);
      expect(session.requireUser).not.toHaveBeenCalled();
      expect(api.getBusiness).not.toHaveBeenCalled();
    },
  );

  it("is a 404 for a locale that does not exist, and checks no session", async () => {
    await expect(render("xx", ID)).rejects.toMatchObject(is404);
    expect(session.requireUser).not.toHaveBeenCalled();
  });

  it("uses the id in lower case for the session path and the API", async () => {
    await render("en", ID.toUpperCase());
    expect(session.requireUser).toHaveBeenCalledWith("en", `/businesses/${ID}`);
    expect(api.getBusiness).toHaveBeenCalledWith("tok", ID);
  });

  it("checks the session before asking the API, with the user's token", async () => {
    await render("he", ID);
    expect(session.requireUser).toHaveBeenCalledWith("he", `/businesses/${ID}`);
    expect(session.requireUser.mock.invocationCallOrder[0]).toBeLessThan(
      api.getBusiness.mock.invocationCallOrder[0] ?? 0,
    );
    expect(api.getBusiness).toHaveBeenCalledWith("tok", ID);
  });

  it.each([
    ["he", `/sign-in?next=%2Fbusinesses%2F${ID}`],
    ["en", `/en/sign-in?next=%2Fbusinesses%2F${ID}`],
  ])(
    "signed out (%s): redirects to sign-in with a next built from the id, no API call",
    async (locale, target) => {
      session.requireUser.mockImplementation((l: "he", path: string) => redirectToSignIn(l, path));
      expect(await redirectTarget(() => render(locale, ID.toUpperCase()))).toBe(target);
      expect(api.getBusiness).not.toHaveBeenCalled();
    },
  );

  it.each([
    ["he", `/sign-in?next=%2Fbusinesses%2F${ID}`],
    ["en", `/en/sign-in?next=%2Fbusinesses%2F${ID}`],
  ])("redirects to sign-in when the API refuses the token (%s)", async (locale, target) => {
    api.getBusiness.mockResolvedValue({ status: "unauthenticated" });
    expect(await redirectTarget(() => render(locale, ID))).toBe(target);
  });

  it("answers not-found when the API says 404 (another user's business or an id that does not exist)", async () => {
    api.getBusiness.mockResolvedValue({ status: "not_found" });
    await expect(render("he", ID)).rejects.toMatchObject(is404);
    await expect(render("en", ID)).rejects.toMatchObject(is404);
  });

  it.each(MALFORMED.slice(0, 2))(
    "a malformed id while signed out is still a 404, not a redirect (%j)",
    async (id) => {
      session.requireUser.mockImplementation((l: "he", path: string) => redirectToSignIn(l, path));
      await expect(render("he", id)).rejects.toMatchObject(is404);
    },
  );

  it("does not swallow other errors", async () => {
    session.requireUser.mockRejectedValue(new AuthRetryableFetchError("x", 0));
    await expect(render("en", ID)).rejects.toBeInstanceOf(AuthRetryableFetchError);
  });
});

describe.each(["he", "en"] as const)("dashboard in %s", (locale) => {
  const m = catalogues[locale];
  const prefix = locale === "he" ? "" : "/en";

  it("layout renders the page after its checks", async () => {
    expect(html(locale, await layout(locale, ID))).toContain("page body");
  });

  it("calls the API once for the layout and the page of one request", async () => {
    await layout(locale, ID);
    await page(locale, ID);
    expect(api.getBusiness).toHaveBeenCalledTimes(1);
    expect(session.requireUser).toHaveBeenCalledTimes(1);
  });

  it.each([
    ["owner", "roleOwner"],
    ["administrator", "roleAdministrator"],
    ["operator", "roleOperator"],
    ["viewer", "roleViewer"],
  ] as const)(
    "shows the title with the name in <bdi>, and a card with the time zone, category and the %s role",
    async (role, key) => {
      api.getBusiness.mockResolvedValue({
        status: "ok",
        business: view({
          name: "Dana & <b>Sons</b>",
          role,
          category: "beauty_salon",
          time_zone: "Europe/London",
        }),
      });
      const out = html(locale, await page(locale, ID));
      const title = m.Dashboard.title.replace("<name></name>", "");
      expect(out).toMatch(
        new RegExp(
          `<h1 class="[^"]*">${title.trim()} ?(<!-- -->)?<bdi>Dana &amp; &lt;b&gt;Sons&lt;/b&gt;</bdi></h1>`,
        ),
      );
      expect(out).not.toContain("<b>");
      expect(out).toMatch(/<div data-slot="card" class="[^"]*rounded-xl[^"]*">/);
      expect(out).toContain('<bdi dir="ltr">Europe/London</bdi>');
      // UX-2: each label/value pair is a `div` with a small gap inside it; the pairs sit in a larger one.
      expect(out).toMatch(/<dl class="[^"]*\bgap-4\b[^"]*">/);
      const pairs = [...out.matchAll(/<div class="([^"]*)"><dt[^>]*>(.*?)<\/dt><dd[^>]*>/g)];
      expect(pairs.map((pair) => pair[2])).toEqual([
        m.Dashboard.timeZone,
        m.Dashboard.category,
        m.Dashboard.role,
      ]);
      for (const pair of pairs) expect(pair[1]!.split(" ")).toContain("gap-1");
      expect(out).toContain(`>${m.Dashboard.timeZone}</dt>`);
      expect(out).toContain(`>${m.Dashboard.category}</dt><dd>${m.Categories.beauty_salon}</dd>`);
      expect(out).toContain(`>${m.Dashboard.role}</dt><dd>${m.Businesses[key]}</dd>`);
    },
  );

  it("shows the error state when the API fails: title, alert, retry to this dashboard, sign-out, no business name", async () => {
    // The result carries a business with a distinctive name that a page which read it on the error
    // path would print (and that the page's own metadata and the session claims would never hold).
    api.getBusiness.mockResolvedValue({
      status: "error",
      business: view({ name: "LEAKED-NAME-XYZ", time_zone: "Mars/Base" }),
    });
    for (const element of [await layout(locale, ID), await page(locale, ID)]) {
      const out = html(locale, element);
      expect(out).toContain(`<h1 class="text-2xl font-medium">${m.Dashboard.errorTitle}</h1>`);
      expect(out).toMatch(new RegExp(`<p role="alert"[^>]*>${esc(m.Dashboard.loadError)}</p>`));
      expect(out).toMatch(
        new RegExp(`<a href="${prefix}/businesses/${ID}"[^>]*>${m.Businesses.retry}</a>`),
      );
      expect(out).toMatch(new RegExp(`<button[^>]*>.*${m.Account.signOut}.*</button>`));
      expect(out).not.toContain("page body");
      expect(out).not.toContain("LEAKED-NAME-XYZ");
      expect(out).not.toContain("Mars/Base");
      expect(out).not.toContain("<bdi");
    }
  });

  it("shows the error state, with no redirect, when Auth is unavailable", async () => {
    session.requireUser.mockRejectedValue(new AuthUnavailableError("down"));
    const out = html(locale, await layout(locale, ID));
    expect(out).toContain(esc(m.Dashboard.loadError));
    expect(api.getBusiness).not.toHaveBeenCalled();
  });
});

describe("dashboard: metadata", () => {
  it("has the page title from Dashboard.pageTitle, with no business name", async () => {
    const { getTranslations } = await import("next-intl/server");
    vi.mocked(getTranslations).mockImplementation(
      (async ({ locale }: { locale: "he" | "en" }) =>
        (key: string) =>
          (catalogues[locale].Dashboard as Record<string, string>)[key]) as never,
    );
    const { generateMetadata } = await import("./page");
    for (const locale of ["he", "en"] as const) {
      expect(await generateMetadata({ params: Promise.resolve({ locale, id: ID }) })).toEqual({
        title: catalogues[locale].Dashboard.pageTitle,
      });
    }
    expect(await generateMetadata({ params: Promise.resolve({ locale: "xx", id: ID }) })).toEqual(
      {},
    );
  });
});
