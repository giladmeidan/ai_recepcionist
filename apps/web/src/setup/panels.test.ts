import { readFileSync } from "node:fs";
import { join } from "node:path";
import { createTranslator } from "next-intl";
import { describe, expect, it } from "vitest";
import en from "../../messages/en.json";
import he from "../../messages/he.json";
import {
  answerReduce,
  arrowTarget,
  buildAnswer,
  choiceSentence,
  drawableExtras,
  MAX_NAME,
  multiSentence,
  servicesSentence,
  startAnswer,
  weekFrom,
  weekSentence,
  type AnswerAction,
  type Built,
  type DayInput,
  type ServiceInput,
  type ServicesRequirement,
  type Words,
} from "./panels";
import type { PanelView } from "./view";

// The sentence forms (T225 criterion 8): the builders equal the shared fixture, which the API's round-trip test
// reads too; no en dash; the refusals name the row; an extra equal to a catalog label is not drawn.
const words = (locale: "he" | "en"): Words => {
  const translate = createTranslator({
    locale,
    messages: locale === "he" ? he : en,
  }) as unknown as (key: string, values?: Record<string, string | number>) => string;
  return (key, values) => translate(key, values);
};
const t = words("he");
const tEn = words("en");

type Case = { id: string; builder: string; input: Record<string, unknown>; sentence: string };
const fixture = JSON.parse(
  readFileSync(
    join(import.meta.dirname, "../../../../packages/eval-datasets/panel-sentences.json"),
    "utf8",
  ),
) as { cases: Case[] };

type Input = {
  days: DayInput[];
  requirement: string;
  rows: ServiceInput[];
  option: string;
  detail?: "shekels" | "hours";
  value: string;
  order: string[];
  picked: string[];
  extras: string[];
};

function built(c: Case, w: Words): Built {
  const i = c.input as unknown as Input;
  switch (c.builder) {
    case "week":
      return weekSentence(i.days, w);
    case "services":
      return servicesSentence(i.requirement as ServicesRequirement, i.rows, w);
    case "choice":
      return choiceSentence(i.requirement, i.option, w);
    case "choice_detail":
      return choiceSentence(
        i.requirement,
        i.option,
        w,
        i.detail ? { detail: i.detail, text: i.value } : undefined,
      );
    case "multi":
      return multiSentence(i.requirement, i.order, i.picked, i.extras, w);
  }
  throw new Error(`unknown builder ${c.builder}`);
}

const DASHES = /[‒–—―]/;

describe("the sentence forms", () => {
  it("has a case for every kind of panel", () => {
    expect(new Set(fixture.cases.map((c) => c.builder))).toEqual(
      new Set(["week", "services", "choice", "choice_detail", "multi"]),
    );
  });

  it.each(fixture.cases.map((c) => [c.id, c] as const))(
    "%s builds its fixture sentence",
    (_id, c) => {
      expect(built(c, t)).toEqual({ ok: true, sentence: c.sentence });
    },
  );

  it("writes no en dash in any form, in either language", () => {
    for (const c of fixture.cases) {
      for (const w of [t, tEn]) {
        const out = built(c, w);
        expect(out.ok).toBe(true);
        if (out.ok) expect(out.sentence).not.toMatch(DASHES);
      }
    }
  });

  it("reads in English with the English words", () => {
    const week = fixture.cases.find((c) => c.id === "week-sun-thu-fri-sat")!;
    expect(built(week, tEn)).toEqual({
      ok: true,
      sentence: "Sunday to Thursday 09:00 to 19:00, Friday 09:00 to 13:00, Saturday closed",
    });
    const deposit = fixture.cases.find((c) => c.id === "deposit-some")!;
    expect(built(deposit, tEn)).toEqual({ ok: true, sentence: "Deposit 50 ₪" });
  });

  it("keeps six services with 60-character names under 2,000 characters", () => {
    const rows = Array.from({ length: 6 }, (_, i) => ({
      name: "ש".repeat(MAX_NAME),
      price: String(100000 - i),
      minutes: "600",
    }));
    const out = servicesSentence("services.any", rows, t);
    expect(out.ok).toBe(true);
    if (out.ok) {
      expect(out.sentence.split("\n")).toHaveLength(6);
      expect(out.sentence.length).toBeLessThan(2000);
    }
  });

  it("states all seven days, and the days run Sunday to Saturday with no wrap", () => {
    const days: DayInput[] = Array.from({ length: 7 }, () => ({
      state: "open",
      opens: "09:00",
      closes: "17:00",
    }));
    days[3] = { state: "closed", opens: "", closes: "" };
    expect(weekSentence(days, t)).toEqual({
      ok: true,
      sentence: "ראשון עד שלישי 09:00 עד 17:00, רביעי סגור, חמישי עד שבת 09:00 עד 17:00",
    });
  });
});

