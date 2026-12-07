import { NextIntlClientProvider } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import en from "../../messages/en.json";
import he from "../../messages/he.json";
import { CODE_RESEND_S, type CodeRequestState, type CodeVerifyState } from "../auth/code";

vi.mock("../auth/code-actions", () => ({ requestCodeAction: vi.fn(), verifyCodeAction: vi.fn() }));

import { CodeSignInForm, resendSecondsLeft } from "./code-sign-in-form";

const catalogues = { he, en } as const;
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

const SENT: CodeRequestState = {
  email: "a@example.com",
  sent: true,
  sentAt: 1_700_000_000_000,
  error: null,
};
const addressStep = (locale: "he" | "en", initialRequest?: CodeRequestState) =>
  render(
    locale,
    <CodeSignInForm
      locale={locale}
      next="/account"
      initialEmail="a@example.com"
      initialRequest={initialRequest}
    />,
  );
const codeStep = (
  locale: "he" | "en",
  initialVerify?: CodeVerifyState,
  initialRequest: CodeRequestState = SENT,
) =>
  render(
    locale,
    <CodeSignInForm
      locale={locale}
      next="/account"
      initialRequest={initialRequest}
      initialVerify={initialVerify}
    />,
  );

const alerts = (html: string) =>
  [...html.matchAll(/<p id="([^"]+)" role="alert" class="([^"]*)">([^<]*)<\/p>/g)].map((m) => ({
    id: m[1]!,
    text: m[3]!,
    at: m.index,
  }));
const tag = (html: string, id: string) => new RegExp(`<input[^>]*id="${id}"[^>]*>`).exec(html)![0];

describe("resendSecondsLeft", () => {
  it("counts down from CODE_RESEND_S in whole seconds and stops at 0", () => {
    expect(resendSecondsLeft(1000, 1000)).toBe(CODE_RESEND_S);
    expect(resendSecondsLeft(1000, 1999)).toBe(CODE_RESEND_S);
    expect(resendSecondsLeft(1000, 2000)).toBe(CODE_RESEND_S - 1);
    expect(resendSecondsLeft(1000, 1000 + (CODE_RESEND_S - 1) * 1000)).toBe(1);
    expect(resendSecondsLeft(1000, 1000 + CODE_RESEND_S * 1000)).toBe(0);
    expect(resendSecondsLeft(1000, 1000 + 10 * CODE_RESEND_S * 1000)).toBe(0);
  });
  it("never shows more than CODE_RESEND_S, whatever the clock does", () => {
    expect(resendSecondsLeft(5000, 1000)).toBe(CODE_RESEND_S);
  });
});

describe.each(["he", "en"] as const)("the code way, address step, in %s", (locale) => {
  const m = catalogues[locale];

  it("has one labelled email field, the send button, a hint and no code field", () => {
    const html = addressStep(locale);
    expect(html).toMatch(new RegExp(`<label[^>]*for="email"[^>]*>${m.SignIn.email}</label>`));
    const email = tag(html, "email");
    expect(email).toContain('type="email"');
    expect(email).toContain('autoComplete="email"');
    expect(email).toContain('dir="ltr"');
    expect(email).toContain('value="a@example.com"');
    expect(html.replaceAll("&#x27;", "'")).toContain(m.SignInCode.requestHint);
    expect(html).toMatch(new RegExp(`<button[^>]*type="submit"[^>]*>.*${m.SignInCode.send}`));
    expect(html).toMatch(/<form[^>]*noValidate/);
    expect(html).not.toContain('id="code"');
  });

  it("has an empty alert region and an empty status line before an answer", () => {
    const html = addressStep(locale);
    const [region] = alerts(html);
    expect(alerts(html)).toHaveLength(1);
    expect(region!.text).toBe("");
    expect(html).toMatch(/<p role="status" class="sr-only"><\/p>/);
    expect(tag(html, "email")).not.toContain('aria-invalid="');
  });

  it.each([
    ["emailRequired", m.AuthErrors.emailRequired],
    ["emailInvalid", m.AuthErrors.emailInvalid],
    ["rateLimited", m.AuthErrors.rateLimited],
    ["codeUnavailable", m.CodeErrors.codeUnavailable],
  ] as const)("shows %s in the alert, ties it to the field and marks it invalid", (error, text) => {
    const html = addressStep(locale, { email: "a@example.com", sent: false, sentAt: null, error });
    const [region] = alerts(html);
    expect(region!.text).toBe(text);
    const email = tag(html, "email");
    expect(email).toContain('aria-invalid="true"');
    expect(/aria-describedby="([^"]*)"/.exec(email)![1]).toContain(region!.id);
    expect(html).toMatch(new RegExp(`<form[^>]*aria-describedby="${region!.id}"`));
  });
});

