// After an answer the code way puts focus back where the person has to type (T214, criterion 12):
// the address field after an address problem, the code field when the code step opens and after a
// refusal, the address field after "another address". Like focus-after-error.test.tsx, the effects
// do not run in `renderToStaticMarkup` and there is no DOM, so this test stands in for the browser:
// `Input` hands the form's refs fake elements with a `focus` spy, `useEffect` only collects the
// effects, and the test runs them as React would after mounting (the first run is the mount, which
// never focuses, the second is the answer).
import { NextIntlClientProvider } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import en from "../../messages/en.json";

const dom = vi.hoisted(() => ({
  effects: [] as (() => void)[],
  focus: { email: vi.fn(), code: vi.fn() },
  request: { email: "a@example.com", sent: false, sentAt: null, error: null } as unknown,
  verify: { email: "a@example.com", error: null } as unknown,
  calls: 0,
}));

vi.mock("react", async (original) => ({
  ...(await original<typeof import("react")>()),
  useEffect: (effect: () => void) => void dom.effects.push(effect),
  // The form asks for the request's state first and the verification's second.
  useActionState: () => [dom.calls++ % 2 === 0 ? dom.request : dom.verify, "ACTION"],
}));
vi.mock("@aibos/ui", async (original) => ({
  ...(await original<typeof import("@aibos/ui")>()),
  Input: ({ name, ref }: { name: "email" | "code"; ref?: { current: unknown } }) => {
    if (ref) ref.current = { focus: dom.focus[name] };
    return <input name={name} />;
  },
}));
vi.mock("../auth/code-actions", () => ({ requestCodeAction: vi.fn(), verifyCodeAction: vi.fn() }));

import { CodeSignInForm } from "./code-sign-in-form";

function afterAnswer(request: object, verify: object, initialSent = false) {
  dom.request = { email: "a@example.com", sent: false, sentAt: null, error: null, ...request };
  dom.verify = { email: "a@example.com", error: null, ...verify };
  dom.calls = 0;
  dom.effects.length = 0;
  const html = renderToStaticMarkup(
    <NextIntlClientProvider locale="en" messages={en} timeZone="Asia/Jerusalem">
      <CodeSignInForm
        locale="en"
        next="/account"
        initialRequest={
          initialSent
            ? { email: "a@example.com", sent: true, sentAt: 1_700_000_000_000, error: null }
            : undefined
        }
      />
    </NextIntlClientProvider>,
  );
  for (const effect of [...dom.effects, ...dom.effects]) effect();
  return html;
}

beforeEach(() => {
  dom.focus.email.mockClear();
  dom.focus.code.mockClear();
});

describe("focus in the code way", () => {
  it.each(["emailRequired", "emailInvalid", "rateLimited", "codeUnavailable"])(
    "%s on the address step puts focus on the address field",
    (error) => {
      afterAnswer({ error }, {});
      expect(dom.focus.email).toHaveBeenCalledTimes(1);
      expect(dom.focus.code).not.toHaveBeenCalled();
    },
  );

  it.each(["codeFormat", "codeWrong", "codeExpired", "rateLimited", "codeUnavailable"])(
    "%s on the code step puts focus on the code field",
    (error) => {
      afterAnswer({}, { error }, true);
      expect(dom.focus.code).toHaveBeenCalled();
      expect(dom.focus.email).not.toHaveBeenCalled();
    },
  );

  it("a code that was just sent puts focus on the code field", () => {
    afterAnswer({ sent: true, sentAt: 1_700_000_000_000 }, {}, true);
    expect(dom.focus.code).toHaveBeenCalledTimes(1);
    expect(dom.focus.email).not.toHaveBeenCalled();
  });

  it("a failed resend puts focus on the code field (the resend button is disabled again)", () => {
    afterAnswer({ error: "rateLimited" }, {}, true);
    expect(dom.focus.code).toHaveBeenCalled();
    expect(dom.focus.email).not.toHaveBeenCalled();
  });

  it("a plain first render focuses nothing", () => {
    afterAnswer({}, {});
    expect(dom.focus.email).not.toHaveBeenCalled();
    expect(dom.focus.code).not.toHaveBeenCalled();
  });
});
