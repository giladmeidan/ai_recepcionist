// "הגדרת התורים" (T350): what a template would change and keep, which treatments get a suggested length, and the
// form's values as the API takes them. Shared by the client screen and the server actions, so no server import.
// Nothing here reads a template's id or a business's category to decide: both are only compared.
import type { components } from "@aibos/api-contracts";

type Schemas = components["schemas"];

export type Template = Schemas["BookingTemplate"];
export type Rules = Required<Schemas["Rules"]>;

// In the order the form and the review show them.
export const RULE_KEYS = [
  "customer_picks_staff",
  "approval",
  "questions",
  "min_notice_minutes",
  "horizon_days",
  "gap_minutes",
  "step_minutes",
  "cancel_until_minutes",
] as const;
export type RuleKey = (typeof RULE_KEYS)[number];
export type RuleValue = Rules[RuleKey];

export type Service = { id: string; name: string; duration: number | null };

// The rules alone, every one filled: from the settings (which also hold the mode) or a template's.
export function rulesOf(value: Schemas["Rules"]): Rules {
  const found = { template: value.template ?? null } as Record<string, unknown>;
  for (const key of RULE_KEYS) found[key] = value[key];
  return found as Rules;
}

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);
export const sameRules = (a: Rules, b: Rules) =>
  a.template === b.template && RULE_KEYS.every((key) => same(a[key], b[key]));
export const isDefault = (rules: Rules, defaults: Rules) => sameRules(rules, defaults);

// --- the suggested lengths ---

