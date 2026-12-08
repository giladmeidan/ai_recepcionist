// The forgot-password form: its states (sent, errors, pending) and where focus goes after an error.
// Same stand-ins as `focus-after-error.test.tsx`: the app has no DOM test environment, so `Input`
// hands the form's ref a fake element with a `focus` spy and `useEffect` only collects the effects.
import { NextIntlClientProvider } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import en from "../../messages/en.json";
import he from "../../messages/he.json";
import type { ForgotPasswordState } from "../auth/recovery";

const dom = vi.hoisted(() => ({
  effects: [] as (() => void)[],
  focus: vi.fn(),
  focusSent: vi.fn(),
  state: undefined as unknown,
  pending: false,
  actionCalls: [] as unknown[][],
}));

vi.mock("react", async (original) => {
  const actual = await original<typeof import("react")>();
  return {
    ...actual,
    // The static render attaches no refs. A ref made with `null` (the email field's, which the
    // `Input` stand-in overwrites, and the sent message's) gets a fake element with a `focus` spy
    // for the sent message; `useRef(false)` (the form's "answered" flag) stays real.
    useRef: (initial: unknown) =>
      initial === null ? { current: { focus: dom.focusSent } } : actual.useRef(initial),
    useEffect: (effect: () => void) => void dom.effects.push(effect),
    useActionState: (...args: unknown[]) => {
      dom.actionCalls.push(args);
      return [dom.state, "FORGOT-ACTION"];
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
      <input
        name={String(rest.name)}
        type={String(rest.type)}
        dir={String(rest.dir)}
        disabled={rest.disabled as boolean}
        defaultValue={rest.defaultValue as string}
        aria-invalid={rest["aria-invalid"] as boolean}
        aria-describedby={rest["aria-describedby"] as string}
      />
    );
  },
}));
vi.mock("../auth/recovery-actions", () => ({ requestPasswordResetAction: vi.fn() }));

import { requestPasswordResetAction } from "../auth/recovery-actions";
import { ForgotPasswordForm } from "./forgot-password-form";

const catalogues = { he, en } as const;
const START: ForgotPasswordState = { email: "", sent: false, error: null };

function render(
  locale: "he" | "en",
  state: ForgotPasswordState = START,
  notice: "link" | "unavailable" | null = null,
) {
  dom.state = state;
  dom.effects.length = 0;
  return renderToStaticMarkup(
    <NextIntlClientProvider locale={locale} messages={catalogues[locale]} timeZone="Asia/Jerusalem">
      <ForgotPasswordForm locale={locale} notice={notice} />
    </NextIntlClientProvider>,
  );
}

beforeEach(() => {
  dom.focus.mockClear();
  dom.focusSent.mockClear();
  dom.pending = false;
  dom.actionCalls.length = 0;
});

