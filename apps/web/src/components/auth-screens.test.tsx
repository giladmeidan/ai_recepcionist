import { NextIntlClientProvider } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import en from "../../messages/en.json";
import he from "../../messages/he.json";
import type { SignUpErrorKey } from "../auth/actions";
import AccountLoading from "../app/[locale]/account/loading";
import { AccountDetails, AccountLoadError } from "./account-view";
import { SignInForm, SignUpForm } from "./sign-in-form";

const catalogues = { he, en } as const;
const ID = "11111111-1111-1111-1111-111111111111";

const intlErrors: unknown[] = [];

function render(locale: "he" | "en", node: React.ReactNode) {
  return renderToStaticMarkup(
    <NextIntlClientProvider
      locale={locale}
      messages={catalogues[locale]}
      timeZone="Asia/Jerusalem"
      onError={(error) => intlErrors.push(error)}
    >
      {node}
    </NextIntlClientProvider>,
  );
}

beforeEach(() => {
  intlErrors.length = 0;
});
afterEach(() => {
  expect(intlErrors).toEqual([]);
});

describe.each(["he", "en"] as const)("sign-in form in %s", (locale) => {
  const m = catalogues[locale];

  it("has a visible label for every field, LTR fields, and the right autocomplete", () => {
    const html = render(locale, <SignInForm locale={locale} next="/account" />);
    expect(html).toContain(`>${m.SignIn.email}</label>`);
    expect(html).toContain(`>${m.SignIn.password}</label>`);
    expect(html).toMatch(/<label[^>]*for="email"/);
    expect(html).toMatch(/<label[^>]*for="password"/);
    expect(html).toMatch(/<input type="email"[^>]*id="email"/);
    expect(html).toContain('autoComplete="email"');
    expect(html).toContain('autoComplete="current-password"');
    expect(html.match(/dir="ltr"/g)).toHaveLength(2);
    expect(html.match(/required/g)).toHaveLength(2);
    expect(html).toMatch(new RegExp(`<button[^>]*>.*${m.SignIn.submit}.*</button>`));
    // `noValidate`: the page's own messages show, not the browser's in its own language.
    expect(html).toMatch(/<form[^>]*noValidate/);
    expect(html).toContain('<input type="hidden" name="locale"');
    expect(html).toContain(`value="${locale}"`);
    expect(html).toContain('name="next" value="/account"');
  });

  it("has an empty alert region with room reserved, and no description, before an error", () => {
    const html = render(locale, <SignInForm locale={locale} next="/account" />);
    // Always in the page, so an error does not push the form around.
    expect(html).toMatch(/<p id="[^"]+" role="alert" class="[^"]*min-h-5[^"]*"><\/p>/);
    expect(html).not.toContain("aria-describedby");
    expect(html).toMatch(/<p role="status" class="sr-only"><\/p>/);
  });

  it.each([
    ["invalidCredentials", false, false],
    ["emailInvalid", true, false],
    ["passwordRequired", false, true],
  ] as const)(
    "shows %s in an alert, keeps the email and empties the password",
    (error, emailBad, passwordBad) => {
      const html = render(
        locale,
        <SignInForm
          locale={locale}
          next="/account"
          initialState={{ email: "a@example.com", error }}
        />,
      );
      expect(html).toMatch(new RegExp(`<p[^>]*role="alert"[^>]*>${m.AuthErrors[error]}</p>`));
      expect(html).toContain('value="a@example.com"');
      expect(html).not.toMatch(/<input[^>]*type="password"[^>]*value=/);
      const alertId = /<p id="([^"]+)" role="alert"/.exec(html)?.[1];
      expect(alertId).toBeTruthy();
      expect(html).toMatch(new RegExp(`<form[^>]*aria-describedby="${alertId}"`));
      expect(/<input[^>]*id="email"[^>]*aria-invalid="true"/.test(html)).toBe(emailBad);
      expect(/<input[^>]*id="password"[^>]*aria-invalid="true"/.test(html)).toBe(passwordBad);
    },
  );
});

describe.each(["he", "en"] as const)("sign-in form without sign-up's extras in %s", (locale) => {
  it("has no minLength, no hint and keeps current-password", () => {
    const html = render(locale, <SignInForm locale={locale} next="/account" />);
    expect(html).not.toMatch(/minLength/i);
    expect(html).not.toContain(catalogues[locale].SignUp.passwordHint.replace("{min}", "8"));
    expect(html).toContain('autoComplete="current-password"');
    expect(html).not.toContain("new-password");
  });
});

