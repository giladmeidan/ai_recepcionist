import { useLocale, useTranslations } from "next-intl";
import type { BusinessView } from "../api/businesses";
import type { Proposals, Waiting } from "../api/proposals";
import { canEdit } from "../business/labels";
import { suggestionPath } from "../business/sections";
import { suggestedEntry } from "../business/suggestion-forms";
import {
  CONFLICTS,
  groupsOf,
  isCard,
  isCritical,
  lineCount,
  mayGoInBulk,
  seenOf,
  type Line,
} from "../business/suggestions";
import { getPathname } from "../i18n/navigation";
import {
  alikeFields,
  BrainSource,
  BrainValue,
  OptionNotes,
  OptionValue,
  Sources,
  SuggestionContent,
  SuggestionLine,
  SuggestionPill,
  useSuggestionName,
} from "./suggestion-content";
import { WaitingList } from "./waiting-list";

// What each suggestion is called here. Those of one name (from a page and from a file, say) are told apart by number,
// so no two buttons have one name. `title` is the plain text (for the buttons' names); `shown` is the same words drawn
// with only the name isolated in its own direction, so an English page reads "Keratin, suggestion 1 of 2" left to
// right even when the name is Hebrew.
const MARK = "\u2063";

function useTitles(
  waiting: readonly Waiting[],
): Map<string, { title: string; shown: React.ReactNode }> {
  const t = useTranslations("Suggestions");
  const nameOf = useSuggestionName();
  const same = new Map<string, Waiting[]>();
  for (const one of waiting) {
    const name = nameOf(one);
    same.set(name, [...(same.get(name) ?? []), one]);
  }
  return new Map(
    [...same].flatMap(([name, ones]) =>
      ones.map(({ id }, index) => {
        const of = { name, index: index + 1, count: ones.length };
        if (ones.length === 1) return [id, { title: name, shown: <bdi>{name}</bdi> }] as const;
        const [before = "", after = ""] = t("one", { ...of, name: MARK }).split(MARK);
        const shown = (
          <>
            {before}
            <bdi>{name}</bdi>
            {after}
          </>
        );
        return [id, { title: t("one", of), shown }] as const;
      }),
    ),
  );
}

// The suggestions that wait: first the cards (sets of values that differ, and a lone value that replaces one the Brain
// has, T209), then the groups of ADR-010, each fact a line that opens (T213). Duplicates are one line with all their
// sources. Each says everything a decision needs. The words are made here and the choosing and deciding are
// `waiting-list.tsx` and `conflict-card.tsx`. A role that may not edit sees the same, with no control.
export function WaitingSuggestions({
  business,
  proposals,
  approved,
}: {
  business: BusinessView;
  proposals: Pick<Proposals, "waiting" | "more" | "origins">;
  // One was just approved on its own page.
  approved: boolean;
}) {
  const t = useTranslations("Suggestions");
  const locale = useLocale();
  const nameOf = useSuggestionName();
  const { waiting, more, origins } = proposals;
  const edits = canEdit(business.role);
  const grouped = groupsOf(waiting);
  // The lead of each line stands for it: the others are named in `also`.
  const titles = useTitles(grouped.flatMap(({ sets }) => sets.flat().map((line) => line[0]!)));
  const total = lineCount(waiting);
  const rowOf = (line: Line, hide: readonly string[] = []) => {
    const [one, ...also] = line as [Waiting, ...Waiting[]];
    const { title, shown } = titles.get(one.id)!;
    return {
      id: one.id,
      ids: line.map(({ id }) => id),
      title,
      shown,
      seen: seenOf(one),
      whole: one.after !== null,
      bulk: mayGoInBulk(one),
      href: getPathname({ href: suggestionPath(business.id, one.id), locale }),
      pill: <SuggestionPill one={one} />,
      line: <SuggestionLine one={one} also={also} />,
      content: <SuggestionContent one={one} also={also} name={title} edits={edits} />,
      value: <OptionValue one={one} hide={hide} />,
      sources: <Sources line={line} name={title} />,
      notes: <OptionNotes one={one} edits={edits} />,
      kind: one.kind,
      similar: one.similar,
    };
  };
  // A set that is one card: each value once, and the Brain's when it is about an entry that is there.
  const cardOf = (set: Line[]) => {
    const lead = set[0]![0]!;
    const known = set.map((line) => line[0]!).find(({ before }) => before !== null);
    const before = (known?.before ?? null) as
      (Record<string, unknown> & { source: string; updated_at: string; id?: string }) | null;
    const wholes = set.map((line) => line[0]!).filter(({ after }) => after !== null);
    const hide =
      wholes.length + (before ? 1 : 0) > 1
        ? alikeFields(lead.kind, [...wholes.map(suggestedEntry), ...(before ? [before] : [])])
        : [];
    const origin =
      before === null
        ? null
        : (origins.find(
            ({ kind, entry_id }) => kind === lead.kind && entry_id === (before.id ?? null),
          ) ?? null);
    return {
      name: nameOf(lead),
      card: {
        brain: before && {
          seen: known!.before!.updated_at,
          value: <BrainValue kind={lead.kind} entry={before} hide={hide} />,
          source: <BrainSource entry={before} origin={origin} timeZone={business.time_zone} />,
        },
        partial: more,
      },
      rows: set.map((line) => rowOf(line, hide)),
    };
  };
  const cards = grouped.flatMap(({ sets }) => sets.filter(isCard));
  return (
    <WaitingList
      businessId={business.id}
      edits={edits}
      approved={approved && edits}
      count={total === 0 ? null : t(more ? "countMore" : "count", { count: total })}
      intro={total === 0 ? t("empty") : t(edits ? "hint" : "hintReadOnly")}
      more={more ? t("more", { count: total }) : null}
      groups={[
        ...(cards.length === 0
          ? []
          : [
              {
                group: CONFLICTS,
                title: "",
                count: "",
                critical: true,
                sets: cards.map(cardOf),
              },
            ]),
        ...grouped
          .map(({ group, sets }) => ({ group, sets: sets.filter((set) => !isCard(set)) }))
          .filter(({ sets }) => sets.length > 0)
          .map(({ group, sets }) => ({
            group,
            title: t(`groups.${group}`),
            count: t("count", { count: sets.length }),
            critical: isCritical(group),
            sets: sets.map((set) => ({ name: "", card: null, rows: [rowOf(set[0]!)] })),
          })),
      ]}
    />
  );
}
