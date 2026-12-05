import { describe, expect, it } from "vitest";
import type { InterviewTurn } from "./state";
import {
  askedNow,
  changesOf,
  nextStep,
  openQuestion,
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
  const candidates = ["location.phone", "location.street", "hours.sunday"];

  it("before the first answer is the first candidate: the agent asks first", () => {
    expect(openQuestion([], session({ has_sources: null }), ["setup.sources"])).toBe(
      "setup.sources",
    );
  });

  it("is none while the stored question is still one of the candidates", () => {
    expect(openQuestion([turn()], session(), candidates)).toBeNull();
    // The model may pick the second of three: it still stands.
    expect(openQuestion([turn({ asked: "location.street" })], session(), candidates)).toBeNull();
  });

  it("after 'not now' is the next candidate, and the skipped one is put off", () => {
    const skipped = session({ skipped: ["location.phone"] });
    expect(openQuestion([turn()], skipped, candidates)).toBe("location.street");
    expect(askedNow([turn()], skipped, candidates)).toBe("location.street");
    expect(skippable("location.phone", skipped)).toBe(false);
    expect(skippable("location.street", skipped)).toBe(true);
  });

  it("after a move to a step whose candidates are others is that step's first", () => {
    expect(
      openQuestion([turn()], session({ state: "preferences" }), ["preferences.handoff_rules"]),
    ).toBe("preferences.handoff_rules");
  });

  it("is none after a failed or running turn, and when nothing is left", () => {
    expect(openQuestion([turn({ state: "failed" })], session(), candidates)).toBeNull();
    expect(openQuestion([turn({ state: "running" })], session(), candidates)).toBeNull();
    expect(openQuestion([turn({ asked: null, reply: null })], session(), [])).toBeNull();
  });

  it("the website question cannot be put off", () => {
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
