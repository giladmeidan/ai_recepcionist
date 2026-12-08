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
  Input: ({
    type,
    startIcon,
    endAction,
  }: {
    type: string;
    startIcon: React.ReactNode;
    endAction: React.ReactNode;
  }) => (
    <span>
      <span data-start="">{startIcon}</span>
      <input id="password" type={type} />
      {endAction}
    </span>
  ),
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
    expect(render(false)).not.toContain(en.AuthLook.hidePassword);
    expect(render(true)).toMatch(/type="text"/);
    expect(render(true)).toContain(en.AuthLook.hidePassword);
    expect(render(true)).not.toContain(en.AuthLook.showPassword);
  });

  // T217: the button is an icon inside the field, at its end, after the lock at its start. Its name is
  // the action, in visually hidden text (not `aria-label`, so a search by the field's own label finds
  // the field alone); the eye is decoration.
  it("is a 44 px icon button at the field's end, named by hidden text, with a lock at the start", () => {
    for (const [shown, name] of [
      [false, en.AuthLook.showPassword],
      [true, en.AuthLook.hidePassword],
    ] as const) {
      const html = render(shown);
      const button = /<button[^>]*>(.*?)<\/button>/.exec(html)!;
      expect(button[0]).toContain('type="button"');
      expect(button[0]).not.toContain("aria-label");
      expect(/class="([^"]*)"/.exec(button[0])![1]!.split(" ")).toContain("size-11");
      expect(button[1]).toMatch(
        new RegExp(`^<svg aria-hidden="true"[^>]*>.*</svg><span class="sr-only">${name}</span>$`),
      );
      expect(html.indexOf('type="' + (shown ? "text" : "password"))).toBeLessThan(
        html.indexOf("<button"),
      );
      expect(html).toMatch(/<span data-start=""><svg aria-hidden="true"/);
    }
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
