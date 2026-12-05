import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import type { InterviewTurn } from "./state";
import {
  askingStep,
  missingInOrder,
  setupCard,
  stepToComplete,
  toComplete,
  changesOf,
  nextStep,
  openBubble,
  questionAfter,
  previousStep,
  publishWarning,
  questionOf,
  skippable,
  type OnboardingSession,
} from "./view";

const session = (over: Partial<OnboardingSession> = {}): OnboardingSession => ({
  state: "discovery",
  started_at: "2026-12-06T10:00:00Z",
  has_sources: false,
  skipped: [],
  ...over,
});
const turn = (over: Partial<InterviewTurn> = {}): InterviewTurn => ({
  turn: 1,
  owner_text: "אנחנו בחולון",
  state: "replied",
  reply: "מה מספר הטלפון?",
  asked: "location.phone",
  changes: [],
  nones: [],
  suggestions: 0,
  refused: 0,
  ...over,
});
const CHANGE = "11111111-1111-4111-8111-111111111111";

describe("the steps", () => {
  it("are the plan's five; next is one forward, back one back, none past the ends or before the start", () => {
    expect(nextStep("discovery")).toBe("sources");
    expect(nextStep("preferences")).toBe("ready");
    expect(nextStep("ready")).toBeNull();
    expect(previousStep("discovery")).toBeNull();
    expect(previousStep("review")).toBe("sources");
    expect(nextStep("created")).toBeNull();
    expect(previousStep("created")).toBeNull();
  });
});

describe("the question under a turn", () => {
  it("is the stored words; the catalog's hint when the words were not kept; nothing left; none for a failure", () => {
    expect(questionOf(turn())).toEqual({ kind: "text", text: "מה מספר הטלפון?" });
    expect(questionOf(turn({ reply: null, fallback: "claims_a_record" }))).toEqual({
      kind: "hint",
      requirement: "location.phone",
    });
    expect(questionOf(turn({ reply: null, asked: null }))).toEqual({ kind: "nothingLeft" });
    expect(questionOf(turn({ state: "failed", reply: null, failure_code: "model_timeout" }))).toBe(
      null,
    );
    expect(questionOf(turn({ state: "running", reply: null }))).toBe(null);
  });
});

describe("the open question", () => {
  const phone = { requirement: "location.phone", text: "מה מספר הטלפון?" };

  it("is drawn at the bottom unless it is the last turn's own question", () => {
    expect(openBubble([], { requirement: "setup.sources", text: null })).toEqual({
      requirement: "setup.sources",
      text: null,
    });
    expect(openBubble([turn()], phone)).toBeNull();
    // After "not now" or a move the server asks another thing in the catalog's words: drawn.
    expect(openBubble([turn()], { requirement: "location.street", text: null })).not.toBeNull();
    // The same thing after a move away and back: the stored words stand, never asked twice in a row.
    expect(openBubble([turn()], { requirement: "location.phone", text: null })).toBeNull();
    // A reply that fell back shows the hint itself.
    expect(
      openBubble([turn({ reply: null, fallback: "two_questions" })], {
        requirement: "location.phone",
        text: null,
      }),
    ).toBeNull();
  });

  it("after a failed turn is the question it was answering, drawn again under it; none while a turn runs", () => {
    expect(openBubble([turn(), turn({ turn: 2, state: "failed", reply: null })], phone)).toEqual(
      phone,
    );
    expect(openBubble([turn({ state: "running", reply: null })], phone)).toBeNull();
    expect(openBubble([turn()], null)).toBeNull();
  });

  it("when a turn has just ended is the turn's own until the server's is read", () => {
    expect(questionAfter(turn(), null)).toEqual(phone);
    expect(questionAfter(turn({ reply: null, asked: null }), phone)).toBeNull();
    expect(questionAfter(turn({ state: "failed", reply: null }), phone)).toBe(phone);
  });

  it("may be put off once, never the website question", () => {
    expect(skippable("location.phone", session({ skipped: ["location.phone"] }))).toBe(false);
    expect(skippable("location.street", session())).toBe(true);
    expect(skippable("setup.sources", session())).toBe(false);
    expect(skippable(null, session())).toBe(false);
  });
});

