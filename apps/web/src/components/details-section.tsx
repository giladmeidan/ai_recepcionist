import { useFormatter, useLocale, useTranslations } from "next-intl";
import { buttonVariants, Card } from "@aibos/ui";
import type { Brain, LiveVersion } from "../api/brain";
import type { BusinessView } from "../api/businesses";
import {
  entriesOf,
  FORMS,
  hasAmount,
  LIST_OF,
  storedValues,
  type FormName,
  type FormValues,
  type ListForm,
} from "../business/details-forms";
import { canEdit } from "../business/labels";
import { detailsPath, type Section } from "../business/sections";
import { getPathname } from "../i18n/navigation";
import { DayText } from "./day-fields";
import { DeleteEntry, DetailsForm } from "./details-form";
import { DraftBanner } from "./draft-banner";
import { LinkRow } from "./link-row";

type Details = { business: BusinessView; brain: Brain; live: LiveVersion | null };

// The frame of every page under a section: the way back, the title, the draft banner.
function Frame({
  back,
  title,
  text,
  details,
  children,
}: {
  // The section to go back to from an entry; none is the landing page.
  back?: Section;
  title: React.ReactNode;
  text?: string;
  details: Details;
  children: React.ReactNode;
}) {
  const t = useTranslations("Details");
  const locale = useLocale();
  return (
    <main className="flex flex-col gap-5">
      <header>
        <p className="mb-4 text-small">
          <a
            href={getPathname({ href: detailsPath(details.business.id, back), locale })}
            className="relative rounded-sm font-medium text-primary underline underline-offset-4 after:absolute after:-inset-x-1 after:-inset-y-3.5 after:content-[''] hover:text-primary-hover"
          >
            {back ? t(`sections.${back}.title`) : t("title")}
          </a>
        </p>
        <h1 className="text-2xl font-medium wrap-anywhere">{title}</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          {canEdit(details.business.role) ? text : t("readOnly")}
        </p>
      </header>
      <DraftBanner live={details.live} />
      {children}
    </main>
  );
}

// What a list says about an entry: its name, and the line beside it. "Not filled in" is said, so an empty
// price never reads as free.
function EntryName({ form, values }: { form: ListForm; values: FormValues }) {
  const format = useFormatter();
  if (form === "dates") {
    return format.dateTime(new Date(`${values.on_date}T00:00:00Z`), {
      dateStyle: "full",
      timeZone: "UTC",
    });
  }
  return <bdi>{form === "faqs" ? values.question : values.name}</bdi>;
}

function EntryLine({ form, values }: { form: ListForm; values: FormValues }) {
  const t = useTranslations("DetailsForm.services");
  const format = useFormatter();
  if (form === "dates") return <DayText values={values} />;
  if (form === "faqs") return <bdi className="line-clamp-2">{values.answer}</bdi>;
  if (form === "staff") return <bdi>{values.role}</bdi>;
  const kind = values.price_kind ?? "";
  const price = format.number(Number(values.price_amount), {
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
    ...(values.duration_minutes ? [t("minutes", { count: Number(values.duration_minutes) })] : []),
  ].join(" · ");
}

function EntryList({ form, details }: { form: ListForm; details: Details }) {
  const t = useTranslations("DetailsForm");
  const locale = useLocale();
  const { business, brain } = details;
  const entries = entriesOf(form, brain);
  const edits = canEdit(business.role);
  const path = detailsPath(business.id, FORMS[form].section);
  return (
    <Card className="p-0">
      {/* Nothing to say above a list that cannot be added to. */}
      {(edits || form === "dates" || entries.length === 0) && (
        <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-4">
          <div className="min-w-0 flex-1">
            {form === "dates" && <h2 className="text-base font-medium">{t("dates.title")}</h2>}
            {entries.length === 0 && (
              <p className="text-sm text-muted-foreground">{t(`${form}.empty`)}</p>
            )}
          </div>
          {edits && (
            <a
              href={getPathname({ href: `${path}/new`, locale })}
              className={buttonVariants({ variant: form === "dates" ? "secondary" : "default" })}
            >
              {t(`${form}.add`)}
            </a>
          )}
        </div>
      )}
      <ul>
        {entries.map(({ id }) => {
          const values = storedValues(form, brain, id)!;
          return (
            <LinkRow key={id} href={getPathname({ href: `${path}/${id}`, locale })}>
              <span className="min-w-0 text-base wrap-anywhere">
                <EntryName form={form} values={values} />
              </span>
              <span className="min-w-0 text-small wrap-anywhere text-muted-foreground sm:max-w-1/2 sm:text-end">
                <EntryLine form={form} values={values} />
              </span>
            </LinkRow>
          );
        })}
      </ul>
    </Card>
  );
}

// One section: its list, or its one form. The hours have both, the week and then the dated days.
export function SectionView({ section, details }: { section: Section; details: Details }) {
  const t = useTranslations("Details");
  const week = useTranslations("DetailsForm.week");
  const { business, brain } = details;
  const list = LIST_OF[section];
  const form: FormName | null =
    section === "hours"
      ? "week"
      : section === "contact" || section === "policies" || section === "preferences"
        ? section
        : null;
  return (
    <Frame
      title={t(`sections.${section}.title`)}
      text={t(`sections.${section}.description`)}
      details={details}
    >
      {form === "week" && (
        <div>
          <h2 className="text-base font-medium">{week("title")}</h2>
          <p className="text-small text-muted-foreground">{week("hint")}</p>
        </div>
      )}
      {form && (
        <DetailsForm
          form={form}
          businessId={business.id}
          stored={storedValues(form, brain)!}
          readOnly={!canEdit(business.role)}
        />
      )}
      {list && <EntryList form={list} details={details} />}
    </Frame>
  );
}

// One entry of a list, or (`entry` null) a new one. A role that may not edit sees the entry's values, and
// nothing under "new".
export function EntryView({
  form,
  entry,
  details,
}: {
  form: ListForm;
  entry: { id: string; values: FormValues } | null;
  details: Details;
}) {
  const t = useTranslations("DetailsForm");
  const { business, brain } = details;
  const edits = canEdit(business.role);
  return (
    <Frame
      back={FORMS[form].section}
      title={entry ? <EntryName form={form} values={entry.values} /> : t(`${form}.new`)}
      text={form === "dates" ? t("dates.hint") : undefined}
      details={details}
    >
      {(entry || edits) && (
        <DetailsForm
          form={form}
          businessId={business.id}
          entryId={entry?.id}
          stored={entry?.values ?? storedValues(form, brain)!}
          readOnly={!edits}
        />
      )}
      {entry && edits && <DeleteEntry form={form} businessId={business.id} entryId={entry.id} />}
    </Frame>
  );
}
