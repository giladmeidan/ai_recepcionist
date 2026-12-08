import { createTranslator, NextIntlClientProvider } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import en from "../../../../messages/en.json";
import he from "../../../../messages/he.json";

const catalogues = { he, en } as const;
// `getTranslations` needs the request config the Next plugin sets up; a plain translator does the same job.
vi.mock("next-intl/server", () => ({
  getTranslations: async ({ locale, namespace }: { locale: "he" | "en"; namespace: "SignIn" }) =>
    createTranslator({ locale, messages: catalogues[locale], namespace }),
}));

// Whether Auth offers Google (T215): off unless a test turns it on.
const google = vi.hoisted(() => ({ enabled: false }));
vi.mock("../../../auth/auth-settings", () => ({ isGoogleEnabled: async () => google.enabled }));
beforeEach(() => {
  google.enabled = false;
});

import SignInPage from "./page";

async function render(locale: string, next?: string | string[], error?: string | string[]) {
  const element = await SignInPage({
    params: Promise.resolve({ locale }),
    searchParams: Promise.resolve({
      ...(next === undefined ? {} : { next }),
      ...(error === undefined ? {} : { error }),
    }),
  });
  const messages = catalogues[locale === "en" ? "en" : "he"];
  return renderToStaticMarkup(
    <NextIntlClientProvider
      locale={locale === "en" ? "en" : "he"}
      messages={messages}
      timeZone="Asia/Jerusalem"
    >
      {element}
    </NextIntlClientProvider>,
  );
}

describe("sign-in page", () => {
  it.each([
    ["he", he],
    ["en", en],
  ] as const)(
    "shows the title and the form in %s, and gives the form its own locale",
    async (locale, m) => {
      const html = await render(locale);
      expect(html).toContain(m.SignIn.title);
      expect(html).toContain(`name="locale" value="${locale}"`);
    },
  );

  // T217: the panel is the frame's (the layout's `AuthFrame`), so no card of its own inside it.
  it("opens <main> with the mark and the title, and ends it with the centred cross link", async () => {
    const html = await render("en");
    const top =
      /^<main><div class="([^"]*)"><svg aria-hidden="true"[^>]*>.*?<\/svg><h1 class="([^"]*)"/.exec(
        html,
      );
    expect(top, "the heading opens <main>, the mark first").toBeTruthy();
    expect(top![1]!.split(" ")).toEqual(expect.arrayContaining(["items-center", "text-center"]));
    expect(top![2]!.split(" ")).toContain("text-h1");
    expect(html).not.toContain('data-slot="card"');
    expect(html).toMatch(
      /<p class="[^"]*\btext-center\b[^"]*">[^<]*<a [^>]*>[^<]*<\/a>[^<]*<\/p><\/main>/,
    );
  });

  // T214: a title with one line saying what the page does, then the two ways in.
  it.each([
    ["he", he],
    ["en", en],
  ] as const)("has a description under the title and the two ways in, in %s", async (locale, m) => {
    const html = await render(locale);
    expect(html).toContain(
      `</h1><p class="mt-2 text-small text-muted-foreground">${m.AuthLook.signInIntro}</p>`,
    );
    expect(html).toContain(`aria-label="${m.SignInCode.waysLabel}"`);
    expect(html.indexOf(m.AuthLook.signInIntro)).toBeLessThan(html.indexOf(m.SignInCode.waysLabel));
    expect(html.indexOf(m.SignInCode.waysLabel)).toBeLessThan(html.indexOf("<form"));
  });

  it("passes a safe next path to the form", async () => {
    expect(await render("en", "/a/b")).toContain('name="next" value="/a/b"');
  });

  it.each([
    ["none", undefined],
    ["a hostile one", "//evil.example"],
    ["a dot segment hiding a double slash", "/.//evil.example"],
    ["a scheme", "https://evil.example"],
    ["a list of values", ["/a", "/b"]],
    ["an empty one", ""],
  ])("gives the form /businesses for %s", async (_name, next) => {
    expect(await render("he", next)).toContain('name="next" value="/businesses"');
  });

  describe.each([
    ["he", "/sign-up"],
    ["en", "/en/sign-up"],
  ] as const)("the link to sign-up in %s", (locale, path) => {
    const m = catalogues[locale];
    const text = m.SignIn.noAccount.replace(/<\/?link>/g, "");
    const link = m.SignIn.noAccount.match(/<link>(.*)<\/link>/)![1];

    it("is a sentence with the words linked to sign-up", async () => {
      const html = await render(locale);
      expect(html).toMatch(new RegExp(`<a[^>]*href="${path}"[^>]*>${link}</a>`));
      expect(html.replace(/<[^>]+>/g, "")).toContain(text);
      expect(html.indexOf("</form>")).toBeLessThan(
        html.search(new RegExp(`<a[^>]*href="${path}"`)),
      );
    });

    it("carries a non-default safe next", async () => {
      const html = await render(locale, "/a/b");
      expect(html).toMatch(new RegExp(`<a[^>]*href="${path}\\?next=%2Fa%2Fb"`));
    });

    it.each(["//evil.example", "/.//evil.example", "https://evil.example", ""])(
      "carries no next for %j",
      async (next) => {
        const html = await render(locale, next);
        expect(html).toMatch(new RegExp(`<a[^>]*href="${path}"`));
        expect(html).not.toContain("evil");
      },
    );

    it("carries /account, which is no longer the default", async () => {
      expect(await render(locale, "/account")).toMatch(
        new RegExp(`<a[^>]*href="${path}\\?next=%2Faccount"`),
      );
    });

    it("carries no next for /businesses", async () => {
      expect(await render(locale, "/businesses")).toMatch(new RegExp(`<a[^>]*href="${path}"`));
    });
  });

  // T092 B9, D12: the way into password recovery. Its own line between the form and the sign-up
  // sentence, and it never carries a `next`: there is none in the recovery flow.
  describe.each([
    ["he", "/forgot-password"],
    ["en", "/en/forgot-password"],
  ] as const)("the link to password recovery in %s", (locale, path) => {
    const m = catalogues[locale];
    const link = (html: string) =>
      new RegExp(
        `<a[^>]*href="${path}"[^>]*>${m.SignIn.forgotPassword.replace(/[?.*+^$]/g, "\\$&")}</a>`,
      ).exec(html);

    it("is on its own line, after the form and before the sign-up sentence", async () => {
      const html = await render(locale);
      expect(link(html), "the link").toBeTruthy();
      const at = html.search(new RegExp(`<a[^>]*href="${path}"`));
      expect(html.indexOf("</form>")).toBeLessThan(at);
      expect(at).toBeLessThan(html.search(/<a[^>]*href="[^"]*sign-up/));
      const own = /<p[^>]*>(<a[^>]*href="[^"]*forgot-password"[^>]*>[^<]*<\/a>)<\/p>/.exec(html);
      expect(own, "a paragraph that holds nothing but the link").toBeTruthy();
    });

    it.each([undefined, "/a/b", "/account", "//evil.example", "https://evil.example"])(
      "carries no next, even when sign-in has next=%s",
      async (next) => {
        const html = await render(locale, next);
        expect(link(html)).toBeTruthy();
        expect(html).not.toMatch(/<a[^>]*forgot-password[^"]*[?&]next=/);
      },
    );

    it("leaves the sign-up link its next", async () => {
      const html = await render(locale, "/a/b");
      expect(html).toMatch(
        new RegExp(`<a[^>]*href="${locale === "en" ? "/en" : ""}/sign-up\\?next=%2Fa%2Fb"`),
      );
    });

    it("leaves 28 px between the two links' touch areas (each reaches 14 px past its text)", async () => {
      const html = await render(locale);
      const gap = /<p class="([^"]*)">[^<]*<a[^>]*href="[^"]*sign-up/.exec(html)![1]!;
      const margin = /(?:^|\s)mt-(\d+)(?:\s|$)/.exec(gap)!;
      expect(Number(margin[1]) * 4).toBeGreaterThanOrEqual(28);
    });
  });

  it("is a 404 for a locale that does not exist", async () => {
    await expect(render("xx")).rejects.toMatchObject({ digest: expect.stringContaining("404") });
  });
});

