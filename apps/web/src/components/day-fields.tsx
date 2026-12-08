"use client";

import { useContext } from "react";
import { useTranslations } from "next-intl";
import { cn, Input, Label, Select } from "@aibos/ui";
import { known, type FormValues } from "../business/details-forms";
import { FieldProblemText, FormContext, TextField, useChoice, useField } from "./form-fields";

// A stored day in one line: its hours with the break and the note, "closed", or nothing when it is not known.
// `prefix` is the weekday's, in the values of a week.
export function DayText({ values, prefix = "" }: { values: FormValues; prefix?: string }) {
  const t = useTranslations("DetailsForm.day");
  const get = (name: string) => values[prefix + name] ?? "";
  if (get("state") === "") return null;
  // Left to right, so the opening hour is read first.
  const range = (from: string, to: string) => (
    <bdi dir="ltr" className="whitespace-nowrap">
      {get(from)}–{get(to)}
    </bdi>
  );
  return (
    <>
      {get("state") === "closed" ? t("closed") : range("opens_at", "closes_at")}
      {get("break_starts_at") && (
        <>
          {" · "}
          {t.rich("breakText", { times: () => range("break_starts_at", "break_ends_at") })}
        </>
      )}
      {get("note") && (
        <>
          {" · "}
          <bdi>{get("note")}</bdi>
        </>
      )}
    </>
  );
}

function TimeField({ name, label }: { name: string; label: string }) {
  const { input } = useField(name);
  return (
    <div className="flex min-w-0 flex-1 flex-col gap-1.5">
      <Label htmlFor={input.id}>{label}</Label>
      <Input {...input} type="time" />
    </div>
  );
}

// One day: open, closed or (in the week) not known. The hours show for an open day only, the break and the
// note behind a native `<details>` that is open when there is something in it. What is hidden stays in the
// form, so a day that is marked closed by mistake keeps its hours; they are not sent
// (`details-forms.ts`). `label` is the weekday's name, which then names the choice. In the week each day is a row: its
// name and choice at the start, its hours beside them from 640 px, the boxes on one line (the choice moves down by the
// height of the hours' labels while the hours show).
export function DayFields({ prefix = "", label }: { prefix?: string; label?: string }) {
  const t = useTranslations("DetailsForm.day");
  const details = useTranslations("Details");
  const { values } = useContext(FormContext);
  const state = useField(`${prefix}state`);
  const { chosen, select } = useChoice(state.input.name);
  const opens = useField(`${prefix}opens_at`);
  const closes = useField(`${prefix}closes_at`);
  const breakStarts = useField(`${prefix}break_starts_at`);
  const breakEnds = useField(`${prefix}break_ends_at`);
  const note = useField(`${prefix}note`);
  const extra = [breakStarts, breakEnds, note];
  const filled = extra.some((field) => known(values[field.input.name]) || field.problem);

  return (
    <div
      role={label && "group"}
      aria-label={label}
      className={cn(
        label && "grid gap-x-6 border-t py-4 first:border-t-0 first:pt-0 sm:grid-cols-[15rem_1fr]",
      )}
    >
      <div className={cn(label && chosen === "open" && "sm:pt-6.5")}>
        <div
          className={
            label ? "grid grid-cols-[1fr_9rem] items-center gap-3" : "flex flex-col gap-1.5"
          }
        >
          <Label htmlFor={state.input.id} className={cn(label && "text-sm")}>
            {label ?? t("state")}
          </Label>
          <Select {...state.input} {...select}>
            {label && <option value="">{details("notFilled")}</option>}
            <option value="open">{t("open")}</option>
            <option value="closed">{t("closed")}</option>
          </Select>
        </div>
        <FieldProblemText id={state.errorId} problem={state.problem} />
      </div>
      <div hidden={chosen === ""} className={cn("min-w-0", label ? "max-sm:mt-3" : "mt-4.5")}>
        <div hidden={chosen !== "open"}>
          <div className="flex gap-3">
            <TimeField name={opens.input.name} label={t("opensAt")} />
            <TimeField name={closes.input.name} label={t("closesAt")} />
          </div>
          <FieldProblemText id={opens.errorId} problem={opens.problem} />
          <FieldProblemText id={closes.errorId} problem={closes.problem} />
        </div>
        <details open={filled} className={cn("group/more", chosen === "open" && "mt-1")}>
          <summary className="inline-flex min-h-11 cursor-pointer list-none items-center gap-1.5 rounded-sm text-small font-medium text-brand hover:text-brand-hover [&::-webkit-details-marker]:hidden">
            {chosen === "open" ? t("more") : t("note")}
            <svg
              aria-hidden="true"
              viewBox="0 0 16 16"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.5"
              strokeLinecap="round"
              strokeLinejoin="round"
              className="size-3.5 shrink-0 group-open/more:rotate-180"
            >
              <path d="M4 6l4 4 4-4" />
            </svg>
          </summary>
          <div hidden={chosen !== "open"} className="mb-4.5">
            <div className="flex gap-3">
              <TimeField name={breakStarts.input.name} label={t("breakStartsAt")} />
              <TimeField name={breakEnds.input.name} label={t("breakEndsAt")} />
            </div>
            <FieldProblemText id={breakStarts.errorId} problem={breakStarts.problem} />
            <FieldProblemText id={breakEnds.errorId} problem={breakEnds.problem} />
          </div>
          <TextField name={note.input.name} label={t("note")} />
        </details>
      </div>
    </div>
  );
}
