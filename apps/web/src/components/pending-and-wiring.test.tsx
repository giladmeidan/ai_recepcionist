import { NextIntlClientProvider } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import en from "../../messages/en.json";
import he from "../../messages/he.json";

// While `pending` is true every `useFormStatus` says so, as it does while a server action runs.
const form = vi.hoisted(() => ({ pending: false, actionCalls: [] as unknown[][] }));
vi.mock("react-dom", async (original) => ({
  ...(await original<typeof import("react-dom")>()),
  useFormStatus: () => ({ pending: form.pending }),
}));
// `useActionState` hands back a string where the real one hands back the action to run, so the
// markup shows which action the form is wired to and the test can see what it was given.
vi.mock("react", async (original) => ({
  ...(await original<typeof import("react")>()),
  useActionState: (...args: unknown[]) => {
    form.actionCalls.push(args);
    return [args[1], "SIGN-IN-ACTION"];
  },
}));
vi.mock("../auth/actions", () => ({
  signInAction: vi.fn(),
  signUpAction: vi.fn(),
  signOutAction: "SIGN-OUT-ACTION",
}));

import { signInAction, signUpAction } from "../auth/actions";
import { SignInForm, SignUpForm } from "./sign-in-form";
import { SignOutButton } from "./sign-out-button";
import { SubmitButton } from "./submit-button";

const catalogues = { he, en } as const;
const render = (locale: "he" | "en", node: React.ReactNode) =>
  renderToStaticMarkup(
    <NextIntlClientProvider locale={locale} messages={catalogues[locale]} timeZone="Asia/Jerusalem">
      {node}
    </NextIntlClientProvider>,
  );

// The attribute, not the class: the button's classes contain `disabled:` variants.
const disabledAttribute = /<(button|input)[^>]*\sdisabled=""/;

beforeEach(() => {
  form.pending = false;
  form.actionCalls.length = 0;
});

describe("SubmitButton", () => {
  it("is enabled, with the label showing, when nothing is running", () => {
    const html = render("en", <SubmitButton label="Send" pendingLabel="Sending…" />);
    expect(html).not.toMatch(disabledAttribute);
    expect(html).toMatch(/<span class="col-start-1 row-start-1">Send<\/span>/);
    expect(html).toMatch(
      /<span class="col-start-1 row-start-1 invisible" aria-hidden="true">Sending…<\/span>/,
    );
  });

  it("is disabled, with the pending label showing, while the action runs", () => {
    form.pending = true;
    const html = render("en", <SubmitButton label="Send" pendingLabel="Sending…" />);
    expect(html).toMatch(disabledAttribute);
    expect(html).toMatch(/<span class="col-start-1 row-start-1">Sending…<\/span>/);
    expect(html).toMatch(
      /<span class="col-start-1 row-start-1 invisible" aria-hidden="true">Send<\/span>/,
    );
  });

  it("keeps both labels in the button, so it keeps the width of the longer one", () => {
    for (const pending of [false, true]) {
      form.pending = pending;
      const html = render("en", <SubmitButton label="Send" pendingLabel="Sending…" />);
      expect(html).toContain("Send");
      expect(html).toContain("Sending…");
      expect(html).toContain("inline-grid");
    }
  });

  // T217: an optional decorative icon after the label; without it the button is what it was. It is in
  // each label's layer, so the shown label and its icon are centred together.
  it("draws an end icon after each label, hidden from screen readers, only when given one", () => {
    const plain = render("en", <SubmitButton label="Send" pendingLabel="Sending…" />);
    expect(plain).not.toContain("ICON");
    expect(plain).toContain('<span class="col-start-1 row-start-1">Send</span>');
    for (const pending of [false, true]) {
      form.pending = pending;
      const html = render(
        "en",
        <SubmitButton label="Send" pendingLabel="Sending…" endIcon={<svg>ICON</svg>} />,
      );
      const icon = '<span aria-hidden="true" class="flex"><svg>ICON</svg></span>';
      const layer = (text: string, hidden: boolean) =>
        `<span class="col-start-1 row-start-1 inline-flex items-center justify-center gap-2${hidden ? ' invisible" aria-hidden="true"' : '"'}>${text}${icon}</span>`;
      expect(html).toContain(layer("Send", pending));
      expect(html).toContain(layer("Sending…", !pending));
      expect(html).toMatch(/<\/span><\/span><\/span><\/button>/);
      expect(html).not.toContain("aria-label");
    }
  });
});

