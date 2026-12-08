import { NextIntlClientProvider } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import en from "../../messages/en.json";
import he from "../../messages/he.json";
import type { SignUpErrorKey } from "../auth/actions";
import AccountLoading from "../app/[locale]/account/loading";
import { AccountDetails, AccountLoadError } from "./account-view";
import { SignInForm, SignUpForm } from "./sign-in-form";

// `AccountDetails` has the link back to the list, which reads the pathname.
vi.mock("next/navigation", async (original) =>
  (await import("../test-support/navigation")).withNavigation(await original()),
);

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

// The two error regions of a form, in page order: the one under the email field, then the one under
// the password field. Both are always in the page. T221: they are the kit's `FieldError` (a danger icon
// before the text once there is one).
type Region = { id: string; classes: string; text: string; at: number };
function regionsOf(html: string): Region[] {
  return [
    ...html.matchAll(
      /<p data-slot="field-error" class="([^"]*)" id="([^"]+)" role="alert">(?:<svg\b.*?<\/svg>)?([^<]*)<\/p>/g,
    ),
  ].map((match) => ({ id: match[2]!, classes: match[1]!, text: match[3]!, at: match.index }));
}
// The classes of an empty region that would hide it (it would leave the accessibility tree, and an
// announcement into a region that was not there may be lost) or reserve space for a message: any
// height, margin, padding or gap utility, and `hidden`, `invisible`, `sr-only`..., whatever variant
// they sit behind (`empty:hidden`, `empty:min-h-5`, `sm:mt-2`, `*:min-h-5`). The one thing allowed is
// the margin the message brings with it: `not-empty:mt-*`. A plain `gap-*` is allowed too (T221, the kit's
// `FieldError`): it only spaces children, and an empty region has none.
const HIDES = /^(?:hidden|invisible|collapse|sr-only|opacity-0)$/;
const RESERVES = /^-?(?:m[trblxyse]?|p[trblxyse]?|min-h|max-h|h|size|gap|space-y)-/;
const SPACES_CHILDREN = /^gap-/;
function reservesSpaceOrHides(classes: string): string[] {
  return classes.split(/\s+/).filter((name) => {
    const [utility, ...variants] = name.split(":").reverse();
    if (HIDES.test(utility!)) return true;
    if (SPACES_CHILDREN.test(utility!) && variants.length === 0) return false;
    return RESERVES.test(utility!) && !(variants.length === 1 && variants[0] === "not-empty");
  });
}

describe("reservesSpaceOrHides", () => {
  it("rejects hiding and reserved space, behind any variant", () => {
    for (const bad of [
      "hidden",
      "empty:hidden",
      "not-empty:hidden",
      "sr-only",
      "invisible",
      "min-h-5",
      "empty:min-h-5",
      "*:min-h-5",
      "sm:mt-2",
      "empty:my-2",
      "not-empty:sm:mt-2",
      "py-2",
      "sm:gap-2",
      "h-5",
      "-mt-1",
    ]) {
      expect(reservesSpaceOrHides(`text-small ${bad}`), bad).toEqual([bad]);
    }
  });

  it("accepts the message's own margin and ordinary text classes", () => {
    expect(
      reservesSpaceOrHides("text-small font-medium text-destructive not-empty:mt-1.5"),
    ).toEqual([]);
  });
});

const inputTag = (html: string, id: "email" | "password") =>
  new RegExp(`<input[^>]*id="${id}"[^>]*>`).exec(html)![0];
