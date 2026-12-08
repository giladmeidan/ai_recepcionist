"use client";

import { useContext, useState } from "react";
import { useTranslations } from "next-intl";
import { Badge, Card, FieldHint, SegmentedControl, Switch } from "@aibos/ui";
import { Fact, FormContext, TextField } from "./form-fields";
import { useLanguageNames } from "./language-names";

// The fields of the receptionist's settings (T211), in the cards of the design (Config.dc.html): the voice and style,
// the languages, when to hand over, and what she does not talk about. They are the fields of the preferences form
// (`details-forms.ts`) and send what it reads. What the design has and we do not (voice, permissions, skills, Arabic,
// the three tones) is left out, not drawn disabled.

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  const { readOnly } = useContext(FormContext);
  return (
    <Card>
      <h2 className="mb-4 text-h3">{title}</h2>
      {readOnly ? (
        <dl className="flex flex-col gap-4">{children}</dl>
      ) : (
        <div className="flex flex-col gap-5">{children}</div>
      )}
    </Card>
  );
}

// How long her answers are: three exclusive choices. None is chosen while the Brain has none; a save sends what is
// chosen, or nothing.
function ReplyLength() {
  const t = useTranslations("Receptionist");
  const { id, values, readOnly } = useContext(FormContext);
  const value = values.reply_length ?? "";
  const label = `${id}-reply_length-label`;
  const hint = `${id}-reply_length-hint`;
  const lengths = ["short", "balanced", "detailed"] as const;
  if (readOnly) {
    return (
      <Fact label={t("style.replyLength")}>{value !== "" && t(`lengths.${value as "short"}`)}</Fact>
    );
  }
  return (
    <div className="flex flex-col gap-1.5">
      <p id={label} className="text-small font-medium">
        {t("style.replyLength")}
      </p>
      <SegmentedControl
        name="reply_length"
        aria-labelledby={label}
        aria-describedby={hint}
        className="w-fit max-w-full"
        defaultValue={value}
        options={lengths.map((length) => ({ value: length, label: t(`lengths.${length}`) }))}
      />
      <FieldHint id={hint}>{t("style.replyLengthHint")}</FieldHint>
    </div>
  );
}

// Hebrew is always on and is the main language; English is a switch; any other code that is stored stays and is said
// (T102 decision 8). The field the form sends is `languages`: the codes, with `_` between.
function Languages() {
  const t = useTranslations("Receptionist.languages");
  const names = useLanguageNames();
  const { id, values, readOnly } = useContext(FormContext);
  const stored = (values.languages || "he").split("_");
  const [english, setEnglish] = useState(stored.includes("en"));
  const others = stored.filter((code) => code !== "he" && code !== "en");
  // Hebrew first; what was stored stays where it was; English is added at the end when it was not there.
  const sent = [
    "he",
    ...stored.filter((code) => code !== "he" && (code !== "en" || english)),
    ...(english && !stored.includes("en") ? ["en"] : []),
  ];
  const hint = `${id}-english-hint`;
  const note = others.length > 0 && (
    <p className="text-small text-muted-foreground">{t("others", { names: names(others) })}</p>
  );
  if (readOnly) {
    return (
      <>
        <Fact label={t("hebrew")}>{t("primary")}</Fact>
        <Fact label={t("english")}>{t(english ? "on" : "off")}</Fact>
        {note}
      </>
    );
  }
  return (
    <>
      <input type="hidden" name="languages" value={sent.join("_")} />
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
        <div className="min-w-0">
          <p className="text-sm font-medium">{t("hebrew")}</p>
          <p className="text-small text-muted-foreground">{t("hebrewHint")}</p>
        </div>
        <Badge tone="brand">{t("primary")}</Badge>
      </div>
      <div className="flex flex-col gap-1.5 border-t pt-5">
        <Switch
          checked={english}
          onChange={(event) => setEnglish(event.target.checked)}
          aria-describedby={hint}
        >
          <span className="text-sm font-medium">{t("english")}</span>
        </Switch>
        <FieldHint id={hint}>{t("englishHint")}</FieldHint>
      </div>
      {note}
    </>
  );
}

export function ReceptionistFields() {
  const t = useTranslations("Receptionist");
  return (
    <div className="grid items-start gap-4 lg:grid-cols-2">
      <div className="flex min-w-0 flex-col gap-4">
        <Section title={t("style.title")}>
          <TextField name="tone" label={t("style.tone")} hint={t("style.toneHint")} />
          <ReplyLength />
          <TextField
            name="greeting"
            label={t("style.greeting")}
            hint={t("style.greetingHint")}
            block
          />
        </Section>
        <Section title={t("languages.title")}>
          <Languages />
        </Section>
      </div>
      <div className="flex min-w-0 flex-col gap-4">
        <Section title={t("handoff.title")}>
          <TextField
            name="handoff_rules"
            label={t("handoff.label")}
            hint={t("handoff.hint")}
            block
          />
        </Section>
        <Section title={t("topics.title")}>
          <TextField
            name="topics_to_avoid"
            label={t("topics.label")}
            hint={t("topics.hint")}
            block
          />
        </Section>
      </div>
    </div>
  );
}
