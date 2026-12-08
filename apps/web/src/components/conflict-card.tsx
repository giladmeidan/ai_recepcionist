"use client";

import { useId, useState } from "react";
import { useTranslations } from "next-intl";
import { buttonVariants, Card, cn, Radio } from "@aibos/ui";
import { BRAIN_CHOICE as BRAIN, settleOf } from "../business/suggestions";
import { StatusPill } from "./status-pill";
import { SubmitButton } from "./submit-button";

// The card of a disagreement (T209; the design's "Conflict card"): every value once, each with all the places it was
// found in, and the Brain's own value when there is one. Radios, none chosen at first; one button approves the chosen
// value and the rest close in the same step, or keeps what the Brain says. "Another value" opens the edit page of one
// of them. What the value and its sources look like is made on the server and comes in as nodes; the choosing and
// the forms are here. A role that may not decide sees the same, with no control.

// One value: the suggestions that say it, the first its lead.
export type CardRow = {
  // The lead's id, and every id of the line.
  id: string;
  ids: string[];
  // As its buttons call it.
  title: string;
  // What an approval says it was shown.
  seen: string;
  // It can be chosen here; else only on its page, after it is completed.
  whole: boolean;
  href: string;
  value: React.ReactNode;
  sources: React.ReactNode;
  notes: React.ReactNode;
};

export type CardBrain = {
  seen: string;
  value: React.ReactNode;
  source: React.ReactNode;
};

function Group({
  edits,
  labelledBy,
  legend,
  children,
}: {
  edits: boolean;
  labelledBy: string;
  legend: string;
  children: React.ReactNode;
}) {
  if (!edits) {
    return (
      <div role="group" aria-labelledby={labelledBy} className="min-w-0">
        {children}
      </div>
    );
  }
  return (
    <fieldset aria-labelledby={labelledBy} className="min-w-0">
      <legend className="mb-2 text-sm font-medium">{legend}</legend>
      {children}
    </fieldset>
  );
}

export function ConflictCard<Row extends CardRow>({
  name,
  rows,
  brain,
  partial,
  edits,
  action,
  pending,
  target,
  where,
  message,
  link,
}: {
  // What the card is about, as text in a direction of its own.
  name: string;
  rows: Row[];
  brain: CardBrain | null;
  // Said when there are more suggestions than could be read, so a value may be missing.
  partial: boolean;
  edits: boolean;
  action: (formData: FormData) => void;
  pending: boolean;
  // The fields every decision of the page carries (the locale and the business).
  target: React.ReactNode;
  // Where it stands in the list, for the message that comes of deciding it: its group and the row before it.
  where: { group: string; previous: string };
  // What came of a decision on one of its values, when that is here.
  message: React.ReactNode;
  // The question "is it the same?" of a value with a near name, which has forms of its own.
  link: (row: Row) => React.ReactNode;
}) {
  const t = useTranslations("Conflicts");
  const s = useTranslations("Suggestions");
  const group = useId();
  const heading = `${group}-name`;
  const [picked, setPicked] = useState("");
  // A choice whose value is gone (decided elsewhere) is no choice.
  const settle = settleOf(rows, brain, picked);
  const chosen = settle === null ? "" : picked;
  const first = rows[0]!;
  const keep = settle?.decision === "keep";
  // "Another value": the page of the first value that is a whole entry, or else of the first.
  const other = (rows.find((one) => one.whole) ?? first).href;

  const option = (
    key: string,
    node: React.ReactNode,
    details: React.ReactNode,
    choose: boolean,
  ) => (
    // The whole tile chooses its value, not only the line of the value: a tap on its sources or its quote is a tap
    // on it. What has a control of its own (a link, a button, the form of a near name) keeps it. The radio is still
    // the one thing the keyboard and a screen reader use.
    <li
      key={key}
      onClick={
        choose && !pending
          ? (event) => {
              if (
                !(event.target as HTMLElement).closest("a, button, input, label, summary, form")
              ) {
                setPicked(key);
              }
            }
          : undefined
      }
      className={cn(
        "flex min-w-0 flex-col rounded-lg border bg-background px-4 pb-3 has-checked:border-brand has-checked:bg-accent-faint",
        choose && !pending && "cursor-pointer",
      )}
    >
      {choose ? (
        <Radio
          name={group}
          value={key}
          checked={chosen === key}
          onChange={() => setPicked(key)}
          disabled={pending}
          aria-describedby={`${group}-${key}`}
          className="w-full items-start justify-start py-2.5"
        >
          <span className="min-w-0 flex-1">{node}</span>
        </Radio>
      ) : (
        <div className="min-w-0 py-3">{node}</div>
      )}
      <div id={`${group}-${key}`} className={cn("flex flex-col gap-3", choose && "ps-7")}>
        {details}
      </div>
    </li>
  );

  return (
    <Card className="flex flex-col gap-4 border-destructive/30">
      <div>
        <h3 id={heading} className="flex flex-wrap items-center gap-2 text-h3">
          <StatusPill tone="danger">{s("status.conflict")}</StatusPill>
          <bdi className="wrap-anywhere">{name}</bdi>
        </h3>
        <p className="mt-1 text-small text-muted-foreground">
          {!edits ? t("hintReadOnly") : rows.length > 1 ? t("hint") : t("hintBrain")}
        </p>
        {partial && <p className="text-small text-warning">{t("partial")}</p>}
      </div>
      {message}
      {/* Named by the card's heading: seven cards are seven groups with seven names. Who may not choose has no group
          to choose in, so no legend that asks them to. */}
      <Group edits={edits} labelledBy={heading} legend={t("choose")}>
        <ul className="grid gap-3 lg:grid-cols-2">
          {brain &&
            option(
              BRAIN,
              <>
                <p className="mb-1 text-small font-medium text-muted-foreground">{t("brainNow")}</p>
                {brain.value}
              </>,
              brain.source,
              edits,
            )}
          {rows.map((one) =>
            option(
              one.id,
              one.whole ? (
                one.value
              ) : (
                <>
                  {one.value}
                  <p className="mt-1 text-small text-muted-foreground">{t("notWhole")}</p>
                </>
              ),
              <>
                {one.sources}
                {one.notes}
                {edits && link(one)}
              </>,
              edits && one.whole,
            ),
          )}
        </ul>
      </Group>
      {edits && (
        <form action={action} className="flex flex-wrap items-center gap-2 max-sm:*:px-2.5">
          {target}
          <input type="hidden" name="group" value={where.group} />
          <input type="hidden" name="previous" value={where.previous} />
          <input type="hidden" name="proposal" value={settle?.proposal ?? ""} />
          <input type="hidden" name="seen" value={settle?.seen ?? ""} />
          {settle?.also.map((id) => (
            <input key={id} type="hidden" name="also" value={id} />
          ))}
          <SubmitButton
            name="decision"
            value={keep ? "keep" : "approve"}
            disabled={pending || chosen === ""}
            label={keep ? t("keep") : t("approveChosen")}
            accessibleName={keep ? t("keepOf", { name }) : t("approveChosenOf", { name })}
            pendingLabel={keep ? s("rejecting") : s("approving")}
          />
          <a
            href={other}
            aria-label={t("otherOf", { name })}
            className={buttonVariants({ variant: "secondary" })}
          >
            {t("other")}
          </a>
        </form>
      )}
    </Card>
  );
}
