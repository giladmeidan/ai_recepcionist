// What the receptionist may do (T301): the typed configuration of the Brain, as a form's text and back. One row, never
// a suggestion; the API holds the rules (the codes below are its closed lists, and `tsc` fails here when the contract
// gains one). The form sends text only (`FormValues`): a switch is "true" or "" (a checkbox sends nothing when off),
// the rules are `condition:action` pairs with a comma between.
import type { components } from "@aibos/api-contracts";
import type { Brain } from "../api/brain";
import type { FormValues } from "./details-forms";

type Schemas = components["schemas"];
export type Condition = Schemas["HandoffCondition"];
export type Action = Schemas["RuleAction"];
export type OutsideHours = Schemas["OutsideHours"];
export type Rule = Schemas["HandoffRule"];
export type Configuration = Schemas["ConfigurationData"];

const CONDITION_CODES = {
  asks_for_person: true,
  complaint: true,
  unknown_answer: true,
  booking_failed: true,
} satisfies Record<Condition, true>;
const ACTION_CODES = { hand_off: true, take_message: true } satisfies Record<Action, true>;
const OUTSIDE_CODES = { as_usual: true, message_only: true } satisfies Record<OutsideHours, true>;

export const CONDITIONS = Object.keys(CONDITION_CODES) as Condition[];
export const ACTIONS = Object.keys(ACTION_CODES) as Action[];
export const OUTSIDE_HOURS = Object.keys(OUTSIDE_CODES) as OutsideHours[];
// The API holds at most this many rules; one per condition makes the lists' length the lower of the two.
export const MAX_RULES = CONDITIONS.length;

// What a business has before its owner chooses (Q4): the message and the handoff on; booking, leads and suggesting
// more off; outside hours as usual; a person asked for and a complaint go to a person. The compiler says the same.
export const DEFAULTS: Configuration = {
  take_message: true,
  handoff: true,
  capture_lead: false,
  book: false,
  upselling: false,
  outside_hours: "as_usual",
  handoff_rules: [
    { condition: "asks_for_person", action: "hand_off" },
    { condition: "complaint", action: "hand_off" },
  ],
};

export const SWITCHES = ["handoff", "capture_lead", "book", "upselling"] as const;
export type Switched = (typeof SWITCHES)[number];

export const RULES_FIELD = "handoff_rules";

export const isCondition = (value: string): value is Condition =>
  Object.hasOwn(CONDITION_CODES, value);
export const isAction = (value: string): value is Action => Object.hasOwn(ACTION_CODES, value);
export const isOutsideHours = (value: string): value is OutsideHours =>
  Object.hasOwn(OUTSIDE_CODES, value);

export const rulesText = (rules: readonly Rule[]): string =>
  rules.map(({ condition, action }) => `${condition}:${action}`).join(",");

// The rules a text holds. A pair that is not one of the lists is not read; one condition twice keeps the first.
export function rulesOf(text: string | undefined): Rule[] {
  const rules: Rule[] = [];
  for (const pair of (text ?? "").split(",")) {
    const [condition, action] = pair.split(":");
    if (!condition || !action || !isCondition(condition) || !isAction(action)) continue;
    if (rules.some((rule) => rule.condition === condition)) continue;
    rules.push({ condition, action });
  }
  return rules;
}

// What is stored, or the defaults while nothing is, as the text a form starts with.
export function configurationValues(stored: Brain["configuration"] | undefined): FormValues {
  const now = stored ?? DEFAULTS;
  return {
    ...Object.fromEntries(SWITCHES.map((name) => [name, now[name] ? "true" : ""])),
    outside_hours: now.outside_hours,
    [RULES_FIELD]: rulesText(now.handoff_rules ?? []),
  };
}

// What a form's text sends. `take_message` is always on: it has no field.
export function configurationBody(values: FormValues): Configuration {
  const outside = values.outside_hours ?? "";
  return {
    take_message: true,
    handoff: values.handoff === "true",
    capture_lead: values.capture_lead === "true",
    book: values.book === "true",
    upselling: values.upselling === "true",
    outside_hours: isOutsideHours(outside) ? outside : DEFAULTS.outside_hours,
    handoff_rules: rulesOf(values[RULES_FIELD]),
  };
}