// T215: "Continue with Google" above the two ways when Auth says Google is on, and the notice the
// callback leaves in `?error=`.
describe("Continue with Google on the sign-in page", () => {
  it.each([
    ["he", he],
    ["en", en],
  ] as const)("is not on the page when Auth says Google is off (%s)", async (locale, m) => {
    const html = await render(locale);
    expect(html).not.toContain(m.Google.button);
    expect(html).not.toContain("google-g.svg");
  });

  it.each([
    ["he", he],
    ["en", en],
  ] as const)(
    "is a form above the two ways, with the divider between, in %s",
    async (locale, m) => {
      google.enabled = true;
      const html = await render(locale, "/a/b");
      expect(html).toContain(m.Google.button);
      expect(html).toContain(`>${m.Google.or}<`);
      const form = /<form[^>]*>(?:(?!<\/form>).)*google-g\.svg(?:(?!<\/form>).)*<\/form>/.exec(
        html,
      );
      expect(form, "the button's own form").toBeTruthy();
      expect(form![0]).toContain('name="next" value="/a/b"');
      expect(form![0]).toContain(`name="locale" value="${locale}"`);
      const or = html.indexOf(`>${m.Google.or}<`);
      expect(html.indexOf(m.Google.button)).toBeLessThan(or);
      expect(or).toBeLessThan(html.indexOf(m.SignInCode.waysLabel));
      expect(html.indexOf(m.AuthLook.signInIntro)).toBeLessThan(html.indexOf(m.Google.button));
    },
  );

  it.each([
    ["google", "noticeGoogle"],
    ["unavailable", "noticeUnavailable"],
  ] as const)(
    "?error=%s shows its notice above the form, in both languages",
    async (error, key) => {
      for (const [locale, m] of [
        ["he", he],
        ["en", en],
      ] as const) {
        const html = await render(locale, undefined, error);
        const text = m.Google[key].replace("'", "&#x27;"); // the markup escapes the apostrophe
        expect(html).toContain(text);
        expect(html.indexOf(text)).toBeLessThan(html.indexOf("<form"));
      }
    },
  );

  it.each([undefined, "", "other", "link", ["google", "google"]])(
    "?error=%j shows no notice",
    async (error) => {
      const html = await render("en", undefined, error);
      expect(html).not.toContain("couldn&#x27;t sign you in with Google");
      expect(html).not.toContain("unavailable right now");
    },
  );

  it("shows the notice even with the button hidden (Auth down when the page was made)", async () => {
    expect(await render("en", undefined, "unavailable")).toContain("unavailable right now");
  });
});
