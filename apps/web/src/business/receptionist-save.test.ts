import { describe, expect, it } from "vitest";
import {
  canSave,
  IDLE,
  lines,
  type Answer,
  type Round,
  partsToSave,
  type Part,
  type PartReport,
  type Reports,
} from "./receptionist-save";

const reports = (
  configuration: Partial<PartReport> = {},
  preferences: Partial<PartReport> = {},
): Reports => ({
  configuration: { ...IDLE, ...configuration },
  preferences: { ...IDLE, ...preferences },
});
const sent = (parts: Part[], before: Partial<Record<Part, Answer>> = {}): Round => ({
  parts,
  before,
});
const saved = (change?: string) => ({ status: "saved" as const, change });
const refused = (problem: "unavailable" | null = "unavailable") => ({
  status: "refused" as const,
  problem,
});

describe("what the page's Save sends", () => {
  it("sends both parts when both were changed, in the page's order", () => {
    expect(partsToSave(reports({ unsaved: true }, { unsaved: true }))).toEqual([
      "configuration",
      "preferences",
    ]);
  });

  it("sends only the part that was changed", () => {
    expect(partsToSave(reports({ unsaved: true }))).toEqual(["configuration"]);
    expect(partsToSave(reports({}, { unsaved: true }))).toEqual(["preferences"]);
  });

  it("sends nothing and cannot be pressed when nothing was changed", () => {
    expect(partsToSave(reports())).toEqual([]);
    expect(canSave(reports())).toBe(false);
  });

  it("can be pressed when something was changed, and not while a part is being saved", () => {
    expect(canSave(reports({ unsaved: true }))).toBe(true);
    expect(canSave(reports({ unsaved: true }, { pending: true }))).toBe(false);
  });
});

describe("what the page says after a Save", () => {
  const both = sent(["configuration", "preferences"]);

  it("says each part was saved, by name, with its own change to undo, when both were sent", () => {
    const out = lines(both, reports({ answer: saved("c1") }, { answer: saved("c2") }), {});
    expect(out).toEqual([
      { kind: "saved", part: "configuration", named: true, change: "c1", undone: false },
      { kind: "saved", part: "preferences", named: true, change: "c2", undone: false },
    ]);
  });

  it("says plainly 'saved', with no name, when one part was sent", () => {
    expect(lines(sent(["preferences"]), reports({}, { answer: saved("c2") }), {})).toEqual([
      { kind: "saved", part: "preferences", named: false, change: "c2", undone: false },
    ]);
  });

  it("does not speak of a part that was not sent, whatever an earlier Save left in it", () => {
    expect(
      lines(sent(["preferences"]), reports({ answer: saved("old") }, { answer: saved("c2") }), {}),
    ).toHaveLength(1);
  });

  it("says which part was not saved when the other was, and never reports both as saved", () => {
    const out = lines(
      both,
      reports({ answer: saved("c1") }, { answer: refused("unavailable") }),
      {},
    );
    expect(out).toEqual([
      { kind: "saved", part: "configuration", named: true, change: "c1", undone: false },
      { kind: "notSaved", part: "preferences", problem: "unavailable" },
    ]);
    expect(out.filter((line) => line.kind === "saved")).toHaveLength(1);
  });

  it("the other way round: the configuration is not saved and the speech is, and only that is said saved", () => {
    const out = lines(
      both,
      reports({ answer: refused("unavailable") }, { answer: saved("c2") }),
      {},
    );
    expect(out).toEqual([
      { kind: "notSaved", part: "configuration", problem: "unavailable" },
      { kind: "saved", part: "preferences", named: true, change: "c2", undone: false },
    ]);
  });

  it("says a lone part was not saved by name too, also when the fields carry the problem", () => {
    expect(lines(sent(["configuration"]), reports({ answer: refused(null) }), {})).toEqual([
      { kind: "notSaved", part: "configuration", problem: null },
    ]);
  });

  it("says nothing of a part whose form has not answered this click yet, whatever it answered before", () => {
    const earlier = saved("old");
    const out = lines(
      sent(["configuration", "preferences"], { configuration: earlier }),
      reports({ answer: earlier }, { answer: saved("c2") }),
      {},
    );
    expect(out).toEqual([]);
    const answered = lines(
      sent(["configuration", "preferences"], { configuration: earlier }),
      reports({ answer: saved("c1") }, { answer: saved("c2") }),
      {},
    );
    expect(answered).toHaveLength(2);
  });

  it("says nothing while a part is still being saved", () => {
    expect(
      lines(both, reports({ answer: saved("c1") }, { pending: true, answer: saved("c0") }), {}),
    ).toEqual([]);
  });

  it("marks an undone part, and only that one", () => {
    const out = lines(both, reports({ answer: saved("c1") }, { answer: saved("c2") }), {
      configuration: "c1",
    });
    expect(out.map((line) => line.kind === "saved" && line.undone)).toEqual([true, false]);
  });

  it("a save that changed nothing has no change to undo", () => {
    expect(lines(sent(["configuration"]), reports({ answer: saved() }), {})).toEqual([
      { kind: "saved", part: "configuration", named: false, change: null, undone: false },
    ]);
  });
});
