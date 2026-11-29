import { createTranslator, NextIntlClientProvider } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import en from "../../../../messages/en.json";
import he from "../../../../messages/he.json";

const catalogues = { he, en } as const;
// `getTranslations` needs the request config the Next plugin sets up; a plain translator does the same job.
vi.mock("next-intl/server", () => ({
  getTranslations: async ({
    locale,
    namespace,
  }: {
    locale: "he" | "en";
    namespace: "SignIn" | "SignUp";
  }) => createTranslator({ locale, messages: catalogues[locale], namespace }),
}));

import SignUpPage, { generateMetadata } from "./page";

async function render(locale: string, next?: string | string[]) {
  const element = await SignUpPage({
    params: Promise.resolve({ locale }),
    searchParams: Promise.resolve(next === undefined ? {} : { next }),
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

describe("sign-up page", () => {
  it.each([
    ["he", he],
    ["en", en],
  ] as const)(
    "shows the title and the sign-up form in %s, and gives the form its own locale",
    async (locale, m) => {
      const html = await render(locale);
      expect(html).toMatch(new RegExp(`<h1[^>]*>${m.SignUp.title}</h1>`));
      expect(html).toContain(`name="locale" value="${locale}"`);
      expect(html).toContain('autoComplete="new-password"');
      expect(html).toMatch(/<main>/);
    },
  );

  it.each([
    ["he", he],
    ["en", en],
  ] as const)("has the page title from SignUp.pageTitle in %s", async (locale, m) => {
    expect(await generateMetadata({ params: Promise.resolve({ locale }) })).toEqual({
      title: m.SignUp.pageTitle,
    });
    expect(await generateMetadata({ params: Promise.resolve({ locale: "xx" }) })).toEqual({});
  });

  it("passes a safe next path to the form", async () => {
    expect(await render("en", "/a/b")).toContain('name="next" value="/a/b"');
  });

  it.each([
    ["none", undefined],
    ["a hostile one", "//evil.example"],
    ["a dot segment hiding a double slash", "/.//evil.example"],
    ["a scheme", "https://evil.example"],
    ["a backslash", "/\\evil.example"],
    ["an encoded double slash", "/%2F%2Fevil.example"],
    ["a list of values", ["/a", "/b"]],
    ["an empty one", ""],
  ])("gives the form /account for %s", async (_name, next) => {
    for (const locale of ["he", "en"]) {
      const html = await render(locale, next);
      expect(html).toContain('name="next" value="/account"');
      expect(html).not.toContain("evil");
    }
  });

  describe.each([
    ["he", "/sign-in"],
    ["en", "/en/sign-in"],
  ] as const)("the link to sign-in in %s", (locale, path) => {
    const m = catalogues[locale];
    const link = m.SignUp.haveAccount.match(/<link>(.*)<\/link>/)![1];

    it("is a sentence with the words linked to sign-in, under the form", async () => {
      const html = await render(locale);
      expect(html).toMatch(new RegExp(`<a[^>]*href="${path}"[^>]*>${link}</a>`));
      expect(html.replace(/<[^>]+>/g, "")).toContain(
        m.SignUp.haveAccount.replace(/<\/?link>/g, ""),
      );
      expect(html.indexOf("</form>")).toBeLessThan(
        html.search(new RegExp(`<a[^>]*href="${path}"`)),
      );
    });

    it("carries a non-default safe next", async () => {
      expect(await render(locale, "/a/b")).toMatch(
        new RegExp(`<a[^>]*href="${path}\\?next=%2Fa%2Fb"`),
      );
    });

    it.each(["//evil.example", "/.//evil.example", "https://evil.example", "", "/account"])(
      "carries no next for %j",
      async (next) => {
        const html = await render(locale, next);
        expect(html).toMatch(new RegExp(`<a[^>]*href="${path}"`));
        expect(html).not.toContain("evil");
      },
    );
  });

  it("gives the cross link a 44 px tap target and a focus ring with the design's offset, visible in forced colours", async () => {
    const html = await render("en");
    const classes = /<a class="([^"]*)" href="\/en\/sign-in"/.exec(html)?.[1] ?? "";
    expect(classes).toContain("min-h-11");
    expect(classes).toContain("focus-visible:ring-2");
    expect(classes).toContain("focus-visible:ring-offset-2");
    expect(classes).toContain("focus-visible:ring-offset-background");
    // `outline-none` would leave nothing to draw in forced-colours mode.
    expect(classes).toContain("outline-hidden");
    expect(classes).not.toContain("outline-none");
    expect(classes).toContain("text-primary");
  });

  it("is a 404 for a locale that does not exist", async () => {
    await expect(render("xx")).rejects.toMatchObject({ digest: expect.stringContaining("404") });
  });
});
