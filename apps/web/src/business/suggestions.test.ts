import { describe, expect, it } from "vitest";
import { proposalId, replaced, waiting } from "../test-support/proposals";
import {
  groupsOf,
  isCard,
  lineCount,
  linesOf,
  saysTheSame,
  setOf,
  settleOf,
  statusOf,
} from "./suggestions";
import { formOfSuggestion, SUGGESTION_FORMS, suggestionValues } from "./suggestion-forms";

const one = (n: number, over: object) => waiting({ id: proposalId(n), ...over });
const described = { suggested: { name: "גבות", description: "בחוט" } };
const num = ({ id }: { id: string }) => Number(id.at(-1));
// A set is lines, a line is the suggestions that state the same thing: `[[1, 2], [3]]` is two lines.
const ids = (groups: ReturnType<typeof groupsOf>) =>
  groups.map(({ group, sets }) => [group, sets.map((set) => set.map((line) => line.map(num)))]);

// Criterion 14.
describe("groupsOf", () => {
  it("prices are what states a price, then hours, policies and the rest; an empty group is not there", () => {
    const list = [
      one(1, { kind: "faq", suggested: { question: "a", answer: "b" } }),
      one(2, { kind: "policy", suggested: { topic: "pets", statement: "a" } }),
      one(3, described),
      one(4, { suggested: { name: "א", price_kind: "on_consultation", price_amount: null } }),
      one(5, { kind: "hours", suggested: { weekday: 1, is_closed: true } }),
    ];
    expect(ids(groupsOf(list))).toEqual([
      ["prices", [[[4]]]],
      ["hours", [[[5]]]],
      ["policies", [[[2]]]],
      ["rest", [[[1]], [[3]]]],
    ]);
    expect(ids(groupsOf(list.slice(2, 4)))).toEqual([
      ["prices", [[[4]]]],
      ["rest", [[[3]]]],
    ]);
  });

  // 1 and 3 state a description each, 3 and 4 a price each.
  it("those that differ are together, in the first group any of them is in", () => {
    const list = [
      one(1, { ...described, disagrees_with: [proposalId(3)] }),
      one(2, {}),
      one(3, { disagrees_with: [proposalId(1), proposalId(4)] }),
      one(4, { disagrees_with: [proposalId(3), proposalId(9)] }),
    ];
    expect(ids(groupsOf(list))).toEqual([["prices", [[[1], [3], [4]], [[2]]]]]);
  });

  // T209: the same fact found twice is one line, and a set that differs is made of lines.
  it("duplicates are one line, wherever they are in the list, and a set holds lines", () => {
    const list = [
      one(1, { same_as: [proposalId(3)], disagrees_with: [proposalId(2)] }),
      one(2, { disagrees_with: [proposalId(1), proposalId(3)] }),
      one(3, { same_as: [proposalId(1)], disagrees_with: [proposalId(2)] }),
      one(4, {}),
    ];
    expect(linesOf(list).map((line) => line.map(num))).toEqual([[1, 3], [2], [4]]);
    expect(lineCount(list)).toBe(3);
    expect(ids(groupsOf(list))).toEqual([["prices", [[[1, 3], [2]], [[4]]]]]);
  });

  it("a line is one only if the suggestion is named by the other: a stray id is not followed", () => {
    expect(lineCount([one(1, { same_as: [proposalId(9)] }), one(2, {})])).toBe(2);
  });
});

describe("what is a card", () => {
  const set = (...lines: object[][]) => lines.map((line) => line.map((over) => one(1, over)));
  it("a set of lines that differ, and a lone suggestion that replaces a known value", () => {
    expect(isCard(set([{}], [{}]))).toBe(true);
    expect(isCard(set([{}, {}]))).toBe(false);
    expect(isCard([[replaced()]])).toBe(true);
    expect(isCard([[replaced({ blocks: ["similar_name"] })]])).toBe(false);
    expect(isCard([[waiting({ blocks: ["entry_deleted"] })]])).toBe(false);
  });
});

describe("setOf", () => {
  const list = [
    one(1, { disagrees_with: [proposalId(2)] }),
    one(2, { disagrees_with: [proposalId(1)] }),
    one(3, {}),
  ];
  it("the set a suggestion is in, as lines; none for one that is not listed", () => {
    expect(setOf(list, proposalId(2))!.map((line) => line.map(num))).toEqual([[1], [2]]);
    expect(setOf(list, proposalId(3))!.map((line) => line.map(num))).toEqual([[3]]);
    expect(setOf(list, proposalId(9))).toBeNull();
  });
});