// Without vowel points, with one kind of apostrophe, and "+" read as "and".
const words = (text: string) =>
  text
    .normalize("NFC")
    // The marks only: the Hebrew hyphen sits among them, and it parts two words.
    .replace(/\p{Mn}/gu, "")
    .replace(/[\u05f3\u2019`\u00b4]/g, "'")
    .replace(/\s*\+\s*/g, " ו")
    .toLowerCase()
    .split(/[^\p{L}\p{N}']+/u)
    .filter(Boolean);

// A word of the name is the listed one, also behind one of the letters Hebrew writes onto a word (the, and, to).
const is = (word: string, listed: string) =>
  word === listed || (/^[הול]/.test(word) && word.slice(1) === listed);

type Match = { from: number; to: number; length: number; minutes: number };

// Where the name holds the phrase: from which word to which, or null.
function found(name: string[], phrase: string[]): { from: number; to: number } | null {
  const from = name.findIndex((_, start) =>
    phrase.every((listed, i) => is(name[start + i] ?? "", listed)),
  );
  return from === -1 ? null : { from, to: from + phrase.length };
}

// The minutes of the listed treatments the name holds, or null. A phrase that lies inside or across a longer one is
// part of that one's name, not a treatment of its own. Of those left, the longer appointment, which is the one that
// cannot double book.
export function suggestedMinutes(name: string, treatments: Template["treatments"]): number | null {
  const named = words(name);
  const matches: Match[] = treatments.flatMap(({ words: phrases, minutes }) =>
    phrases.flatMap((phrase) => {
      const listed = words(phrase);
      const at = found(named, listed);
      return at === null ? [] : [{ ...at, length: listed.join(" ").length, minutes }];
    }),
  );
  const own = matches.filter(
    (one) =>
      !matches.some(
        (other) => other.length > one.length && other.from < one.to && one.from < other.to,
      ),
  );
  return own.length === 0 ? null : Math.max(...own.map((one) => one.minutes));
}

// --- applying a template ---

export type Change = { key: RuleKey; from: RuleValue; to: RuleValue };
// A rule the owner set, where the template says otherwise.
export type Kept = { key: RuleKey; current: RuleValue; offered: RuleValue };
export type Suggestion = { id: string; name: string; minutes: number };
export type Plan = {
  changes: Change[];
  kept: Kept[];
  suggestions: Suggestion[];
  // Treatments with no length that the template has no suggestion for.
  unmatched: number;
  // What would be saved, and whether saving it changes anything.
  rules: Rules;
  writesRules: boolean;
};

// A rule is the owner's own when it differs from what the template chosen before says, also when it is back at the
// default: after a template, only the owner can have put it there. With none chosen before, from the default.
export function planOf(
  template: Template,
  stored: Rules,
  templates: Template[],
  defaults: Rules,
  services: Service[],
): Plan {
  const offered = rulesOf(template.rules);
  const found = templates.find((one) => one.id === stored.template);
  const before = found === undefined ? defaults : rulesOf(found.rules);
  const rules = { ...stored, template: template.id } as Rules;
  const changes: Change[] = [];
  const kept: Kept[] = [];
  for (const key of RULE_KEYS) {
    const current = stored[key];
    const to = offered[key];
    if (same(current, to)) continue;
    if (!same(current, before[key])) {
      kept.push({ key, current, offered: to });
    } else {
      changes.push({ key, from: current, to });
      Object.assign(rules, { [key]: to });
    }
  }
  const unset = services.filter((service) => service.duration === null);
  const suggestions = unset.flatMap(({ id, name }) => {
    const minutes = suggestedMinutes(name, template.treatments);
    return minutes === null ? [] : [{ id, name, minutes }];
  });
  return {
    changes,
    kept,
    suggestions,
    unmatched: unset.length - suggestions.length,
    rules,
    writesRules: !sameRules(rules, stored),
  };
}

// A length as typed: whole minutes the Brain takes, or null.
export function lengthOf(text: string): number | null {
  const minutes = /^\s*\d+\s*$/.test(text) ? Number(text) : 0;
  return minutes >= 1 && minutes <= 1440 ? minutes : null;
}

// --- the form ---

export const MAX_QUESTIONS = 3;
export const STEPS = [5, 10, 15, 20, 30, 60] as const;

// What is typed. Notice and cancelling are in hours, which is how an owner says them.
export type RulesDraft = {
  customerPicks: boolean;
  approval: Rules["approval"];
  questions: string[];
  notice: string;
  days: string;
  gap: string;
  step: string;
  cancel: string;
};
export type DraftField = "notice" | "days" | "gap" | "step" | "cancel" | "approval";

export function draftFromForm(form: FormData): RulesDraft {
  const text = (name: string) => {
    const value = form.get(name);
    return typeof value === "string" ? value : "";
  };
  return {
    customerPicks: form.get("picks") !== null,
    approval: text("approval") as Rules["approval"],
    questions: form.getAll("question").map(String),
    notice: text("notice"),
    days: text("days"),
    gap: text("gap"),
    step: text("step"),
    cancel: text("cancel"),
  };
}

// Two decimals of an hour are within half a minute, so the same minutes come back.
const hours = (minutes: number) => String(Number((minutes / 60).toFixed(2)));

export function draftOfRules(rules: Rules): RulesDraft {
  return {
    customerPicks: rules.customer_picks_staff,
    approval: rules.approval,
    questions: rules.questions,
    notice: hours(rules.min_notice_minutes),
    days: String(rules.horizon_days),
    gap: String(rules.gap_minutes),
    step: String(rules.step_minutes),
    cancel: hours(rules.cancel_until_minutes),
  };
}

// An empty field or no number is sent as null, which the API refuses: never as 0.
const number = (text: string, times = 1) => {
  const value = text.trim() === "" ? NaN : Number(text) * times;
  return Number.isFinite(value) ? value : null;
};
const minutes = (text: string) => {
  const value = number(text, 60);
  return value === null ? null : Math.round(value);
};
const asked = (questions: string[]) => questions.filter((question) => question.trim() !== "");

export function rulesFromDraft(draft: RulesDraft, template: string | null): Rules {
  return {
    template,
    customer_picks_staff: draft.customerPicks,
    approval: draft.approval,
    questions: asked(draft.questions),
    min_notice_minutes: minutes(draft.notice),
    horizon_days: number(draft.days),
    gap_minutes: number(draft.gap),
    step_minutes: number(draft.step),
    cancel_until_minutes: minutes(draft.cancel),
    // A null is refused by the API, which is where the limits live.
  } as Rules;
}

const FIELD_OF: Record<string, DraftField> = {
  min_notice_minutes: "notice",
  horizon_days: "days",
  gap_minutes: "gap",
  step_minutes: "step",
  cancel_until_minutes: "cancel",
  approval: "approval",
};

// The places of the API's 422 as fields of the form; `question-<i>` is the i-th line typed. A place the form does not
// have is left out, and the form then says so at its foot.
export function problemsOfRefusal(fields: string[], draft: RulesDraft): Record<string, true> {
  const sent = draft.questions.flatMap((question, i) => (question.trim() === "" ? [] : [i]));
  const problems: Record<string, true> = {};
  for (const field of fields) {
    const [head = "", index] = field.split(".");
    const line = head === "questions" ? sent[Number(index)] : undefined;
    if (line !== undefined) problems[`question-${line}`] = true;
    else if (FIELD_OF[head]) problems[FIELD_OF[head]] = true;
  }
  return problems;
}