describe.each(["he", "en"] as const)("the form in %s", (locale) => {
  const m = catalogues[locale];

  it("is wired to the reset action, with the page's locale in a hidden field", () => {
    const html = render(locale);
    expect(html).toContain('action="FORGOT-ACTION"');
    expect(html).toContain(`name="locale" value="${locale}"`);
    expect(dom.actionCalls[0]![0]).toBe(requestPasswordResetAction);
    expect(html).toContain("noValidate");
  });

  it("starts with both live regions in the page and empty", () => {
    const html = render(locale);
    expect(html).toMatch(/<div role="status" tabindex="-1" class="[^"]*"><\/div>/);
    expect(html).toMatch(/<p data-slot="field-error" class="[^"]*" id="[^"]+" role="alert"><\/p>/);
    expect(html).not.toContain(m.ForgotPassword.sentHelp);
  });

  it("after 'sent' says so in the live region, with the email isolated left to right, and keeps the email in the field", () => {
    const html = render(locale, { email: "a@example.com", sent: true, error: null });
    const region = /<div role="status"[^>]*>(.*?)<\/div>/.exec(html)![1]!;
    expect(region).toMatch(/<bdi dir="ltr"[^>]*>a@example\.com<\/bdi>/);
    expect(region.replace(/<[^>]+>/g, "").replaceAll("&#x27;", "'")).toContain(
      m.ForgotPassword.sent.replace(/<email>\{email\}<\/email>/, "a@example.com"),
    );
    expect(region).toContain(m.ForgotPassword.sentHelp);
    // T221 (ux minor a): the cue has the info icon at its start, as an info Alert does; decorative.
    expect(region).toMatch(/^<svg aria-hidden="true"[^>]*class="[^"]*\btext-brand\b/);
    expect(html).toMatch(/<input[^>]*name="email"[^>]*value="a@example.com"/);
    expect(html).toMatch(/<p data-slot="field-error" class="[^"]*" id="[^"]+" role="alert"><\/p>/);
  });

  it("escapes the email in the sent message", () => {
    const html = render(locale, { email: '"><script>x</script>@e', sent: true, error: null });
    expect(html).not.toContain("<script>");
  });

  it.each(["emailRequired", "emailInvalid", "rateLimited", "resetUnavailable"] as const)(
    "after %s shows the message in the alert, describes the field by it and says nothing was sent",
    (error) => {
      const html = render(locale, { email: "a@b", sent: false, error });
      const id =
        /<p data-slot="field-error" class="[^"]*" id="([^"]+)" role="alert"[^>]*>(?:<svg\b.*?<\/svg>)?([^<]+)<\/p>/.exec(
          html,
        )!;
      expect(id[2]).toBe(m.AuthErrors[error]);
      expect(html).toMatch(new RegExp(`<input[^>]*aria-describedby="${id[1]}"`));
      expect(html).not.toContain(m.ForgotPassword.sentHelp);
      expect(html).toMatch(/<input[^>]*value="a@b"/);
    },
  );

  it("marks the field invalid only for an email problem", () => {
    expect(render(locale, { email: "a", sent: false, error: "emailInvalid" })).toMatch(
      /<input[^>]*aria-invalid="true"/,
    );
    expect(render(locale, { email: "a", sent: false, error: "rateLimited" })).not.toMatch(
      /<input[^>]*aria-invalid/,
    );
  });

  it("while pending disables the field, shows the pending label and says so for screen readers", () => {
    dom.pending = true;
    const html = render(locale);
    expect(html).toMatch(/<input[^>]*disabled/);
    expect(html).toMatch(
      new RegExp(`<p role="status" class="sr-only">${m.ForgotPassword.submitting}</p>`),
    );
  });

  it("has no next field", () => {
    expect(render(locale)).not.toContain('name="next"');
  });
});

describe("focus after an answer", () => {
  // Mount: the effect runs once (it notes the first state is not an answer), then again when the state changes.
  const afterAnswer = (state: ForgotPasswordState) => {
    render("en", state);
    for (const effect of [...dom.effects, ...dom.effects]) effect();
  };

  it.each(["emailRequired", "emailInvalid", "rateLimited", "resetUnavailable"] as const)(
    "%s puts focus back on the email field, not on the sent message",
    (error) => {
      afterAnswer({ email: "a@b", sent: false, error });
      expect(dom.focus).toHaveBeenCalledTimes(1);
      expect(dom.focusSent).not.toHaveBeenCalled();
    },
  );

  it("moves focus to the sent message after 'sent', so it does not fall to <body>", () => {
    afterAnswer({ email: "a@example.com", sent: true, error: null });
    expect(dom.focusSent).toHaveBeenCalledTimes(1);
    expect(dom.focus).not.toHaveBeenCalled();
  });

  it("does not move focus on first render, nor when nothing was answered", () => {
    render("en", { email: "", sent: false, error: "emailRequired" });
    dom.effects[0]!();
    expect(dom.focus).not.toHaveBeenCalled();
    afterAnswer(START);
    expect(dom.focus).not.toHaveBeenCalled();
    expect(dom.focusSent).not.toHaveBeenCalled();
  });

  it("makes the sent message focusable by script only, and keeps the global focus ring", () => {
    const html = render("en", { email: "a@example.com", sent: true, error: null });
    const region = /<div[^>]*role="status"[^>]*>/.exec(html)![0];
    expect(region).toContain('tabindex="-1"');
    expect(region).not.toContain("outline-none");
  });

  it("lets a long email wrap anywhere inside its isolated run, so it cannot overflow the card", () => {
    const html = render("en", {
      email: "t029-r5-known@example.com",
      sent: true,
      error: null,
    });
    const bdi = /<bdi[^>]*>/.exec(html)![0];
    expect(bdi).toContain('dir="ltr"');
    for (const cls of ["inline-block", "max-w-full", "[overflow-wrap:anywhere]"]) {
      expect(bdi).toContain(cls);
    }
  });
});

