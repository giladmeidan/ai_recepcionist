"use client";

import { useContext } from "react";
import { useTranslations } from "next-intl";
import { Input, Label } from "@aibos/ui";
import {
  dayPrefix,
  hasAmount,
  POLICY_TOPICS,
  WEEKDAYS,
  type FormName,
} from "../business/details-forms";
import type { SuggestionFormName } from "../business/suggestion-forms";
import { DayFields, DayText } from "./day-fields";
import { useDayName } from "./day-name";
import { useLanguageNames } from "./language-names";
import {
  Fact,
  FieldProblemText,
  FormContext,
  SelectField,
  TextField,
  useChoice,
  useField,
} from "./form-fields";

// What is in each form of the details pages. The names of the fields are those of `details-forms.ts`.

function Contact() {
  const t = useTranslations("DetailsForm.contact");
  return (
    <>
      <TextField name="city" label={t("city")} required />
      <TextField name="street" label={t("street")} />
      <TextField name="phone" label={t("phone")} ltr inputMode="tel" />
      <TextField name="email" label={t("email")} ltr inputMode="email" />
      <TextField name="website" label={t("website")} ltr inputMode="url" />
      <TextField
        name="arrival_notes"
        label={t("arrivalNotes")}
        hint={t("arrivalNotesHint")}
        block
      />
    </>
  );
}

function Services() {
  const t = useTranslations("DetailsForm.services");
  const details = useTranslations("Details");
  const { chosen, select } = useChoice("price_kind");
  return (
    <>
      <TextField name="name" label={t("name")} required />
      <TextField name="description" label={t("description")} block />
      <SelectField
        name="price_kind"
        label={t("priceKind")}
        select={select}
        options={[
          ["", details("notFilled")],
          ["fixed", t("kinds.fixed")],
          ["from", t("kinds.from")],
          ["on_consultation", t("kinds.on_consultation")],
        ]}
      />
      {/* Hidden and not removed: changing the kind back finds the amount again. */}
      <div hidden={!hasAmount(chosen)}>
        <TextField name="price_amount" label={t("priceAmount")} required ltr inputMode="decimal" />
      </div>
      <TextField name="duration_minutes" label={t("duration")} ltr inputMode="numeric" />
    </>
  );
}

function Staff() {
  const t = useTranslations("DetailsForm.staff");
  return (
    <>
      <TextField name="name" label={t("name")} required />
      <TextField name="role" label={t("role")} />
      <TextField name="specialties" label={t("specialties")} />
      <TextField name="notes" label={t("notes")} hint={t("notesHint")} block />
    </>
  );
}

function Faqs() {
  const t = useTranslations("DetailsForm.faqs");
  return (
    <>
      <TextField name="question" label={t("question")} required />
      <TextField name="answer" label={t("answer")} required block />
    </>
  );
}

function Week() {
  const dayName = useDayName();
  const { values, readOnly } = useContext(FormContext);
  const days = WEEKDAYS.map((weekday) => {
    const prefix = dayPrefix(weekday);
    const name = dayName({ weekday });
    return readOnly ? (
      <Fact key={weekday} label={name}>
        {values[`${prefix}state`] && <DayText values={values} prefix={prefix} />}
      </Fact>
    ) : (
      <DayFields key={weekday} prefix={prefix} label={name} />
    );
  });
  return readOnly ? days : <div>{days}</div>;
}

function Dates() {
  const t = useTranslations("DetailsForm.dates");
  const details = useTranslations("Details");
  const { input, problem, errorId } = useField("on_date");
  const { values, readOnly } = useContext(FormContext);
  if (readOnly) {
    // The date is the page's title.
    return (
      <Fact label={details("sections.hours.title")}>
        <DayText values={values} />
      </Fact>
    );
  }
  return (
    <>
      <div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor={input.id}>{t("date")}</Label>
          <Input {...input} type="date" required />
        </div>
        <FieldProblemText id={errorId} problem={problem} />
      </div>
      <DayFields />
    </>
  );
}

// One day of the week and one policy, for a suggestion about it. Which one it is, is the page's title, and not for
// editing.
function Fixed({ name }: { name: string }) {
  const { values } = useContext(FormContext);
  return <input type="hidden" name={name} value={values[name] ?? ""} />;
}

function Day() {
  return (
    <>
      <Fixed name="weekday" />
      <DayFields />
    </>
  );
}

function Policy() {
  const t = useTranslations("Suggestions");
  return (
    <>
      <Fixed name="topic" />
      <TextField name="statement" label={t("statement")} required block />
    </>
  );
}

function Policies() {
  const t = useTranslations("DetailsForm.policies");
  return POLICY_TOPICS.map((topic) => (
    <TextField key={topic} name={topic} label={t(topic)} block />
  ));
}

function Preferences() {
  const t = useTranslations("DetailsForm.preferences");
  const details = useTranslations("Details");
  const languageNames = useLanguageNames();
  const languages = useContext(FormContext).values.languages || "he";
  return (
    <>
      <TextField name="greeting" label={t("greeting")} />
      <TextField name="tone" label={t("tone")} hint={t("toneHint")} />
      <SelectField
        name="reply_length"
        label={t("replyLength")}
        options={[
          ["", details("notFilled")],
          ["short", t("lengths.short")],
          ["balanced", t("lengths.balanced")],
          ["detailed", t("lengths.detailed")],
        ]}
      />
      <SelectField
        name="languages"
        label={t("languages")}
        options={[
          ["he", t("he")],
          ["he_en", t("he_en")],
          // Others that were suggested and not chosen here: a save keeps them.
          ...(["he", "he_en"].includes(languages)
            ? []
            : [[languages, languageNames(languages.split("_"))] as [string, string]]),
        ]}
      />
      <TextField name="topics_to_avoid" label={t("topicsToAvoid")} block />
      <TextField
        name="handoff_rules"
        label={t("handoffRules")}
        hint={t("handoffRulesHint")}
        block
      />
    </>
  );
}

// The configuration form (T301) brings its own fields (`receptionist-configuration.tsx`).
export const FIELDS: Record<
  Exclude<FormName, "configuration"> | SuggestionFormName,
  React.ComponentType
> = {
  contact: Contact,
  services: Services,
  staff: Staff,
  faqs: Faqs,
  week: Week,
  dates: Dates,
  policies: Policies,
  preferences: Preferences,
  day: Day,
  policy: Policy,
};
