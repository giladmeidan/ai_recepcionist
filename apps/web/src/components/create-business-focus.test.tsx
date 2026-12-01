// After an error the create form puts focus back on the first field in error (name, time zone,
// category's first toggle); an error about no field goes to the name. The effect that does it does
// not run in `renderToStaticMarkup` and the app has no DOM test environment, so this test stands in
// for the browser like `focus-after-error.test.tsx`: `useRef` hands out plain ref objects in call
// order (the form calls it for the name, the zone, the first toggle, then its own "answered" flag),
// the test fills the first three with fake elements that have a `focus` spy, and `useEffect` only
// collects the effects, which the test runs the way React would after mounting (the first run is the
// form's "not answered yet" guard, the second is the effect).
import { NextIntlClientProvider } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import en from "../../messages/en.json";

const dom = vi.hoisted(() => ({
  effects: [] as (() => void)[],
  refs: [] as { current: unknown }[],
  state: undefined as unknown,
}));

vi.mock("react", async (original) => ({
  ...(await original<typeof import("react")>()),
  useEffect: (effect: () => void) => void dom.effects.push(effect),
  useRef: (initial: unknown) => {
    const ref = { current: initial };
    dom.refs.push(ref);
    return ref;
  },
  useActionState: () => [dom.state, "ACTION"],
}));
vi.mock("../business/actions", () => ({ createBusinessAction: vi.fn() }));

import type { CreateBusinessState } from "../business/actions";
import { CreateBusinessForm } from "./create-business-form";

const focus = { name: vi.fn(), zone: vi.fn(), category: vi.fn() };

// `runs`: 1 is the mount alone, 2 is the mount and then the change of state.
function afterError(errors: Partial<CreateBusinessState["errors"]>, runs = 2) {
  dom.state = {
    name: "x",
    timeZone: "",
    category: "",
    errors: { name: null, timeZone: null, category: null, form: null, ...errors },
  };
  dom.effects.length = 0;
  dom.refs.length = 0;
  renderToStaticMarkup(
    <NextIntlClientProvider locale="en" messages={en} timeZone="Asia/Jerusalem">
      <CreateBusinessForm locale="en" timeZones={["Asia/Jerusalem"]} />
    </NextIntlClientProvider>,
  );
  const [name, zone, category] = dom.refs;
  name!.current = { focus: focus.name };
  zone!.current = { focus: focus.zone };
  category!.current = { focus: focus.category };
  for (let run = 0; run < runs; run++) for (const effect of [...dom.effects]) effect();
}

beforeEach(() => {
  for (const spy of Object.values(focus)) spy.mockClear();
});

const focused = () =>
  Object.entries(focus)
    .filter(([, spy]) => spy.mock.calls.length > 0)
    .map(([field, spy]) => `${field}x${spy.mock.calls.length}`);

describe("focus after an error on the create-business form", () => {
  it("a name error focuses the name", () => {
    afterError({ name: "errorName" });
    expect(focused()).toEqual(["namex1"]);
  });

  it("a required-name error focuses the name", () => {
    afterError({ name: "errorNameRequired" });
    expect(focused()).toEqual(["namex1"]);
  });

  it("a time-zone error alone focuses the select", () => {
    afterError({ timeZone: "errorTimeZone" });
    expect(focused()).toEqual(["zonex1"]);
  });

  it("a category error alone focuses the first toggle", () => {
    afterError({ category: "errorCategory" });
    expect(focused()).toEqual(["categoryx1"]);
  });

  it("name plus category focuses the name", () => {
    afterError({ name: "errorName", category: "errorCategory" });
    expect(focused()).toEqual(["namex1"]);
  });

  it("time zone plus category focuses the select", () => {
    afterError({ timeZone: "errorTimeZone", category: "errorCategory" });
    expect(focused()).toEqual(["zonex1"]);
  });

  it("all three focus the name", () => {
    afterError({ name: "errorName", timeZone: "errorTimeZone", category: "errorCategory" });
    expect(focused()).toEqual(["namex1"]);
  });

  it.each(["errorUnavailable", "errorGeneric"] as const)("%s focuses the name", (form) => {
    afterError({ form });
    expect(focused()).toEqual(["namex1"]);
  });

  it("no error focuses nothing", () => {
    afterError({});
    expect(focused()).toEqual([]);
  });

  it("the mount alone (the first run of the effect) focuses nothing, even with an error in the state", () => {
    afterError({ name: "errorName" }, 1);
    expect(focused()).toEqual([]);
  });
});
