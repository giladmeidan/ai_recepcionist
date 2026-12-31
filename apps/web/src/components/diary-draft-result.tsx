"use client";

import { useEffect, useRef } from "react";
import { useTranslations } from "next-intl";
import { Alert } from "@aibos/ui";
import type { Confirmed } from "../business/diary-draft-actions";
import { RULE_KEYS, type RuleKey, type Rules } from "../business/diary-settings";
import { useRuleText } from "./diary-settings-text";

// What a confirm did (T351): who was added and who was there already, the rules that changed, and each length saved or
// not. It takes the focus when it arrives.

export function DraftResult({ result, rules }: { result: Confirmed; rules: Rules }) {
  const t = useTranslations("Diary.draft.result");
  const why = useTranslations("Diary.setup.applied.why");
  const names = useTranslations("Diary.setup.rules");
  const length = useTranslations("Diary.draft.treatments");
  const ruleText = useRuleText();
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => box.current?.focus(), [result]);
  const partly = result.failed.length > 0;
  // A confirm that added and changed nothing, as a second press after a lost answer does.
  const nothing =
    result.added.length + result.alreadyThere.length + result.rulesChanged.length === 0 &&
    result.saved.length + result.failed.length === 0;
  const changed = RULE_KEYS.filter((key: RuleKey) => result.rulesChanged.includes(key));
  const list = (title: string, items: React.ReactNode[]) =>
    items.length > 0 && (
      <div>
        <p className="font-medium">{title}</p>
        <ul className="list-disc ps-5">
          {items.map((item, i) => (
            <li key={i}>{item}</li>
          ))}
        </ul>
      </div>
    );
  const people = (all: string[]) => all.map((name) => <bdi key={name}>{name}</bdi>);

  return (
    <Alert
      ref={box}
      tabIndex={-1}
      tone={partly ? "warning" : "success"}
      title={t(partly ? "partly" : nothing ? "nothingNew" : "title")}
      data-confirmed={partly ? "partly" : "all"}
    >
      <div className="flex flex-col gap-2 wrap-anywhere">
        {result.added.length > 0
          ? list(t("added"), people(result.added))
          : !nothing && <p>{t("none")}</p>}
        {list(t("already"), people(result.alreadyThere))}
        {changed.length === 0
          ? !nothing && <p>{t("rulesSame")}</p>
          : list(
              t("rules"),
              changed.map((key) => (
                <span key={key}>
                  {names(key)}: {ruleText(key, rules[key])}
                </span>
              )),
            )}
        {list(
          t("lengths"),
          result.saved.map(({ name, minutes }) => (
            <span key={name}>
              <bdi>{name}</bdi> · {length("minutes", { count: minutes })}
            </span>
          )),
        )}
        {list(
          t("failed"),
          result.failed.map(({ name, why: reason }) => (
            <span key={name}>
              <bdi>{name}</bdi>. {why(reason)}
            </span>
          )),
        )}
        {list(t("skipped"), people(result.skipped))}
      </div>
    </Alert>
  );
}