const describedBy = (tag: string) => /aria-describedby="([^"]*)"/.exec(tag)?.[1];
const at = (html: string, pattern: RegExp) => html.search(pattern);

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
    // Both fields (T217: each also sits in an icon wrapper that takes its direction).
    expect(html.match(/<input [^>]*dir="ltr"/g)).toHaveLength(2);
    expect(html.match(/required/g)).toHaveLength(2);
    expect(html).toMatch(new RegExp(`<button[^>]*>.*${m.SignIn.submit}.*</button>`));
    // `noValidate`: the page's own messages show, not the browser's in its own language.
    expect(html).toMatch(/<form[^>]*noValidate/);
    expect(html).toContain('<input type="hidden" name="locale"');
    expect(html).toContain(`value="${locale}"`);
    expect(html).toContain('name="next" value="/account"');
  });

  it("has two empty alert regions with no reserved space, and no description, before an error", () => {
    const html = render(locale, <SignInForm locale={locale} next="/account" />);
    const regions = regionsOf(html);
    expect(regions).toHaveLength(2);
    for (const region of regions) {
      expect(region.text).toBe("");
      // An empty region takes no height: nothing reserved, no margin or gap that applies when empty.
      expect(reservesSpaceOrHides(region.classes), region.classes).toEqual([]);
    }
    expect(html).not.toContain("aria-describedby");
    expect(html).toMatch(/<p role="status" class="sr-only"><\/p>/);
  });

  it("has no flex gap around its fields, which would be drawn around an empty region as well", () => {
    const html = render(locale, <SignInForm locale={locale} next="/account" />);
    expect(/<form[^>]*class="([^"]*)"/.exec(html)![1]).not.toMatch(/\b(flex|grid|gap-)/);
  });

  it("puts the email's message under the email field, before the password label", () => {
    const html = render(
      locale,
      <SignInForm
        locale={locale}
        next="/account"
        initialState={{ email: "", error: "emailRequired" }}
      />,
    );
    const [emailRegion, lowerRegion] = regionsOf(html);
    expect(emailRegion!.text).toBe(m.AuthErrors.emailRequired);
    expect(lowerRegion!.text).toBe("");
    expect(at(html, /<input[^>]*id="email"/)).toBeLessThan(emailRegion!.at);
    expect(emailRegion!.at).toBeLessThan(at(html, /<label[^>]*for="password"/));
    const email = inputTag(html, "email");
    expect(describedBy(email)).toBe(emailRegion!.id);
    expect(email).toContain('aria-invalid="true"');
    expect(html).toMatch(new RegExp(`<form[^>]*aria-describedby="${emailRegion!.id}"`));
  });

  it.each(["invalidCredentials", "rateLimited", "unavailable", "generic"] as const)(
    "puts %s under the password field, which it describes without being invalid",
    (error) => {
      const html = render(
        locale,
        <SignInForm
          locale={locale}
          next="/account"
          initialState={{ email: "a@example.com", error }}
        />,
      );
      const [emailRegion, lowerRegion] = regionsOf(html);
      expect(emailRegion!.text).toBe("");
      expect(lowerRegion!.text).toBe(m.AuthErrors[error]);
      expect(at(html, /<input[^>]*id="password"/)).toBeLessThan(lowerRegion!.at);
      expect(lowerRegion!.at).toBeLessThan(at(html, /<button[^>]*type="submit"/));
      const password = inputTag(html, "password");
      expect(describedBy(password)).toBe(lowerRegion!.id);
      expect(password).not.toContain('aria-invalid="');
      expect(inputTag(html, "email")).not.toContain("aria-describedby");
      expect(inputTag(html, "email")).not.toContain('aria-invalid="');
      expect(html).toMatch(new RegExp(`<form[^>]*aria-describedby="${lowerRegion!.id}"`));
    },
  );

  it.each([
    ["emailRequired", true],
    ["emailInvalid", true],
    ["passwordRequired", false],
  ] as const)(
    "shows %s in an alert, keeps the email and empties the password",
    (error, emailBad) => {
      const html = render(
        locale,
        <SignInForm
          locale={locale}
          next="/account"
          initialState={{ email: "a@example.com", error }}
        />,
      );
      const [emailRegion, lowerRegion] = regionsOf(html);
      expect((emailBad ? emailRegion : lowerRegion)!.text).toBe(m.AuthErrors[error]);
      expect((emailBad ? lowerRegion : emailRegion)!.text).toBe("");
      expect(html).toContain('value="a@example.com"');
      expect(html).not.toMatch(/<input[^>]*type="password"[^>]*value=/);
      const email = inputTag(html, "email");
      const password = inputTag(html, "password");
      expect(email.includes('aria-invalid="true"')).toBe(emailBad);
      expect(password.includes('aria-invalid="true"')).toBe(!emailBad);
      expect(email.includes("aria-describedby")).toBe(emailBad);
      expect(describedBy(password)).toBe(emailBad ? undefined : lowerRegion!.id);
    },
  );
});

