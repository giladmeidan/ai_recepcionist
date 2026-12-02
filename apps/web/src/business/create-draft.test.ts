// The memory the language switch uses to carry a half-filled create form (T075, D7-D11). Plain
// TypeScript: there is no DOM here, so the real hand-over between two pages is proved in the browser.
import { createElement } from "react";
import { NextIntlClientProvider } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import he from "../../messages/he.json";

const link = vi.hoisted(() => ({ props: [] as Record<string, unknown>[] }));
vi.mock("next/link", () => ({
  default: (props: Record<string, unknown>) => {
    link.props.push(props);
    return null;
  },
}));
vi.mock("next/navigation", async (original) => ({
  ...(await original<typeof import("next/navigation")>()),
  usePathname: () => "/businesses/new",
  useSearchParams: () => new URLSearchParams("next=%2Fbusinesses"),
}));

import { LocaleSwitch } from "../components/locale-switch";
import {
  draftFromForm,
  keepDraft,
  peekDraft,
  registerDraftReader,
  START,
  startState,
  type Draft,
} from "./create-draft";

const ZONES = ["Asia/Jerusalem", "Europe/London", "UTC"];
const typed: Draft = { name: "Noa", timeZone: "Europe/London", category: "barbershop" };
const form = (entries: Record<string, string>) => {
  const data = new FormData();
  for (const [key, value] of Object.entries(entries)) data.append(key, value);
  return data;
};

// Registered readers are module state; every test ends by unregistering what it registered.
const cleanups: (() => void)[] = [];
const register = (read: () => Draft | null) => {
  const cleanup = registerDraftReader(read);
  cleanups.push(cleanup);
  return cleanup;
};
afterEach(() => {
  while (cleanups.length) cleanups.pop()!();
  link.props.length = 0;
});

describe("what a form gives", () => {
  it("reads the three fields", () => {
    expect(draftFromForm(form({ name: "Noa", time_zone: "UTC", category: "other" }))).toEqual({
      name: "Noa",
      timeZone: "UTC",
      category: "other",
    });
  });

  it("an unchosen category or zone is empty", () => {
    expect(draftFromForm(form({ name: "Noa" }))).toEqual({
      name: "Noa",
      timeZone: "",
      category: "",
    });
  });

  it("no name entry (the form is being sent, its fields are disabled) gives nothing", () => {
    expect(draftFromForm(form({ time_zone: "UTC", category: "other" }))).toBeNull();
    expect(draftFromForm(form({}))).toBeNull();
  });
});

describe("the first state of the form", () => {
  it("no draft is the fresh form", () => {
    expect(startState(null, ZONES)).toBe(START);
  });

  it("a full draft comes back without errors", () => {
    expect(startState(typed, ZONES)).toEqual({ ...typed, errors: START.errors });
  });

  it("only a category: the name and zone have their normal start", () => {
    expect(startState({ name: "", timeZone: "", category: "other" }, ZONES)).toEqual({
      ...START,
      category: "other",
    });
  });

  it("only a name: the zone and category have their normal start", () => {
    expect(startState({ name: "Noa", timeZone: "", category: "" }, ZONES)).toEqual({
      ...START,
      name: "Noa",
    });
  });

  it("nothing typed is the fresh form's start", () => {
    expect(startState({ name: "", timeZone: "", category: "" }, ZONES)).toEqual(START);
  });

  it.each(["Mars/Base", "__proto__", "constructor", "toString", ""])(
    "a zone that is not in the list (%s) is dropped",
    (timeZone) => {
      expect(startState({ ...typed, timeZone }, ZONES).timeZone).toBe("");
    },
  );

  it.each(["spa", "__proto__", "constructor", "toString", ""])(
    "a category that is not one of ours (%s) is dropped",
    (category) => {
      expect(startState({ ...typed, category }, ZONES).category).toBe("");
    },
  );

  it("a bad zone does not cost the name or the category", () => {
    expect(startState({ ...typed, timeZone: "Mars/Base" }, ZONES)).toEqual({
      ...typed,
      timeZone: "",
      errors: START.errors,
    });
  });
});

describe("the hand-over", () => {
  it("keepDraft stores what the registered form reads", () => {
    register(() => typed);
    keepDraft();
    expect(peekDraft()).toEqual(typed);
  });

  it("a reader with nothing (a form being sent) stores nothing", () => {
    register(() => null);
    keepDraft();
    expect(peekDraft()).toBeNull();
  });

  it("keepDraft with no form registered does nothing", () => {
    expect(() => keepDraft()).not.toThrow();
    expect(peekDraft()).toBeNull();
  });

  // There is no "no form registered, a draft waiting" state to test: `draft` is set only while a reader
  // is registered, and whatever removes the reader clears it. What can happen is a second tap.
  it("pressing the switch twice keeps the same values", () => {
    register(() => typed);
    keepDraft();
    keepDraft();
    expect(peekDraft()).toEqual(typed);
  });

  it("reading never clears: the same draft is there for every render", () => {
    register(() => typed);
    keepDraft();
    expect(peekDraft()).toEqual(typed);
    expect(peekDraft()).toEqual(typed);
  });

  it("the form that mounts after the switch clears the draft by registering", () => {
    const old = register(() => typed);
    keepDraft();
    // The new form has read the draft while rendering; the old one's cleanup and the new one's
    // registration clear it, and a late cleanup of the old form does not bring anything back.
    register(() => null);
    expect(peekDraft()).toBeNull();
    old();
    expect(peekDraft()).toBeNull();
  });

  it("the form that stored the draft clears it when it unmounts", () => {
    const cleanup = register(() => typed);
    keepDraft();
    cleanup();
    expect(peekDraft()).toBeNull();
    // and it is no longer asked
    keepDraft();
    expect(peekDraft()).toBeNull();
  });

  it("a late cleanup of an old form does not remove the new form's reader or draft", () => {
    const old = register(() => typed);
    register(() => ({ ...typed, name: "New" }));
    old();
    keepDraft();
    expect(peekDraft()).toEqual({ ...typed, name: "New" });
    old();
    expect(peekDraft()).toEqual({ ...typed, name: "New" });
  });
});

describe("the language link", () => {
  function render() {
    renderToStaticMarkup(
      createElement(NextIntlClientProvider, {
        locale: "he",
        messages: he,
        timeZone: "Asia/Jerusalem",
        children: createElement(LocaleSwitch),
      }),
    );
    return link.props.at(-1)!;
  }

  it("starts the hand-over on a client-side navigation, not on any click", () => {
    const props = render();
    expect(props.onNavigate).toBe(keepDraft);
    expect(props).not.toHaveProperty("onClick");
  });

  it("keeps the query in its href", () => {
    expect(render().href).toBe("/en/businesses/new?next=%2Fbusinesses");
  });
});
