"use client";

import { useContext, useState } from "react";
import { useTranslations } from "next-intl";
import { Badge, Card, cn, FieldHint, SegmentedControl, Switch } from "@aibos/ui";
import { sentLanguages } from "../business/receptionist-draft";
import { groupId, type Group } from "../business/receptionist-profile";
import { AgentBubble } from "./chat-parts";
import { Fact, FormContext, TextField } from "./form-fields";
import { useLanguageNames } from "./language-names";

// The fields of the receptionist's settings (T211), in three groups (T226): how she speaks (tone, length, languages),
// how a chat opens (the greeting, with a preview), and boundaries (what she avoids, when she hands over). They are the fields of the preferences form
// (`details-forms.ts`) and send what it reads. What the design has and we do not (voice, permissions, skills, Arabic,
// the three tones) is left out, not drawn disabled.

// One group of the screen: a card with an anchor (`receptionist-speech`, `-greeting`, `-boundaries`: the profile's
// links land on them), its name, and a short line of what it is for, which only a role that may edit is told.
function Section({
  group,
  className,
  children,
}: {
  group: Group;
  className?: string;
  children: React.ReactNode;
}) {
  const t = useTranslations("Receptionist.groups");
  const { readOnly } = useContext(FormContext);
  return (
    <Card id={groupId(group)} className={cn("scroll-mt-4", className)}>
      <h2 className="text-h3">{t(`${group}.title`)}</h2>
      {!readOnly && (
        <p className="mt-1 mb-4 text-small text-muted-foreground">{t(`${group}.hint`)}</p>
      )}
      {readOnly ? (
        <dl className="mt-4 flex flex-col gap-4">{children}</dl>
      ) : (
        <div className="flex flex-col gap-5">{children}</div>
      )}
    </Card>
  );
}

// The greeting and, under it, what the customer will see as it is typed: the preview reads every input of the
// field's wrapper, so it follows the text before it is saved. An empty one says what she opens with then.
function Greeting() {
  const t = useTranslations("Receptionist");
  const { values, readOnly } = useContext(FormContext);
  const [typed, setTyped] = useState(values.greeting ?? "");
  const text = typed.trim();
  // The label above the bubble is the one of the playground's chat: the preview is that bubble.
  const who = useTranslations("Playground")("receptionist");
  const field = (
    <TextField name="greeting" label={t("style.greeting")} hint={t("style.greetingHint")} block />
  );
  // A list of facts holds facts only: the preview is for typing.
  if (readOnly) return field;
  return (
    <>
      <div
        onInput={(event) => {
          if (event.target instanceof HTMLTextAreaElement) setTyped(event.target.value);
        }}
      >
        {field}
      </div>
      <div className="flex flex-col gap-1.5">
        <p className="text-small font-medium">{t("greetingPreview.label")}</p>
        <AgentBubble
          name={who}
          className={cn(
            "wrap-anywhere whitespace-pre-line",
            text === "" && "text-muted-foreground",
          )}
        >
          {text === "" ? t("greetingPreview.empty") : <span dir="auto">{typed}</span>}
        </AgentBubble>
      </div>
    </>
  );
}

// How long her answers are: three exclusive choices (exported for the suggestion's inline edit, T227). None is chosen while the Brain has none; a save sends what is
// chosen, or nothing.
export function ReplyLength() {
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
export function Languages() {
  const t = useTranslations("Receptionist.languages");
  const names = useLanguageNames();
  const { id, values, readOnly } = useContext(FormContext);
  const stored = (values.languages || "he").split("_");
  const [english, setEnglish] = useState(stored.includes("en"));
  const others = stored.filter((code) => code !== "he" && code !== "en");
  const sent = sentLanguages(stored, english);
  const hint = `${id}-english-hint`;
  if (readOnly) {
    // A list of facts holds facts only: the others are one more, not a paragraph among them.
    return (
      <>
        <Fact label={t("hebrew")}>{t("primary")}</Fact>
        <Fact label={t("english")}>{t(english ? "on" : "off")}</Fact>
        {others.length > 0 && <Fact label={t("othersLabel")}>{names(others)}</Fact>}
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
      {others.length > 0 && (
        <p className="text-small text-muted-foreground">{t("others", { names: names(others) })}</p>
      )}
    </>
  );
}

export function ReceptionistFields() {
  const t = useTranslations("Receptionist");
  const { readOnly } = useContext(FormContext);
  const boundaries = [
    <TextField
      key="topics"
      name="topics_to_avoid"
      label={t("topics.label")}
      hint={t("topics.hint")}
      block
    />,
    <TextField
      key="handoff"
      name="handoff_rules"
      label={t("handoff.label")}
      hint={t("handoff.hint")}
      block
    />,
  ];
  return (
    <div className="grid items-start gap-4 lg:grid-cols-2">
      <Section group="speech">
        <TextField name="tone" label={t("style.tone")} hint={t("style.toneHint")} />
        <ReplyLength />
        <Languages />
      </Section>
      <Section group="greeting">
        <Greeting />
      </Section>
      <Section group="boundaries" className="lg:col-span-2">
        {readOnly ? (
          boundaries
        ) : (
          <div className="grid gap-5 lg:grid-cols-2 lg:gap-x-8">{boundaries}</div>
        )}
      </Section>
    </div>
  );
}
