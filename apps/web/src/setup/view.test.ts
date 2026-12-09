import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import type { InterviewTurn } from "./state";
import type { SourceView } from "../sources/view";
import {
  chatItems,
  askingStep,
  missingInOrder,
  settingsAnchor,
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
  sourcesAnswer,
  STEPS,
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
  it("are the plan's four, sources first; next is one forward, back one back, none past the ends or before the start", () => {
    expect(STEPS).toEqual(["sources", "discovery", "review", "ready"]);
    expect(nextStep("sources")).toBe("discovery");
    expect(nextStep("review")).toBe("ready");
    expect(nextStep("ready")).toBeNull();
    expect(previousStep("sources")).toBeNull();
    expect(previousStep("discovery")).toBe("sources");
    expect(previousStep("review")).toBe("discovery");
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
    expect(openBubble([], { requirement: "location.city", text: null })).toEqual({
      requirement: "location.city",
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

  it("may be put off once", () => {
    expect(skippable("location.phone", session({ skipped: ["location.phone"] }))).toBe(false);
    expect(skippable("location.street", session())).toBe(true);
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
    ).toEqual({ missing: ["location.phone"], settings: [], saidNone: ["policies.deposit"] });
    expect(publishWarning({ missing_critical: [], critical_by_none: ["policies.deposit"] })).toBe(
      null,
    );
    expect(publishWarning(null)).toBe(null);
  });

  it("gives the receptionist's settings apart: they are never among what the agent asks", () => {
    expect(
      publishWarning({
        missing_critical: ["location.phone", "preferences.handoff_rules"],
        critical_by_none: [],
      }),
    ).toEqual({
      missing: ["location.phone"],
      settings: ["preferences.handoff_rules"],
      saidNone: [],
    });
    expect(
      publishWarning({ missing_critical: ["preferences.handoff_rules"], critical_by_none: [] }),
    ).toEqual({ missing: [], settings: ["preferences.handoff_rules"], saidNone: [] });
  });
});

describe("where a setting is set", () => {
  it("each has its card on the receptionist's screen; an unknown one goes to the page top", () => {
    expect(settingsAnchor("preferences.handoff_rules")).toBe("receptionist-boundaries");
    expect(settingsAnchor("preferences.greeting")).toBe("receptionist-greeting");
    expect(settingsAnchor("preferences.tone")).toBe("receptionist-speech");
    expect(settingsAnchor("preferences.other")).toBeNull();
  });
});

describe("the step that asks a requirement", () => {
  it("each requirement is asked in the step the catalog says; the settings are asked in none", () => {
    const catalog = JSON.parse(
      readFileSync(
        new URL("../../../../packages/domain-schemas/salon-template.json", import.meta.url),
        "utf8",
      ),
    ) as { requirements: { id: string; state: string }[] };
    expect(catalog.requirements.length).toBeGreaterThan(30);
    for (const requirement of catalog.requirements) {
      expect([requirement.id, askingStep(requirement.id) ?? "settings"]).toEqual([
        requirement.id,
        requirement.state,
      ]);
    }
    expect(catalog.requirements.filter(({ state }) => state === "settings")).toHaveLength(3);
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

  it("never goes for a setting of the receptionist's screen, even when it is the only one missing", () => {
    const settings = {
      missing: [item("preferences.handoff_rules"), item("preferences.tone")],
      missing_critical: ["preferences.handoff_rules", "preferences.tone"],
    };
    expect(toComplete(settings, { skipped: [] })).toBeNull();
    expect(
      toComplete(
        {
          missing: [...settings.missing, item("location.phone")],
          missing_critical: [...settings.missing_critical, "location.phone"],
        },
        { skipped: [] },
      ),
    ).toBe("location.phone");
  });

  it("moves back to the step that asks it, never forward", () => {
    expect(stepToComplete("ready", "location.phone")).toBe("discovery");
    expect(stepToComplete("ready", "preferences.handoff_rules")).toBeNull();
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

// --- what the chat shows between the turns (T207) ---

const src = (id: string, over: Partial<SourceView> = {}): SourceView => ({
  id: `00000000-0000-4000-8000-00000000000${id}`,
  kind: "website",
  name: `site${id}.example`,
  file_type: null,
  size_bytes: null,
  status: "done",
  failure_code: null,
  pages: 3,
  characters: 900,
  pages_without_text: 0,
  suggested_count: 1,
  known_count: 0,
  dropped_count: 0,
  over_cap_count: 0,
  rejected_before_count: 0,
  address: `https://site${id}.example/`,
  pages_not_read: 0,
  suggested_kinds: { service: 1 },
  finished_at: "2026-12-06T10:00:00Z",
  created_at: "2026-12-06T09:59:00Z",
  updated_at: "2026-12-06T10:00:00Z",
  ...over,
});
const at = (n: number, over: Partial<InterviewTurn> = {}) =>
  turn({ turn: n, at: `2026-12-06T10:0${n}:00Z`, ...over });
const shape = (items: ReturnType<typeof chatItems>) =>
  items.map((item) => (item.kind === "turn" ? `turn${item.turn.turn}` : item.source.name));

describe("chatItems: a source that ended is a bubble where it ended among the turns", () => {
  it("before the first turn that ended after it, after the last turn when none did", () => {
    const turns = [at(1), at(3)];
    const items = chatItems(turns, [
      src("1", { finished_at: "2026-12-06T10:00:30Z" }), // before turn 1 ended
      src("2", { finished_at: "2026-12-06T10:02:00Z" }), // between the two turns
      src("3", { finished_at: "2026-12-06T10:09:00Z" }), // after both
    ]);
    expect(shape(items)).toEqual([
      "site1.example",
      "turn1",
      "site2.example",
      "turn3",
      "site3.example",
    ]);
  });

  it("many sources at once come oldest first; the turns keep their own order; a file and a failure count too", () => {
    const items = chatItems(
      [at(1), at(2)],
      [
        src("2", { finished_at: "2026-12-06T10:05:00Z", kind: "file", name: "price.pdf" }),
        src("1", {
          finished_at: "2026-12-06T10:04:00Z",
          status: "failed",
          failure_code: "website_robots",
        }),
      ],
    );
    expect(shape(items)).toEqual(["turn1", "turn2", "site1.example", "price.pdf"]);
  });

  it("one still going on or stuck has no bubble, and a turn with no time is the newest", () => {
    const items = chatItems(
      [at(1), turn({ turn: 2, at: null })],
      [
        src("1", { status: "reading", finished_at: null }),
        src("2", { status: "stalled", finished_at: null }),
        src("3", { finished_at: "2026-12-06T10:30:00Z" }),
      ],
    );
    expect(shape(items)).toEqual(["turn1", "site3.example", "turn2"]);
  });

  it("with no list of sources (it could not be read) the chat is only the turns", () => {
    expect(shape(chatItems([at(1)], null))).toEqual(["turn1"]);
    expect(chatItems([], [src("1")]).length).toBe(1);
  });
});

describe("sourcesAnswer: what each button of the sources step tells the API", () => {
  it("continue with a source that counts is true; with an empty list, false", () => {
    expect(sourcesAnswer("continue", [src("1")])).toBe(true);
    expect(sourcesAnswer("continue", [src("1", { status: "reading" })])).toBe(true);
    expect(sourcesAnswer("continue", [])).toBe(false);
  });

  it("continue with only a failed or stalled source is false; one good source among them is true", () => {
    expect(sourcesAnswer("continue", [src("1", { status: "failed" })])).toBe(false);
    expect(sourcesAnswer("continue", [src("1", { status: "stalled" })])).toBe(false);
    expect(
      sourcesAnswer("continue", [src("1", { status: "failed" }), src("2", { status: "done" })]),
    ).toBe(true);
  });

  it("'none' is false even with sources; continue on an unread list is not decided", () => {
    expect(sourcesAnswer("none", [src("1")])).toBe(false);
    expect(sourcesAnswer("none", null)).toBe(false);
    expect(sourcesAnswer("continue", null)).toBeNull();
  });
});
