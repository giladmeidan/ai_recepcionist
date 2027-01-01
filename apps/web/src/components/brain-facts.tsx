import { useTranslations } from "next-intl";
import { Card, cn } from "@aibos/ui";
import type { Brain } from "../api/brain";
import type { Origin } from "../api/proposals";
import { searchText, shownFacts, viewHref } from "../business/details-view";
import { originOf, type BrainFact } from "../business/entries";
import { detailsPath, filledIn, SECTIONS, type Section } from "../business/sections";
import { Link } from "../i18n/navigation";
import { EntryValue, useEntryName } from "./entry-value";
import { FactSearch, type SearchSection } from "./fact-search";
import { CELL, FactsTable, STICKY } from "./facts-table";
import { FACTS_ID, LINK } from "./overview-parts";
import { ScrollRow } from "./scroll-row";
import { FactSource } from "./source-line";
import { StatusPill } from "./status-pill";

// What the receptionist knows: a menu of the sections (beside the table from 1280 px; above it, as a row of chips that
// scrolls, below that, where the sidebar leaves too little room for both) and one section at a time, as the design's
// table (Knowledge:
// fact, value, source), and a search across all of them (T213). Everything here is approved, so no row says so. Every
// row says its source; the owner's own word, typed or said in the interview, says "you" (T222). The links are the
// router's: a full load would end an upload that goes on (T378).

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
  name,
  origin,
  href,
}: {
  fact: BrainFact;
  name: string;
  origin: Origin | null;
  // The fact's own form, when it has one that is not the section's.
  href: string | null;
}) {
  // The one entry of its section is called what the section is, just above it.
  const named = fact.id !== null;
  return (
    <tr className="border-t group/fact transition-[background-color] hover:bg-background">
      {named && (
        <th
          scope="row"
          className={cn(
            CELL,
            STICKY,
            "bg-card font-medium wrap-anywhere transition-[background-color] group-hover/fact:bg-background",
          )}
        >
          {href ? (
            <Link
              href={href}
              prefetch={false}
              className="-my-3 inline-block min-w-11 py-3 text-brand underline decoration-accent-border underline-offset-4 hover:text-brand-hover hover:decoration-current"
            >
              <bdi>{name}</bdi>
            </Link>
          ) : (
            <bdi>{name}</bdi>
          )}
        </th>
      )}
      <td colSpan={named ? 1 : 2} className={cn(CELL, "min-w-0 wrap-anywhere")}>
        <EntryValue {...fact} />
      </td>
      <td className={CELL}>
        <FactSource source={fact.source} origin={origin} name={name} />
      </td>
    </tr>
  );
}

// The sections, as links. On a phone a row that scrolls sideways; a dot where a suggestion waits.
function SectionMenu({
  path,
  brain,
  current,
  waiting,
}: {
  path: string;
  brain: Brain;
  current: Section;
  waiting: ReadonlySet<Section>;
}) {
  const t = useTranslations("Details");
  return (
    <nav aria-label={t("sectionsLabel")} className="min-w-0 xl:sticky xl:top-4">
      <ScrollRow className="flex gap-1.5 overflow-x-auto xl:flex-col xl:gap-0.5 xl:overflow-visible">
        {SECTIONS.map((section) => {
          const count = shownFacts(section, brain).length;
          const here = section === current;
          return (
            <li key={section} className="shrink-0">
              <Link
                href={viewHref(path, "facts", section)}
                prefetch={false}
                aria-current={here ? "page" : undefined}
                className={cn(
                  "relative flex min-h-11 items-center gap-2 rounded-lg px-3 text-sm whitespace-nowrap transition-[color,background-color,border-color] max-xl:border",
                  here
                    ? "bg-accent font-medium text-primary max-xl:border-accent-border"
                    : "text-muted-foreground hover:bg-secondary hover:text-foreground max-xl:bg-card",
                )}
              >
                {t(`sections.${section}.title`)}
                {waiting.has(section) && (
                  <span className="size-1.5 shrink-0 rounded-full bg-warning">
                    <span className="sr-only">{t("waitingHere")}</span>
                  </span>
                )}
                {count > 0 && (
                  <span className="ms-auto text-caption text-muted-foreground">{count}</span>
                )}
              </Link>
            </li>
          );
        })}
      </ScrollRow>
    </nav>
  );
}

// `origins` is empty when they could not be read: each fact then says only who stands behind it. `waiting`: the
// sections that have a suggestion waiting.
export function BrainFacts({
  businessId,
  brain,
  origins,
  waiting,
  edits,
  section: current,
}: {
  businessId: string;
  brain: Brain;
  origins: readonly Origin[];
  waiting: ReadonlySet<Section>;
  edits: boolean;
  section: Section;
}) {
  const t = useTranslations("Details");
  const entryName = useEntryName();

  const rowsOf = (section: Section) => {
    const path = detailsPath(businessId, section);
    return shownFacts(section, brain).map((fact) => {
      const name = entryName(fact.kind, fact.entry as object);
      // Days of the week and policies are edited together, in the section's one form.
      const own =
        fact.kind === "service" ||
        fact.kind === "employee" ||
        fact.kind === "faq" ||
        (fact.kind === "hours" && fact.entry.on_date != null);
      const key = fact.id ?? fact.kind;
      return {
        key,
        text: searchText(name, t(`sections.${section}.title`), fact.entry),
        row: (
          <Fact
            key={key}
            fact={fact}
            name={name}
            origin={originOf(origins, fact.kind, fact.id)}
            href={own ? `${path}/${fact.id}` : null}
          />
        ),
      };
    });
  };
  const all: SearchSection[] = SECTIONS.map((section) => ({
    section,
    title: t(`sections.${section}.title`),
    rows: rowsOf(section),
  }));

  const title = t(`sections.${current}.title`);
  const rows = all.find((one) => one.section === current)!.rows;
  const shown = shownFacts(current, brain);
  const oneEntry = shown.length === 1 && shown[0]!.id === null;
  const action = t(!edits ? "view" : rows.length > 0 ? "edit" : "fill");
  return (
    <section aria-labelledby={FACTS_ID} className="flex flex-col gap-3">
      <h2 id={FACTS_ID} tabIndex={-1} className="sr-only">
        {t("sectionsTitle")}
      </h2>
      <div className="grid grid-cols-[minmax(0,1fr)] gap-4 xl:grid-cols-[12rem_minmax(0,1fr)] xl:items-start">
        <SectionMenu
          path={detailsPath(businessId)}
          brain={brain}
          current={current}
          waiting={waiting}
        />
        {/* Keyed by the section: a move to another one starts with an empty search, which would cover it. */}
        <FactSearch key={current} sections={all}>
          <Card className="p-0">
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 px-5 py-1.5">
              <h3 id={`${FACTS_ID}-${current}`} className="text-h3">
                {title}
              </h3>
              <Summary section={current} brain={brain} />
              <Link
                href={detailsPath(businessId, current)}
                prefetch={false}
                aria-label={t("sectionLink", { action, section: title })}
                className={`ms-auto inline-flex h-11 min-w-11 items-center justify-end px-1 text-small ${LINK}`}
              >
                {action}
              </Link>
            </div>
            {rows.length > 0 && (
              <FactsTable labelledBy={`${FACTS_ID}-${current}`} head={!oneEntry}>
                {rows.map((row) => row.row)}
              </FactsTable>
            )}
          </Card>
        </FactSearch>
      </div>
    </section>
  );
}