// T092 D9: the notice a rejected link leaves (`?error=link`, `?error=unavailable`) is shown above the
// form until the first answer. Left on the page it would stand above "we've sent it a link".
describe.each(["he", "en"] as const)("the notice in %s (T092 B3)", (locale) => {
  const m = catalogues[locale];
  const textOf = (html: string) => html.replaceAll("&#x27;", "'");

  it("shows linkInvalid above the form, and the form stays usable", () => {
    const html = render(locale, START, "link");
    expect(textOf(html)).toContain(m.ForgotPassword.linkInvalid);
    expect(html.indexOf(m.ForgotPassword.linkInvalid.slice(0, 12))).toBeLessThan(
      html.indexOf("<form"),
    );
    expect(html).toMatch(/<input[^>]*name="email"/);
    expect(html).not.toMatch(/<input[^>]*name="email"[^>]*disabled/);
    expect(html).toMatch(new RegExp(`<button[^>]*type="submit"[^>]*>.*${m.ForgotPassword.submit}`));
  });

  it("shows AuthErrors.resetUnavailable for the unavailable notice, above the form", () => {
    const html = render(locale, START, "unavailable");
    expect(textOf(html)).toContain(m.AuthErrors.resetUnavailable);
    expect(html.indexOf(m.AuthErrors.resetUnavailable.slice(0, 10))).toBeLessThan(
      html.indexOf("<form"),
    );
    expect(textOf(html)).not.toContain(m.ForgotPassword.linkInvalid);
  });

  it("shows nothing without a notice", () => {
    const html = textOf(render(locale));
    expect(html).not.toContain(m.ForgotPassword.linkInvalid);
    expect(html).not.toContain(m.AuthErrors.resetUnavailable);
  });

  it.each([
    ["sent", { email: "a@example.com", sent: true, error: null }],
    ["a field error", { email: "", sent: false, error: "emailRequired" }],
    ["rateLimited", { email: "a@b", sent: false, error: "rateLimited" }],
    ["an unavailable answer", { email: "a@b", sent: false, error: "resetUnavailable" }],
  ] as const)("is gone after the first answer: %s", (_name, state) => {
    for (const notice of ["link", "unavailable"] as const) {
      const html = textOf(render(locale, state, notice));
      expect(html).not.toContain(m.ForgotPassword.linkInvalid);
      // The unavailable answer's own message is in the alert, once, not twice.
      if (state.error === "resetUnavailable") {
        expect(html.split(m.AuthErrors.resetUnavailable)).toHaveLength(2);
      } else {
        expect(html).not.toContain(m.AuthErrors.resetUnavailable);
      }
    }
  });
});

describe("the sent message's cue (T092 D10)", () => {
  it.each(["he", "en"] as const)(
    "%s: the accent border and fill are behind not-empty:, so the empty region stays invisible, and the sent text is inside",
    (locale) => {
      for (const state of [START, { email: "a@example.com", sent: true, error: null }]) {
        const html = render(locale, state);
        const region = /<div role="status"[^>]*class="([^"]*)"/.exec(html)![1]!;
        for (const cls of [
          "not-empty:border-accent-border",
          "not-empty:bg-accent-faint",
          "not-empty:border",
        ]) {
          expect(region.split(" ")).toContain(cls);
        }
        for (const cls of region.split(" ")) expect(cls).toMatch(/^not-empty:/);
      }
    },
  );
});