it("a conflict is with another suggestion or with the Brain, and a missing detail comes first", () => {
  const status = (...blocks: string[]) => statusOf(waiting({ blocks }));
  expect(status()).toBe("suggested");
  expect(status("entry_deleted")).toBe("suggested");
  expect(status("replaces_value")).toBe("conflict");
  expect(status("several_entries", "suggestions_differ")).toBe("conflict");
  expect(status("incomplete", "suggestions_differ")).toBe("incomplete");
  // A near name waits for an answer: its closed line says so.
  expect(status("similar_name")).toBe("similar");
  expect(status("similar_name", "suggestions_differ")).toBe("conflict");
});

it("the same as the Brain is the entry's own fields, whatever their order", () => {
  const { before } = replaced();
  const { name, description, duration_minutes, price_kind, price_amount } = before as never;
  const after = { price_amount, price_kind, name, description, duration_minutes };
  expect(saysTheSame(replaced({ after }))).toBe(true);
  expect(saysTheSame(replaced())).toBe(false);
  expect(saysTheSame(waiting())).toBe(false);
});

describe("the form of a suggestion", () => {
  const day = { is_closed: false, opens_at: "09:00", closes_at: "14:00" };
  const policy = { topic: "pets", statement: "אפשר" };
  const faq = { question: "חניה?", answer: "כן" };

  // What the form starts with, saved as it is, is the whole entry at its kind's route.
  it.each([
    ["services", "service", waiting().after],
    ["staff", "employee", { name: "תמר", role: "גבות", specialties: null, notes: null }],
    ["faqs", "faq", faq],
    ["policy", "policy", policy],
    ["day", "hours", { ...day, weekday: 2, on_date: null, note: "חצי יום" }],
    ["dates", "hours", { ...day, on_date: "2027-10-10", note: null }],
    ["contact", "location", { city: "חולון", street: null, phone: "03-5550000" }],
    ["preferences", "preferences", { tone: "חם", languages: ["he", "en"], greeting: null }],
  ])("%s: what it starts with is what it sends", (form, kind, after) => {
    const suggestion = waiting({ kind, after, suggested: after });
    expect(formOfSuggestion(suggestion)).toBe(form);
    const values = suggestionValues(suggestion);
    const { fields, write } = SUGGESTION_FORMS[formOfSuggestion(suggestion)];
    expect(Object.keys(values).sort()).toEqual([...fields].sort());
    const price = kind === "service" ? { price_amount: "70" } : {};
    expect(write(values)).toMatchObject({ kind, body: { ...after, ...price } });
  });

  it("what is not a whole entry is over an empty form, or over the entry that is there", () => {
    const suggested = { weekday: 1, note: "בתיאום" };
    const over = { kind: "hours", after: null, blocks: ["incomplete"], suggested };
    expect(suggestionValues(waiting(over))).toMatchObject({
      weekday: "1",
      opens_at: "",
      note: "בתיאום",
    });
    const named = { name: "תספורת!", price_kind: "fixed", price_amount: "90.00" };
    const values = suggestionValues(replaced({ after: null, suggested: named }));
    // The duration is the Brain's, and the name too: an approval does not rename.
    expect(values).toMatchObject({ name: "תספורת", price_amount: "90", duration_minutes: "45" });
  });
});

// T209: what picking a value on a card sends: the value, and every other id of the set, so the rest close with it.
describe("settleOf", () => {
  const rows = [
    { id: "a", ids: ["a", "a2"], seen: "s1", whole: true },
    { id: "b", ids: ["b"], seen: "s2", whole: true },
    { id: "c", ids: ["c"], seen: "s3", whole: false },
  ];
  const brain = { seen: "when" };

  it("a value approves it, with its duplicates and every other value closed with it", () => {
    expect(settleOf(rows, brain, "b")).toEqual({
      decision: "approve",
      proposal: "b",
      also: ["a", "a2", "c"],
      seen: "s2",
    });
    expect(settleOf(rows, null, "a")).toEqual({
      decision: "approve",
      proposal: "a",
      also: ["a2", "b", "c"],
      seen: "s1",
    });
  });

  it("the Brain's value rejects all of them, with the entry as it was shown", () => {
    expect(settleOf(rows, brain, "brain")).toEqual({
      decision: "keep",
      proposal: "a",
      also: ["a2", "b", "c"],
      seen: "when",
    });
  });

  it("nothing chosen, a value that is gone, one that is not a whole entry, or a Brain that is not there: no choice", () => {
    for (const picked of ["", "gone", "c"]) expect(settleOf(rows, brain, picked)).toBeNull();
    expect(settleOf(rows, null, "brain")).toBeNull();
  });
});
