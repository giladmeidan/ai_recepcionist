import { useLocale, useTranslations } from "next-intl";
import type { BusinessView } from "../api/businesses";
import type { Proposals, Waiting } from "../api/proposals";
import { canEdit } from "../business/labels";
import { suggestionPath } from "../business/sections";
import { CONFLICTS, groupsOf, isCritical, mayGoInBulk, seenOf } from "../business/suggestions";
import { getPathname } from "../i18n/navigation";
import {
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

// The suggestions that wait: first the sets of those that differ, each a card of its own, then the groups of ADR-010,
// each suggestion a line that opens (T213). Each says everything a decision needs. The words are made here and the
// choosing and deciding are `waiting-list.tsx`. A role that may not edit sees the same, with no control.
export function WaitingSuggestions({
  business,
  proposals,
  approved,
}: {
  business: BusinessView;
  proposals: Pick<Proposals, "waiting" | "more">;
  // One was just approved on its own page.
  approved: boolean;
}) {
  const t = useTranslations("Suggestions");
  const locale = useLocale();
  const nameOf = useSuggestionName();
  const { waiting, more } = proposals;
  const edits = canEdit(business.role);
  const titles = useTitles(waiting);
  const total = waiting.length;
  const rowOf = (one: Waiting, differShown: boolean) => {
    const { title, shown } = titles.get(one.id)!;
    return {
      id: one.id,
      title,
      shown,
      seen: seenOf(one),
      whole: one.after !== null,
      bulk: mayGoInBulk(one),
      href: getPathname({ href: suggestionPath(business.id, one.id), locale }),
      pill: <SuggestionPill one={one} />,
      line: <SuggestionLine one={one} />,
      content: <SuggestionContent one={one} name={title} edits={edits} differShown={differShown} />,
    };
  };
  const grouped = groupsOf(waiting);
  const differing = grouped.flatMap(({ sets }) => sets.filter((set) => set.length > 1));
  return (
    <WaitingList
      businessId={business.id}
      edits={edits}
      approved={approved && edits}
      count={total === 0 ? null : t(more ? "countMore" : "count", { count: total })}
      intro={total === 0 ? t("empty") : t(edits ? "hint" : "hintReadOnly")}
      more={more ? t("more", { count: total }) : null}
      groups={[
        ...(differing.length === 0
          ? []
          : [
              {
                group: CONFLICTS,
                title: "",
                count: "",
                critical: true,
                sets: differing.map((set) => ({
                  name: nameOf(set[0]!),
                  differ: t("differ", { count: set.length }),
                  rows: set.map((one) => rowOf(one, true)),
                })),
              },
            ]),
        ...grouped
          .map(({ group, sets }) => ({ group, sets: sets.filter((set) => set.length === 1) }))
          .filter(({ sets }) => sets.length > 0)
          .map(({ group, sets }) => ({
            group,
            title: t(`groups.${group}`),
            count: t("count", { count: sets.length }),
            critical: isCritical(group),
            sets: sets.map((set) => ({ name: "", differ: null, rows: [rowOf(set[0]!, false)] })),
          })),
      ]}
    />
  );
}
