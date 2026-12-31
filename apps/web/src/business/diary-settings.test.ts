// What a booking template changes and keeps, which treatments get a suggested length, and the form's values as the
// API takes them (T350). The templates are the checked-in data file, so its words are tested too.
import { describe, expect, it } from "vitest";
import file from "../../../../packages/domain-schemas/booking-templates.v1.json";
import en from "../../messages/en.json";
import he from "../../messages/he.json";
import {
  draftOfRules,
  planOf,
  problemsOfRefusal,
  rulesFromDraft,
  rulesOf,
  suggestedMinutes,
  type Rules,
  type Template,
} from "./diary-settings";

const templates = file.templates.map((template) => ({
  ...template,
  rules: { ...template.rules, template: null },
})) as unknown as Template[];
const of = (id: string) => templates.find((template) => template.id === id)!;
const DEFAULTS: Rules = {
  template: null,
  min_notice_minutes: 120,
  horizon_days: 30,
  gap_minutes: 0,
  step_minutes: 15,
  cancel_until_minutes: 1440,
  customer_picks_staff: true,
  approval: "never",
  questions: [],
};
const rules = (over: Partial<Rules> = {}): Rules => ({ ...DEFAULTS, ...over });
const chosen = (id: string, over: Partial<Rules> = {}) =>
  rules({ ...rulesOf(of(id).rules), template: id, ...over });
const plan = (id: string, stored: Rules, services: Parameters<typeof planOf>[4] = []) =>
  planOf(of(id), stored, templates, DEFAULTS, services);

describe("applying a template", () => {
  it("changes what differs from the defaults and says old and new", () => {
    const found = plan("cosmetics", rules());
    expect(found.changes.map((change) => change.key)).toEqual([
      "approval",
      "questions",
      "min_notice_minutes",
      "horizon_days",
      "gap_minutes",
      "cancel_until_minutes",
    ]);
    expect(found.changes[2]).toEqual({ key: "min_notice_minutes", from: 120, to: 1440 });
    expect(found.kept).toEqual([]);
    expect(found.rules).toEqual(chosen("cosmetics"));
    expect(found.writesRules).toBe(true);
  });

  it("keeps a rule and a question the owner set, and says what stays", () => {
    const found = plan("cosmetics", rules({ min_notice_minutes: 240, questions: ["באיזה צבע?"] }));
    expect(found.kept).toEqual([
      { key: "questions", current: ["באיזה צבע?"], offered: ["זו הפעם הראשונה אצלנו?"] },
      { key: "min_notice_minutes", current: 240, offered: 1440 },
    ]);
    expect(found.rules.min_notice_minutes).toBe(240);
    expect(found.rules.questions).toEqual(["באיזה צבע?"]);
    expect(found.rules.horizon_days).toBe(60);
  });

  it("lets another template replace what the one before it set, not what the owner did", () => {
    const stored = chosen("barbershop", { horizon_days: 45 });
    const found = plan("cosmetics", stored);
    expect(found.rules.min_notice_minutes).toBe(1440);
    expect(found.rules.cancel_until_minutes).toBe(2880);
    expect(found.rules.horizon_days).toBe(45);
    expect(found.kept.map((one) => one.key)).toEqual(["horizon_days"]);
  });

  it.each([
    ["hair_salon", { questions: [] }],
    ["nail_studio", { gap_minutes: 0 }],
    ["cosmetics", { approval: "never" as const }],
  ])("keeps a rule the owner set back to the default after %s (%o)", (id, over) => {
    const found = plan(id, chosen(id, over));
    expect(found.changes).toEqual([]);
    expect(found.kept.map((one) => one.key)).toEqual(Object.keys(over));
    expect(found.rules).toEqual(chosen(id, over));
    expect(found.writesRules).toBe(false);
  });

  it("changes nothing the second time, and only the name when the rules are already there", () => {
    const again = plan("nail_studio", chosen("nail_studio"));
    expect(again.changes).toEqual([]);
    expect(again.writesRules).toBe(false);
    const byHand = plan("nail_studio", { ...chosen("nail_studio"), template: null });
    expect(byHand.changes).toEqual([]);
    expect(byHand.writesRules).toBe(true);
    expect(byHand.rules.template).toBe("nail_studio");
  });

  it("suggests a length only for a treatment that has none", () => {
    const found = plan("hair_salon", rules(), [
      { id: "a", name: "תספורת אישה", duration: null },
      { id: "b", name: "צבע שורש", duration: 75 },
      { id: "c", name: "ייעוץ", duration: null },
    ]);
    expect(found.suggestions).toEqual([{ id: "a", name: "תספורת אישה", minutes: 60 }]);
    expect(found.unmatched).toBe(1);
  });
});

