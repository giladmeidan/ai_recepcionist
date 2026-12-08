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
  // The radios of the group, in order: [label, checked].
  const radios = (html: string) =>
    [
      ...html.matchAll(
        /<label [^>]*>(<input type="radio"[^>]*\/>)(?:<span aria-hidden="true"[^>]*><svg\b.*?<\/svg><\/span>)?([^<]*)<\/label>/g,
      ),
    ].map(([, input, label]) => {
      expect(input).toContain('name="sign-in-way"');
      return [label, input!.includes('checked=""'), /value="(\w+)"/.exec(input!)![1]];
    });

  // T217: the kit's segmented control, a named radio group (one Tab stop, arrows between).
  it("is a named radio group of two, with the password way checked by default", () => {
    const html = render(locale);
    expect(html).toMatch(
      new RegExp(`<div role="radiogroup" [^>]*aria-label="${m.SignInCode.waysLabel}"`),
    );
    expect(radios(html)).toEqual([
      [m.SignInCode.wayPassword, true, "password"],
      [m.SignInCode.wayCode, false, "code"],
    ]);
    // A lock and an envelope before the words, decorative.
    expect(
      html.match(/<label [^>]*><input type="radio"[^>]*\/><span aria-hidden="true"/g),
    ).toHaveLength(2);
  });

  it("shows the password form and what the page puts after it, and not the code form", () => {
    const html = render(locale);
    expect(html).toContain('id="password"');
    expect(html).toContain("FORGOT");
    expect(html).not.toContain('autoComplete="one-time-code"');
    expect(html.indexOf("</form>")).toBeLessThan(html.indexOf("FORGOT"));
  });

  it("starts the password form with the address it was given", () => {
    expect(render(locale, "password", "a@example.com")).toContain('value="a@example.com"');
  });

  it("shows the code way, with its radio checked and no password field and no forgot link", () => {
    const html = render(locale, "code", "a@example.com");
    expect(radios(html)).toEqual([
      [m.SignInCode.wayPassword, false, "password"],
      [m.SignInCode.wayCode, true, "code"],
    ]);
    expect(html).toContain('value="a@example.com"');
    expect(html).not.toContain('id="password"');
    expect(html).not.toContain("FORGOT");
    expect(html.indexOf(m.SignInCode.wayCode)).toBeLessThan(html.indexOf("<form"));
  });

  it("has the group full width and before the form (Tab order), outside it (never sent)", () => {
    const html = render(locale);
    const group = /<div role="radiogroup"[^>]*class="([^"]*)"/.exec(html)![1]!.split(" ");
    expect(group).toEqual(expect.arrayContaining(["grid", "w-full"]));
    expect(html.indexOf("sign-in-way")).toBeLessThan(html.indexOf("<form"));
    expect(html.indexOf("</div>", html.indexOf('role="radiogroup"'))).toBeLessThan(
      html.indexOf("<form"),
    );
  });
});

describe.each(["he", "en"] as const)("show password in %s", (locale) => {
  const m = catalogues[locale];
  it("is an icon button inside the password field on sign-in, with the password hidden", () => {
    const html = render(locale);
    expect(html).toMatch(
      new RegExp(
        `<input[^>]*type="password"[^>]*id="password"[^>]*/>.*?<button[^>]*type="button"[^>]*>.*?<span class="sr-only">${m.AuthLook.showPassword}</span></button>`,
      ),
    );
  });
});