describe.each(["he", "en"] as const)("the code way, code step, in %s", (locale) => {
  const m = catalogues[locale];

  it("says where the code went, with the address isolated left to right", () => {
    const html = codeStep(locale);
    expect(html).toContain(
      '<bdi dir="ltr" class="inline-block max-w-full [overflow-wrap:anywhere]">a@example.com</bdi>',
    );
    const sentId = /<p id="([^"]+)" class="text-small">/.exec(html)![1]!;
    expect(html).toContain(sentId);
    expect(/aria-describedby="([^"]*)"/.exec(tag(html, "code"))![1]).toBe(sentId);
    // The sign-up line: no account is told, a link is given.
    expect(html.replace(/<[^>]+>/g, "")).toContain(
      m.SignInCode.noAccount.replace(/<\/?link>/g, ""),
    );
    expect(html).toMatch(
      new RegExp(`<a[^>]*href="${locale === "en" ? "/en" : ""}/sign-up\\?next=%2Faccount"`),
    );
  });

  it("has one labelled code field built for a one-time code, with no length cut", () => {
    const html = codeStep(locale);
    expect(html).toMatch(new RegExp(`<label[^>]*for="code"[^>]*>${m.SignInCode.code}</label>`));
    const code = tag(html, "code");
    expect(code).toContain('inputMode="numeric"');
    expect(code).toContain('autoComplete="one-time-code"');
    expect(code).toContain('dir="ltr"');
    expect(code).toContain('name="code"');
    expect(code).not.toMatch(/maxLength|pattern=/i);
    expect(html).not.toContain('id="email"');
  });

  it("carries the address, the send time, the locale and next as hidden fields of the code form", () => {
    const html = codeStep(locale);
    const form = /<form[^>]*>(.*?)<\/form>/.exec(html)![1]!;
    expect(form).toContain('name="email" value="a@example.com"');
    expect(form).toContain('name="sentAt" value="1700000000000"');
    expect(form).toContain(`name="locale" value="${locale}"`);
    expect(form).toContain('name="next" value="/account"');
  });

  it("puts the controls in reading order: code, sign in, send again (disabled), another address", () => {
    const html = codeStep(locale);
    const order = [
      html.indexOf('id="code"'),
      html.indexOf(`>${m.SignInCode.verify}<`),
      html.indexOf(`>${m.SignInCode.resend}<`),
      html.indexOf(`>${m.SignInCode.otherAddress}<`),
    ];
    expect(order.every((position) => position >= 0)).toBe(true);
    expect([...order].sort((a, b) => a - b)).toEqual(order);
  });

  it("shows send-again disabled with the full countdown beside it, outside any live region", () => {
    const html = codeStep(locale);
    const resend = new RegExp(
      `<button[^>]*type="submit"[^>]*>(?:(?!</button>).)*${m.SignInCode.resend}`,
    ).exec(html)![0];
    expect(resend).toContain("disabled");
    const text = html.replace(/<[^>]+>/g, "");
    expect(text).toContain(String(CODE_RESEND_S));
    const countdown = /<p class="mt-2 text-small text-muted-foreground">([^<]+)<\/p>/.exec(html);
    expect(countdown![1]).toContain(String(CODE_RESEND_S));
    expect(html).not.toMatch(/aria-live/);
  });

  it("has two alert regions, the code's and the resend's, empty before an answer", () => {
    const found = alerts(codeStep(locale));
    expect(found).toHaveLength(2);
    expect(found.map((a) => a.text)).toEqual(["", ""]);
  });

  it.each([
    ["codeFormat", m.CodeErrors.codeFormat],
    ["codeWrong", m.CodeErrors.codeWrong],
    ["codeExpired", m.CodeErrors.codeExpired],
    ["rateLimited", m.AuthErrors.rateLimited],
    ["codeUnavailable", m.CodeErrors.codeUnavailable],
  ] as const)("shows %s in the code's alert, still on the code step", (error, text) => {
    const html = codeStep(locale, { email: "a@example.com", error });
    const [region, resendRegion] = alerts(html);
    expect(region!.text).toBe(text);
    expect(resendRegion!.text).toBe("");
    const code = tag(html, "code");
    expect(code).toContain('aria-invalid="true"');
    expect(/aria-describedby="([^"]*)"/.exec(code)![1]).toContain(region!.id);
    expect(html).toMatch(new RegExp(`<form[^>]*aria-describedby="${region!.id}"`));
    expect(html).toContain('id="code"');
  });
});

describe("the code form is not the password form", () => {
  it("has no password field, no show-password button and no forgot link", () => {
    const html = codeStep("en");
    expect(html).not.toContain('type="password"');
    expect(html).not.toContain(en.AuthLook.showPassword);
    expect(html).not.toContain(en.SignIn.forgotPassword);
  });
});
