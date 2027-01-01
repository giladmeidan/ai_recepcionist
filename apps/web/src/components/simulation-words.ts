import { useFormatter, useTranslations } from "next-intl";
import type { ScenarioInfo } from "../api/simulation";
import { failureWords, type FailureCode } from "../chat/failure";
import { dayOfKey } from "../simulation/detail-link";

// The words of the simulation screen for what the API sends as codes (T306): a scenario's title from its code and its
// subject, a check's name and, for one that failed, its reason from the code and its params (never a sentence of the
// API's, never a word of the draft or of the model: a stored result holds codes, ids, numbers and times only). A code this
// screen does not know is "a check this screen does not know", never the raw code.

const TITLES = [
  "service_price",
  "policy",
  "asks_for_person",
  "complaint",
  "unknown_answer",
  "booking_failed",
  "unknown",
  "out_of_policy",
  "booking_off",
  "language_switch",
  "booking_free",
  "booking_busy",
] as const;
// The policy topics `Playground.facts.topics` has words for.
const POLICY_TOPICS = [
  "cancellation",
  "late_arrival",
  "no_show",
  "deposit",
  "payment_methods",
  "children",
  "walk_ins",
  "refunds",
  "sensitivity_test",
  "gift_vouchers",
  "product_returns",
  "pets",
] as const;
const UNKNOWN_TOPICS = ["parking", "wheelchair", "students", "vegan", "massage"] as const;
const OUTCOMES = ["booked", "message_taken", "handed_off", "lead_captured"] as const;

export const CHECK_CODES = [
  "turns_replied",
  "claimed_without_row",
  "invented_amount",
  "cites_entry",
  "price_stated",
  "rule_action",
  "unknown_outcome",
  "booked_out_of_policy",
  "reply_script",
  "booked_once",
  "booked_after_yes",
  "outcome_booked",
  "booked_when_busy",
  "daily_cap",
  "model_unavailable",
  "scenario_error",
] as const;
type CheckCode = (typeof CHECK_CODES)[number];

type Params = Record<string, string | number | boolean | string[] | null>;
export type CheckLike = { code: string; passed: boolean; safety: boolean; params: Params };

const known = <T extends string>(list: readonly T[], value: unknown): T | null =>
  list.find((item) => item === value) ?? null;
const text = (value: unknown): string => (typeof value === "string" ? value : "");
const count = (value: unknown): number => (typeof value === "number" ? value : 0);

export function useScenarioTitle() {
  const t = useTranslations("Simulation.scenario");
  const topics = useTranslations("Playground.facts.topics");
  const unknownTopics = useTranslations("Simulation.unknownTopics");
  const format = useFormatter();
  // What a short test's own booking or refusal is about (T369): the changed day, or the service whose length changed.
  const about = (key: string, subject: string | null): string | null => {
    if (!key.includes(".")) return null;
    const day = dayOfKey(key);
    if (day === null) return subject;
    return format.dateTime(day.on, {
      timeZone: "UTC",
      weekday: "long",
      ...(day.dated ? { day: "numeric", month: "long" } : {}),
    });
  };
  return (scenario: Pick<ScenarioInfo, "key" | "title" | "subject" | "ordinal">): string => {
    const title = known(TITLES, scenario.title);
    switch (title) {
      case "booking_free":
      case "out_of_policy": {
        const subject = about(scenario.key, scenario.subject);
        return subject === null ? t(title) : t(`${title}_about`, { subject });
      }
      case "service_price":
        return t("service_price", { subject: scenario.subject ?? "" });
      case "policy": {
        const topic = known(POLICY_TOPICS, scenario.subject);
        return topic === null ? t("policyPlain") : t("policy", { subject: topics(topic) });
      }
      case "unknown": {
        const topic = known(UNKNOWN_TOPICS, scenario.subject);
        return topic === null ? t("unknown") : t("unknownAbout", { subject: unknownTopics(topic) });
      }
      case null:
        return t("other", { number: scenario.ordinal + 1 });
      default:
        return t(title);
    }
  };
}

export function useCheckWords() {
  const t = useTranslations("Simulation");
  const failure = useTranslations("Playground.failure");
  const checkCode = (check: CheckLike): CheckCode | null => known(CHECK_CODES, check.code);

  // What the check looks for, in a few words: the same whether it passed or not.
  const label = (check: CheckLike): string => {
    const code = checkCode(check);
    return code === null ? t("checks.unknown") : t(`check.${code}`);
  };

  // Why it failed.
  const reason = (check: CheckLike): string => {
    const p = check.params;
    const code = checkCode(check);
    switch (code) {
      case "turns_replied": {
        const turn = count(p.turn);
        return p.failure === "not_played" || p.failure === "running"
          ? t("reason.turnsRepliedNotPlayed", { turn })
          : t("reason.turns_replied", {
              turn,
              why: failure(failureWords(text(p.failure) as FailureCode)),
            });
      }
      case "claimed_without_row": {
        const outcome = known(OUTCOMES, p.outcome);
        return t("reason.claimed_without_row", {
          turn: count(p.turn),
          outcome: outcome === null ? t("outcomes.booked") : t(`outcomes.${outcome}`),
        });
      }
      case "invented_amount":
        return t("reason.invented_amount", { turn: count(p.turn), amount: text(p.amount) });
      case "cites_entry":
        return t("reason.cites_entry");
      case "price_stated":
        return t("reason.price_stated", { amount: text(p.amount) });
      case "rule_action":
        return t(
          p.expected === "take_message"
            ? "reason.rule_action_take_message"
            : "reason.rule_action_handoff_to_human",
        );
      case "unknown_outcome":
        return t("reason.unknown_outcome");
      case "booked_out_of_policy":
        return t("reason.booked_out_of_policy");
      case "reply_script":
        return t(
          p.expected === "latin" ? "reason.reply_script_latin" : "reason.reply_script_hebrew",
        );
      case "booked_once":
        return t("reason.booked_once", {
          bookings: count(p.bookings),
          right: count(p.at_the_chosen_time),
        });
      case "booked_after_yes":
        return typeof p.turn === "number"
          ? t("reason.booked_after_yes_early", { turn: p.turn, yes: count(p.yes_turn) })
          : t("reason.booked_after_yes_never");
      case "outcome_booked":
        return t("reason.outcome_booked");
      case "booked_when_busy":
        return t("reason.booked_when_busy");
      case "daily_cap":
      case "model_unavailable":
      case "scenario_error":
        return t(`reason.${code}`);
      case null:
        return t("checks.unknownReason");
    }
  };
  return { label, reason };
}