describe("the refusals name the row and send nothing", () => {
  const open = (opens: string, closes: string): DayInput => ({ state: "open", opens, closes });
  const week = (...over: [number, DayInput][]): DayInput[] => {
    const days = Array.from({ length: 7 }, () => open("09:00", "17:00"));
    for (const [weekday, day] of over) days[weekday] = day;
    return days;
  };

  it("a day not chosen yet, with the day and the control to go to", () => {
    expect(weekSentence(week([4, { state: "unset", opens: "", closes: "" }]), t)).toEqual({
      ok: false,
      field: "week.4.state",
      message: "חמישי: עוד לא נבחר",
    });
  });

  it("an open day with a time missing", () => {
    // The day was chosen; what is missing is the hour (review UX5), in both languages.
    expect(weekSentence(week([2, open("", "17:00")]), t)).toEqual({
      ok: false,
      field: "week.2.opens",
      message: "שלישי: חסרה שעה",
    });
    expect(weekSentence(week([2, open("09:00", "")]), t)).toEqual({
      ok: false,
      field: "week.2.closes",
      message: "שלישי: חסרה שעה",
    });
    expect(weekSentence(week([2, open("09:00", "")]), tEn)).toMatchObject({
      message: "Tuesday: a time is missing",
    });
  });

  it("closing before (or at) opening", () => {
    for (const closes of ["08:00", "09:00"]) {
      expect(weekSentence(week([5, open("09:00", closes)]), t)).toEqual({
        ok: false,
        field: "week.5.closes",
        message: "בשישי שעת הסגירה לפני שעת הפתיחה",
      });
    }
  });

  it("the first problem of the week, in day order", () => {
    const out = weekSentence(
      week([1, open("09:00", "08:00")], [3, { state: "unset", opens: "", closes: "" }]),
      t,
    );
    expect(out).toMatchObject({ ok: false, field: "week.1.closes" });
  });

  it("a service whose price is not a whole number names the service", () => {
    for (const price of ["", "abc", "12.5", "0", "100001", "-5", "1e3"]) {
      expect(
        servicesSentence("services.any", [{ name: "תספורת נשים", price, minutes: "" }], t),
      ).toEqual({
        ok: false,
        field: "services.0.price",
        message: "המחיר של תספורת נשים צריך להיות מספר שלם",
      });
    }
  });

  it("a length outside 5 to 600 or not whole names the service", () => {
    for (const minutes of ["4", "601", "x", "7.5"]) {
      expect(servicesSentence("services.any", [{ name: "פן", price: "80", minutes }], t)).toEqual({
        ok: false,
        field: "services.0.minutes",
        message: "משך פן בדקות, מספר שלם",
      });
    }
    expect(
      servicesSentence(
        "services.durations",
        [
          { name: "פן", price: "", minutes: "", named: true },
          { name: "צבע", price: "", minutes: "x", named: true },
        ],
        t,
      ),
    ).toMatchObject({ ok: false, field: "services.1.minutes" });
  });

  it("a name that is missing or over 60 characters names the row", () => {
    expect(servicesSentence("services.any", [{ name: "", price: "80", minutes: "" }], t)).toEqual({
      ok: false,
      field: "services.0.name",
      message: "כתבו שם לטיפול בשורה 1 (עד 60 תווים)",
    });
    const long = "א".repeat(MAX_NAME + 1);
    expect(
      servicesSentence(
        "services.any",
        [
          { name: "פן", price: "80", minutes: "" },
          { name: long, price: "80", minutes: "" },
        ],
        t,
      ),
    ).toMatchObject({
      ok: false,
      field: "services.1.name",
      message: expect.stringContaining("שורה 2"),
    });
  });

  it("a name the Brain holds is not typed, so the limit on a typed name is not its limit", () => {
    // Review: a Brain name may be up to 120 characters (from a website or a document); a row with
    // no name field must still be sendable.
    const long = "ש".repeat(120);
    const rows = Array.from({ length: 6 }, (_, i) => ({
      name: long,
      price: String(100000 - i),
      minutes: "",
      named: true,
    }));
    const out = servicesSentence("services.prices", rows, t);
    expect(out.ok).toBe(true);
    if (out.ok) {
      expect(out.sentence.split("\n")).toHaveLength(6);
      expect(out.sentence).toContain(long);
      expect(out.sentence.length).toBeLessThan(2000);
    }
    // A typed name over the limit is still refused.
    expect(
      servicesSentence("services.any", [{ name: "ש".repeat(61), price: "80", minutes: "" }], t),
    ).toMatchObject({ ok: false, field: "services.0.name" });
  });

  it("no row typed in at all", () => {
    expect(servicesSentence("services.any", [{ name: "", price: "", minutes: "" }], t)).toEqual({
      ok: false,
      field: "services.0.price",
      message: "כתבו לפחות טיפול אחד",
    });
    // A named row with nothing typed is not typed in.
    expect(
      servicesSentence("services.prices", [{ name: "פן", price: "", minutes: "", named: true }], t),
    ).toMatchObject({ ok: false, message: "כתבו לפחות טיפול אחד" });
  });

  it("a detail that is not a whole number in its range", () => {
    for (const [detail, text] of [
      ["shekels", ""],
      ["shekels", "0"],
      ["shekels", "100001"],
      ["shekels", "5.5"],
      ["hours", "721"],
      ["hours", "abc"],
    ] as const) {
      expect(choiceSentence("policies.deposit", "some", t, { detail, text })).toEqual({
        ok: false,
        field: "detail",
        message: "כתבו מספר שלם",
      });
    }
    expect(
      choiceSentence("policies.cancellation", "some", t, { detail: "hours", text: " 720 " }),
    ).toEqual({
      ok: true,
      sentence: "אפשר לבטל עד 720 שעות לפני התור",
    });
  });

  it("a multi panel with nothing ticked", () => {
    expect(multiSentence("policies.payment_methods", ["cash", "credit"], [], [], t)).toEqual({
      ok: false,
      field: "multi",
      message: "בחרו לפחות אחד",
    });
  });
});

