import { useFormatter, useTranslations } from "next-intl";
import type { AnyEntry, ChangeKind, EntryKey } from "../business/entries";
import { SECTION_OF } from "../business/entries";
import { dayValues, hasAmount, POLICY_TOPICS } from "../business/details-forms";
import { useDayName } from "./day-name";
import { DayText } from "./day-fields";
import { useLanguageNames } from "./language-names";

// An entry of the Brain, or what a suggestion would make of one, in words: its name and its value. Every text
// in it may have come from a web page or a file, so it is text (never markup or a link) in a direction of its
// own.

// What an entry is called, as plain text (for a button's name too): the contact and the preferences by their
// section.
export function useEntryName() {
  const t = useTranslations();
  const dayName = useDayName();
  return (kind: ChangeKind, key: EntryKey): string => {
    switch (kind) {
      case "configuration":
        return t("Receptionist.configuration.changeTitle");
      case "hours":
        return dayName(key);
      case "policy": {
        const topic = POLICY_TOPICS.find((known) => known === key.topic);
        return topic ? t(`DetailsForm.policies.${topic}`) : "";
      }
      case "service":
      case "employee":
        return key.name ?? "";
      case "faq":
        return key.question ?? "";
      default:
        return t(`Details.sections.${SECTION_OF[kind]}.title`);
    }
  };
}

// The price and the length of a service in one line. A price that is not known is said, so that it never reads
// as free.
export function ServiceLine({
  kind,
  amount,
  minutes,
}: {
  kind: string | null;
  amount: number | string | null;
  minutes: number | null;
}) {
  const t = useTranslations("DetailsForm.services");
  const format = useFormatter();
  const price = format.number(Number(amount), {
    style: "currency",
    currency: "ILS",
    trailingZeroDisplay: "stripIfInteger",
  });
  return [
    !kind
      ? t("noPrice")
      : !hasAmount(kind)
        ? t("kinds.on_consultation")
        : kind === "from"
          ? t("fromPrice", { price })
          : price,
    ...(minutes ? [t("minutes", { count: minutes })] : []),
  ].join(" · ");
}

const LINES = "wrap-anywhere whitespace-pre-line";

// The fields that are known, each with its label.
function Fields({ fields }: { fields: [label: string, value?: string | null, ltr?: boolean][] }) {
  return (
    <dl className="flex flex-col gap-1">
      {fields.map(
        ([label, value, ltr]) =>
          value && (
            <div key={label} className="flex flex-wrap gap-x-2">
              <dt className="text-muted-foreground">{label}</dt>
              <dd className={LINES}>
                <bdi dir={ltr ? "ltr" : undefined}>{value}</bdi>
              </dd>
            </div>
          ),
      )}
    </dl>
  );
}

export const PlainText = ({ children }: { children: string }) => (
  <p className={LINES}>
    <bdi>{children}</bdi>
  </p>
);

export function EntryValue({ kind, entry }: AnyEntry) {
  const t = useTranslations("DetailsForm");
  const languageNames = useLanguageNames();
  switch (kind) {
    case "location":
      return (
        <Fields
          fields={[
            [t("contact.city"), entry.city],
            [t("contact.street"), entry.street],
            [t("contact.phone"), entry.phone, true],
            [t("contact.email"), entry.email, true],
            [t("contact.website"), entry.website, true],
            [t("contact.arrivalNotes"), entry.arrival_notes],
          ]}
        />
      );
    case "hours":
      return (
        <p className={LINES}>
          <DayText values={dayValues(entry)} />
        </p>
      );
    case "service":
      return (
        <>
          <p>
            <ServiceLine
              kind={entry.price_kind ?? null}
              amount={entry.price_amount ?? null}
              minutes={entry.duration_minutes ?? null}
            />
          </p>
          {entry.description && <PlainText>{entry.description}</PlainText>}
        </>
      );
    case "employee":
      return (
        <Fields
          fields={[
            [t("staff.role"), entry.role],
            [t("staff.specialties"), entry.specialties],
            [t("staff.notes"), entry.notes],
          ]}
        />
      );
    case "policy":
      return <PlainText>{entry.statement}</PlainText>;
    case "faq":
      return <PlainText>{entry.answer}</PlainText>;
    case "preferences":
      return (
        <Fields
          fields={[
            [t("preferences.greeting"), entry.greeting],
            [t("preferences.tone"), entry.tone],
            [
              t("preferences.replyLength"),
              entry.reply_length && t(`preferences.lengths.${entry.reply_length}`),
            ],
            [t("preferences.languages"), languageNames(entry.languages ?? ["he"])],
            [t("preferences.topicsToAvoid"), entry.topics_to_avoid],
            [t("preferences.handoffRules"), entry.handoff_rules],
          ]}
        />
      );
  }
}