describe("what a turn recorded", () => {
  it("is one item per change, a week's days together, from the rows", () => {
    const day = (weekday: string, undone = false) => ({
      change_id: CHANGE,
      kind: "hours" as const,
      entry_id: null,
      after: { weekday, opens_at: "09:00", closes_at: "19:00" },
      quote: "א׳–ה׳ 9–19",
      undone,
    });
    const echo = changesOf(turn({ changes: [day("sunday"), day("monday", true)] }));
    expect(echo).toHaveLength(1);
    expect(echo[0]!.entries).toHaveLength(2);
    expect(echo[0]!.quotes).toEqual(["א׳–ה׳ 9–19"]);
    expect(echo[0]!.undone).toBe(true);
  });
});

describe("the publish warning", () => {
  it("lists the missing critical ones, and apart the ones said to be none; nothing missing: none", () => {
    expect(
      publishWarning({
        missing_critical: ["location.phone"],
        critical_by_none: ["policies.deposit"],
      }),
    ).toEqual({ missing: ["location.phone"], saidNone: ["policies.deposit"] });
    expect(publishWarning({ missing_critical: [], critical_by_none: ["policies.deposit"] })).toBe(
      null,
    );
    expect(publishWarning(null)).toBe(null);
  });
});

describe("the step that asks a requirement", () => {
  it("each requirement is asked in the step the catalog says", () => {
    const catalog = JSON.parse(
      readFileSync(
        new URL("../../../../packages/domain-schemas/salon-template.json", import.meta.url),
        "utf8",
      ),
    ) as { requirements: { id: string; state: string }[] };
    expect(catalog.requirements.length).toBeGreaterThan(30);
    for (const requirement of catalog.requirements) {
      expect([requirement.id, askingStep(requirement.id)]).toEqual([
        requirement.id,
        requirement.state,
      ]);
    }
  });
});

describe("complete with the setup agent", () => {
  const item = (id: string, status: "missing" | "waiting" = "missing") => ({
    id,
    tier: "critical" as const,
    group: "business",
    status,
    blocked_by: [],
  });
  const status = {
    missing: [item("location.city", "waiting"), item("location.phone"), item("hours.sunday")],
    missing_critical: ["location.city", "location.phone", "hours.sunday"],
  };

  it("goes for the first critical one the agent can ask: not a waiting one, a put-off one last", () => {
    expect(toComplete(status, { skipped: [] })).toBe("location.phone");
    expect(toComplete(status, { skipped: ["location.phone"] })).toBe("hours.sunday");
    expect(toComplete(status, { skipped: ["location.phone", "hours.sunday"] })).toBe(
      "location.phone",
    );
    expect(
      toComplete({ missing: [item("a.b", "waiting")], missing_critical: ["a.b"] }, session()),
    ).toBe(null);
  });

  it("moves back to the step that asks it, never forward", () => {
    expect(stepToComplete("ready", "location.phone")).toBe("discovery");
    expect(stepToComplete("ready", "preferences.handoff_rules")).toBe("preferences");
    expect(stepToComplete("review", "preferences.handoff_rules")).toBeNull();
    expect(stepToComplete("discovery", "location.phone")).toBeNull();
    expect(stepToComplete("created", "location.phone")).toBeNull();
    expect(stepToComplete("ready", null)).toBeNull();
  });
});

describe("still missing", () => {
  it("lists the critical ones first, then the useful ones, each in the API's order", () => {
    const ids = missingInOrder([
      { id: "u1", tier: "useful" },
      { id: "c1", tier: "critical" },
      { id: "u2", tier: "useful" },
      { id: "c2", tier: "critical" },
    ]).map((item) => item.id);
    expect(ids).toEqual(["c1", "c2", "u1", "u2"]);
  });
});

describe("the dashboard's card", () => {
  it("start, continue until READY; at READY publish while nothing was ever published; a reader none", () => {
    expect(setupCard("created", null, true)).toBe("start");
    expect(setupCard("review", true, true)).toBe("continue");
    expect(setupCard("ready", false, true)).toBe("publish");
    expect(setupCard("ready", true, true)).toBeNull();
    expect(setupCard("ready", null, true)).toBeNull();
    expect(setupCard("created", false, false)).toBeNull();
    expect(setupCard("discovery", false, false)).toBeNull();
  });
});
