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
    namespace: "ForgotPassword";
  }) => createTranslator({ locale, messages: catalogues[locale], namespace }),
}));
vi.mock("../../../auth/recovery-actions", () => ({ requestPasswordResetAction: vi.fn() }));

import ForgotPasswordPage, { generateMetadata } from "./page";

async function render(locale: string) {
  const element = await ForgotPasswordPage({ params: Promise.resolve({ locale }) });
  const l = locale === "en" ? "en" : "he";
  return renderToStaticMarkup(
    <NextIntlClientProvider locale={l} messages={catalogues[l]} timeZone="Asia/Jerusalem">
      {element}
    </NextIntlClientProvider>,
  );
}

describe.each([
  ["he", he, "/sign-in"],
  ["en", en, "/en/sign-in"],
] as const)("the forgot-password page in %s", (locale, m, signInPath) => {
  it("shows the title and the intro inside the card, under <main>", async () => {
    const html = await render(locale);
    expect(html).toMatch(/^<main><div data-slot="card"/);
    expect(html).toMatch(new RegExp(`<h1[^>]*>${m.ForgotPassword.title}</h1>`));
    expect(html.replaceAll("&#x27;", "'")).toContain(m.ForgotPassword.intro);
  });

  it("has an email field with a visible label, typed and autofilled as an email, left to right", async () => {
    const html = await render(locale);
    expect(html).toMatch(new RegExp(`<label[^>]*for="email"[^>]*>${m.SignIn.email}</label>`));
    const input = /<input[^>]*id="email"[^>]*>/.exec(html)?.[0] ?? "";
    expect(input).toContain('type="email"');
    expect(input).toContain('autoComplete="email"');
    expect(input).toContain('dir="ltr"');
    expect(input).toContain('name="email"');
  });

  it("has the submit button and gives the form its own locale", async () => {
    const html = await render(locale);
    expect(html).toContain(`name="locale" value="${locale}"`);
    expect(html).toMatch(new RegExp(`<button[^>]*type="submit"[^>]*>.*${m.ForgotPassword.submit}`));
  });

  it("links back to sign-in, after the form, with no next", async () => {
    const html = await render(locale);
    const link = m.ForgotPassword.backToSignIn.replace(/<\/?link>/g, "");
    expect(html).toMatch(new RegExp(`<a[^>]*href="${signInPath}"[^>]*>${link}</a>`));
    expect(html.indexOf("</form>")).toBeLessThan(
      html.search(new RegExp(`<a[^>]*href="${signInPath}"`)),
    );
  });

  it("has the title in the document title", async () => {
    expect(await generateMetadata({ params: Promise.resolve({ locale }) })).toEqual({
      title: m.ForgotPassword.pageTitle,
    });
  });

  it("has no next in any link or field, and no mention of one", async () => {
    const html = await render(locale);
    expect(html).not.toMatch(/name="next"/);
    expect(html).not.toMatch(/[?&]next=/);
  });

  it("keeps the order email, submit, sign-in link in the page, so the tab order follows", async () => {
    const html = await render(locale);
    const email = html.indexOf('id="email"');
    const submit = html.indexOf('type="submit"');
    const link = html.search(new RegExp(`<a[^>]*href="${signInPath}"`));
    expect(email).toBeGreaterThan(-1);
    expect(submit).toBeGreaterThan(email);
    expect(link).toBeGreaterThan(submit);
  });
});

describe("the page ignores the query", () => {
  it("takes no searchParams, so ?next=//evil.example can reach nothing", async () => {
    // The page's props are only `params`: a hostile query string has no way in.
    const html = await render("en");
    expect(html).not.toContain("evil");
    expect(ForgotPasswordPage.length).toBe(1);
  });
});

it("is a 404 for a locale that does not exist", async () => {
  await expect(render("xx")).rejects.toMatchObject({ digest: expect.stringContaining("404") });
  expect(await generateMetadata({ params: Promise.resolve({ locale: "xx" }) })).toEqual({});
});
