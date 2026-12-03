"use client";

import { useContext, useState } from "react";
import { useFormatter, useTranslations } from "next-intl";
import { Input, Label } from "@aibos/ui";
import {
  dayPrefix,
  hasAmount,
  POLICY_TOPICS,
  WEEKDAYS,
  type FormName,
} from "../business/details-forms";
import { DayFields, DayText } from "./day-fields";
import {
  Fact,
  FieldProblemText,
  FormContext,
  SelectField,
  TextField,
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
  const kind = useField("price_kind").value;
  const [chosen, setChosen] = useState(kind);
  return (
    <>
      <TextField name="name" label={t("name")} required />
      <TextField name="description" label={t("description")} block />
      <SelectField
        name="price_kind"
        label={t("priceKind")}
        onChoose={setChosen}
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
  const format = useFormatter();
  const { values, readOnly } = useContext(FormContext);
  const days = WEEKDAYS.map((weekday) => {
    const prefix = dayPrefix(weekday);
    // 1 January 2023 was a Sunday.
    const name = format.dateTime(new Date(Date.UTC(2023, 0, 1 + weekday)), {
      weekday: "long",
      timeZone: "UTC",
    });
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

function Policies() {
  const t = useTranslations("DetailsForm.policies");
  return POLICY_TOPICS.map((topic) => (
    <TextField key={topic} name={topic} label={t(topic)} block />
  ));
}

function Preferences() {
  const t = useTranslations("DetailsForm.preferences");
  const details = useTranslations("Details");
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

export const FIELDS: Record<FormName, React.ComponentType> = {
  contact: Contact,
  services: Services,
  staff: Staff,
  faqs: Faqs,
  week: Week,
  dates: Dates,
  policies: Policies,
  preferences: Preferences,
};
