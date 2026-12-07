import { NextIntlClientProvider } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import en from "../../messages/en.json";
import he from "../../messages/he.json";

vi.mock("../auth/actions", () => ({ signInAction: vi.fn(), signUpAction: vi.fn() }));
vi.mock("../auth/code-actions", () => ({ requestCodeAction: vi.fn(), verifyCodeAction: vi.fn() }));

import { SignInWays, type SignInWay } from "./sign-in-ways";

const catalogues = { he, en } as const;
const render = (locale: "he" | "en", way?: SignInWay, email = "") =>
  renderToStaticMarkup(
    <NextIntlClientProvider locale={locale} messages={catalogues[locale]} timeZone="Asia/Jerusalem">
      <SignInWays
        locale={locale}
        next="/account"
        initialWay={way}
        initialEmail={email}
        afterPassword={<p data-testid="forgot">FORGOT</p>}
      />
    </NextIntlClientProvider>,
  );

describe.each(["he", "en"] as const)("the sign-in ways in %s", (locale) => {
  const m = catalogues[locale];
  const buttons = (html: string) =>
    [
      ...html.matchAll(
        /<button type="button" aria-pressed="(true|false)"[^>]*>(?:<svg[\s\S]*?<\/svg>)?([^<]*)<\/button>/g,
      ),
    ].map((match) => [match[2], match[1]]);

  it("is a labelled group of two buttons with the password way pressed by default", () => {
    const html = render(locale);
    expect(html).toContain(`role="group" aria-label="${m.SignInCode.waysLabel}"`);
    expect(buttons(html)).toEqual([
      [m.SignInCode.wayPassword, "true"],
      [m.SignInCode.wayCode, "false"],
    ]);
  });

  it("shows the password form and what the page puts after it, and not the code form", () => {
    const html = render(locale);
    expect(html).toContain('id="password"');
    expect(html).toContain("FORGOT");
    expect(html).not.toContain('autoComplete="one-time-code"');
    // In the row under the password field, inside the password form.
    expect(html.indexOf('id="password"')).toBeLessThan(html.indexOf("FORGOT"));
    expect(html.indexOf("FORGOT")).toBeLessThan(html.indexOf("</form>"));
  });

  it("starts the password form with the address it was given", () => {
    expect(render(locale, "password", "a@example.com")).toContain('value="a@example.com"');
  });

  it("shows the code way, with its button pressed and no password field and no forgot link", () => {
    const html = render(locale, "code", "a@example.com");
    expect(buttons(html)).toEqual([
      [m.SignInCode.wayPassword, "false"],
      [m.SignInCode.wayCode, "true"],
    ]);
    expect(html).toContain('value="a@example.com"');
    expect(html).not.toContain('id="password"');
    expect(html).not.toContain("FORGOT");
    expect(html.indexOf(m.SignInCode.wayCode)).toBeLessThan(html.indexOf("<form"));
  });

  it("has both buttons 44 px tall and the toggle before the form (Tab order)", () => {
    const html = render(locale);
    expect(html.match(/<button type="button" aria-pressed[^>]*class="[^"]*\bh-11\b/g)).toHaveLength(
      2,
    );
    expect(html.indexOf(m.SignInCode.wayCode)).toBeLessThan(html.indexOf("<form"));
  });
});

describe.each(["he", "en"] as const)("show password in %s", (locale) => {
  const m = catalogues[locale];
  it("is a button under the password field on sign-in, with the password hidden", () => {
    const html = render(locale);
    expect(html).toMatch(
      new RegExp(
        `<label[^>]*for="password"[^>]*>${m.SignIn.password}</label>[\\s\\S]*?<input[^>]*id="password"[^>]*>[\\s\\S]*?<button type="button"[^>]*>${m.AuthLook.showPassword}</button>`,
      ),
    );
    expect(html).toMatch(/<input[^>]*type="password"[^>]*id="password"/);
  });
});
