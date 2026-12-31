import { useLocale, useTranslations } from "next-intl";
import { buttonVariants, Card, PageHeader } from "@aibos/ui";
import type { Brain, LiveVersion } from "../api/brain";
import type { PublishView } from "../api/snapshots";
import type { BusinessView } from "../api/businesses";
import {
  entriesOf,
  FORMS,
  LIST_OF,
  storedValues,
  type FormName,
  type FormValues,
  type ListForm,
} from "../business/details-forms";
import { canEdit } from "../business/labels";
import type { SavedNote } from "../business/saved-change";
import { viewHref } from "../business/details-view";
import { detailsPath, type Section } from "../business/sections";
import { getPathname } from "../i18n/navigation";
import { BACK_LINE, BACK_LINK } from "./back-link";
import { DayText } from "./day-fields";
import { useDayName } from "./day-name";
import { DeleteEntry, DetailsForm } from "./details-form";
import { DraftBanner } from "./draft-banner";
import { ServiceLine } from "./entry-value";
import { LinkRow } from "./link-row";
import { SavedNotice } from "./undo";

export type Details = { business: BusinessView; brain: Brain; live: LiveVersion | null };
// The pages under the first one, which draw the banner (T363): also the publish view, or null when it could not be
// read. "הגדרות המזכירה" has `Details` alone.
export type BrainPage = Details & { publish: PublishView | null };

// The frame of every page under the first one: the way back (a cobalt link, like every link in running text), the
// kit's page header, the draft banner.
export function Frame({
  back,
  from,
  title,
  text,
  details,
  children,
}: {
  // The section to go back to from an entry; none is the landing page.
  back?: Section;
  // A section's own page goes back to that section on the landing page's facts tab (T213).
  from?: Section;
  title: React.ReactNode;
  text?: string;
  details: BrainPage;
  children: React.ReactNode;
}) {
  const t = useTranslations("Details");
  const locale = useLocale();
  return (
    <main className="flex flex-col gap-5">
      <header>
        <p className={BACK_LINE}>
          <a
            href={
              from && !back
                ? viewHref(
                    getPathname({ href: detailsPath(details.business.id), locale }),
                    "facts",
                    from,
                  )
                : getPathname({ href: detailsPath(details.business.id, back), locale })
            }
            className={BACK_LINK}
          >
            {back ? t(`sections.${back}.title`) : t("title")}
          </a>
        </p>
        <PageHeader
          title={title}
          titleProps={{ className: "wrap-anywhere" }}
          description={canEdit(details.business.role) ? text : t("readOnly")}
        />
      </header>
      <DraftBanner businessId={details.business.id} live={details.live} view={details.publish} />
      {children}
    </main>
  );
}

// What a list says about an entry: its name, and the line beside it.
function EntryName({ form, values }: { form: ListForm; values: FormValues }) {
  const dayName = useDayName();
  if (form === "dates") return dayName({ on_date: values.on_date });
  return <bdi>{form === "faqs" ? values.question : values.name}</bdi>;
}

function EntryLine({ form, values }: { form: ListForm; values: FormValues }) {
  if (form === "dates") return <DayText values={values} />;
  if (form === "faqs") return <bdi className="line-clamp-2">{values.answer}</bdi>;
  if (form === "staff") return <bdi>{values.role}</bdi>;
  return (
    <ServiceLine
      kind={values.price_kind ?? null}
      amount={values.price_amount ?? null}
      minutes={Number(values.duration_minutes) || null}
    />
  );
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
            {form === "dates" && <h2 className="text-h3">{t("dates.title")}</h2>}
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
              <span className="min-w-0 text-sm font-medium text-foreground wrap-anywhere">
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

// One section: its list, or its one form. The hours have both, the week and then the dated days. `note` is the
// save or the delete of an entry that came back here.
export function SectionView({
  section,
  details,
  note,
}: {
  section: Section;
  details: BrainPage;
  note: SavedNote | null;
}) {
  const t = useTranslations("Details");
  const week = useTranslations("DetailsForm.week");
  const { business, brain } = details;
  const list = LIST_OF[section];
  const form: FormName | null =
    section === "hours" ? "week" : section === "contact" || section === "policies" ? section : null;
  return (
    <Frame
      from={section}
      title={t(`sections.${section}.title`)}
      text={t(`sections.${section}.description`)}
      details={details}
    >
      {list && canEdit(business.role) && (
        <SavedNotice businessId={business.id} section={section} note={note} />
      )}
      {form === "week" && (
        <div>
          <h2 className="text-h3">{week("title")}</h2>
          <p className="mt-0.5 text-small text-muted-foreground">{week("hint")}</p>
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
  details: BrainPage;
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