describe.each(["he", "en"] as const)("sign-up form in %s", (locale) => {
  const m = catalogues[locale];
  const hint = m.SignUp.passwordHint.replace("{min}", "8");
  const view = (initialState?: { email: string; error: SignUpErrorKey | null }) =>
    render(locale, <SignUpForm locale={locale} next="/account" initialState={initialState} />);

  it("has a visible label for every field, LTR fields, new-password and minLength 8", () => {
    const html = view();
    expect(html).toContain(`>${m.SignIn.email}</label>`);
    expect(html).toContain(`>${m.SignIn.password}</label>`);
    expect(html).toMatch(/<label[^>]*for="email"/);
    expect(html).toMatch(/<label[^>]*for="password"/);
    expect(html).toContain('autoComplete="email"');
    expect(html).toContain('autoComplete="new-password"');
    expect(html).not.toContain("current-password");
    expect(html).toMatch(/<input[^>]*type="password"[^>]*minLength="8"/);
    expect(html).not.toMatch(/<input[^>]*type="email"[^>]*minLength/);
    expect(html.match(/dir="ltr"/g)).toHaveLength(2);
    expect(html.match(/required/g)).toHaveLength(2);
    expect(html).toMatch(/<form[^>]*noValidate/);
    expect(html).toContain('name="next" value="/account"');
    expect(html).toContain(`name="locale" value="${locale}"`);
  });

  it("labels the button with the sign-up text, not the sign-in text", () => {
    const html = view();
    expect(html).toMatch(new RegExp(`<button[^>]*>.*${m.SignUp.submit}.*</button>`));
    expect(html).not.toContain(m.SignIn.submit);
  });

  it("shows the hint, with the number 8, before any error, and ties it to the password field", () => {
    const html = view();
    expect(html).toContain(hint);
    expect(hint).toContain("8");
    const hintId = new RegExp(`<p id="([^"]+)" class="[^"]*">${hint}</p>`).exec(html)?.[1];
    expect(hintId).toBeTruthy();
    expect(html).toMatch(
      new RegExp(`<input[^>]*id="password"[^>]*aria-describedby="${hintId}"(?![^>]*role)`),
    );
    expect(html).toMatch(/<p id="[^"]+" role="alert" class="[^"]*min-h-5[^"]*"><\/p>/);
    // The email field is not described by the hint.
    expect(/<input[^>]*id="email"[^>]*aria-describedby/.test(html)).toBe(false);
  });

  it.each([
    ["emailTaken", true, false],
    ["emailInvalid", true, false],
    ["emailRequired", true, false],
    ["weakPassword", false, true],
    ["passwordTooLong", false, true],
    ["passwordRequired", false, true],
    ["rateLimited", false, false],
    ["signUpUnavailable", false, false],
    ["signUpGeneric", false, false],
  ] as const)(
    "shows %s in an alert with the number 8, keeps the email, empties the password",
    (error, emailBad, passwordBad) => {
      const html = view({ email: "a@example.com", error });
      const text = m.AuthErrors[error].replace("{min}", "8");
      expect(html).toMatch(new RegExp(`<p[^>]*role="alert"[^>]*>${text}</p>`));
      expect(html).toContain('value="a@example.com"');
      expect(html).not.toMatch(/<input[^>]*type="password"[^>]*value=/);
      const alertId = /<p id="([^"]+)" role="alert"/.exec(html)?.[1];
      expect(alertId).toBeTruthy();
      expect(html).toMatch(new RegExp(`<form[^>]*aria-describedby="${alertId}"`));
      expect(/<input[^>]*id="email"[^>]*aria-invalid="true"/.test(html)).toBe(emailBad);
      expect(/<input[^>]*id="password"[^>]*aria-invalid="true"/.test(html)).toBe(passwordBad);
      expect(/<input[^>]*id="email"[^>]*aria-describedby="[^"]*"/.test(html)).toBe(emailBad);
      if (passwordBad) {
        // The hint and the error, in that order.
        expect(html).toMatch(
          new RegExp(`<input[^>]*id="password"[^>]*aria-describedby="[^" ]+ ${alertId}"`),
        );
      }
    },
  );

  it("shows the weak-password text with the number 8 in it", () => {
    expect(view({ email: "a@example.com", error: "weakPassword" })).toContain("8");
    expect(m.AuthErrors.weakPassword).toContain("{min}");
  });
});

describe.each(["he", "en"] as const)("account screens in %s", (locale) => {
  const m = catalogues[locale];
  const home = locale === "he" ? "/account" : "/en/account";

  it("shows the email and the id left-to-right, and a sign-out form", () => {
    const html = render(
      locale,
      <AccountDetails locale={locale} me={{ id: ID, email: "a@example.com" }} />,
    );
    expect(html).toContain(m.Account.title);
    expect(html).toContain('<bdi dir="ltr" class="break-all">a@example.com</bdi>');
    expect(html).toMatch(new RegExp(`<bdi dir="ltr"[^>]*>${ID}</bdi>`));
    expect(html).toContain(`>${m.Account.email}</dt>`);
    expect(html).toContain(`>${m.Account.userId}</dt>`);
    expect(html).toMatch(new RegExp(`<button[^>]*>.*${m.Account.signOut}.*</button>`));
    expect(html).toContain(`name="locale" value="${locale}"`);
    expect(html).not.toContain(m.Account.noEmail);
  });

  it("shows the no-email text when the account has no email", () => {
    const html = render(locale, <AccountDetails locale={locale} me={{ id: ID, email: null }} />);
    expect(html).toContain(m.Account.noEmail);
    expect(html).toContain(ID);
  });

  it("shows the load error as an alert on the message, keeping the main landmark", () => {
    const html = render(locale, <AccountLoadError locale={locale} />);
    expect(html).toMatch(/<main>/);
    expect(html).not.toMatch(/<main[^>]*role=/);
    expect(html).toMatch(new RegExp(`<p role="alert"[^>]*>${m.Account.loadError}</p>`));
    expect(html).toMatch(new RegExp(`<a href="${home}"[^>]*>${m.Account.retry}</a>`));
  });

  it("lets a signed-in owner sign out from the load error", () => {
    const html = render(locale, <AccountLoadError locale={locale} />);
    expect(html).toContain(`name="locale" value="${locale}"`);
    expect(html).toMatch(new RegExp(`<button[^>]*>.*${m.Account.signOut}.*</button>`));
  });

  it("shows the shared loading text while the page loads", () => {
    const html = render(locale, <AccountLoading />);
    expect(html).toContain(m.Loading.label);
    expect(html).toContain('role="status"');
  });
});
