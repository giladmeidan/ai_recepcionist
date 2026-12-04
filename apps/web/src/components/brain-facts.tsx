import { useLocale, useTranslations } from "next-intl";
import { Card } from "@aibos/ui";
import type { Brain } from "../api/brain";
import type { Origin } from "../api/proposals";
import { factsOf, originOf, type BrainFact } from "../business/entries";
import { detailsPath, filledIn, SECTIONS, type Section } from "../business/sections";
import { getPathname } from "../i18n/navigation";
import { EntryValue, useEntryName } from "./entry-value";
import { FACTS_ID, LINK } from "./overview-parts";
import { FactSource } from "./source-line";
import { StatusPill } from "./status-pill";

// Every fact of the Brain by section: the design's table (Knowledge.dc.html: fact, value, source, status), as
// rows that stack on a phone. What is in the Brain is approved, so that is every row's status.

// How much is in a section, or that nothing is. The contact and the preferences are one entry, which is there to
// read.
function Summary({ section, brain }: { section: Section; brain: Brain }) {
  const t = useTranslations("Details");
  const filled = filledIn(section, brain);
  if (filled === "filled") return null;
  if (filled.length === 0) return <StatusPill tone="neutral">{t("notFilled")}</StatusPill>;
  return (
    <span className="text-small text-muted-foreground">
      {filled.map(({ of, count }) => t(`counts.${of}`, { count })).join(" · ")}
    </span>
  );
}

function Fact({
  fact,
  origin,
  href,
}: {
  fact: BrainFact;
  origin: Origin | null;
  // The fact's own form, when it has one that is not the section's.
  href: string | null;
}) {
  const t = useTranslations("Details");
  const name = useEntryName()(fact.kind, fact.entry as object);
  // The one entry of its section is called what the section is, just above it.
  const named = fact.id !== null;
  return (
    <li className="grid gap-x-6 gap-y-2 border-t px-5 py-3.5 sm:grid-cols-[minmax(0,10rem)_minmax(0,1fr)_minmax(0,15rem)]">
      {named && (
        <p className="text-sm font-medium wrap-anywhere">
          {href ? (
            <a
              href={href}
              className="-my-3 inline-block min-w-11 py-3 underline decoration-muted-foreground underline-offset-4 hover:text-primary-hover"
            >
              <bdi>{name}</bdi>
            </a>
          ) : (
            <bdi>{name}</bdi>
          )}
        </p>
      )}
      <div className={named ? "min-w-0 text-sm" : "min-w-0 text-sm sm:col-span-2"}>
        <EntryValue {...fact} />
      </div>
      <div className="flex min-w-0 items-start justify-between gap-3">
        <FactSource source={fact.source} origin={origin} name={name} />
        <StatusPill tone="approved">{t("approved")}</StatusPill>
      </div>
    </li>
  );
}

// `origins` is empty when they could not be read: each fact then says only who stands behind it.
export function BrainFacts({
  businessId,
  brain,
  origins,
  edits,
}: {
  businessId: string;
  brain: Brain;
  origins: readonly Origin[];
  edits: boolean;
}) {
  const t = useTranslations("Details");
  const locale = useLocale();
  return (
    <section className="flex flex-col gap-4">
      <h2 id={FACTS_ID} tabIndex={-1} className="scroll-mt-4 text-lg font-medium">
        {t("sectionsTitle")}
      </h2>
      {SECTIONS.map((section) => {
        const path = detailsPath(businessId, section);
        const title = t(`sections.${section}.title`);
        // A row that was saved empty says nothing, so the section is as good as empty.
        const facts = filledIn(section, brain).length > 0 ? factsOf(section, brain) : [];
        const action = t(!edits ? "view" : facts.length > 0 ? "edit" : "fill");
        return (
          <Card key={section} className="p-0">
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 px-5 py-1.5">
              <h3 className="text-base font-medium">{title}</h3>
              <Summary section={section} brain={brain} />
              <a
                href={getPathname({ href: path, locale })}
                aria-label={t("sectionLink", { action, section: title })}
                className={`ms-auto inline-flex h-11 min-w-11 items-center justify-end px-1 text-small ${LINK}`}
              >
                {action}
              </a>
            </div>
            {facts.length > 0 && (
              <ul>
                {facts.map((fact) => {
                  // Days of the week and policies are edited together, in the section's one form.
                  const own =
                    fact.kind === "service" ||
                    fact.kind === "employee" ||
                    fact.kind === "faq" ||
                    (fact.kind === "hours" && fact.entry.on_date != null);
                  return (
                    <Fact
                      key={fact.id ?? fact.kind}
                      fact={fact}
                      origin={originOf(origins, fact.kind, fact.id)}
                      href={own ? getPathname({ href: `${path}/${fact.id}`, locale }) : null}
                    />
                  );
                })}
              </ul>
            )}
          </Card>
        );
      })}
    </section>
  );
}
