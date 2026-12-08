// The reset-password form: its states (empty, errors, pending, done) and where focus goes. Same
// stand-ins as `forgot-password-form.test.tsx`: the app has no DOM test environment, so `Input` hands
// the form's ref a fake element with a `focus` spy and `useEffect` only collects the effects.
import { NextIntlClientProvider } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import en from "../../messages/en.json";
import he from "../../messages/he.json";
import type { ResetPasswordState } from "../auth/recovery";

const dom = vi.hoisted(() => ({
  effects: [] as (() => void)[],
  focus: vi.fn(),
  focusDone: vi.fn(),
  state: undefined as unknown,
  pending: false,
  actionCalls: [] as unknown[][],
}));

vi.mock("react", async (original) => {
  const actual = await original<typeof import("react")>();
  return {
    ...actual,
    // A ref made with `null` is the password field's (which the `Input` stand-in overwrites) or the
    // done message's (a fake element with a `focus` spy); `useRef(false)` stays real.
    useRef: (initial: unknown) =>
      initial === null ? { current: { focus: dom.focusDone } } : actual.useRef(initial),
    useEffect: (effect: () => void) => void dom.effects.push(effect),
    useActionState: (...args: unknown[]) => {
      dom.actionCalls.push(args);
      return [dom.state, "RESET-ACTION"];
    },
  };
});
vi.mock("react-dom", async (original) => ({
  ...(await original<typeof import("react-dom")>()),
  useFormStatus: () => ({ pending: dom.pending }),
}));
vi.mock("@aibos/ui", async (original) => ({
  ...(await original<typeof import("@aibos/ui")>()),
  Input: ({ ref, ...rest }: { ref?: { current: unknown } } & Record<string, unknown>) => {
    if (ref) ref.current = { focus: dom.focus };
    return (
      <span data-input-group="">
        <input
          id={String(rest.id)}
          name={String(rest.name)}
          type={String(rest.type)}
          dir={String(rest.dir)}
          autoComplete={String(rest.autoComplete)}
          minLength={rest.minLength as number}
          required={rest.required as boolean}
          disabled={rest.disabled as boolean}
          aria-invalid={rest["aria-invalid"] as boolean}
          aria-describedby={rest["aria-describedby"] as string}
        />
        {rest.endAction as React.ReactNode}
      </span>
    );
  },
}));
vi.mock("../auth/recovery-actions", () => ({ updatePasswordAction: vi.fn() }));

import { updatePasswordAction } from "../auth/recovery-actions";
import { ResetPasswordForm } from "./reset-password-form";

const catalogues = { he, en } as const;
const START: ResetPasswordState = { done: false, error: null };
const DONE: ResetPasswordState = { done: true, error: null };

const ACCOUNT = "33333333-3333-3333-3333-333333333333";

function render(
  locale: "he" | "en",
  state: ResetPasswordState = START,
  email: string | null = "owner@example.com",
) {
  dom.state = state;
  dom.effects.length = 0;
  return renderToStaticMarkup(
    <NextIntlClientProvider locale={locale} messages={catalogues[locale]} timeZone="Asia/Jerusalem">
      <ResetPasswordForm locale={locale} account={ACCOUNT} email={email} />
    </NextIntlClientProvider>,
  );
}
const text = (html: string) => html.replace(/<[^>]+>/g, "").replaceAll("&#x27;", "'");

beforeEach(() => {
  dom.focus.mockClear();
  dom.focusDone.mockClear();
  dom.pending = false;
  dom.actionCalls.length = 0;
});