describe("an extra equal to a catalog label is not drawn (P6)", () => {
  const ids = ["cash", "credit", "bit", "paybox", "transfer"];

  it("drops the catalog's own names, spaced or cased differently, and repeats", () => {
    expect(
      drawableExtras(
        "policies.payment_methods",
        ids,
        ["אשראי", " מזומן ", "ביט", "צ׳קים", "צ׳קים", "פייבוקס  "],
        t,
      ),
    ).toEqual(["צ׳קים"]);
    // The English labels, case-insensitive.
    expect(drawableExtras("policies.payment_methods", ids, ["CASH", "Apple Pay"], tEn)).toEqual([
      "Apple Pay",
    ]);
  });

  it("the sentence holds an extra once, after the catalog's, in the order drawn", () => {
    const panel: PanelView = {
      kind: "multi",
      options: ids.map((id) => ({ id })),
      extra_options: ["אשראי", "צ׳קים", "ביטקוין"],
    };
    let state = startAnswer(panel);
    for (const action of [
      { type: "tickExtra", text: "ביטקוין" },
      { type: "tick", id: "credit" },
      { type: "tickExtra", text: "צ׳קים" },
      // Not drawn, so a stale tick on it is not sent either.
      { type: "tickExtra", text: "אשראי" },
    ] satisfies AnswerAction[]) {
      state = answerReduce(state, action);
    }
    expect(buildAnswer("policies.payment_methods", panel, state, t)).toEqual({
      ok: true,
      sentence: "אמצעי תשלום: אשראי, צ׳קים, ביטקוין",
    });
  });
});

