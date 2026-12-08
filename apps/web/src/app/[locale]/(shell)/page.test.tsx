import { NextIntlClientProvider } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import en from "../../../../messages/en.json";
import he from "../../../../messages/he.json";
import HomePage from "./page";

const catalogues = { he, en } as const;

describe.each([
  ["he", "/sign-in", "/sign-up"],
  ["en", "/en/sign-in", "/en/sign-up"],
] as const)("home page in %s", (locale, signIn, signUp) => {
  const m = catalogues[locale];
  const html = renderToStaticMarkup(
    <NextIntlClientProvider locale={locale} messages={m} timeZone="Asia/Jerusalem">
      <HomePage />
    </NextIntlClientProvider>,
  );

  // T217: the panel's heading, the mark above a centred page title.
  it("has the page's one h1 at the page-title step, under the brand mark", () => {
    expect(html.match(/<h1\b/g)).toHaveLength(1);
    expect(html).toMatch(
      /<svg aria-hidden="true"[^>]*>.*<\/svg><h1 class="[^"]*\btext-h1\b[^"]*">/,
    );
    expect(html).toContain(`>${m.Home.title}</h1>`);
  });

  it("has the sign-in link, as before, full width, its chevron decorative", () => {
    expect(html).toMatch(
      new RegExp(`<a[^>]*href="${signIn}"[^>]*>${m.Home.signIn}<svg aria-hidden="true"[^>]*>`),
    );
    const signInTag = new RegExp(`<a[^>]*href="${signIn}"[^>]*>`).exec(html)![0];
    expect(signInTag).toContain("w-full");
  });

  it("has a sign-up link next to it, as a secondary button", () => {
    expect(html).toMatch(new RegExp(`<a[^>]*href="${signUp}"[^>]*>${m.Home.signUp}</a>`));
    const signUpTag = new RegExp(`<a[^>]*href="${signUp}"[^>]*>`).exec(html)![0];
    const signInTag = new RegExp(`<a[^>]*href="${signIn}"[^>]*>`).exec(html)![0];
    expect(signUpTag).toContain("bg-card");
    expect(signUpTag).toContain("border-border");
    expect(signInTag).not.toContain("bg-card");
    expect(signInTag).toContain("bg-primary");
    expect(html.indexOf(signIn)).toBeLessThan(html.indexOf(signUp));
  });
});
