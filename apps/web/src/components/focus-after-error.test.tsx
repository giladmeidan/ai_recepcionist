// After an error the form puts focus back where the person has to type: the email field when the
// email is the problem, else the password field. The effect that does it does not run in
// `renderToStaticMarkup`, and the app has no DOM test environment (and no jsdom dependency), so this
// test stands in for the browser: `Input` hands the form's refs fake elements with a `focus` spy,
// and `useEffect` only collects the effects, which the test then runs the way React would after
// mounting (the first run is the form's "not answered yet" guard, the second is the effect).
import { NextIntlClientProvider } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import en from "../../messages/en.json";

const dom = vi.hoisted(() => ({
  effects: [] as (() => void)[],
  focus: { email: vi.fn(), password: vi.fn() },
  state: { email: "a@example.com", error: null as string | null },
}));

vi.mock("react", async (original) => ({
  ...(await original<typeof import("react")>()),
  useEffect: (effect: () => void) => void dom.effects.push(effect),
  useActionState: () => [dom.state, "ACTION"],
}));
vi.mock("@aibos/ui", async (original) => ({
  ...(await original<typeof import("@aibos/ui")>()),
  Input: ({ name, ref }: { name: "email" | "password"; ref?: { current: unknown } }) => {
    if (ref) ref.current = { focus: dom.focus[name] };
    return <input name={name} />;
  },
}));
vi.mock("../auth/actions", () => ({ signInAction: vi.fn(), signUpAction: vi.fn() }));

import { SignInForm, SignUpForm } from "./sign-in-form";

function afterError(Form: typeof SignInForm | typeof SignUpForm, error: string | null) {
  dom.state = { email: "a@example.com", error };
  dom.effects.length = 0;
  renderToStaticMarkup(
    <NextIntlClientProvider locale="en" messages={en} timeZone="Asia/Jerusalem">
      <Form locale="en" next="/account" />
    </NextIntlClientProvider>,
  );
  // Mount: the form's effect runs once (it only notes that the first answer is not an error to
  // focus on), then again when the state changes.
  for (const effect of [...dom.effects, ...dom.effects]) effect();
}

beforeEach(() => {
  dom.focus.email.mockClear();
  dom.focus.password.mockClear();
});

describe.each([
  ["sign-in", SignInForm],
  ["sign-up", SignUpForm],
] as const)("focus after an error on the %s form", (_name, Form) => {
  it.each(["emailRequired", "emailInvalid"])("%s puts focus on the email field", (error) => {
    afterError(Form, error);
    expect(dom.focus.email).toHaveBeenCalledTimes(1);
    expect(dom.focus.password).not.toHaveBeenCalled();
  });

  it.each(["passwordRequired", "rateLimited", "unavailable"])(
    "%s puts focus on the password field",
    (error) => {
      afterError(Form, error);
      expect(dom.focus.password).toHaveBeenCalledTimes(1);
      expect(dom.focus.email).not.toHaveBeenCalled();
    },
  );

  it("moves focus nowhere when there is no error", () => {
    afterError(Form, null);
    expect(dom.focus.email).not.toHaveBeenCalled();
    expect(dom.focus.password).not.toHaveBeenCalled();
  });
});

describe("focus after an error on the sign-up form only", () => {
  it("emailTaken puts focus on the email field", () => {
    afterError(SignUpForm, "emailTaken");
    expect(dom.focus.email).toHaveBeenCalledTimes(1);
    expect(dom.focus.password).not.toHaveBeenCalled();
  });

  it.each(["weakPassword", "passwordTooLong", "signUpUnavailable", "signUpGeneric"])(
    "%s puts focus on the password field",
    (error) => {
      afterError(SignUpForm, error);
      expect(dom.focus.password).toHaveBeenCalledTimes(1);
      expect(dom.focus.email).not.toHaveBeenCalled();
    },
  );
});