describe.each(["he", "en"] as const)("the form in %s", (locale) => {
  const m = catalogues[locale];

  it("is wired to the update action, with the page's locale in a hidden field and no next", () => {
    const html = render(locale);
    expect(html).toContain('action="RESET-ACTION"');
    expect(html).toContain(`name="locale" value="${locale}"`);
    expect(html).not.toContain('name="next"');
    expect(dom.actionCalls[0]![0]).toBe(updatePasswordAction);
    expect(html).toContain("noValidate");
  });

  it("has a show-password button in the field after the label, with the password hidden (T214, T217)", () => {
    const html = render(locale);
    expect(html).toMatch(
      new RegExp(
        `<label[^>]*for="password"[^>]*>${m.ResetPassword.newPassword}</label><span data-input-group=""><input[^>]*id="password"[^>]*type="password"[^>]*/>.*?<button[^>]*type="button"[^>]*>.*?<span class="sr-only">${m.AuthLook.showPassword}</span></button>`,
      ),
    );
  });

  it("carries the verified account id in a hidden field, once", () => {
    const html = render(locale);
    expect(html.match(/<input[^>]*name="account"/g)).toHaveLength(1);
    expect(html).toContain(`type="hidden" name="account" value="${ACCOUNT}"`);
  });

  it("has a visually hidden, read-only username field with the email, before the password, out of the tab order and hidden from screen readers", () => {
    const html = render(locale);
    const username = /<input[^>]*name="username"[^>]*>/.exec(html)?.[0] ?? "";
    expect(username).toContain('value="owner@example.com"');
    expect(username).toContain('autoComplete="username"');
    for (const part of [
      'readOnly=""',
      'tabindex="-1"',
      'aria-hidden="true"',
      "sr-only",
      'dir="ltr"',
    ]) {
      expect(username, part).toContain(part);
    }
    expect(html.indexOf('name="username"')).toBeLessThan(html.indexOf('id="password"'));
    expect(html.match(/<input[^>]*type="password"/g)).toHaveLength(1);
  });

  it("has no username field without an email", () => {
    expect(render(locale, START, null)).not.toContain('name="username"');
  });

  it("has a labelled new-password field: a password, autofilled as new, 8 characters at least, left to right", () => {
    const html = render(locale);
    expect(html).toMatch(
      new RegExp(`<label[^>]*for="password"[^>]*>${m.ResetPassword.newPassword}</label>`),
    );
    const input = /<input[^>]*id="password"[^>]*>/.exec(html)?.[0] ?? "";
    expect(input).toContain('type="password"');
    expect(input).toContain('autoComplete="new-password"');
    expect(input).toContain('minLength="8"');
    expect(input).toContain('dir="ltr"');
    expect(input).toContain('name="password"');
    expect(input).toContain("required");
  });

  it("shows the hint naming 8 and describes the field by it", () => {
    const html = render(locale);
    const hint = m.SignUp.passwordHint.replace("{min}", "8");
    const found = new RegExp(`<p id="([^"]+)"[^>]*>${hint}</p>`).exec(html);
    expect(found, "the hint paragraph").toBeTruthy();
    expect(/<input[^>]*aria-describedby="([^"]*)"/.exec(html)![1]!.split(" ")).toContain(found![1]);
  });

  it("starts with the done message and the error message as live regions in the page, both empty", () => {
    const html = render(locale);
    expect(html).toMatch(/<div role="status" tabindex="-1" class="[^"]*"><\/div>/);
    expect(html).toMatch(/<p data-slot="field-error" class="[^"]*" id="[^"]+" role="alert"><\/p>/);
    expect(html).not.toContain(m.ResetPassword.done);
  });

  it("has the submit button, and no account or old-password field", () => {
    const html = render(locale);
    expect(html).toMatch(new RegExp(`<button[^>]*type="submit"[^>]*>.*${m.ResetPassword.submit}`));
    expect(html.match(/<input[^>]*type="password"/g)).toHaveLength(1);
    expect(html).not.toContain('type="email"');
  });

  it.each([
    "passwordRequired",
    "weakPassword",
    "passwordTooLong",
    "samePassword",
    "rateLimited",
    "resetUnavailable",
    "resetGeneric",
  ] as const)(
    "after %s shows the message in the alert and adds it to the field's description",
    (error) => {
      const html = render(locale, { done: false, error });
      const alert =
        /<p data-slot="field-error" class="[^"]*" id="([^"]+)" role="alert"[^>]*>(?:<svg\b.*?<\/svg>)?([^<]+)<\/p>/.exec(
          html,
        )!;
      expect(alert[2]!.replaceAll("&#x27;", "'")).toBe(
        m.AuthErrors[error as keyof typeof m.AuthErrors].replace("{min}", "8"),
      );
      const described = /<input[^>]*aria-describedby="([^"]*)"/.exec(html)![1]!.split(" ");
      expect(described).toContain(alert[1]);
      expect(described).toHaveLength(2); // the hint, then the message
      expect(html).not.toContain(m.ResetPassword.done);
    },
  );

  it("names 8 in the weak-password message", () => {
    const html = render(locale, { done: false, error: "weakPassword" });
    expect(html).toMatch(
      /<p data-slot="field-error" class="[^"]*" id="[^"]+" role="alert"[^>]*>(?:<svg\b.*?<\/svg>)?[^<]*8[^<]*<\/p>/,
    );
  });

  it("marks the field invalid for a problem with the password, not for the others", () => {
    for (const error of [
      "passwordRequired",
      "weakPassword",
      "passwordTooLong",
      "samePassword",
    ] as const) {
      expect(render(locale, { done: false, error }), error).toMatch(
        /<input[^>]*aria-invalid="true"/,
      );
    }
    for (const error of ["rateLimited", "resetUnavailable", "resetGeneric"] as const) {
      expect(render(locale, { done: false, error }), error).not.toMatch(/<input[^>]*aria-invalid/);
    }
    expect(render(locale)).not.toMatch(/<input[^>]*aria-invalid/);
  });

  it("while pending disables the field, shows the pending label and says so for screen readers", () => {
    dom.pending = true;
    const html = render(locale);
    expect(html).toMatch(/<input[^>]*disabled/);
    expect(html).toMatch(
      new RegExp(`<p role="status" class="sr-only">${m.ResetPassword.submitting}</p>`),
    );
  });

  it("while pending shows no earlier error, and keeps the empty alert region in the page", () => {
    dom.pending = true;
    const html = render(locale, { done: false, error: "samePassword" });
    expect(html).not.toContain(m.AuthErrors.samePassword.replaceAll("'", "&#x27;"));
    expect(html).toMatch(/<p data-slot="field-error" class="[^"]*" id="[^"]+" role="alert"><\/p>/);
    expect(html).not.toMatch(/<input[^>]*aria-invalid/);
    const described = /<input[^>]*id="password"[^>]*aria-describedby="([^"]*)"/.exec(html)![1]!;
    expect(described.split(" ")).toHaveLength(1);
  });

  it("after done replaces the form with the message in the live region and a link to the businesses", () => {
    const html = render(locale, DONE);
    expect(html).not.toContain("<form");
    expect(html).not.toContain('type="password"');
    expect(html).not.toContain('name="username"');
    expect(html).not.toContain('name="account"');
    const region = /<div role="status"[^>]*>(.*?)<\/div>/.exec(html)![1]!;
    expect(text(region)).toBe(m.ResetPassword.done);
    // T217: full width, the forward chevron after the words (decorative).
    const link =
      /<a [^>]*href="([^"]+)"[^>]*>([^<]*)<svg aria-hidden="true"[^>]*>.*?<\/svg><\/a>/.exec(html)!;
    expect(link[1]).toBe(locale === "en" ? "/en/businesses" : "/businesses");
    expect(link[2]).toBe(m.ResetPassword.continue);
    // The primary button, as a link (a page, not an action).
    expect(/<a [^>]*class="([^"]*)"/.exec(html)![1]).toContain("bg-primary");
    expect(/<a [^>]*class="([^"]*)"/.exec(html)![1]!.split(" ")).toContain("w-full");
  });

  it("sets the message at 14 px, the design's body size, behind not-empty: like the rest of the cue", () => {
    const region = /<div role="status"[^>]*class="([^"]*)"/.exec(render(locale))![1]!;
    expect(region.split(" ")).toContain("not-empty:text-sm");
  });

  it("gives the message the accent cue only when it has text (the empty region stays invisible)", () => {
    for (const state of [START, DONE]) {
      const region = /<div role="status"[^>]*class="([^"]*)"/.exec(render(locale, state))![1]!;
      for (const cls of [
        "not-empty:border-accent-border",
        "not-empty:bg-accent-faint",
        "not-empty:border",
      ]) {
        expect(region.split(" ")).toContain(cls);
      }
      // Every visual class of the cue is behind `not-empty:`; no bare border, fill or padding.
      for (const cls of region.split(" ")) expect(cls).toMatch(/^not-empty:/);
    }
  });
});

