"use client";

import { createContext, useContext, useEffect, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { cn, FieldError, FieldHint, Input, Label, Select, Textarea } from "@aibos/ui";
import { known, type FieldProblem, type FormValues } from "../business/details-forms";

// The fields of the details forms. A field knows only its name: its value, its error and whether the form is
// for reading come from the form around it (`DetailsForm`).
export const FormContext = createContext<{
  // Makes the ids of one form's fields unique in the page.
  id: string;
  values: FormValues;
  problems: Record<string, FieldProblem>;
  // A role that may not edit sees the same fields as text.
  readOnly: boolean;
  // A field that changes the form without a native input event (the rules' hidden field) says so here: React's change
  // event is not fired for a hidden input, so the form would not see it.
  edited?: () => void;
}>({ id: "", values: {}, problems: {}, readOnly: false });

export const PROBLEM = "text-small font-medium text-destructive not-empty:mt-1.5";

// What an input needs from the form, and its state.
export function useField(name: string) {
  const { id, values, problems, readOnly } = useContext(FormContext);
  const value = values[name] ?? "";
  const problem = problems[name];
  const fieldId = `${id}-${name}`;
  return {
    value,
    problem,
    readOnly,
    errorId: `${fieldId}-error`,
    input: {
      id: fieldId,
      name,
      defaultValue: value,
      "aria-invalid": problem ? true : undefined,
      "aria-describedby": problem ? `${fieldId}-error` : undefined,
    },
  };
}

// What a select says now, for the fields that show with a choice, and what its `Select` needs. React does not
// hear of a choice that was made before it ran: the browser puts one back after Back, and a person can choose
// before the JavaScript is there. So the select itself is read, after the mount and after every answer.
export function useChoice(name: string) {
  const { values } = useContext(FormContext);
  const [chosen, setChosen] = useState(values[name] ?? "");
  const ref = useRef<HTMLSelectElement>(null);
  // Every answer comes with new `values`.
  useEffect(() => {
    if (ref.current) setChosen(ref.current.value);
  }, [values]);
  return {
    chosen,
    select: {
      ref,
      onChange: (event: React.ChangeEvent<HTMLSelectElement>) => setChosen(event.target.value),
    },
  };
}

// The message of a field in error: the kit's `FieldError` (with its icon, so it is not told by colour alone). It is
// always in the page, empty until there is one: a live region that already exists is announced reliably, and an empty
// one takes no room.
export function FieldProblemText({ id, problem }: { id: string; problem?: FieldProblem }) {
  const t = useTranslations("DetailsForm.problems");
  return (
    <FieldError id={id} role="alert">
      {problem && t(problem)}
    </FieldError>
  );
}

// One fact for reading: its name and its value, or that it is not filled in.
export function Fact({ label, children }: { label: string; children?: React.ReactNode }) {
  const t = useTranslations("Details");
  return (
    <div className="grid gap-1 sm:grid-cols-[11rem_1fr] sm:gap-x-8">
      <dt className="text-small text-muted-foreground">{label}</dt>
      <dd className="text-sm wrap-anywhere whitespace-pre-line">
        {children || <span className="text-muted-foreground">{t("notFilled")}</span>}
      </dd>
    </div>
  );
}

// The text of a field is the owner's own and may be in either language, whatever the page's: it follows its first
// letter. React leaves an attribute alone that it did not set, so this one is set by hand while the person types.
function followText(event: React.InputEvent<HTMLInputElement | HTMLTextAreaElement>) {
  const field = event.currentTarget;
  if (field.value === "") field.removeAttribute("dir");
  else field.dir = "auto";
}

// A line or (`block`) a paragraph of text. One that may stay empty says "not filled in" while it is: empty is
// "not known", and never 0 or "none". No `maxLength`: the browser would cut a pasted text without a word.
// Numbers are text too, because an `<input type="number">` sends nothing at all for what is not a number, and
// so are addresses, because an `<input type="email">` rewrites what is typed. `inputMode` gives a phone the
// right keyboard and changes no text.
export function TextField({
  name,
  label,
  hint,
  required,
  block,
  ltr,
  inputMode,
  className,
}: {
  name: string;
  label: string;
  hint?: string;
  required?: boolean;
  block?: boolean;
  // A phone number, an address on the web, a number: left to right, at the start of the page's line.
  ltr?: boolean;
  inputMode?: "tel" | "email" | "url" | "decimal" | "numeric";
  className?: string;
}) {
  const t = useTranslations("Details");
  const { input, value, problem, errorId, readOnly } = useField(name);
  if (readOnly) {
    return (
      <Fact label={label}>{known(value) && <bdi dir={ltr ? "ltr" : undefined}>{value}</bdi>}</Fact>
    );
  }
  const hintId = `${input.id}-hint`;
  // An empty field with `dir="auto"` has no letter to follow and falls back to left to right, so its placeholder would sit
  // on the wrong side of an RTL page. The direction follows the text only while there is some (`followText`).
  const props = {
    ...input,
    dir: !ltr && value !== "" ? ("auto" as const) : undefined,
    onInput: ltr ? undefined : followText,
    required,
    placeholder: required ? undefined : t("notFilled"),
    autoComplete: "off",
    "aria-describedby": [problem && errorId, hint && hintId].filter(Boolean).join(" ") || undefined,
  };
  return (
    <div className={className}>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor={input.id}>{label}</Label>
        {/* The text is the owner's own and may be in either language, whatever the page's: it follows its first letter. */}
        {block ? (
          <Textarea {...props} />
        ) : (
          <Input
            {...props}
            inputMode={inputMode}
            // A phone starts a line with a capital letter, which is wrong in an address.
            autoCapitalize={inputMode === "email" || inputMode === "url" ? "none" : undefined}
            dir={ltr ? "ltr" : props.dir}
            className={cn(ltr && "rtl:text-end")}
          />
        )}
        {hint && <FieldHint id={hintId}>{hint}</FieldHint>}
      </div>
      <FieldProblemText id={errorId} problem={problem} />
    </div>
  );
}

// A choice from a short list. `options` are value and label; a choice that may stay open has an empty value.
export function SelectField({
  name,
  label,
  options,
  select,
}: {
  name: string;
  label: string;
  options: [value: string, label: string][];
  // From `useChoice`, when other fields show with this one.
  select?: ReturnType<typeof useChoice>["select"];
}) {
  const { input, value, problem, errorId, readOnly } = useField(name);
  if (readOnly) {
    return (
      <Fact label={label}>{value !== "" && options.find(([option]) => option === value)?.[1]}</Fact>
    );
  }
  return (
    <div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor={input.id}>{label}</Label>
        <Select {...input} {...select}>
          {options.map(([option, text]) => (
            <option key={option} value={option}>
              {text}
            </option>
          ))}
        </Select>
      </div>
      <FieldProblemText id={errorId} problem={problem} />
    </div>
  );
}