describe.each(["he", "en"] as const)("the sign-in form in %s", (locale) => {
  const m = catalogues[locale];
  const view = () => render(locale, <SignInForm locale={locale} next="/account" />);

  it("is wired to the sign-in action, starting from an empty state", () => {
    expect(view()).toMatch(/<form[^>]*action="SIGN-IN-ACTION"/);
    expect(form.actionCalls[0]?.[0]).toBe(signInAction);
    expect(form.actionCalls[0]?.[1]).toEqual({ email: "", error: null });
  });

  it("disables the button and both fields, and says so politely, while signing in", () => {
    form.pending = true;
    const html = view();
    expect(html.match(/<input[^>]*\sdisabled=""/g)).toHaveLength(2);
    expect(html).toMatch(disabledAttribute);
    // The existing `submitting` string, no new copy: in the button and in the status line.
    expect(html).toMatch(new RegExp(`<p role="status" class="sr-only">${m.SignIn.submitting}</p>`));
    expect(html).toMatch(
      // The shown layer (not `invisible`), with the chevron beside the words (T217).
      new RegExp(
        `<span class="col-start-1 row-start-1 inline-flex [^"]*gap-2">${m.SignIn.submitting}<span aria-hidden`,
      ),
    );
  });

  it("leaves the fields and the status line alone when nothing is running", () => {
    const html = view();
    expect(html).not.toMatch(/<input[^>]*\sdisabled=""/);
    expect(html).not.toContain(`>${m.SignIn.submitting}</p>`);
  });
});

describe.each(["he", "en"] as const)("the sign-up form in %s", (locale) => {
  const m = catalogues[locale];
  const view = () => render(locale, <SignUpForm locale={locale} next="/account" />);

  it("is wired to the sign-up action, not the sign-in one, starting from an empty state", () => {
    expect(view()).toMatch(/<form[^>]*action="SIGN-IN-ACTION"/);
    expect(form.actionCalls[0]?.[0]).toBe(signUpAction);
    expect(form.actionCalls[0]?.[0]).not.toBe(signInAction);
    expect(form.actionCalls[0]?.[1]).toEqual({ email: "", error: null });
  });

  it("disables the button and both fields, and says so politely, while creating the account", () => {
    form.pending = true;
    const html = view();
    expect(html.match(/<input[^>]*\sdisabled=""/g)).toHaveLength(2);
    expect(html).toMatch(disabledAttribute);
    expect(html).toMatch(new RegExp(`<p role="status" class="sr-only">${m.SignUp.submitting}</p>`));
    expect(html).toMatch(
      // The shown layer (not `invisible`), with the chevron beside the words (T217).
      new RegExp(
        `<span class="col-start-1 row-start-1 inline-flex [^"]*gap-2">${m.SignUp.submitting}<span aria-hidden`,
      ),
    );
    expect(html).not.toContain(m.SignIn.submitting);
  });

  it("leaves the fields and the status line alone when nothing is running", () => {
    const html = view();
    expect(html).not.toMatch(/<input[^>]*\sdisabled=""/);
    expect(html).not.toContain(`>${m.SignUp.submitting}</p>`);
  });
});

describe.each(["he", "en"] as const)("the sign-out button in %s", (locale) => {
  const m = catalogues[locale];

  it("is wired to the sign-out action and carries the locale", () => {
    const html = render(locale, <SignOutButton locale={locale} />);
    expect(html).toMatch(/<form[^>]*action="SIGN-OUT-ACTION"/);
    expect(html).toContain(`name="locale" value="${locale}"`);
  });

  it("shows the signing-out label and is disabled while the action runs", () => {
    form.pending = true;
    const html = render(locale, <SignOutButton locale={locale} />);
    expect(html).toMatch(disabledAttribute);
    expect(html).toMatch(
      new RegExp(`<span class="col-start-1 row-start-1">${m.Account.signingOut}</span>`),
    );
    expect(html).toMatch(new RegExp(`aria-hidden="true">${m.Account.signOut}</span>`));
  });
});