describe("focus after an answer", () => {
  const afterAnswer = (state: ResetPasswordState) => {
    render("en", state);
    for (const effect of [...dom.effects, ...dom.effects]) effect();
  };

  it.each(["passwordRequired", "weakPassword", "samePassword", "resetUnavailable"] as const)(
    "%s puts focus back on the password field, not on the done message",
    (error) => {
      afterAnswer({ done: false, error });
      expect(dom.focus).toHaveBeenCalledTimes(1);
      expect(dom.focusDone).not.toHaveBeenCalled();
    },
  );

  it("moves focus to the done message, so it does not fall to <body> when the form goes", () => {
    afterAnswer(DONE);
    expect(dom.focusDone).toHaveBeenCalledTimes(1);
    expect(dom.focus).not.toHaveBeenCalled();
  });

  it("does not move focus on first render, nor when nothing was answered", () => {
    render("en", { done: false, error: "weakPassword" });
    dom.effects[0]!();
    expect(dom.focus).not.toHaveBeenCalled();
    afterAnswer(START);
    expect(dom.focus).not.toHaveBeenCalled();
    expect(dom.focusDone).not.toHaveBeenCalled();
  });

  it("makes the done message focusable by script only, and keeps the global focus ring", () => {
    const region = /<div[^>]*role="status"[^>]*>/.exec(render("en", DONE))![0];
    expect(region).toContain('tabindex="-1"');
    expect(region).not.toContain("outline-none");
  });
});