describe("the suggested length of a treatment's name", () => {
  it.each([
    ["hair_salon", "תספורת אישה", 60],
    ["hair_salon", "תספורת נשים ארוכה", 60],
    ["hair_salon", "תספורת לגבר", 30],
    // The Hebrew hyphen parts two words, as a space does.
    ["hair_salon", "תספורת\u05beגבר", 30],
    ["hair_salon", "פן", 30],
    ["hair_salon", "החלקה יפנית", 180],
    // A word is a whole word: "פן" is not inside "פנים", and a plain haircut there has no length of its own.
    ["hair_salon", "טיפול פנים", null],
    ["hair_salon", "תספורת", null],
    ["barbershop", "תספורת", 30],
    ["barbershop", "תספורת ילדים", 20],
    ["barbershop", "עיצוב זקן", 20],
    ["barbershop", "תספורת וזקן", 45],
    ["barbershop", "תספורת + זקן", 45],
    ["nail_studio", "לק ג׳ל", 60],
    ["nail_studio", "הסרת לק ג'ל", 30],
    ["nail_studio", "מניקור ולק ג'ל", 60],
    ["cosmetics", "עיצוב הגבות", 30],
    ["cosmetics", "שַׁעֲוָה", 45],
    ["cosmetics", "עיסוי", null],
    // Two listed treatments in one name: the longer appointment, not the longer phrase.
    ["nail_studio", "מילוי והסרת לק", 90],
    ["nail_studio", "הסרת לק ובנייה", 120],
    ["hair_salon", "גוונים ותספורת גבר", 150],
  ])("%s: %s is %s", (id, name, minutes) => {
    expect(suggestedMinutes(name, of(id).treatments)).toBe(minutes);
  });
});

describe("the form's values", () => {
  it("shows hours for minutes and sends the same minutes back", () => {
    for (const minutes of [0, 20, 45, 90, 93, 120, 10080]) {
      const stored = rules({ min_notice_minutes: minutes });
      expect(rulesFromDraft(draftOfRules(stored), null).min_notice_minutes).toBe(minutes);
    }
    expect(draftOfRules(rules({ cancel_until_minutes: 90 })).cancel).toBe("1.5");
  });

  it("sends an empty field as nothing, never as 0, and keeps the template", () => {
    const draft = { ...draftOfRules(chosen("hair_salon")), days: " ", gap: "abc" };
    const sent = rulesFromDraft(draft, "hair_salon");
    expect(sent.template).toBe("hair_salon");
    expect(sent.horizon_days).toBeNull();
    expect(sent.gap_minutes).toBeNull();
  });

  it("leaves an empty question out, and puts a refusal at the line it was typed in", () => {
    const draft = { ...draftOfRules(rules()), questions: ["", "א?", "ב?"] };
    expect(rulesFromDraft(draft, null).questions).toEqual(["א?", "ב?"]);
    expect(problemsOfRefusal(["questions.1", "horizon_days"], draft)).toEqual({
      "question-2": true,
      days: true,
    });
  });
});

it("has a name and a line for every template, in both languages", () => {
  for (const messages of [he, en]) {
    expect(Object.keys(messages.Diary.setup.templates).sort()).toEqual(
      templates.map((template) => template.id).sort(),
    );
  }
});
