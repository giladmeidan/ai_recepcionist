// Choosing a way in the radio group (T217): the address typed in the way that is leaving goes to the
// way that arrives, and choosing the way that is already shown changes nothing. There is no DOM here:
// the group is stood in for by a component that keeps the props it was given (so the test can choose,
// as the radios' change does), `useState` by spies, and the root's ref by a fake element whose email
// field holds what the person typed.
import { NextIntlClientProvider } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import en from "../../messages/en.json";

const dom = vi.hoisted(() => ({
  setters: [] as ReturnType<typeof vi.fn>[],
  typed: "typed@example.com",
  group: null as null | { value: string; onValueChange: (value: string) => void },
}));

vi.mock("react", async (original) => ({
  ...(await original<typeof import("react")>()),
  useState: (initial: unknown) => {
    const setter = vi.fn();
    dom.setters.push(setter);
    return [initial, setter];
  },
  useRef: () => ({
    current: { querySelector: () => ({ value: dom.typed }) },
  }),
}));
vi.mock("@aibos/ui", async (original) => ({
  ...(await original<typeof import("@aibos/ui")>()),
  SegmentedControl: (props: { value: string; onValueChange: (value: string) => void }) => {
    dom.group = props;
    return null;
  },
}));
vi.mock("./sign-in-form", () => ({ SignInForm: () => null }));
vi.mock("./code-sign-in-form", () => ({ CodeSignInForm: () => null }));

import { SignInWays } from "./sign-in-ways";

function render(initialWay: "password" | "code") {
  dom.setters.length = 0;
  renderToStaticMarkup(
    <NextIntlClientProvider locale="en" messages={en} timeZone="Asia/Jerusalem">
      <SignInWays locale="en" next="/account" afterPassword={null} initialWay={initialWay} />
    </NextIntlClientProvider>,
  );
  // The component's two states, in order: the way, then the address.
  const [setWay, setEmail] = dom.setters;
  return { setWay: setWay!, setEmail: setEmail! };
}

describe("choosing a sign-in way", () => {
  beforeEach(() => {
    dom.group = null;
  });

  it("is the group's value, and the address typed goes with the way that arrives", () => {
    const { setWay, setEmail } = render("password");
    expect(dom.group!.value).toBe("password");
    dom.group!.onValueChange("code");
    expect(setEmail).toHaveBeenCalledWith("typed@example.com");
    expect(setWay).toHaveBeenCalledWith("code");
  });

  it("works the other way too", () => {
    const { setWay, setEmail } = render("code");
    expect(dom.group!.value).toBe("code");
    dom.group!.onValueChange("password");
    expect(setEmail).toHaveBeenCalledWith("typed@example.com");
    expect(setWay).toHaveBeenCalledWith("password");
  });

  it("changes nothing when the way shown is chosen again", () => {
    const { setWay, setEmail } = render("password");
    dom.group!.onValueChange("password");
    expect(setEmail).not.toHaveBeenCalled();
    expect(setWay).not.toHaveBeenCalled();
  });
});
