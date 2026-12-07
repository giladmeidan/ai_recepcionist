// "Show password" turns the field into plain text, and submitting the form turns it back (T214,
// review). There is no DOM here: the button's ref is a fake element that belongs to a fake form,
// `useState` is stood in for with a spy, and the test runs the collected effects as React would
// after mounting.
import { NextIntlClientProvider } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import en from "../../messages/en.json";

const dom = vi.hoisted(() => ({
  effects: [] as (() => void | (() => void))[],
  shown: false,
  setShown: vi.fn(),
  form: { addEventListener: vi.fn(), removeEventListener: vi.fn() },
}));

vi.mock("react", async (original) => ({
  ...(await original<typeof import("react")>()),
  useEffect: (effect: () => void) => void dom.effects.push(effect),
  useState: () => [dom.shown, dom.setShown],
  useRef: () => ({ current: { form: dom.form } }),
}));
vi.mock("@aibos/ui", async (original) => ({
  ...(await original<typeof import("@aibos/ui")>()),
  Input: ({ type }: { type: string }) => <input id="password" type={type} />,
}));

import { PasswordField } from "./password-field";

function render(shown: boolean) {
  dom.shown = shown;
  dom.effects.length = 0;
  return renderToStaticMarkup(
    <NextIntlClientProvider locale="en" messages={en} timeZone="Asia/Jerusalem">
      <PasswordField label="Password" id="password" name="password" />
    </NextIntlClientProvider>,
  );
}

describe("PasswordField", () => {
  it("is a password field with 'show password', and plain text with 'hide password' once shown", () => {
    expect(render(false)).toMatch(/type="password"/);
    expect(render(false)).toContain(en.AuthLook.showPassword);
    expect(render(true)).toMatch(/type="text"/);
    expect(render(true)).toContain(en.AuthLook.hidePassword);
  });

  it("goes back to hidden when its form is submitted, and stops listening when it leaves", () => {
    dom.form.addEventListener.mockClear();
    dom.setShown.mockClear();
    render(true);
    const cleanup = dom.effects[0]!();
    expect(dom.form.addEventListener).toHaveBeenCalledWith("submit", expect.any(Function));
    const hide = dom.form.addEventListener.mock.calls[0]![1] as () => void;
    hide();
    expect(dom.setShown).toHaveBeenCalledWith(false);
    (cleanup as () => void)();
    expect(dom.form.removeEventListener).toHaveBeenCalledWith("submit", hide);
  });
});