// T214: a "show password" button on both forms; the field starts hidden. T217: the button is an icon
// inside the field, after it in the markup, named by hidden text. T221: its box takes the page's
// direction (no `dir`), so the eye is at the end of the line in Hebrew and in English, while the
// password itself is typed left to right.
describe.each(["he", "en"] as const)("show password on sign-in and sign-up in %s", (locale) => {
  it.each([
    ["sign-in", SignInForm],
    ["sign-up", SignUpForm],
  ] as const)(
    "%s has the button in the field after the label and a hidden password",
    (_name, Form) => {
      const html = render(locale, <Form locale={locale} next="/account" />);
      expect(html).toMatch(
        new RegExp(
          `<label[^>]*for="password"[^>]*>${catalogues[locale].SignIn.password}</label><div data-slot="input-group" class="[^"]*"><input[^>]*type="password"[^>]*id="password"[^>]*dir="ltr"[^>]*/>.*?<button[^>]*type="button"[^>]*>.*?<span class="sr-only">${catalogues[locale].AuthLook.showPassword}</span></button>`,
        ),
      );
    },
  );

  // T217: the fields' leading icons (decorative), the envelope and the lock. The email's box is the
  // field's own direction (the envelope at the left in Hebrew, like the mockup); the password's is the
  // page's (T221), so its lock is at the start of the line and the eye at its end.
  it("puts an icon at the start of both fields, hidden from screen readers", () => {
    const html = render(locale, <SignInForm locale={locale} next="/account" />);
    const groups = [
      ...html.matchAll(/<div data-slot="input-group"( dir="ltr")?[^>]*>(.*?)<\/div>/g),
    ];
    expect(groups.map((group) => group[1] ?? null)).toEqual([' dir="ltr"', null]);
    for (const group of groups) {
      expect(group[2]).toMatch(/<span aria-hidden="true" class="[^"]*\bstart-3\b[^"]*"><svg /);
    }
  });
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
    // Both fields (T217: each also sits in an icon wrapper that takes its direction).
    expect(html.match(/<input [^>]*dir="ltr"/g)).toHaveLength(2);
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
    expect(describedBy(inputTag(html, "password"))).toBe(hintId);
    const regions = regionsOf(html);
    expect(regions).toHaveLength(2);
    for (const region of regions) {
      expect(region.text).toBe("");
      expect(reservesSpaceOrHides(region.classes), region.classes).toEqual([]);
    }
    // The email field is not described by the hint.
    expect(inputTag(html, "email")).not.toContain("aria-describedby");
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
    "shows %s under the right field, with the number 8, keeps the email, empties the password",
    (error, emailBad, passwordBad) => {
      const html = view({ email: "a@example.com", error });
      const text = m.AuthErrors[error].replace("{min}", "8");
      const [emailRegion, lowerRegion] = regionsOf(html);
      expect((emailBad ? emailRegion : lowerRegion)!.text).toBe(text);
      expect((emailBad ? lowerRegion : emailRegion)!.text).toBe("");
      expect(html).toContain('value="a@example.com"');
      expect(html).not.toMatch(/<input[^>]*type="password"[^>]*value=/);
      const email = inputTag(html, "email");
      const password = inputTag(html, "password");
      const region = emailBad ? emailRegion! : lowerRegion!;
      expect(html).toMatch(new RegExp(`<form[^>]*aria-describedby="${region.id}"`));
      expect(email.includes('aria-invalid="true"')).toBe(emailBad);
      expect(password.includes('aria-invalid="true"')).toBe(passwordBad);
      expect(describedBy(email)).toBe(emailBad ? emailRegion!.id : undefined);
      // The hint first, then the message, in that order. Never the email's region.
      const hintId = new RegExp(`<p id="([^"]+)" class="[^"]*">${hint}</p>`).exec(html)![1]!;
      expect(describedBy(password)).toBe(emailBad ? hintId : `${hintId} ${lowerRegion!.id}`);
      // Position: email message after the email input and before the password label; the other
      // after the password input and its hint, before the button.
      if (emailBad) {
        expect(at(html, /<input[^>]*id="email"/)).toBeLessThan(emailRegion!.at);
        expect(emailRegion!.at).toBeLessThan(at(html, /<label[^>]*for="password"/));
      } else {
        expect(html.indexOf(hint)).toBeLessThan(lowerRegion!.at);
        expect(lowerRegion!.at).toBeLessThan(at(html, /<button[^>]*type="submit"/));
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

  it("shows the email and the id left-to-right", () => {
    const html = render(locale, <AccountDetails me={{ id: ID, email: "a@example.com" }} />);
    expect(html).toContain(m.Account.title);
    // T221: whole on its own line, broken only if longer than the line.
    expect(html).toContain('<bdi dir="ltr" class="[overflow-wrap:anywhere]">a@example.com</bdi>');
    expect(html).toMatch(new RegExp(`<bdi dir="ltr"[^>]*>${ID}</bdi>`));
    expect(html).toContain(`>${m.Account.email}</dt>`);
    expect(html).toContain(`>${m.Account.userId}</dt>`);
    // T075 D4: sign-out is in the frame (account/layout.test.tsx), not in the page body.
    expect(html).not.toContain("<form");
    expect(html).not.toContain("<button");
    expect(html).not.toContain(m.Account.noEmail);
  });

  it("has the design's page title: 24 px, weight 500", () => {
    const html = render(locale, <AccountDetails me={{ id: ID, email: "a@b.c" }} />);
    // T218: the kit's PageHeader also sets the foreground colour.
    expect(html).toMatch(/<h1 class="text-h1[ "]/);
    expect(render(locale, <AccountLoadError locale={locale} />)).toMatch(/<h1 class="text-h1[ "]/);
  });

  it("shows the id in the mono font and the retry link as a secondary button", () => {
    const html = render(locale, <AccountDetails me={{ id: ID, email: null }} />);
    expect(html).toMatch(/<bdi dir="ltr" class="font-mono[^"]*">/);
    // T075 D4: the sign-out button that was the details' secondary action is the frame's now.
    expect(html).not.toContain("data-variant");
    expect(render(locale, <AccountLoadError locale={locale} />)).toMatch(
      /<a href="[^"]*" class="[^"]*bg-card[^"]*"/,
    );
  });

  it("shows the no-email text when the account has no email", () => {
    const html = render(locale, <AccountDetails me={{ id: ID, email: null }} />);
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

  // T075 D4: an owner can still leave from the load error, through the frame's button: the layout's
  // and the page's tests (account/layout.test.tsx, account/page.test.tsx) hold that. The body has none.
  it("has no sign-out of its own in the load error: the frame has it", () => {
    const html = render(locale, <AccountLoadError locale={locale} />);
    expect(html).not.toContain("<form");
    expect(html).not.toContain(m.Account.signOut);
    expect(html).toMatch(new RegExp(`<a href="${home}"[^>]*>${m.Account.retry}</a>`));
  });

  // T075 D5/A6: a way back, above the title, in both states, to the list in this page's locale.
  it.each([
    ["the details", <AccountDetails key="d" me={{ id: ID, email: "a@b.c" }} />],
    ["the load error", <AccountLoadError key="e" locale={locale} />],
  ])("%s: the link to all businesses is above the title and goes to the list", (_state, view) => {
    const html = render(locale, view);
    const prefix = locale === "he" ? "" : "/en";
    const link = new RegExp(
      `<a [^>]*href="${prefix}/businesses"[^>]*>${m.Sidebar.allBusinesses}</a>`,
    ).exec(html);
    expect(link).not.toBeNull();
    expect(html.match(/href="[^"]*\/businesses"/g)).toHaveLength(1);
    expect(html.indexOf("<main")).toBeLessThan(link!.index);
    expect(link!.index).toBeLessThan(html.indexOf("<h1"));
  });

  it("shows the shared loading text while the page loads", () => {
    const html = render(locale, <AccountLoading />);
    expect(html).toContain(m.Loading.label);
    expect(html).toContain('role="status"');
  });
});
