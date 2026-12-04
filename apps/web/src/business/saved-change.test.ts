import { beforeEach, describe, expect, it, vi } from "vitest";
import { ENTRY } from "../test-support/brain";
import { change, CHANGE, ME } from "../test-support/proposals";

const jar = vi.hoisted(() => ({ value: undefined as string | undefined }));
vi.mock("next/headers", () => ({
  cookies: async () => ({
    get: () => (jar.value === undefined ? undefined : { value: jar.value }),
  }),
}));

import { changeOf, rememberedChange } from "./saved-change";

// T201 criterion 15: the offer is of exactly the save that was just made, or there is none.
describe("changeOf", () => {
  const old = change({ change_id: "old", kind: "faq" });
  const mine = change();
  const entry = { id: ENTRY.services };
  const of = (before: object[], after: object[], saved: object = { kind: "service", entry }) =>
    changeOf(saved as never, ME, before as never, after as never);

  it.each([
    ["the first change there is", [], [mine]],
    ["a new one above the last", [old], [mine, old]],
    [
      "the other person's newer one is of something else",
      [old],
      [change({ change_id: "theirs", changed_by: "x", kind: "faq" }), mine, old],
    ],
  ])("%s", (_name, before, after) => {
    expect(of(before, after)).toBe(CHANGE);
  });

  it.each([
    ["nothing changed, and the last change is an older one of the same entry", [mine], [mine]],
    [
      "only the other person's change of the same entry is new",
      [old],
      [change({ change_id: "theirs", changed_by: "x" }), old],
    ],
    [
      "the other person changed the entry again at once",
      [old],
      [change({ change_id: "theirs", changed_by: "x" }), change({ undoable: false }), old],
    ],
    [
      "two of this person's own, from two tabs",
      [old],
      [change({ change_id: "other tab" }), mine, old],
    ],
    ["an older one moved up because another was undone", [old], [old, mine]],
    ["the last one before the save is gone", [old], [mine]],
    [
      "it is of another entry",
      [],
      [change({ entries: [{ entry_id: ENTRY.faqs, what: "changed" }] })],
    ],
    ["it is of another kind", [], [change({ kind: "employee" })]],
  ])("none: %s", (_name, before, after) => {
    expect(of(before, after)).toBeNull();
  });

  it("a new entry is found by being added, and a section by its kind", () => {
    const added = change({ entries: [{ entry_id: ENTRY.faqs, what: "added" }] });
    expect(of([], [added], { kind: "service", entry: "added" })).toBe(CHANGE);
    expect(of([], [mine], { kind: "service", entry: "added" })).toBeNull();
    expect(of([], [mine], { kind: "service" })).toBe(CHANGE);
  });
});

describe("rememberedChange", () => {
  beforeEach(() => void (jar.value = undefined));

  it.each([
    [undefined, null],
    [`saved.${CHANGE}`, { what: "saved", change: CHANGE }],
    [`deleted.${CHANGE}`, { what: "deleted", change: CHANGE }],
    [`published.${CHANGE}`, null],
    ["saved.<b>x", null],
    ["saved", null],
  ])("%j is %j", async (value, note) => {
    jar.value = value;
    expect(await rememberedChange()).toEqual(note);
  });
});
