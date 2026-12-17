// After an error the create form puts focus back on the first field in error (name, time zone,
// category's first toggle); an error about no field goes to the name. The effect that does it does
// not run in `renderToStaticMarkup` and the app has no DOM test environment, so this test stands in
// for the browser like `focus-after-error.test.tsx`: `useRef` hands out plain ref objects in call
// order (the form calls it for the name, the zone, the first toggle, then its own "answered" flag),
// the test fills the first three with fake elements that have a `focus` spy, and `useEffect` only
// collects the effects, which the test runs the way React would after mounting (the first run is the
// form's "not answered yet" guard, the second is the effect). The form has a second effect, which
// hands its fields to the language switch (T075); it is the second one collected and has its own
// tests at the end.
import { NextIntlClientProvider } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import en from "../../messages/en.json";

const dom = vi.hoisted(() => ({
  effects: [] as (() => void)[],
  deps: [] as (readonly unknown[] | undefined)[],
  refs: [] as { current: unknown }[],
  state: undefined as unknown,
}));

vi.mock("react", async (original) => ({
  ...(await original<typeof import("react")>()),
  useEffect: (effect: () => void, deps?: readonly unknown[]) => {
    dom.effects.push(effect);
    dom.deps.push(deps);
  },
  useRef: (initial: unknown) => {
    const ref = { current: initial };
    dom.refs.push(ref);
    return ref;
  },
  useActionState: () => [dom.state, "ACTION"],
}));
vi.mock("../business/actions", () => ({ createBusinessAction: vi.fn() }));

import type { CreateBusinessState } from "../business/actions";
import { keepDraft, peekDraft } from "../business/create-draft";
import { CreateBusinessForm } from "./create-business-form";

const focus = { name: vi.fn(), zone: vi.fn(), category: vi.fn(), scroll: vi.fn() };

function render(errors: Partial<CreateBusinessState["errors"]>) {
  dom.state = {
    name: "x",
    timeZone: "",
    category: "",
    errors: { name: null, timeZone: null, category: null, form: null, ...errors },
  };
  dom.effects.length = 0;
  dom.deps.length = 0;
  dom.refs.length = 0;
  renderToStaticMarkup(
    <NextIntlClientProvider locale="en" messages={en} timeZone="Asia/Jerusalem">
      <CreateBusinessForm locale="en" timeZones={["Asia/Jerusalem"]} />
    </NextIntlClientProvider>,
  );
  const [name, zone, category, region] = dom.refs;
  name!.current = { focus: focus.name };
  zone!.current = { focus: focus.zone };
  category!.current = { focus: focus.category };
  region!.current = { scrollIntoView: focus.scroll };
}

// `runs`: 1 is the mount alone, 2 is the mount and then the change of state. The form's second
// effect finds no form element here (its ref stays null), so it registers nothing.
function afterError(errors: Partial<CreateBusinessState["errors"]>, runs = 2) {
  render(errors);
  for (let run = 0; run < runs; run++) for (const effect of [...dom.effects]) effect();
}

beforeEach(() => {
  for (const spy of Object.values(focus)) spy.mockClear();
});

const focused = () =>
  Object.entries(focus)
    .filter(([field]) => field !== "scroll")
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

  // UX-3: an error about no field is below the toggles; focusing the name must not scroll the page
  // away from it (the keyboard of a phone opens over the lower part of the form), and the message
  // is scrolled into view.
  it.each(["errorUnavailable", "errorLimit", "errorGeneric"] as const)(
    "%s focuses the name without scrolling and scrolls the message into view",
    (form) => {
      afterError({ form });
      expect(focused()).toEqual(["namex1"]);
      expect(focus.name).toHaveBeenCalledWith({ preventScroll: true });
      expect(focus.scroll).toHaveBeenCalledWith({ block: "nearest" });
    },
  );

  it("a field error scrolls nothing and focuses normally", () => {
    afterError({ name: "errorName" });
    expect(focus.name).toHaveBeenCalledWith();
    expect(focus.scroll).not.toHaveBeenCalled();
  });

  // QA-2: the effect that moves focus must run again whenever the action returns a new state. Its
  // dependency array is the state object itself; `[]` would focus nothing after an error.
  it("the focus effect depends on the state the action returned", () => {
    afterError({ name: "errorName" });
    expect(dom.deps).toHaveLength(2);
    expect(dom.deps[0]).toHaveLength(1);
    expect(dom.deps[0]![0]).toBe(dom.state);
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

// The form's second effect (T075). `FormData` is stood in for, as there is no DOM; the form element
// is the last ref the form creates.
describe("the create-business form hands its fields to the language switch", () => {
  const fields: Record<string, string> = {};
  const formElementRef = () => dom.refs.at(-1)!;
  beforeEach(() => {
    vi.stubGlobal(
      "FormData",
      class {
        get = (key: string) => fields[key] ?? null;
      },
    );
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    for (const key of Object.keys(fields)) delete fields[key];
  });

  it("registers while mounted, and unmounting removes the reader and clears the draft", () => {
    Object.assign(fields, { name: "Noa", time_zone: "UTC", category: "other" });
    render({});
    formElementRef().current = {};
    const cleanups = dom.effects.map((effect) => effect() as unknown);
    keepDraft();
    expect(peekDraft()).toEqual({ name: "Noa", timeZone: "UTC", category: "other" });
    for (const cleanup of cleanups) if (typeof cleanup === "function") cleanup();
    expect(peekDraft()).toBeNull();
    keepDraft();
    expect(peekDraft()).toBeNull();
  });

  it("mounting clears a draft that was waiting", () => {
    Object.assign(fields, { name: "Noa" });
    render({});
    formElementRef().current = {};
    const [, register] = dom.effects;
    const cleanup = register!() as unknown as () => void;
    keepDraft();
    expect(peekDraft()).not.toBeNull();
    // A second form mounting (here: the same effect again) clears what the first one left.
    const second = register!() as unknown as () => void;
    expect(peekDraft()).toBeNull();
    cleanup();
    second();
  });

  it("a form being sent (no name entry) keeps nothing", () => {
    render({});
    formElementRef().current = {};
    const cleanup = dom.effects[1]!() as unknown as () => void;
    keepDraft();
    expect(peekDraft()).toBeNull();
    cleanup();
  });
});
