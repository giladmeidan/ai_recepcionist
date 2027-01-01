import { useLocale, useTranslations } from "next-intl";
import type { EntryKey } from "../business/entries";
import { SECTION_OF } from "../business/entries";
import { detailsPath, publishPath } from "../business/sections";
import { getPathname } from "../i18n/navigation";
import type { ClosingLine, LeftOut } from "../setup/view";
import { useEntryName } from "./entry-value";

// What the setup screen says by itself (T370): which details of an answer were not recorded, and the line under an
// answer that no reply follows. A detail's name came from a message through the model: it is text, and never decides the
// link, which is its kind's section.
const LINK = "font-medium text-brand underline underline-offset-4 hover:text-brand-hover";

// The words of a field, from the forms. One that is not here (the entry's own name, a policy's text) adds nothing to the
// name beside it.
const FIELD_LABEL: Record<string, string> = {
  city: "DetailsForm.contact.city",
  street: "DetailsForm.contact.street",
  phone: "DetailsForm.contact.phone",
  email: "DetailsForm.contact.email",
  website: "DetailsForm.contact.website",
  arrival_notes: "DetailsForm.contact.arrivalNotes",
  is_closed: "DetailsForm.day.state",
  opens_at: "DetailsForm.day.opensAt",
  closes_at: "DetailsForm.day.closesAt",
  break_starts_at: "DetailsForm.day.breakStartsAt",
  break_ends_at: "DetailsForm.day.breakEndsAt",
  note: "DetailsForm.day.note",
  description: "DetailsForm.services.description",
  price_kind: "DetailsForm.services.priceKind",
  price_amount: "DetailsForm.services.priceKind",
  duration_minutes: "Playground.facts.fields.duration_minutes",
  extra: "Catalog.clarify.extra.label",
  role: "DetailsForm.staff.role",
  specialties: "DetailsForm.staff.specialties",
  notes: "DetailsForm.staff.notes",
  greeting: "DetailsForm.preferences.greeting",
  tone: "DetailsForm.preferences.tone",
  handoff_rules: "DetailsForm.preferences.handoffRules",
  topics_to_avoid: "DetailsForm.preferences.topicsToAvoid",
};

const WEEKDAYS = ["sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday"];

// What names the entry, in the form `useEntryName` reads.
function keyOf({ kind, name }: LeftOut): EntryKey {
  const nothing = { name: null, question: null, topic: null, weekday: null, on_date: null };
  if (name === null) return nothing;
  switch (kind) {
    case "hours":
      return WEEKDAYS.includes(name)
        ? { ...nothing, weekday: WEEKDAYS.indexOf(name) }
        : { ...nothing, on_date: name };
    case "policy":
      return { ...nothing, topic: name as EntryKey["topic"] };
    case "faq":
      return { ...nothing, question: name };
    default:
      return { ...nothing, name };
  }
}

export function useLeftOutWords() {
  const t = useTranslations();
  const entryName = useEntryName();
  return (item: LeftOut): { name: string; fields: string } => {
    const section = t(`Details.sections.${SECTION_OF[item.kind]}.title`);
    const labels = item.fields.flatMap((field) => {
      const key = FIELD_LABEL[field];
      return key === undefined ? [] : [t(key as Parameters<typeof t>[0])];
    });
    return {
      name: (item.name !== null && entryName(item.kind, keyOf(item))) || section,
      fields: [...new Set(labels)].join(", "),
    };
  };
}

export function LeftOutList({ items, businessId }: { items: LeftOut[]; businessId: string }) {
  const t = useTranslations("Setup.after");
  const locale = useLocale();
  const words = useLeftOutWords();
  return (
    <div className="flex flex-col gap-1.5 text-small" data-testid="left-out">
      <p className="font-medium">{t("leftOut", { count: items.length })}</p>
      <ul className="flex list-none flex-col gap-1.5 p-0">
        {items.map((item, index) => {
          const { name, fields } = words(item);
          return (
            <li
              key={index}
              className="flex flex-wrap items-center justify-between gap-x-3 gap-y-0.5 rounded-lg bg-background px-3 py-2"
            >
              <p className="min-w-0 wrap-anywhere">
                <bdi className="font-medium">{name}</bdi>
                {fields !== "" && ` (${fields})`}
                <span className="text-muted-foreground">: {t(`reasons.${item.reason}`)}</span>
              </p>
              <a
                href={getPathname({
                  href: detailsPath(businessId, SECTION_OF[item.kind]),
                  locale,
                })}
                aria-label={t("fillOf", { name })}
                className={`inline-flex min-h-11 items-center sm:min-h-0 ${LINK}`}
              >
                {t("fill")}
              </a>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

export function ClosingText({
  line,
  businessId,
  suggestionsHref,
}: {
  line: ClosingLine;
  businessId: string;
  suggestionsHref: string;
}) {
  const t = useTranslations("Setup.after");
  const locale = useLocale();
  const publishHref = getPathname({ href: publishPath(businessId), locale });
  const to = (href: string) =>
    function Link(text: React.ReactNode) {
      return (
        <a href={href} className={LINK}>
          {text}
        </a>
      );
    };
  return (
    <p data-testid="closing-line">
      {t.rich(`line.${line}`, { publish: to(publishHref), review: to(suggestionsHref) })}
    </p>
  );
}