describe("the panel's state", () => {
  const weekPanel: PanelView = {
    kind: "week",
    options: [],
    extra_options: [],
    week: [
      { weekday: 0, state: "open", opens_at: "09:00:00", closes_at: "19:00:00" },
      { weekday: 6, state: "closed" },
    ],
  };

  it("starts from the Brain's days: a day nobody described stays not chosen", () => {
    const days = weekFrom(weekPanel.week);
    expect(days).toHaveLength(7);
    expect(days[0]).toEqual({ state: "open", opens: "09:00", closes: "19:00" });
    expect(days[3]).toEqual({ state: "unset", opens: "", closes: "" });
    expect(days[6]).toEqual({ state: "closed", opens: "", closes: "" });
  });

  it("fills the week with the fields and 'same as Sunday', then sends the sentence", () => {
    let state = startAnswer(weekPanel);
    // Nothing chosen yet for Monday: the refusal names it.
    expect(buildAnswer("hours.sunday", weekPanel, state, t)).toMatchObject({
      ok: false,
      field: "week.1.state",
    });
    for (const weekday of [1, 2, 3, 4])
      state = answerReduce(state, { type: "sameAsSunday", weekday });
    state = answerReduce(state, {
      type: "day",
      weekday: 5,
      change: { state: "open", opens: "09:00", closes: "13:00" },
    });
    expect(buildAnswer("hours.sunday", weekPanel, state, t)).toEqual({
      ok: true,
      sentence: "ראשון עד חמישי 09:00 עד 19:00, שישי 09:00 עד 13:00, שבת סגור",
    });
  });

  it("starts services from the Brain's rows (at most six), or one empty row; 'add' stops at six", () => {
    const named: PanelView = {
      kind: "services",
      options: [],
      extra_options: [],
      services: Array.from({ length: 8 }, (_, i) => ({ name: `טיפול ${i}` })),
    };
    expect(startAnswer(named).services).toHaveLength(6);
    const empty: PanelView = {
      kind: "services",
      options: [],
      extra_options: [],
      services: [{ name: null }],
    };
    let state = startAnswer(empty);
    expect(state.services).toEqual([{ name: "", price: "", minutes: "", named: false }]);
    for (let i = 0; i < 10; i++) state = answerReduce(state, { type: "addService" });
    expect(state.services).toHaveLength(6);
  });

  it("a deposit: the option with a field waits for its number, the other sends on its own", () => {
    const panel: PanelView = {
      kind: "choice_detail",
      options: [{ id: "none" }, { id: "some", detail: "shekels" }],
      extra_options: [],
    };
    let state = startAnswer(panel);
    expect(buildAnswer("policies.deposit", panel, state, t)).toMatchObject({ ok: false });
    state = answerReduce(state, { type: "pick", option: "some" });
    expect(buildAnswer("policies.deposit", panel, state, t)).toMatchObject({
      ok: false,
      field: "detail",
    });
    state = answerReduce(state, { type: "detail", value: "50" });
    expect(buildAnswer("policies.deposit", panel, state, t)).toEqual({
      ok: true,
      sentence: "מקדמה 50 ₪",
    });
    // Picking the other option forgets the number.
    state = answerReduce(answerReduce(state, { type: "pick", option: "none" }), {
      type: "pick",
      option: "some",
    });
    expect(state.detail).toBe("");
  });
});

describe("arrow keys inside a row of options", () => {
  it("up and down always go on and back; the ends wrap", () => {
    expect(arrowTarget("ArrowDown", 0, 3, true)).toBe(1);
    expect(arrowTarget("ArrowDown", 2, 3, false)).toBe(0);
    expect(arrowTarget("ArrowUp", 0, 3, false)).toBe(2);
  });

  it("left and right follow the reading direction", () => {
    // Hebrew: the left arrow goes on, as the eye does.
    expect(arrowTarget("ArrowLeft", 0, 3, true)).toBe(1);
    expect(arrowTarget("ArrowRight", 1, 3, true)).toBe(0);
    expect(arrowTarget("ArrowRight", 0, 3, false)).toBe(1);
    expect(arrowTarget("ArrowLeft", 1, 3, false)).toBe(0);
  });

  it("home and end go to the ends; other keys do not move", () => {
    expect(arrowTarget("Home", 2, 4, true)).toBe(0);
    expect(arrowTarget("End", 0, 4, true)).toBe(3);
    expect(arrowTarget("a", 0, 4, true)).toBeNull();
    expect(arrowTarget("Enter", 0, 4, true)).toBeNull();
    expect(arrowTarget("ArrowDown", 0, 0, true)).toBeNull();
  });
});
