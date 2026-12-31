// React does not move an uncontrolled `<select>` when its `defaultValue` changes. After an error the
// form's state holds the zone the person chose, and without a new element the select would show the
// preselected `Asia/Jerusalem` again (found in a browser, T072). The fix is in `Select` (packages/ui): its
// `key` is its default value, so a new default mounts a fresh select. A `key` is not in the markup,
// so `renderToStaticMarkup` cannot see it. This test records every element the JSX runtime creates
// and reads the select's key, standing in for that browser check (T013 should make it a Playwright
// case: a 503 stub, then read `select.value`, `input.value` and the checked radio).
import { NextIntlClientProvider } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import en from "../../messages/en.json";

const seen = vi.hoisted(() => ({ selectKeys: [] as unknown[], state: undefined as unknown }));

// Wrap whichever JSX runtime the transform uses (`jsx`, `jsxs` or the dev `jsxDEV`).
function record<T extends (...args: never[]) => unknown>(original: T): T {
  return ((type: unknown, ...rest: unknown[]) => {
    if (type === "select") seen.selectKeys.push(rest[1]);
    return (original as unknown as (...args: unknown[]) => unknown)(type, ...rest);
  }) as unknown as T;
}
vi.mock("react/jsx-runtime", async (original) => {
  const real = await original<typeof import("react/jsx-runtime")>();
  return { ...real, jsx: record(real.jsx), jsxs: record(real.jsxs) };
});
vi.mock("react/jsx-dev-runtime", async (original) => {
  const real = await original<typeof import("react/jsx-dev-runtime")>();
  return { ...real, jsxDEV: record(real.jsxDEV) };
});
vi.mock("react", async (original) => ({
  ...(await original<typeof import("react")>()),
  useActionState: () => [seen.state, "ACTION"],
}));
vi.mock("../business/actions", () => ({ createBusinessAction: vi.fn() }));

import type { CreateBusinessState } from "../business/actions";
import { CreateBusinessForm } from "./create-business-form";

const stateWith = (timeZone: string, zoneError = false): CreateBusinessState => ({
  name: "x",
  timeZone,
  category: "",
  errors: {
    name: null,
    timeZone: zoneError ? "errorTimeZone" : null,
    category: null,
    form: "errorGeneric",
  },
});

function selectKey(timeZone: string, zoneError = false) {
  seen.state = stateWith(timeZone, zoneError);
  seen.selectKeys.length = 0;
  renderToStaticMarkup(
    <NextIntlClientProvider locale="en" messages={en} timeZone="Asia/Jerusalem">
      <CreateBusinessForm locale="en" timeZones={["Asia/Jerusalem", "Europe/London", "UTC"]} />
    </NextIntlClientProvider>,
  );
  expect(seen.selectKeys).toHaveLength(1);
  return seen.selectKeys[0];
}

beforeEach(() => {
  seen.selectKeys.length = 0;
});

describe("the time-zone select is keyed by the returned zone", () => {
  it.each(["Europe/London", "UTC"])("the key is %s", (zone) => {
    expect(selectKey(zone)).toBe(zone);
  });

  it("two states with different zones give different keys, so the select is mounted again", () => {
    expect(selectKey("Europe/London")).not.toBe(selectKey("UTC"));
  });

  // T361: with Israel's zone or none, the list is there only when a time-zone error asks for it.
  it("nothing returned yet: the preselected zone", () => {
    expect(selectKey("", true)).toBe("Asia/Jerusalem");
  });
});
